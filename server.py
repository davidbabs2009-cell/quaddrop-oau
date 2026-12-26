import base64
import csv
import hashlib
import hmac
import io
import json
import mimetypes
import os
import re
import secrets
import urllib.error
import urllib.request
from datetime import datetime, timezone
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import db

PUBLIC_DIR = Path(__file__).parent / "public"
SESSION_COOKIE = "qd_session"
SESSION_TTL = 60 * 60 * 24 * 14  # 14 days

CSP_HEADER = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline'; "
    "style-src 'self' 'unsafe-inline' https://api.fontshare.com https://fonts.googleapis.com; "
    "font-src 'self' https://cdn.fontshare.com https://api.fontshare.com https://fonts.gstatic.com data:; "
    "img-src 'self' data: blob: https://*.public.blob.vercel-storage.com; "
    "media-src 'self' blob:; "
    "connect-src 'self'; "
    "frame-ancestors 'none'; "
    "base-uri 'self'; "
    "form-action 'self'"
)

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "Content-Security-Policy": CSP_HEADER,
}


def hash_session_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def safe_csv_cell(val) -> str:
    """Prevent Excel/Google Sheets CSV formula injection (OWASP defense)."""
    s = str(val if val is not None else "")
    if s and s[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + s
    return s


def normalize_ng_phone(raw: str) -> str:
    digits = re.sub(r"\D", "", str(raw or ""))
    if digits.startswith("234") and len(digits) == 13:
        digits = "0" + digits[3:]
    return digits


def canonical_email(raw: str) -> str:
    email = str(raw or "").strip().lower()
    if "@" not in email:
        return email
    local, domain = email.split("@", 1)
    if "+" in local:
        local = local.split("+", 1)[0]
    if domain in ("gmail.com", "googlemail.com"):
        local = local.replace(".", "")
        domain = "gmail.com"
    return f"{local}@{domain}"


def check_rate_limit(conn, bucket: str, client_key: str, max_hits: int, window_secs: int) -> bool:
    ts = db.now_ts()
    cutoff = ts - window_secs
    conn.execute("DELETE FROM rate_limits WHERE created_at < ?", (cutoff,))
    cnt = conn.execute(
        "SELECT COUNT(*) AS c FROM rate_limits WHERE bucket = ? AND client_key = ? AND created_at >= ?",
        (bucket, client_key, cutoff),
    ).fetchone()["c"]
    return int(cnt) < max_hits


def record_rate_hit(conn, bucket: str, client_key: str):
    conn.execute(
        "INSERT INTO rate_limits (bucket, client_key, created_at) VALUES (?, ?, ?)",
        (bucket, client_key, db.now_ts()),
    )


def clear_rate_hits(conn, bucket: str, client_key: str):
    conn.execute(
        "DELETE FROM rate_limits WHERE bucket = ? AND client_key = ?",
        (bucket, client_key),
    )


def hash_otp(code: str) -> str:
    return hashlib.sha256(code.strip().encode("utf-8")).hexdigest()


def generate_otp() -> str:
    return f"{secrets.randbelow(900000) + 100000}"


def paystack_api_call(method: str, endpoint: str, payload: dict | None = None) -> dict:
    if not db.PAYSTACK_SECRET_KEY:
        raise APIError(503, "Paystack is not configured yet. Add PAYSTACK_SECRET_KEY in Vercel settings.")
    url = f"https://api.paystack.co{endpoint}"
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(
        url,
        data=data,
        headers={
            "Authorization": f"Bearer {db.PAYSTACK_SECRET_KEY}",
            "Content-Type": "application/json",
            "User-Agent": "QuadDrop-OAU/1.0",
        },
        method=method,
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="replace")
        try:
            err_msg = json.loads(raw).get("message") or raw
        except Exception:
            err_msg = raw
        raise APIError(502, f"Paystack error: {err_msg[:180]}")
    except Exception as e:
        raise APIError(502, f"Could not reach Paystack: {e}")


def credit_payment_intent(conn, reference: str, paid_kobo: int, channel: str = "Paystack") -> tuple[bool, dict | None]:
    intent = conn.execute(
        "SELECT * FROM payment_intents WHERE reference = ?", (reference,)
    ).fetchone()
    if not intent:
        return False, None
    if intent["status"] == "completed":
        return False, dict(intent)
    expected_kobo = int(intent["amount_ngn"]) * 100
    if int(paid_kobo) < expected_kobo:
        return False, dict(intent)

    ts = db.now_ts()
    conn.execute(
        "UPDATE payment_intents SET status = 'completed', completed_at = ? WHERE id = ? AND status = 'pending'",
        (ts, intent["id"]),
    )
    check = conn.execute("SELECT status FROM payment_intents WHERE id = ?", (intent["id"],)).fetchone()
    if not check or check["status"] != "completed":
        return False, dict(intent)

    amt = int(intent["amount_ngn"])
    conn.execute(
        "UPDATE users SET wallet_balance_ngn = wallet_balance_ngn + ? WHERE id = ?",
        (amt, intent["user_id"]),
    )
    ch_label = f"Paystack ({channel})" if channel and channel.lower() != "paystack" else "Paystack"
    conn.execute(
        """
        INSERT INTO wallet_transactions (user_id, request_id, tx_type, amount_ngn, note, provider, created_at)
        VALUES (?, NULL, 'topup', ?, ?, ?, ?)
        """,
        (intent["user_id"], amt, f"Wallet top-up ({reference})", ch_label, ts),
    )
    updated = conn.execute("SELECT * FROM payment_intents WHERE id = ?", (intent["id"],)).fetchone()
    return True, dict(updated)


BLOB_URL_RE = re.compile(
    r"^https://[a-z0-9.-]+\.public\.blob\.vercel-storage\.com/[A-Za-z0-9/_.~%-]+$"
)
MAX_PHOTO_BYTES = 2_500_000


def validate_and_decode_image_data_url(data_url: str) -> tuple[bytes, str, str]:
    """Decode & verify JPEG/PNG/WebP magic bytes to block XSS/SVG/non-image uploads."""
    if not isinstance(data_url, str) or not data_url.startswith("data:image/"):
        raise APIError(400, "Upload a valid JPEG, PNG, or WebP photo.")
    if ";base64," not in data_url:
        raise APIError(400, "Invalid image encoding.")
    header, b64_part = data_url.split(";base64,", 1)
    mime = header[5:].strip().lower()
    if mime == "image/jpg":
        mime = "image/jpeg"
    if mime not in ("image/jpeg", "image/png", "image/webp"):
        raise APIError(400, "Only JPEG, PNG, and WebP photos are supported.")
    if len(b64_part) > int(MAX_PHOTO_BYTES * 1.4):
        raise APIError(413, "Photo is too large (max 2.5 MB).")
    try:
        raw = base64.b64decode(b64_part, validate=True)
    except Exception:
        raise APIError(400, "Could not decode uploaded photo.")
    if len(raw) < 32 or len(raw) > MAX_PHOTO_BYTES:
        raise APIError(400, "Photo size must be under 2.5 MB.")

    # Verify real file signature (magic bytes)
    if raw.startswith(b"\xff\xd8\xff"):
        return raw, "image/jpeg", "jpg"
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return raw, "image/png", "png"
    if len(raw) >= 12 and raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return raw, "image/webp", "webp"
    raise APIError(400, "Unsupported or corrupted image file.")


def upload_image_to_vercel_blob(raw_bytes: bytes, content_type: str, ext: str, user_id: int) -> str:
    """Upload validated listing photo to Vercel Blob public CDN and return its HTTPS URL."""
    token = db.BLOB_READ_WRITE_TOKEN
    if not token:
        raise APIError(503, "Vercel Blob is not configured.")
    pathname = f"listings/u{user_id}-{db.now_ts()}-{secrets.token_hex(4)}.{ext}"

    # Preferred: official Vercel Python Blob SDK (`vercel` package)
    try:
        from vercel.blob import sync as vercel_blob

        uploaded = vercel_blob.put_blob(
            pathname,
            raw_bytes,
            access="public",
            content_type=content_type,
            add_random_suffix=True,
        )
        if getattr(uploaded, "url", ""):
            return str(uploaded.url)
    except ImportError:
        pass
    except Exception as e:
        print(f"[QuadDrop Blob SDK WARN] Falling back to Blob REST API: {e}")

    # Direct Vercel Blob REST API fallback (zero external dependencies)
    url = f"https://blob.vercel-storage.com/{pathname}"
    req = urllib.request.Request(
        url,
        data=raw_bytes,
        headers={
            "Authorization": f"Bearer {token}",
            "x-api-version": "7",
            "x-content-type": content_type,
            "x-add-random-suffix": "1",
            "x-access": "public",
            "Content-Type": content_type,
            "User-Agent": "QuadDrop-OAU/1.0",
        },
        method="PUT",
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
            blob_url = str(payload.get("url") or "").strip()
            if not blob_url:
                raise APIError(502, "Vercel Blob did not return a photo URL.")
            return blob_url
    except APIError:
        raise
    except urllib.error.HTTPError as e:
        raw_err = e.read().decode("utf-8", errors="replace")[:180]
        raise APIError(502, f"Photo upload failed: {raw_err}")
    except Exception as e:
        raise APIError(502, f"Could not reach Vercel Blob storage: {e}")


def resolve_listing_image(image_input: str, user_id: int) -> tuple[str, str]:
    """Validate and store a listing image. Returns (stored_url_or_data, storage_kind)."""
    val = str(image_input or "").strip()
    if not val:
        return "", "none"
    if BLOB_URL_RE.match(val):
        return val, "vercel_blob"
    if val.startswith("data:image/"):
        raw, ctype, ext = validate_and_decode_image_data_url(val)
        if db.BLOB_ENABLED:
            blob_url = upload_image_to_vercel_blob(raw, ctype, ext, user_id)
            return blob_url, "vercel_blob"
        if len(val) > 1_200_000:
            raise APIError(400, "Photo is too large. Please pick a smaller image.")
        return val, "inline"
    raise APIError(400, "Invalid listing photo URL.")


def send_resend_email(to_email: str, subject: str, html_body: str) -> bool:
    if not db.RESEND_API_KEY:
        return False
    payload = json.dumps(
        {
            "from": db.RESEND_FROM_EMAIL,
            "to": [to_email],
            "subject": subject,
            "html": html_body,
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        "https://api.resend.com/emails",
        data=payload,
        headers={
            "Authorization": f"Bearer {db.RESEND_API_KEY}",
            "Content-Type": "application/json",
            "User-Agent": "QuadDrop-OAU/1.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return 200 <= resp.status < 300
    except Exception as e:
        print(f"[QuadDrop Resend WARN] Failed to send email to {to_email}: {e}")
        return False


def is_top_10_waitlist_referrer(conn, email: str, whatsapp: str = "") -> bool:
    target_mail = canonical_email(email)
    target_phone = normalize_ng_phone(whatsapp)
    top_rows = conn.execute(
        """
        SELECT email, whatsapp FROM waitlist
        WHERE referral_count > 0
        ORDER BY referral_count DESC, id ASC
        LIMIT 10
        """
    ).fetchall()
    for r in top_rows:
        if canonical_email(r["email"]) == target_mail:
            return True
        if target_phone and normalize_ng_phone(r["whatsapp"]) == target_phone:
            return True
    return False


def create_and_send_otp(conn, email: str, purpose: str, full_name: str = "OAU Student") -> tuple[str, bool]:
    ts = db.now_ts()
    conn.execute(
        "UPDATE email_otps SET used = 1 WHERE email = ? AND purpose = ? AND used = 0",
        (email, purpose),
    )
    code = generate_otp()
    conn.execute(
        """
        INSERT INTO email_otps (email, purpose, code_hash, expires_at, used, created_at)
        VALUES (?, ?, ?, ?, 0, ?)
        """,
        (email, purpose, hash_otp(code), ts + 600, ts),
    )
    if purpose == "verify_email":
        subj = f"{code} is your QuadDrop OAU verification code"
        html = (
            f"<div style='font-family:sans-serif;max-width:480px;margin:0 auto;padding:24px;'>"
            f"<h2 style='color:#1f45c4;'>Verify your QuadDrop OAU email</h2>"
            f"<p>Hi {full_name}, enter this 6-digit code in the app to verify your OAU student account:</p>"
            f"<div style='font-size:32px;font-weight:900;letter-spacing:6px;padding:16px;background:#eaf0fe;color:#12246b;border-radius:10px;text-align:center;'>{code}</div>"
            f"<p style='color:#46527e;font-size:13px;margin-top:16px;'>This code expires in 10 minutes. Never share it with anyone.</p>"
            f"</div>"
        )
    else:
        subj = f"{code} — Reset your QuadDrop OAU password"
        html = (
            f"<div style='font-family:sans-serif;max-width:480px;margin:0 auto;padding:24px;'>"
            f"<h2 style='color:#1f45c4;'>Reset your QuadDrop OAU password</h2>"
            f"<p>Hi {full_name}, use this 6-digit code to set a new password:</p>"
            f"<div style='font-size:32px;font-weight:900;letter-spacing:6px;padding:16px;background:#fff3c4;color:#12246b;border-radius:10px;text-align:center;'>{code}</div>"
            f"<p style='color:#46527e;font-size:13px;margin-top:16px;'>Expires in 10 minutes. If you didn't request this, you can safely ignore this email.</p>"
            f"</div>"
        )
    sent = send_resend_email(email, subj, html)
    return code, sent


class APIError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def format_public_name(full_name: str) -> str:
    parts = [p for p in str(full_name or "").strip().split() if p]
    if not parts:
        return "OAU Student"
    if len(parts) == 1:
        return parts[0]
    return f"{parts[0]} {parts[-1][0].upper()}."


def create_session(conn, user_id: int) -> str:
    ts = db.now_ts()
    conn.execute("DELETE FROM sessions WHERE expires_at < ?", (ts,))
    raw_token = secrets.token_urlsafe(32)
    token_hash = hash_session_token(raw_token)
    conn.execute(
        "INSERT INTO sessions (token, user_id, expires_at) VALUES (?, ?, ?)",
        (token_hash, user_id, ts + SESSION_TTL),
    )
    return raw_token


def get_request_by_id(conn, req_id: int, viewer_id: int | None):
    row = conn.execute(db.REQUEST_SELECT + " WHERE r.id = ?", (req_id,)).fetchone()
    if not row:
        raise APIError(404, "Listing not found.")
    return row, db.serialize_request(row, viewer_id)


class QuadDropHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format, *args):
        print(f"[QuadDrop OAU] {self.address_string()} - {format % args}")

    def get_client_ip(self) -> str:
        xff = self.headers.get("X-Forwarded-For", "")
        if xff:
            return xff.split(",")[0].strip()[:64]
        xri = self.headers.get("X-Real-IP", "").strip()
        if xri:
            return xri[:64]
        return (self.client_address[0] if self.client_address else "unknown")[:64]

    def is_https(self) -> bool:
        proto = (self.headers.get("X-Forwarded-Proto") or "").lower()
        return proto == "https" or bool(os.environ.get("VERCEL"))

    def enforce_same_origin(self):
        sec_site = (self.headers.get("Sec-Fetch-Site") or "").strip().lower()
        if sec_site == "cross-site":
            raise APIError(403, "Cross-site requests are not allowed.")
        origin = (self.headers.get("Origin") or "").strip()
        if origin:
            origin_host = (urlparse(origin).netloc or "").lower()
            req_host = (
                self.headers.get("X-Forwarded-Host")
                or self.headers.get("Host")
                or ""
            ).split(",")[0].strip().lower()
            if req_host and origin_host and origin_host != req_host:
                raise APIError(403, "Cross-origin request blocked.")

    def send_security_headers(self):
        for k, v in SECURITY_HEADERS.items():
            self.send_header(k, v)
        if self.is_https():
            self.send_header(
                "Strict-Transport-Security",
                "max-age=63072000; includeSubDomains; preload",
            )

    def send_json(self, status: int, data: dict, extra_headers: dict | None = None):
        body = json.dumps(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_security_headers()
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def read_json_body(self, max_bytes: int = 2_500_000) -> dict:
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length == 0:
            return {}
        if length > max_bytes:
            raise APIError(413, "Request payload is too large.")
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
            if not isinstance(data, dict):
                raise ValueError
            return data
        except Exception:
            raise APIError(400, "Invalid JSON payload.")

    def get_session_token(self) -> str | None:
        raw_cookie = self.headers.get("Cookie")
        if not raw_cookie:
            return None
        jar = cookies.SimpleCookie()
        try:
            jar.load(raw_cookie)
        except Exception:
            return None
        morsel = jar.get(SESSION_COOKIE)
        return morsel.value if morsel else None

    def get_current_user(self, conn, required: bool = True):
        token = self.get_session_token()
        if not token:
            if required:
                raise APIError(401, "Please sign in to continue.")
            return None
        token_hash = hash_session_token(token)
        row = conn.execute(
            """
            SELECT u.* FROM sessions s
            JOIN users u ON u.id = s.user_id
            WHERE (s.token = ? OR s.token = ?) AND s.expires_at > ?
            """,
            (token_hash, token, db.now_ts()),
        ).fetchone()
        if not row and required:
            raise APIError(401, "Session expired. Please sign in again.")
        return row

    def require_admin(self, conn):
        user = self.get_current_user(conn, required=True)
        if not user["is_admin"]:
            raise APIError(403, "Founder admin access required.")
        return user

    def cookie_header(self, token: str | None) -> dict:
        sec_attr = "; Secure" if self.is_https() else ""
        if token is None:
            return {
                "Set-Cookie": f"{SESSION_COOKIE}=; Path=/; HttpOnly; SameSite=Lax{sec_attr}; Max-Age=0"
            }
        return {
            "Set-Cookie": f"{SESSION_COOKIE}={token}; Path=/; HttpOnly; SameSite=Lax{sec_attr}; Max-Age={SESSION_TTL}"
        }

    def serve_static(self, url_path: str):
        clean_path = url_path.lstrip("/")
        if clean_path in ("", "waitlist"):
            file_path = PUBLIC_DIR / "index.html"
        elif clean_path == "leaderboard":
            file_path = PUBLIC_DIR / "leaderboard.html"
        elif clean_path == "admin":
            file_path = PUBLIC_DIR / "admin.html"
        elif db.WAITLIST_ONLY and clean_path in ("app", "app.html"):
            file_path = PUBLIC_DIR / "index.html"
        elif clean_path in ("safety", "terms"):
            file_path = PUBLIC_DIR / "safety.html"
        elif clean_path == "app" or not ("." in Path(clean_path).name):
            file_path = PUBLIC_DIR / "index.html" if db.WAITLIST_ONLY else PUBLIC_DIR / "app.html"
        else:
            file_path = (PUBLIC_DIR / clean_path).resolve()
            if not str(file_path).startswith(str(PUBLIC_DIR.resolve())):
                self.send_json(403, {"error": "Forbidden"})
                return
            if not file_path.is_file():
                self.send_json(404, {"error": "Not found"})
                return

        content = file_path.read_bytes()
        ctype, _ = mimetypes.guess_type(str(file_path))
        if file_path.suffix == ".webmanifest":
            ctype = "application/manifest+json"
        elif file_path.suffix == ".svg":
            ctype = "image/svg+xml"
        elif file_path.suffix == ".js":
            ctype = "application/javascript; charset=utf-8"
        elif file_path.suffix == ".css":
            ctype = "text/css; charset=utf-8"
        elif file_path.suffix == ".html":
            ctype = "text/html; charset=utf-8"
        elif file_path.suffix == ".mp4":
            ctype = "video/mp4"
        else:
            ctype = ctype or "application/octet-stream"

        total_len = len(content)
        range_hdr = self.headers.get("Range")
        if range_hdr and range_hdr.startswith("bytes="):
            try:
                spec = range_hdr.split("=", 1)[1].split(",", 1)[0].strip()
                start_s, end_s = spec.split("-", 1)
                start = int(start_s) if start_s else 0
                end = int(end_s) if end_s else total_len - 1
                end = min(end, total_len - 1)
                if 0 <= start <= end:
                    chunk = content[start : end + 1]
                    self.send_response(206)
                    self.send_header("Content-Type", ctype)
                    self.send_header("Accept-Ranges", "bytes")
                    self.send_header("Content-Range", f"bytes {start}-{end}/{total_len}")
                    self.send_header("Content-Length", str(len(chunk)))
                    self.end_headers()
                    self.wfile.write(chunk)
                    return
            except Exception:
                pass

        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(total_len))
        self.send_security_headers()
        if file_path.name == "sw.js":
            self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(content)

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        if not path.startswith("/api/"):
            return self.serve_static(path)

        try:
            self.handle_api_get(path, parse_qs(parsed.query))
        except APIError as e:
            self.send_json(e.status, {"error": e.message})
        except Exception as e:
            print(f"[QuadDrop ERROR] GET {path}: {e}")
            self.send_json(500, {"error": "Internal server error."})

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path
        try:
            self.handle_api_post(path)
        except APIError as e:
            self.send_json(e.status, {"error": e.message})
        except Exception as e:
            print(f"[QuadDrop ERROR] POST {path}: {e}")
            self.send_json(500, {"error": "Internal server error."})

    def handle_api_get(self, path: str, qs: dict):
        if path == "/api/meta":
            ts = db.now_ts()
            with db.get_conn() as conn:
                demos = []
                if not db.PRODUCTION_MODE:
                    demo_rows = conn.execute(
                        """
                        SELECT id, full_name, email, university, department, avatar_initials,
                               avatar_color, wallet_balance_ngn, seller_pass_until
                        FROM users WHERE is_admin = 0 ORDER BY id ASC LIMIT 4
                        """
                    ).fetchall()
                    for r in demo_rows:
                        d = dict(r)
                        d["seller_pass_active"] = int(d["seller_pass_until"] or 0) > ts
                        demos.append(d)

                market_count = conn.execute(
                    "SELECT COUNT(*) AS c FROM requests WHERE status = 'open' AND type = 'market'"
                ).fetchone()["c"]
                side_count = conn.execute(
                    "SELECT COUNT(*) AS c FROM requests WHERE status = 'open' AND type IN ('rental', 'favor')"
                ).fetchone()["c"]
                total_volume = conn.execute(
                    "SELECT COALESCE(SUM(price_ngn), 0) AS s FROM requests WHERE status = 'open'"
                ).fetchone()["s"]

            return self.send_json(
                200,
                {
                    "currency": "NGN",
                    "symbol": "₦",
                    "production_mode": db.PRODUCTION_MODE,
                    "waitlist_only": db.WAITLIST_ONLY,
                    "free_launch_month": db.FREE_LAUNCH_MONTH,
                    "top_referrer_slots": db.TOP_REFERRER_SLOTS,
                    "email_otp_enabled": bool(db.RESEND_API_KEY),
                    "blob_enabled": db.BLOB_ENABLED,
                    "paystack_enabled": db.PAYSTACK_ENABLED,
                    "paystack_public_key": db.PAYSTACK_PUBLIC_KEY,
                    "paystack_test_mode": db.PAYSTACK_TEST_MODE,
                    "pricing": {
                        "seller_pass_ngn": db.SELLER_PASS_PRICE_NGN,
                        "seller_pass_days": db.SELLER_PASS_DAYS,
                        "buyer_fee_ngn": db.BUYER_FEE_NGN,
                    },
                    "universities": db.NIGERIAN_UNIVERSITIES,
                    "buildings": db.CAMPUS_BUILDINGS,
                    "market_categories": db.MARKET_CATEGORIES,
                    "side_categories": db.SIDE_CATEGORIES,
                    "categories": db.CATEGORIES,
                    "dispute_reasons": db.DISPUTE_REASONS,
                    "demo_accounts": demos,
                    "campus_stats": {
                        "market_items": market_count,
                        "side_requests": side_count,
                        "open_requests": market_count + side_count,
                        "active_volume_ngn": total_volume,
                    },
                },
            )

        if path == "/api/waitlist/stats":
            with db.get_conn() as conn:
                total = conn.execute("SELECT COUNT(*) AS c FROM waitlist").fetchone()["c"]
                sellers = conn.execute(
                    "SELECT COUNT(*) AS c FROM waitlist WHERE role IN ('seller', 'both')"
                ).fetchone()["c"]
                total_refs = conn.execute(
                    "SELECT COALESCE(SUM(referral_count), 0) AS s FROM waitlist"
                ).fetchone()["s"]
                halls = conn.execute(
                    """
                    SELECT hall, COUNT(*) AS count
                    FROM waitlist
                    GROUP BY hall
                    ORDER BY count DESC, hall ASC
                    LIMIT 20
                    """
                ).fetchall()
                top_refs = conn.execute(
                    """
                    SELECT full_name, hall, referral_count
                    FROM waitlist
                    WHERE referral_count > 0
                    ORDER BY referral_count DESC, id ASC
                    LIMIT 25
                    """
                ).fetchall()
            ref_board = [
                {
                    "rank": i + 1,
                    "display_name": format_public_name(r["full_name"]),
                    "hall": r["hall"],
                    "referral_count": int(r["referral_count"]),
                    "extra_month_won": (i + 1) <= db.TOP_REFERRER_SLOTS,
                    "free_pass_unlocked": (i + 1) <= db.TOP_REFERRER_SLOTS,
                }
                for i, r in enumerate(top_refs)
            ]
            cutoff_refs = (
                ref_board[db.TOP_REFERRER_SLOTS - 1]["referral_count"]
                if len(ref_board) >= db.TOP_REFERRER_SLOTS
                else 1
            )
            return self.send_json(
                200,
                {
                    "total_count": total,
                    "sellers_count": sellers,
                    "total_referrals": int(total_refs or 0),
                    "unlocked_free_pass_count": min(len(ref_board), db.TOP_REFERRER_SLOTS),
                    "top_referrer_slots": db.TOP_REFERRER_SLOTS,
                    "cutoff_referrals": cutoff_refs,
                    "free_launch_month": db.FREE_LAUNCH_MONTH,
                    "hall_leaderboard": [dict(h) for h in halls],
                    "referral_leaderboard": ref_board,
                },
            )

        if path == "/api/waitlist/rank":
            code = (qs.get("code", [""])[0] or "").strip().upper()[:24]
            if not code or not re.fullmatch(r"[A-Z0-9-]+", code):
                raise APIError(400, "Enter your QuadDrop referral code (e.g. OAU-ADE-7X2).")
            with db.get_conn() as conn:
                entry = conn.execute(
                    "SELECT id, full_name, hall, referral_code, referral_count FROM waitlist WHERE referral_code = ?",
                    (code,),
                ).fetchone()
                if not entry:
                    raise APIError(404, "Referral code not found. Double-check the code you got when joining.")
                my_refs = int(entry["referral_count"] or 0)
                if my_refs > 0:
                    ahead = conn.execute(
                        """
                        SELECT COUNT(*) AS c FROM waitlist
                        WHERE referral_count > ?
                           OR (referral_count = ? AND id < ?)
                        """,
                        (my_refs, my_refs, entry["id"]),
                    ).fetchone()["c"]
                    rank = int(ahead) + 1
                else:
                    rank = None
                top_rows = conn.execute(
                    """
                    SELECT referral_count FROM waitlist
                    WHERE referral_count > 0
                    ORDER BY referral_count DESC, id ASC
                    LIMIT 10
                    """
                ).fetchall()
                tenth_refs = int(top_rows[db.TOP_REFERRER_SLOTS - 1]["referral_count"]) if len(top_rows) >= db.TOP_REFERRER_SLOTS else 0
                in_top_10 = rank is not None and rank <= db.TOP_REFERRER_SLOTS
                invites_needed = 0 if in_top_10 else max(1, (tenth_refs + 1) - my_refs)
                spot = conn.execute(
                    "SELECT COUNT(*) AS c FROM waitlist WHERE id <= ?", (entry["id"],)
                ).fetchone()["c"]
            return self.send_json(
                200,
                {
                    "display_name": format_public_name(entry["full_name"]),
                    "hall": entry["hall"],
                    "referral_code": entry["referral_code"],
                    "referral_count": my_refs,
                    "waitlist_position": int(spot),
                    "rank": rank,
                    "in_top_10": in_top_10,
                    "invites_needed_for_top_10": invites_needed,
                },
            )

        # ADMIN-ONLY ROUTES (HTTP 403 for non-admins!)
        if path == "/api/waitlist/list":
            sort_mode = qs.get("sort", ["newest"])[0]
            order_sql = (
                "referral_count DESC, id ASC"
                if sort_mode == "referrals"
                else "id DESC"
            )
            with db.get_conn() as conn:
                self.require_admin(conn)
                rows = conn.execute(
                    f"SELECT * FROM waitlist ORDER BY {order_sql} LIMIT 5000"
                ).fetchall()
                top10_count = conn.execute(
                    "SELECT COUNT(*) AS c FROM (SELECT id FROM waitlist WHERE referral_count > 0 ORDER BY referral_count DESC, id ASC LIMIT 10) t"
                ).fetchone()["c"]
                total_refs = conn.execute(
                    "SELECT COALESCE(SUM(referral_count), 0) AS s FROM waitlist"
                ).fetchone()["s"]
            return self.send_json(
                200,
                {
                    "entries": [dict(r) for r in rows],
                    "summary": {
                        "total_count": len(rows),
                        "winners_count": top10_count,
                        "total_referrals": total_refs,
                        "database_engine": db.DATABASE_ENGINE,
                        "production_mode": db.PRODUCTION_MODE,
                        "free_launch_month": db.FREE_LAUNCH_MONTH,
                    },
                },
            )

        if path == "/api/waitlist/export.csv":
            with db.get_conn() as conn:
                self.require_admin(conn)
                rows = conn.execute(
                    "SELECT * FROM waitlist ORDER BY referral_count DESC, id ASC"
                ).fetchall()
            buf = io.StringIO()
            writer = csv.writer(buf)
            writer.writerow(
                [
                    "RankByReferrals",
                    "FullName",
                    "Email",
                    "WhatsApp",
                    "Hall",
                    "Role",
                    "ReferralCode",
                    "ReferredBy",
                    "ReferralCount",
                    "Top10ExtraFreeMonth",
                    "JoinedUTC",
                ]
            )
            for idx, r in enumerate(rows, start=1):
                joined = datetime.fromtimestamp(
                    int(r["created_at"]), tz=timezone.utc
                ).strftime("%Y-%m-%d %H:%M:%S")
                writer.writerow(
                    [
                        idx,
                        safe_csv_cell(r["full_name"]),
                        safe_csv_cell(r["email"]),
                        safe_csv_cell(r["whatsapp"]),
                        safe_csv_cell(r["hall"]),
                        safe_csv_cell(r["role"]),
                        safe_csv_cell(r["referral_code"]),
                        safe_csv_cell(r["referred_by"]),
                        r["referral_count"],
                        "YES" if (idx <= db.TOP_REFERRER_SLOTS and int(r["referral_count"]) > 0) else "NO",
                        joined,
                    ]
                )
            csv_bytes = buf.getvalue().encode("utf-8-sig")
            self.send_response(200)
            self.send_header("Content-Type", "text/csv; charset=utf-8")
            self.send_header(
                "Content-Disposition", 'attachment; filename="quaddrop-oau-waitlist.csv"'
            )
            self.send_header("Content-Length", str(len(csv_bytes)))
            self.send_header("Cache-Control", "no-store")
            self.send_security_headers()
            self.end_headers()
            self.wfile.write(csv_bytes)
            return

        if path == "/api/revenue":
            ts = db.now_ts()
            with db.get_conn() as conn:
                self.require_admin(conn)
                total_rev = conn.execute(
                    "SELECT COALESCE(SUM(amount_ngn), 0) AS s FROM platform_revenue"
                ).fetchone()["s"]
                pass_rev = conn.execute(
                    "SELECT COALESCE(SUM(amount_ngn), 0) AS s FROM platform_revenue WHERE source_type = 'seller_pass'"
                ).fetchone()["s"]
                buyer_rev = conn.execute(
                    "SELECT COALESCE(SUM(amount_ngn), 0) AS s FROM platform_revenue WHERE source_type = 'buyer_fee'"
                ).fetchone()["s"]
                active_sellers = conn.execute(
                    "SELECT COUNT(*) AS c FROM users WHERE is_admin = 0 AND seller_pass_until > ?",
                    (ts,),
                ).fetchone()["c"]
                paid_orders = conn.execute(
                    "SELECT COUNT(*) AS c FROM platform_revenue WHERE source_type = 'buyer_fee'"
                ).fetchone()["c"]
                open_disputes = conn.execute(
                    "SELECT COUNT(*) AS c FROM disputes WHERE status = 'open'"
                ).fetchone()["c"]
                pending_payouts = conn.execute(
                    "SELECT COUNT(*) AS c FROM payout_requests WHERE status = 'pending'"
                ).fetchone()["c"]
                total_withdrawn = conn.execute(
                    "SELECT COALESCE(SUM(amount_ngn), 0) AS s FROM admin_withdrawals WHERE status != 'failed'"
                ).fetchone()["s"]
                withdrawals = conn.execute(
                    """
                    SELECT aw.*, u.full_name AS admin_name
                    FROM admin_withdrawals aw
                    JOIN users u ON u.id = aw.admin_id
                    ORDER BY aw.created_at DESC, aw.id DESC
                    LIMIT 30
                    """
                ).fetchall()
                recent = conn.execute(
                    """
                    SELECT pr.*, u.full_name AS student_name
                    FROM platform_revenue pr
                    JOIN users u ON u.id = pr.user_id
                    ORDER BY pr.created_at DESC, pr.id DESC
                    LIMIT 30
                    """
                ).fetchall()
            available_rev = max(0, int(total_rev) - int(total_withdrawn))
            return self.send_json(
                200,
                {
                    "total_revenue_ngn": total_rev,
                    "total_withdrawn_ngn": total_withdrawn,
                    "available_revenue_ngn": available_rev,
                    "seller_pass_revenue_ngn": pass_rev,
                    "buyer_fee_revenue_ngn": buyer_rev,
                    "active_sellers": active_sellers,
                    "paid_orders": paid_orders,
                    "open_disputes": open_disputes,
                    "pending_payouts": pending_payouts,
                    "paystack_enabled": db.PAYSTACK_ENABLED,
                    "paystack_test_mode": db.PAYSTACK_TEST_MODE,
                    "blob_enabled": db.BLOB_ENABLED,
                    "database_engine": db.DATABASE_ENGINE,
                    "production_mode": db.PRODUCTION_MODE,
                    "free_launch_month": db.FREE_LAUNCH_MONTH,
                    "withdrawals": [dict(w) for w in withdrawals],
                    "recent": [dict(r) for r in recent],
                },
            )

        if path == "/api/admin/payouts":
            with db.get_conn() as conn:
                self.require_admin(conn)
                rows = conn.execute(
                    """
                    SELECT pr.*, u.full_name AS student_name, u.email AS student_email, u.matric_no
                    FROM payout_requests pr
                    JOIN users u ON u.id = pr.user_id
                    ORDER BY CASE pr.status WHEN 'pending' THEN 1 ELSE 2 END, pr.created_at DESC
                    LIMIT 100
                    """
                ).fetchall()
            return self.send_json(200, {"payouts": [dict(r) for r in rows]})

        if path == "/api/admin/disputes":
            with db.get_conn() as conn:
                self.require_admin(conn)
                rows = conn.execute(
                    """
                    SELECT d.*,
                           r.title AS req_title, r.type AS req_type, r.price_ngn,
                           r.buyer_fee_ngn, r.deposit_ngn, r.building,
                           u_open.full_name AS opened_by_name,
                           u1.full_name AS requester_name,
                           u2.full_name AS helper_name
                    FROM disputes d
                    JOIN requests r ON r.id = d.request_id
                    JOIN users u_open ON u_open.id = d.opened_by
                    JOIN users u1 ON u1.id = r.requester_id
                    LEFT JOIN users u2 ON u2.id = r.helper_id
                    ORDER BY CASE d.status WHEN 'open' THEN 1 ELSE 2 END, d.created_at DESC
                    LIMIT 50
                    """
                ).fetchall()
            return self.send_json(200, {"disputes": [dict(r) for r in rows]})

        if path == "/api/auth/me":
            with db.get_conn() as conn:
                user = self.get_current_user(conn, required=False)
                return self.send_json(
                    200, {"user": db.serialize_user(user) if user else None}
                )

        if path == "/api/requests":
            req_type = qs.get("type", ["market"])[0]
            building = qs.get("building", ["all"])[0]
            category = qs.get("category", ["all"])[0]
            scope = qs.get("scope", ["radar"])[0]
            search = qs.get("q", [""])[0].strip().lower()
            sort = qs.get("sort", ["newest"])[0]

            with db.get_conn() as conn:
                user = self.get_current_user(conn, required=False)
                uid = user["id"] if user else None

                clauses = []
                params = []
                if scope == "mine":
                    if uid is None:
                        raise APIError(401, "Sign in to view your orders & listings.")
                    clauses.append("(r.requester_id = ? OR r.helper_id = ?)")
                    params.extend([uid, uid])
                else:
                    clauses.append("r.status = 'open'")

                if req_type in ("market", "favor", "rental"):
                    clauses.append("r.type = ?")
                    params.append(req_type)
                elif req_type == "side":
                    clauses.append("r.type IN ('rental', 'favor')")

                if building and building != "all":
                    clauses.append("r.building = ?")
                    params.append(building)

                if category and category != "all":
                    clauses.append("r.category = ?")
                    params.append(category)

                if search:
                    clauses.append(
                        "(LOWER(r.title) LIKE ? OR LOWER(r.description) LIKE ? OR LOWER(r.building) LIKE ?)"
                    )
                    like = f"%{search}%"
                    params.extend([like, like, like])

                order_by = "r.created_at DESC"
                if sort == "urgent":
                    order_by = "r.expires_at ASC"
                elif sort == "highest":
                    order_by = "r.price_ngn DESC, r.created_at DESC"
                elif sort == "lowest":
                    order_by = "r.price_ngn ASC, r.created_at DESC"
                elif scope == "mine":
                    order_by = "CASE r.status WHEN 'disputed' THEN 1 WHEN 'in_progress' THEN 2 WHEN 'accepted' THEN 3 WHEN 'open' THEN 4 WHEN 'completed' THEN 5 ELSE 6 END, r.created_at DESC"

                sql = db.REQUEST_SELECT
                if clauses:
                    sql += " WHERE " + " AND ".join(clauses)
                sql += f" ORDER BY {order_by} LIMIT 80"

                rows = conn.execute(sql, params).fetchall()
                items = [db.serialize_request(r, uid) for r in rows]
                return self.send_json(200, {"requests": items, "server_time": db.now_ts()})

        m = re.fullmatch(r"/api/requests/(\d+)", path)
        if m:
            req_id = int(m.group(1))
            with db.get_conn() as conn:
                user = self.get_current_user(conn, required=False)
                uid = user["id"] if user else None
                is_adm = bool(user["is_admin"]) if user else False
                row, data = get_request_by_id(conn, req_id, uid)

                messages = []
                if is_adm or (uid and (row["requester_id"] == uid or row["helper_id"] == uid)):
                    msg_rows = conn.execute(
                        """
                        SELECT m.*, u.full_name AS sender_name, u.avatar_initials AS sender_initials,
                               u.avatar_color AS sender_color
                        FROM messages m
                        JOIN users u ON u.id = m.sender_id
                        WHERE m.request_id = ?
                        ORDER BY m.created_at ASC, m.id ASC
                        """,
                        (req_id,),
                    ).fetchall()
                    messages = [dict(mr) for mr in msg_rows]

                dispute = None
                if is_adm or (uid and (row["requester_id"] == uid or row["helper_id"] == uid)):
                    drow = conn.execute(
                        """
                        SELECT d.*, u.full_name AS opened_by_name
                        FROM disputes d JOIN users u ON u.id = d.opened_by
                        WHERE d.request_id = ?
                        """,
                        (req_id,),
                    ).fetchone()
                    if drow:
                        dispute = dict(drow)

                reviewed = False
                if uid:
                    rev = conn.execute(
                        "SELECT id FROM reviews WHERE request_id = ? AND reviewer_id = ?",
                        (req_id, uid),
                    ).fetchone()
                    reviewed = rev is not None

                return self.send_json(
                    200,
                    {
                        "request": data,
                        "messages": messages,
                        "dispute": dispute,
                        "has_reviewed": reviewed,
                        "server_time": db.now_ts(),
                    },
                )

        if path == "/api/wallet":
            with db.get_conn() as conn:
                user = self.get_current_user(conn, required=True)
                txs = conn.execute(
                    """
                    SELECT * FROM wallet_transactions
                    WHERE user_id = ?
                    ORDER BY created_at DESC, id DESC
                    LIMIT 40
                    """,
                    (user["id"],),
                ).fetchall()
                earned = conn.execute(
                    """
                    SELECT COALESCE(SUM(amount_ngn), 0) AS total
                    FROM wallet_transactions
                    WHERE user_id = ? AND tx_type = 'payout'
                    """,
                    (user["id"],),
                ).fetchone()["total"]
                payouts = conn.execute(
                    """
                    SELECT * FROM payout_requests
                    WHERE user_id = ?
                    ORDER BY created_at DESC, id DESC
                    LIMIT 20
                    """,
                    (user["id"],),
                ).fetchall()
                return self.send_json(
                    200,
                    {
                        "wallet_balance_ngn": user["wallet_balance_ngn"],
                        "held_balance_ngn": user["held_balance_ngn"],
                        "total_earned_ngn": earned,
                        "transactions": [dict(t) for t in txs],
                        "payout_requests": [dict(p) for p in payouts],
                    },
                )

        raise APIError(404, "API endpoint not found.")

    def handle_api_post(self, path: str):
        # Paystack Webhook: server-to-server, verified by HMAC-SHA512 over raw body bytes
        if path == "/api/payments/paystack/webhook":
            if not db.PAYSTACK_SECRET_KEY:
                raise APIError(503, "Paystack webhook secret not configured.")
            length = int(self.headers.get("Content-Length", "0") or 0)
            if length <= 0 or length > 500_000:
                raise APIError(400, "Invalid webhook payload size.")
            raw_bytes = self.rfile.read(length)
            sig = (self.headers.get("X-Paystack-Signature") or "").strip().lower()
            expected_sig = hmac.new(
                db.PAYSTACK_SECRET_KEY.encode("utf-8"), raw_bytes, hashlib.sha512
            ).hexdigest().lower()
            if not sig or not secrets.compare_digest(sig, expected_sig):
                raise APIError(401, "Invalid Paystack signature.")
            try:
                event_obj = json.loads(raw_bytes.decode("utf-8"))
            except Exception:
                raise APIError(400, "Invalid JSON webhook body.")
            if event_obj.get("event") == "charge.success":
                data = event_obj.get("data") or {}
                ref = str(data.get("reference") or "").strip()
                paid_kobo = int(data.get("amount") or 0)
                channel = str(data.get("channel") or "Paystack").strip()
                currency = str(data.get("currency") or "NGN").upper()
                if ref and currency == "NGN" and paid_kobo > 0:
                    with db.get_conn() as conn:
                        credit_payment_intent(conn, ref, paid_kobo, channel)
            return self.send_json(200, {"ok": True})

        self.enforce_same_origin()
        max_len = 16_384 if path in ("/api/waitlist", "/api/auth/login", "/api/auth/signup") else 2_500_000
        body = self.read_json_body(max_bytes=max_len)
        client_ip = self.get_client_ip()

        if db.WAITLIST_ONLY and not (
            path in ("/api/waitlist", "/api/auth/login", "/api/auth/logout", "/api/auth/forgot-password", "/api/auth/reset-password")
            or path.startswith("/api/admin/")
        ):
            raise APIError(
                403,
                "QuadDrop OAU Marketplace launches soon! Join the OAU waitlist to get early access.",
            )

        if path == "/api/waitlist":
            # Silent bot honeypot check
            if str(body.get("website", "")).strip():
                raise APIError(400, "Invalid submission.")

            full_name = str(body.get("full_name", "")).strip()[:80]
            email = str(body.get("email", "")).strip().lower()[:120]
            whatsapp = str(body.get("whatsapp", "")).strip()[:20]
            hall = (str(body.get("hall", "Awolowo Hall (Awo)")).strip() or "Awolowo Hall (Awo)")[:60]
            role = str(body.get("role", "both")).strip().lower()
            referred_by = str(body.get("referred_by", "")).strip().upper()[:24]

            if len(full_name) < 2:
                raise APIError(400, "Enter your name to join the OAU waitlist.")
            if "@" not in email or "." not in email.split("@", 1)[-1]:
                raise APIError(400, "Enter a valid email address.")
            norm_phone = normalize_ng_phone(whatsapp)
            if len(norm_phone) < 10 or len(norm_phone) > 15:
                raise APIError(400, "Enter a valid Nigerian WhatsApp number (e.g. 08012345678).")
            if role not in ("buyer", "seller", "both"):
                role = "both"

            canon_mail = canonical_email(email)
            ts = db.now_ts()
            with db.get_conn() as conn:
                if not check_rate_limit(conn, "waitlist_ip", client_ip, max_hits=6, window_secs=900):
                    raise APIError(429, "Too many waitlist attempts from this network. Try again in 15 minutes.")

                existing = conn.execute("SELECT * FROM waitlist WHERE email = ?", (email,)).fetchone()
                if not existing:
                    all_rows = conn.execute("SELECT * FROM waitlist").fetchall()
                    for r in all_rows:
                        if canonical_email(r["email"]) == canon_mail or normalize_ng_phone(r["whatsapp"]) == norm_phone:
                            existing = r
                            break

                if existing:
                    pos = conn.execute(
                        "SELECT COUNT(*) AS c FROM waitlist WHERE id <= ?", (existing["id"],)
                    ).fetchone()["c"]
                    return self.send_json(
                        200, {"already_joined": True, "entry": dict(existing), "position": pos}
                    )

                record_rate_hit(conn, "waitlist_ip", client_ip)

                ref_code = db.make_referral_code(full_name)
                while conn.execute("SELECT id FROM waitlist WHERE referral_code = ?", (ref_code,)).fetchone():
                    ref_code = db.make_referral_code(full_name)

                valid_ref = ""
                if referred_by and referred_by != ref_code:
                    ref_owner = conn.execute(
                        "SELECT id, email, whatsapp FROM waitlist WHERE referral_code = ?", (referred_by,)
                    ).fetchone()
                    if (
                        ref_owner
                        and canonical_email(ref_owner["email"]) != canon_mail
                        and normalize_ng_phone(ref_owner["whatsapp"]) != norm_phone
                    ):
                        valid_ref = referred_by
                        conn.execute(
                            "UPDATE waitlist SET referral_count = referral_count + 1 WHERE id = ?",
                            (ref_owner["id"],),
                        )

                cur = conn.execute(
                    """
                    INSERT INTO waitlist (
                        full_name, email, whatsapp, hall, role,
                        referral_code, referred_by, referral_count, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?)
                    """,
                    (full_name, email, norm_phone, hall, role, ref_code, valid_ref, ts),
                )
                entry = conn.execute("SELECT * FROM waitlist WHERE id = ?", (cur.lastrowid,)).fetchone()
                pos = conn.execute("SELECT COUNT(*) AS c FROM waitlist").fetchone()["c"]
            return self.send_json(201, {"already_joined": False, "entry": dict(entry), "position": pos})

        if path == "/api/auth/signup":
            full_name = str(body.get("full_name", "")).strip()[:80]
            email = str(body.get("email", "")).strip().lower()[:120]
            password = str(body.get("password", ""))[:128]
            university = str(body.get("university", db.NIGERIAN_UNIVERSITIES[0])).strip()[:80]
            department = str(body.get("department", "")).strip()[:80]
            matric_no = str(body.get("matric_no", "")).strip().upper()[:32]
            hostel_zone = str(body.get("hostel_zone", "Awolowo Hall (Awo)")).strip()[:60] or "Awolowo Hall (Awo)"
            raw_wa = str(body.get("whatsapp", "")).strip()[:20]
            norm_wa = normalize_ng_phone(raw_wa) if raw_wa else ""

            if len(full_name) < 2:
                raise APIError(400, "Enter your full name.")
            if not db.is_valid_email(email):
                raise APIError(400, "Enter a valid email address (Gmail or OAU student email).")
            if raw_wa and (len(norm_wa) < 10 or len(norm_wa) > 15):
                raise APIError(400, "Enter a valid Nigerian WhatsApp number (e.g. 08012345678).")
            if len(password) < 6:
                raise APIError(400, "Password must be at least 6 characters.")
            if len(department) < 2:
                raise APIError(400, "Enter your level & department (e.g. 300L Computer Science).")
            if len(matric_no) < 4:
                raise APIError(400, "Enter your OAU Matric or Reg Number.")

            palette = ["#1d4ed8", "#0f2152", "#d97706", "#153e90", "#0284c7"]
            color = secrets.choice(palette)
            pw_hash, salt = db.hash_password(password)
            ts = db.now_ts()
            starter_bal = 0 if db.PRODUCTION_MODE else 25000

            with db.get_conn() as conn:
                if not check_rate_limit(conn, "signup_ip", client_ip, max_hits=6, window_secs=3600):
                    raise APIError(429, "Too many signup attempts. Please try again later.")
                exists = conn.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
                if exists:
                    raise APIError(409, "An account with this email already exists.")
                record_rate_hit(conn, "signup_ip", client_ip)

                # Free Launch Month: everyone gets 30 days free; Top 10 waitlist referrers get +30 extra days (60 days total!)
                top10_bonus = is_top_10_waitlist_referrer(conn, email, norm_wa)
                free_days = 0
                if db.FREE_LAUNCH_MONTH:
                    free_days += db.SELLER_PASS_DAYS
                if top10_bonus:
                    free_days += db.SELLER_PASS_DAYS
                pass_until = ts + free_days * 86400 if free_days > 0 else 0
                promo_claimed = 1 if db.FREE_LAUNCH_MONTH else 0

                cur = conn.execute(
                    """
                    INSERT INTO users (
                        full_name, email, password_hash, salt, university, department,
                        matric_no, hostel_zone, whatsapp, avatar_initials, avatar_color,
                        wallet_balance_ngn, held_balance_ngn, seller_pass_until, is_admin,
                        rating_sum, rating_count, completed_sales, completed_favors,
                        completed_rentals, verified_edu, email_verified, free_promo_claimed, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, 0, 5.0, 1, 0, 0, 0, 1, 0, ?, ?)
                    """,
                    (
                        full_name,
                        email,
                        pw_hash,
                        salt,
                        university,
                        department,
                        matric_no,
                        hostel_zone,
                        norm_wa,
                        db.make_initials(full_name),
                        color,
                        starter_bal,
                        pass_until,
                        promo_claimed,
                        ts,
                    ),
                )
                uid = cur.lastrowid
                if starter_bal > 0:
                    conn.execute(
                        """
                        INSERT INTO wallet_transactions (user_id, request_id, tx_type, amount_ngn, note, provider, created_at)
                        VALUES (?, NULL, 'topup', ?, 'Welcome OAU Demo Wallet Balance', 'QuadDrop Demo', ?)
                        """,
                        (uid, starter_bal, ts),
                    )
                if free_days > 0:
                    promo_note = (
                        f"Launch Month Free + Top 10 Referrer Bonus ({free_days} Days Seller Pass — ₦0)"
                        if (db.FREE_LAUNCH_MONTH and top10_bonus)
                        else f"Free Launch Month Seller Pass ({free_days} Days — ₦0)"
                    )
                    conn.execute(
                        """
                        INSERT INTO wallet_transactions (user_id, request_id, tx_type, amount_ngn, note, provider, created_at)
                        VALUES (?, NULL, 'seller_pass', 0, ?, 'QuadDrop Launch Promo', ?)
                        """,
                        (uid, promo_note, ts),
                    )
                _, otp_sent = create_and_send_otp(conn, email, "verify_email", full_name)
                token = create_session(conn, uid)
                user = conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
            return self.send_json(
                201,
                {
                    "user": db.serialize_user(user),
                    "free_days_awarded": free_days,
                    "top10_bonus_awarded": top10_bonus,
                    "otp_sent": otp_sent,
                },
                self.cookie_header(token),
            )

        if path == "/api/auth/login":
            email = str(body.get("email", "")).strip().lower()[:120]
            password = str(body.get("password", ""))[:128]
            login_key = f"{client_ip}:{email}"
            auth_failed = False
            with db.get_conn() as conn:
                if not check_rate_limit(conn, "login_fail", client_ip, max_hits=10, window_secs=900) or not check_rate_limit(conn, "login_fail_acct", login_key, max_hits=5, window_secs=900):
                    raise APIError(429, "Too many failed sign-in attempts. Please wait 15 minutes and try again.")
                user = conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
                if not user or not db.verify_password(password, user["password_hash"], user["salt"]):
                    record_rate_hit(conn, "login_fail", client_ip)
                    record_rate_hit(conn, "login_fail_acct", login_key)
                    auth_failed = True
                else:
                    clear_rate_hits(conn, "login_fail_acct", login_key)
                    token = create_session(conn, user["id"])
                    user_payload = db.serialize_user(user)
            if auth_failed:
                raise APIError(401, "Invalid email or password.")
            return self.send_json(
                200, {"user": user_payload}, self.cookie_header(token)
            )

        if path == "/api/auth/demo":
            if db.PRODUCTION_MODE:
                raise APIError(403, "Demo login is disabled in Production Mode.")
            user_id = int(body.get("user_id", 2))
            with db.get_conn() as conn:
                user = conn.execute(
                    "SELECT * FROM users WHERE id = ? AND is_admin = 0", (user_id,)
                ).fetchone()
                if not user:
                    raise APIError(404, "Demo account not found.")
                token = create_session(conn, user["id"])
                return self.send_json(
                    200, {"user": db.serialize_user(user)}, self.cookie_header(token)
                )

        if path == "/api/auth/logout":
            token = self.get_session_token()
            if token:
                token_hash = hash_session_token(token)
                with db.get_conn() as conn:
                    conn.execute("DELETE FROM sessions WHERE token = ? OR token = ?", (token_hash, token))
            return self.send_json(200, {"ok": True}, self.cookie_header(None))

        if path == "/api/auth/request-otp":
            with db.get_conn() as conn:
                user = self.get_current_user(conn, required=True)
                if user["email_verified"]:
                    return self.send_json(200, {"ok": True, "already_verified": True})
                if not check_rate_limit(conn, "otp_req", f"{client_ip}:{user['email']}", max_hits=4, window_secs=900):
                    raise APIError(429, "Too many verification codes requested. Wait 15 minutes.")
                record_rate_hit(conn, "otp_req", f"{client_ip}:{user['email']}")
                code, sent = create_and_send_otp(conn, user["email"], "verify_email", user["full_name"])
            resp = {"ok": True, "sent": sent}
            if not db.PRODUCTION_MODE and not sent:
                resp["dev_code"] = code
            return self.send_json(200, resp)

        if path == "/api/auth/verify-email":
            code = str(body.get("code", "")).strip()
            if not re.fullmatch(r"\d{6}", code):
                raise APIError(400, "Enter the 6-digit verification code sent to your email.")
            ts = db.now_ts()
            with db.get_conn() as conn:
                user = self.get_current_user(conn, required=True)
                otp_row = conn.execute(
                    """
                    SELECT id, code_hash FROM email_otps
                    WHERE email = ? AND purpose = 'verify_email' AND used = 0 AND expires_at >= ?
                    ORDER BY id DESC LIMIT 1
                    """,
                    (user["email"], ts),
                ).fetchone()
                if not otp_row or not secrets.compare_digest(otp_row["code_hash"], hash_otp(code)):
                    raise APIError(400, "Invalid or expired 6-digit code.")
                conn.execute("UPDATE email_otps SET used = 1 WHERE id = ?", (otp_row["id"],))
                conn.execute("UPDATE users SET email_verified = 1 WHERE id = ?", (user["id"],))
                fresh = conn.execute("SELECT * FROM users WHERE id = ?", (user["id"],)).fetchone()
            return self.send_json(200, {"ok": True, "user": db.serialize_user(fresh)})

        if path == "/api/auth/forgot-password":
            email = str(body.get("email", "")).strip().lower()[:120]
            if "@" not in email:
                raise APIError(400, "Enter your registered email address.")
            dev_code = None
            with db.get_conn() as conn:
                if not check_rate_limit(conn, "pw_reset_ip", client_ip, max_hits=5, window_secs=900):
                    raise APIError(429, "Too many password reset requests. Try again in 15 minutes.")
                record_rate_hit(conn, "pw_reset_ip", client_ip)
                user = conn.execute("SELECT id, full_name, email FROM users WHERE email = ?", (email,)).fetchone()
                if user:
                    code, sent = create_and_send_otp(conn, user["email"], "reset_password", user["full_name"])
                    if not db.PRODUCTION_MODE and not sent:
                        dev_code = code
            resp = {"ok": True, "message": "If an account exists for that email, a 6-digit reset code has been sent."}
            if dev_code:
                resp["dev_code"] = dev_code
            return self.send_json(200, resp)

        if path == "/api/auth/reset-password":
            email = str(body.get("email", "")).strip().lower()[:120]
            code = str(body.get("code", "")).strip()
            new_password = str(body.get("new_password", ""))[:128]
            if not re.fullmatch(r"\d{6}", code):
                raise APIError(400, "Enter the 6-digit reset code from your email.")
            if len(new_password) < 8:
                raise APIError(400, "New password must be at least 8 characters.")
            ts = db.now_ts()
            with db.get_conn() as conn:
                if not check_rate_limit(conn, "pw_reset_try", f"{client_ip}:{email}", max_hits=6, window_secs=900):
                    raise APIError(429, "Too many attempts. Wait 15 minutes.")
                otp_row = conn.execute(
                    """
                    SELECT id, code_hash FROM email_otps
                    WHERE email = ? AND purpose = 'reset_password' AND used = 0 AND expires_at >= ?
                    ORDER BY id DESC LIMIT 1
                    """,
                    (email, ts),
                ).fetchone()
                if not otp_row or not secrets.compare_digest(otp_row["code_hash"], hash_otp(code)):
                    record_rate_hit(conn, "pw_reset_try", f"{client_ip}:{email}")
                    bad_code = True
                else:
                    bad_code = False
                    user = conn.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
                    if user:
                        pw_hash, salt = db.hash_password(new_password)
                        conn.execute(
                            "UPDATE users SET password_hash = ?, salt = ? WHERE id = ?",
                            (pw_hash, salt, user["id"]),
                        )
                        conn.execute("DELETE FROM sessions WHERE user_id = ?", (user["id"],))
                    conn.execute("UPDATE email_otps SET used = 1 WHERE id = ?", (otp_row["id"],))
            if bad_code:
                raise APIError(400, "Invalid or expired reset code.")
            return self.send_json(200, {"ok": True, "message": "Password updated! You can now sign in with your new password."})

        if path == "/api/admin/withdraw":
            try:
                amount = int(body.get("amount_ngn", 0))
            except (TypeError, ValueError):
                raise APIError(400, "Enter a valid whole Naira amount.")
            bank_label = str(body.get("bank_label", "")).strip()[:140]
            note = str(body.get("note", "")).strip()[:240]
            if amount < 500:
                raise APIError(400, "Minimum founder withdrawal is ₦500.")
            if len(bank_label) < 3:
                raise APIError(400, "Enter the destination bank & account number (e.g. OPay 8012345678).")
            ts = db.now_ts()
            with db.get_conn() as conn:
                admin = self.require_admin(conn)
                total_rev = conn.execute(
                    "SELECT COALESCE(SUM(amount_ngn), 0) AS s FROM platform_revenue"
                ).fetchone()["s"]
                total_withdrawn = conn.execute(
                    "SELECT COALESCE(SUM(amount_ngn), 0) AS s FROM admin_withdrawals WHERE status != 'failed'"
                ).fetchone()["s"]
                available = max(0, int(total_rev) - int(total_withdrawn))
                if amount > available:
                    raise APIError(
                        400,
                        f"Insufficient available platform revenue (Available: ₦{available:,}).",
                    )
                ref = f"QD-ADM-{secrets.token_hex(4).upper()}"
                cur = conn.execute(
                    """
                    INSERT INTO admin_withdrawals (
                        reference, admin_id, amount_ngn, destination, bank_label,
                        bachs_payout_id, status, note, created_at
                    ) VALUES (?, ?, ?, '', ?, '', 'completed', ?, ?)
                    """,
                    (ref, admin["id"], amount, bank_label, note or f"Founder withdrawal to {bank_label}", ts),
                )
                row = conn.execute("SELECT * FROM admin_withdrawals WHERE id = ?", (cur.lastrowid,)).fetchone()
            return self.send_json(
                201,
                {
                    "ok": True,
                    "withdrawal": dict(row),
                    "available_revenue_ngn": available - amount,
                },
            )

        if path == "/api/seller-pass/subscribe":
            with db.get_conn() as conn:
                user = self.get_current_user(conn, required=True)
                ts = db.now_ts()
                keys = user.keys() if hasattr(user, "keys") else ()
                already_claimed_free = bool(user["free_promo_claimed"]) if "free_promo_claimed" in keys else False
                is_free_promo = db.FREE_LAUNCH_MONTH and not already_claimed_free

                if is_free_promo:
                    user_wa = user["whatsapp"] if "whatsapp" in keys else ""
                    top10_bonus = is_top_10_waitlist_referrer(conn, user["email"], user_wa)
                    days_grant = db.SELLER_PASS_DAYS * (2 if top10_bonus else 1)
                    current_until = int(user["seller_pass_until"] or 0)
                    new_until = max(ts, current_until) + days_grant * 86400
                    conn.execute(
                        "UPDATE users SET seller_pass_until = ?, free_promo_claimed = 1 WHERE id = ?",
                        (new_until, user["id"]),
                    )
                    note = (
                        f"Free Launch Month + Top 10 Referrer Bonus ({days_grant} Days — ₦0)"
                        if top10_bonus
                        else f"Free Launch Month Seller Pass ({days_grant} Days — ₦0)"
                    )
                    conn.execute(
                        """
                        INSERT INTO wallet_transactions (user_id, request_id, tx_type, amount_ngn, note, provider, created_at)
                        VALUES (?, NULL, 'seller_pass', 0, ?, 'QuadDrop Launch Promo', ?)
                        """,
                        (user["id"], note, ts),
                    )
                    fresh = conn.execute("SELECT * FROM users WHERE id = ?", (user["id"],)).fetchone()
                    return self.send_json(
                        200,
                        {"user": db.serialize_user(fresh), "free_promo": True, "days_granted": days_grant},
                    )

                fee = db.SELLER_PASS_PRICE_NGN
                if user["wallet_balance_ngn"] < fee:
                    raise APIError(
                        400,
                        f"You need ₦{fee:,} in your Naira Wallet to activate the Monthly Seller Pass. Top up in Wallet first!",
                    )
                current_until = int(user["seller_pass_until"] or 0)
                new_until = max(ts, current_until) + db.SELLER_PASS_DAYS * 86400

                conn.execute(
                    """
                    UPDATE users
                    SET wallet_balance_ngn = wallet_balance_ngn - ?,
                        seller_pass_until = ?
                    WHERE id = ?
                    """,
                    (fee, new_until, user["id"]),
                )
                conn.execute(
                    """
                    INSERT INTO wallet_transactions (user_id, request_id, tx_type, amount_ngn, note, provider, created_at)
                    VALUES (?, NULL, 'seller_pass', ?, 'OAU Monthly Seller Pass (30 Days)', 'QuadDrop Subscription', ?)
                    """,
                    (user["id"], -fee, ts),
                )
                conn.execute(
                    """
                    INSERT INTO platform_revenue (source_type, user_id, request_id, amount_ngn, note, created_at)
                    VALUES ('seller_pass', ?, NULL, ?, ?, ?)
                    """,
                    (user["id"], fee, f"Monthly Seller Pass — {user['full_name']}", ts),
                )
                fresh = conn.execute("SELECT * FROM users WHERE id = ?", (user["id"],)).fetchone()
                return self.send_json(200, {"user": db.serialize_user(fresh), "free_promo": False})

        if path == "/api/uploads/photo":
            with db.get_conn() as conn:
                user = self.get_current_user(conn, required=True)
                if not check_rate_limit(conn, "photo_up", f"{client_ip}:{user['id']}", max_hits=20, window_secs=900):
                    raise APIError(429, "Too many photo uploads. Wait a few minutes.")
                record_rate_hit(conn, "photo_up", f"{client_ip}:{user['id']}")
                img_input = str(body.get("image_data", "")).strip()
                if not img_input:
                    raise APIError(400, "No photo provided.")
                stored_url, storage_kind = resolve_listing_image(img_input, user["id"])
            return self.send_json(201, {"url": stored_url, "storage": storage_kind})

        if path == "/api/requests":
            with db.get_conn() as conn:
                user = self.get_current_user(conn, required=True)
                req_type = str(body.get("type", "market")).strip()
                if req_type not in ("market", "favor", "rental"):
                    raise APIError(400, "Type must be 'market', 'favor', or 'rental'.")

                ts = db.now_ts()
                if req_type == "market" and int(user["seller_pass_until"] or 0) <= ts:
                    raise APIError(
                        402,
                        "Activate your ₦1,000/month OAU Seller Pass to sell on the marketplace.",
                    )

                title = str(body.get("title", "")).strip()
                description = str(body.get("description", "")).strip()
                category = str(body.get("category", "gadgets")).strip()
                condition = str(body.get("condition", "Neatly Used" if req_type == "market" else "")).strip()
                raw_image = str(body.get("image_data", "")).strip()
                image_data, _ = resolve_listing_image(raw_image, user["id"]) if raw_image else ("", "none")

                building = str(body.get("building", db.CAMPUS_BUILDINGS[0])).strip()
                exact_spot = str(body.get("exact_spot", "")).strip()

                try:
                    price_ngn = int(body.get("price_ngn", 0))
                    deposit_ngn = int(body.get("deposit_ngn", 0)) if req_type == "rental" else 0
                    duration_mins = int(body.get("duration_mins", 120)) if req_type != "market" else 0
                    expires_in_mins = int(body.get("expires_in_mins", 45))
                except (TypeError, ValueError):
                    raise APIError(400, "Prices must be valid whole Naira numbers.")

                if len(title) < 3:
                    raise APIError(400, "Add a clear title (at least 3 characters).")
                if len(exact_spot) < 3:
                    raise APIError(400, "Specify pickup spot (e.g. Awo Gate, Moremi Car Park).")
                if price_ngn < 200 or price_ngn > 500000:
                    raise APIError(400, "Price must be between ₦200 and ₦500,000.")
                if deposit_ngn < 0 or deposit_ngn > 100000:
                    raise APIError(400, "Safety hold must be between ₦0 and ₦100,000.")

                buyer_fee = db.BUYER_FEE_NGN

                if req_type == "market":
                    expires_at = ts + 86400 * 14
                    pickup_code = db.make_code("M")
                    return_code = db.make_code("D")
                else:
                    total_lock = price_ngn + deposit_ngn + buyer_fee
                    if user["wallet_balance_ngn"] < total_lock:
                        raise APIError(
                            400,
                            f"Insufficient wallet balance. You need ₦{total_lock:,} (includes ₦{buyer_fee} protection fee).",
                        )
                    expires_at = ts + max(10, min(expires_in_mins, 180)) * 60
                    pickup_code = db.make_code("P")
                    return_code = db.make_code("R")

                cur = conn.execute(
                    """
                    INSERT INTO requests (
                        type, title, description, category, condition, image_data,
                        building, exact_spot, price_ngn, buyer_fee_ngn, deposit_ngn,
                        duration_mins, status, requester_id, helper_id, pickup_code,
                        return_code, expires_at, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'open', ?, NULL, ?, ?, ?, ?)
                    """,
                    (
                        req_type,
                        title,
                        description or f"Pickup at {exact_spot}, {building}.",
                        category,
                        condition,
                        image_data,
                        building,
                        exact_spot,
                        price_ngn,
                        buyer_fee,
                        deposit_ngn,
                        max(0, min(duration_mins, 480)),
                        user["id"],
                        pickup_code,
                        return_code,
                        expires_at,
                        ts,
                    ),
                )
                req_id = cur.lastrowid

                if req_type != "market":
                    total_lock = price_ngn + deposit_ngn + buyer_fee
                    conn.execute(
                        """
                        UPDATE users
                        SET wallet_balance_ngn = wallet_balance_ngn - ?,
                            held_balance_ngn = held_balance_ngn + ?
                        WHERE id = ?
                        """,
                        (total_lock, total_lock, user["id"]),
                    )
                    conn.execute(
                        """
                        INSERT INTO wallet_transactions (user_id, request_id, tx_type, amount_ngn, note, provider, created_at)
                        VALUES (?, ?, 'escrow_lock', ?, ?, 'Safe Payment Hold', ?)
                        """,
                        (user["id"], req_id, -total_lock, f"Held safely (+₦{buyer_fee} fee): {title}", ts),
                    )

                _, req_data = get_request_by_id(conn, req_id, user["id"])
                fresh_user = conn.execute("SELECT * FROM users WHERE id = ?", (user["id"],)).fetchone()
                return self.send_json(
                    201, {"request": req_data, "user": db.serialize_user(fresh_user)}
                )

        m = re.fullmatch(r"/api/requests/(\d+)/accept", path)
        if m:
            req_id = int(m.group(1))
            with db.get_conn() as conn:
                user = self.get_current_user(conn, required=True)
                row, _ = get_request_by_id(conn, req_id, user["id"])
                if row["status"] != "open":
                    raise APIError(400, "This listing has already been claimed or sold.")
                if row["requester_id"] == user["id"]:
                    raise APIError(400, "You posted this listing.")

                ts = db.now_ts()
                if row["type"] == "market":
                    price = row["price_ngn"]
                    fee = row["buyer_fee_ngn"]
                    total_buyer_pay = price + fee
                    if user["wallet_balance_ngn"] < total_buyer_pay:
                        raise APIError(
                            400,
                            f"Insufficient balance (need ₦{total_buyer_pay:,} = ₦{price:,} + ₦{fee} Safe Buy fee). Add money in Wallet first!",
                        )
                    conn.execute(
                        """
                        UPDATE users
                        SET wallet_balance_ngn = wallet_balance_ngn - ?,
                            held_balance_ngn = held_balance_ngn + ?
                        WHERE id = ?
                        """,
                        (total_buyer_pay, total_buyer_pay, user["id"]),
                    )
                    conn.execute(
                        """
                        INSERT INTO wallet_transactions (user_id, request_id, tx_type, amount_ngn, note, provider, created_at)
                        VALUES (?, ?, 'escrow_lock', ?, ?, 'Safe Buy Protection', ?)
                        """,
                        (user["id"], req_id, -total_buyer_pay, f"Safe buy (₦{price:,} + ₦{fee} fee): {row['title']}", ts),
                    )
                    conn.execute(
                        "UPDATE requests SET status = 'in_progress', helper_id = ?, accepted_at = ?, picked_up_at = ? WHERE id = ?",
                        (user["id"], ts, ts, req_id),
                    )
                    conn.execute(
                        "INSERT INTO messages (request_id, sender_id, body, is_system, created_at) VALUES (?, ?, ?, 1, ?)",
                        (
                            req_id,
                            user["id"],
                            f"{user['full_name']} paid ₦{total_buyer_pay:,} into Safe Buy Protection! Meet at {row['building']} to inspect & confirm code.",
                            ts,
                        ),
                    )
                else:
                    conn.execute(
                        "UPDATE requests SET status = 'accepted', helper_id = ?, accepted_at = ? WHERE id = ?",
                        (user["id"], ts, req_id),
                    )
                    conn.execute(
                        "INSERT INTO messages (request_id, sender_id, body, is_system, created_at) VALUES (?, ?, ?, 1, ?)",
                        (
                            req_id,
                            user["id"],
                            f"{user['full_name']} accepted and is heading to {row['building']}!",
                            ts,
                        ),
                    )

                _, updated = get_request_by_id(conn, req_id, user["id"])
                fresh_user = conn.execute("SELECT * FROM users WHERE id = ?", (user["id"],)).fetchone()
                return self.send_json(200, {"request": updated, "user": db.serialize_user(fresh_user)})

        m = re.fullmatch(r"/api/requests/(\d+)/cancel", path)
        if m:
            req_id = int(m.group(1))
            with db.get_conn() as conn:
                user = self.get_current_user(conn, required=True)
                row, _ = get_request_by_id(conn, req_id, user["id"])
                ts = db.now_ts()

                if row["status"] == "disputed":
                    raise APIError(400, "Funds are frozen under dispute review. Wait for Founder Admin resolution.")

                if row["type"] == "market" and row["status"] == "open":
                    if row["requester_id"] != user["id"]:
                        raise APIError(403, "Only the seller can remove this listing.")
                    conn.execute("UPDATE requests SET status = 'cancelled' WHERE id = ?", (req_id,))
                elif row["type"] == "market" and row["status"] == "in_progress":
                    if user["id"] not in (row["requester_id"], row["helper_id"]):
                        raise APIError(403, "Not allowed.")
                    total_refund = row["price_ngn"] + row["buyer_fee_ngn"]
                    conn.execute(
                        "UPDATE requests SET status = 'open', helper_id = NULL, accepted_at = NULL, picked_up_at = NULL WHERE id = ?",
                        (req_id,),
                    )
                    conn.execute(
                        """
                        UPDATE users
                        SET wallet_balance_ngn = wallet_balance_ngn + ?,
                            held_balance_ngn = MAX(0, held_balance_ngn - ?)
                        WHERE id = ?
                        """,
                        (total_refund, total_refund, row["helper_id"]),
                    )
                    conn.execute(
                        """
                        INSERT INTO wallet_transactions (user_id, request_id, tx_type, amount_ngn, note, provider, created_at)
                        VALUES (?, ?, 'refund', ?, ?, 'Safe Buy Refund', ?)
                        """,
                        (row["helper_id"], req_id, total_refund, f"Order cancelled & refunded: {row['title']}", ts),
                    )
                else:
                    if row["requester_id"] != user["id"]:
                        raise APIError(403, "Only the requester can cancel this post.")
                    if row["status"] != "open":
                        raise APIError(400, "Only open requests can be cancelled.")
                    total_refund = row["price_ngn"] + row["deposit_ngn"] + row["buyer_fee_ngn"]
                    conn.execute("UPDATE requests SET status = 'cancelled' WHERE id = ?", (req_id,))
                    conn.execute(
                        """
                        UPDATE users
                        SET wallet_balance_ngn = wallet_balance_ngn + ?,
                            held_balance_ngn = MAX(0, held_balance_ngn - ?)
                        WHERE id = ?
                        """,
                        (total_refund, total_refund, user["id"]),
                    )
                    conn.execute(
                        """
                        INSERT INTO wallet_transactions (user_id, request_id, tx_type, amount_ngn, note, provider, created_at)
                        VALUES (?, ?, 'refund', ?, ?, 'Safe Payment Refund', ?)
                        """,
                        (user["id"], req_id, total_refund, f"Cancelled refund: {row['title']}", ts),
                    )

                _, updated = get_request_by_id(conn, req_id, user["id"])
                fresh_user = conn.execute("SELECT * FROM users WHERE id = ?", (user["id"],)).fetchone()
                return self.send_json(200, {"request": updated, "user": db.serialize_user(fresh_user)})

        # Open a Dispute & Freeze Held Funds
        m = re.fullmatch(r"/api/requests/(\d+)/dispute", path)
        if m:
            req_id = int(m.group(1))
            reason = str(body.get("reason", "other")).strip()
            details = str(body.get("details", "")).strip()
            if len(details) < 6:
                raise APIError(400, "Briefly describe what happened (at least 6 characters).")

            with db.get_conn() as conn:
                user = self.get_current_user(conn, required=True)
                row, _ = get_request_by_id(conn, req_id, user["id"])
                if user["id"] not in (row["requester_id"], row["helper_id"]):
                    raise APIError(403, "Only order participants can open a dispute.")
                if row["status"] not in ("accepted", "in_progress"):
                    raise APIError(400, "You can only freeze funds on an active order or borrow.")

                existing = conn.execute("SELECT id FROM disputes WHERE request_id = ?", (req_id,)).fetchone()
                if existing:
                    raise APIError(409, "A dispute is already open for this order.")

                ts = db.now_ts()
                conn.execute("UPDATE requests SET status = 'disputed' WHERE id = ?", (req_id,))
                cur = conn.execute(
                    """
                    INSERT INTO disputes (request_id, opened_by, reason, details, status, created_at)
                    VALUES (?, ?, ?, ?, 'open', ?)
                    """,
                    (req_id, user["id"], reason, details[:600], ts),
                )
                conn.execute(
                    "INSERT INTO messages (request_id, sender_id, body, is_system, created_at) VALUES (?, ?, ?, 1, ?)",
                    (
                        req_id,
                        user["id"],
                        f"DISPUTE OPENED by {user['full_name']} ({reason}). Held Naira is now FROZEN pending Founder Admin review.",
                        ts,
                    ),
                )
                dispute = conn.execute("SELECT * FROM disputes WHERE id = ?", (cur.lastrowid,)).fetchone()
                _, updated = get_request_by_id(conn, req_id, user["id"])
                return self.send_json(201, {"request": updated, "dispute": dict(dispute)})

        # Admin Dispute Resolution (Refund Payer OR Release to Seller/Helper)
        m = re.fullmatch(r"/api/admin/disputes/(\d+)/resolve", path)
        if m:
            dispute_id = int(m.group(1))
            action = str(body.get("action", "")).strip()  # 'refund' | 'release' | 'forfeit_deposit'
            note = str(body.get("resolution_note", "")).strip()[:300]
            if action not in ("refund", "release", "forfeit_deposit"):
                raise APIError(400, "Action must be 'refund', 'release', or 'forfeit_deposit'.")

            with db.get_conn() as conn:
                admin = self.require_admin(conn)
                drow = conn.execute("SELECT * FROM disputes WHERE id = ?", (dispute_id,)).fetchone()
                if not drow:
                    raise APIError(404, "Dispute not found.")
                if drow["status"] != "open":
                    raise APIError(400, "Dispute is already resolved.")

                row, _ = get_request_by_id(conn, drow["request_id"], admin["id"])
                ts = db.now_ts()
                price = row["price_ngn"]
                fee = row["buyer_fee_ngn"]
                deposit = row["deposit_ngn"]

                if action == "refund":
                    if row["type"] == "market":
                        payer_id = row["helper_id"]
                        refund_amt = price + fee
                    else:
                        payer_id = row["requester_id"]
                        refund_amt = price + deposit + fee
                    conn.execute(
                        """
                        UPDATE users
                        SET wallet_balance_ngn = wallet_balance_ngn + ?,
                            held_balance_ngn = MAX(0, held_balance_ngn - ?)
                        WHERE id = ?
                        """,
                        (refund_amt, refund_amt, payer_id),
                    )
                    conn.execute(
                        """
                        INSERT INTO wallet_transactions (user_id, request_id, tx_type, amount_ngn, note, provider, created_at)
                        VALUES (?, ?, 'refund', ?, ?, 'Admin Dispute Refund', ?)
                        """,
                        (payer_id, row["id"], refund_amt, f"Dispute resolved — full refund: {row['title']}", ts),
                    )
                    conn.execute("UPDATE requests SET status = 'cancelled' WHERE id = ?", (row["id"],))
                    d_status = "resolved_refund"
                    sys_msg = f"ADMIN RESOLVED: Full ₦{refund_amt:,} refunded to payer. {note}"
                else:
                    if row["type"] == "market":
                        conn.execute(
                            "UPDATE users SET held_balance_ngn = MAX(0, held_balance_ngn - ?) WHERE id = ?",
                            (price + fee, row["helper_id"]),
                        )
                        conn.execute(
                            "UPDATE users SET wallet_balance_ngn = wallet_balance_ngn + ?, completed_sales = completed_sales + 1 WHERE id = ?",
                            (price, row["requester_id"]),
                        )
                        conn.execute(
                            """
                            INSERT INTO wallet_transactions (user_id, request_id, tx_type, amount_ngn, note, provider, created_at)
                            VALUES (?, ?, 'payout', ?, ?, 'Admin Dispute Release', ?)
                            """,
                            (row["requester_id"], row["id"], price, f"Dispute resolved — payout: {row['title']}", ts),
                        )
                        if fee > 0:
                            conn.execute(
                                "INSERT INTO platform_revenue (source_type, user_id, request_id, amount_ngn, note, created_at) VALUES ('buyer_fee', ?, ?, ?, ?, ?)",
                                (row["helper_id"], row["id"], fee, f"₦{fee} Safe Buy fee: {row['title']}", ts),
                            )
                        d_status = "resolved_release"
                        sys_msg = f"ADMIN RESOLVED: ₦{price:,} released to seller. {note}"
                    else:
                        total_held = price + deposit + fee
                        forfeit = action == "forfeit_deposit" and deposit > 0
                        lender_payout = price + (deposit if forfeit else 0)
                        borrower_refund = 0 if forfeit else deposit
                        conn.execute(
                            """
                            UPDATE users
                            SET held_balance_ngn = MAX(0, held_balance_ngn - ?),
                                wallet_balance_ngn = wallet_balance_ngn + ?
                            WHERE id = ?
                            """,
                            (total_held, borrower_refund, row["requester_id"]),
                        )
                        conn.execute(
                            "UPDATE users SET wallet_balance_ngn = wallet_balance_ngn + ? WHERE id = ?",
                            (lender_payout, row["helper_id"]),
                        )
                        conn.execute(
                            """
                            INSERT INTO wallet_transactions (user_id, request_id, tx_type, amount_ngn, note, provider, created_at)
                            VALUES (?, ?, 'payout', ?, ?, 'Admin Dispute Release', ?)
                            """,
                            (row["helper_id"], row["id"], lender_payout, f"Dispute payout: {row['title']}", ts),
                        )
                        if fee > 0:
                            conn.execute(
                                "INSERT INTO platform_revenue (source_type, user_id, request_id, amount_ngn, note, created_at) VALUES ('buyer_fee', ?, ?, ?, ?, ?)",
                                (row["requester_id"], row["id"], fee, f"₦{fee} protection fee: {row['title']}", ts),
                            )
                        d_status = "resolved_forfeit_deposit" if forfeit else "resolved_release"
                        sys_msg = f"ADMIN RESOLVED: ₦{lender_payout:,} released to lender/helper. {note}"
                    conn.execute(
                        "UPDATE requests SET status = 'completed', completed_at = ? WHERE id = ?",
                        (ts, row["id"]),
                    )

                conn.execute(
                    """
                    UPDATE disputes
                    SET status = ?, resolution_note = ?, resolved_by = ?, resolved_at = ?
                    WHERE id = ?
                    """,
                    (d_status, note or sys_msg, admin["id"], ts, dispute_id),
                )
                conn.execute(
                    "INSERT INTO messages (request_id, sender_id, body, is_system, created_at) VALUES (?, ?, ?, 1, ?)",
                    (row["id"], admin["id"], sys_msg, ts),
                )
                return self.send_json(200, {"ok": True, "status": d_status})

        m = re.fullmatch(r"/api/requests/(\d+)/verify-pickup", path)
        if m:
            req_id = int(m.group(1))
            code = str(body.get("code", "")).strip().upper()
            with db.get_conn() as conn:
                user = self.get_current_user(conn, required=True)
                row, _ = get_request_by_id(conn, req_id, user["id"])
                if user["id"] not in (row["requester_id"], row["helper_id"]):
                    raise APIError(403, "Only participants can verify the meetup code.")
                if row["status"] != "accepted":
                    raise APIError(400, "Meetup verification is only available when on the way.")
                if code != row["pickup_code"]:
                    raise APIError(400, "Wrong code. Check the 6-character code and try again.")

                ts = db.now_ts()
                conn.execute(
                    "UPDATE requests SET status = 'in_progress', picked_up_at = ? WHERE id = ?",
                    (ts, req_id),
                )
                msg = (
                    f"Meetup confirmed! {row['duration_mins']}-minute borrow is now active."
                    if row["type"] == "rental"
                    else "Meetup confirmed! Favor is now in progress."
                )
                conn.execute(
                    "INSERT INTO messages (request_id, sender_id, body, is_system, created_at) VALUES (?, ?, ?, 1, ?)",
                    (req_id, user["id"], msg, ts),
                )
                _, updated = get_request_by_id(conn, req_id, user["id"])
                return self.send_json(200, {"request": updated})

        m = re.fullmatch(r"/api/requests/(\d+)/verify-complete", path)
        if m:
            req_id = int(m.group(1))
            code = str(body.get("code", "")).strip().upper()
            with db.get_conn() as conn:
                user = self.get_current_user(conn, required=True)
                row, _ = get_request_by_id(conn, req_id, user["id"])
                if user["id"] not in (row["requester_id"], row["helper_id"]):
                    raise APIError(403, "Only participants can confirm completion.")
                if row["status"] == "disputed":
                    raise APIError(400, "Order is frozen under dispute. Admin must resolve it.")
                if row["status"] != "in_progress":
                    raise APIError(400, "Confirm meetup first before completing.")
                if code != row["return_code"]:
                    raise APIError(400, "Wrong completion code. Check the code and try again.")

                ts = db.now_ts()
                price = row["price_ngn"]
                fee = row["buyer_fee_ngn"]
                deposit = row["deposit_ngn"]

                conn.execute(
                    "UPDATE requests SET status = 'completed', completed_at = ? WHERE id = ?",
                    (ts, req_id),
                )

                if row["type"] == "market":
                    conn.execute(
                        "UPDATE users SET held_balance_ngn = MAX(0, held_balance_ngn - ?) WHERE id = ?",
                        (price + fee, row["helper_id"]),
                    )
                    conn.execute(
                        "UPDATE users SET wallet_balance_ngn = wallet_balance_ngn + ?, completed_sales = completed_sales + 1 WHERE id = ?",
                        (price, row["requester_id"]),
                    )
                    conn.execute(
                        """
                        INSERT INTO wallet_transactions (user_id, request_id, tx_type, amount_ngn, note, provider, created_at)
                        VALUES (?, ?, 'payout', ?, ?, 'QuadDrop Marketplace', ?)
                        """,
                        (row["requester_id"], req_id, price, f"Sold on OAU Market: {row['title']}", ts),
                    )
                    if fee > 0:
                        conn.execute(
                            """
                            INSERT INTO platform_revenue (source_type, user_id, request_id, amount_ngn, note, created_at)
                            VALUES ('buyer_fee', ?, ?, ?, ?, ?)
                            """,
                            (row["helper_id"], req_id, fee, f"₦{fee} Safe Buy fee: {row['title']}", ts),
                        )
                    done_msg = f"Item inspected & confirmed! ₦{price:,} paid to seller (₦{fee} Safe Buy fee settled)."
                else:
                    total_held = price + deposit + fee
                    conn.execute(
                        """
                        UPDATE users
                        SET held_balance_ngn = MAX(0, held_balance_ngn - ?),
                            wallet_balance_ngn = wallet_balance_ngn + ?
                        WHERE id = ?
                        """,
                        (total_held, deposit, row["requester_id"]),
                    )
                    stat_col = "completed_rentals" if row["type"] == "rental" else "completed_favors"
                    conn.execute(
                        f"UPDATE users SET wallet_balance_ngn = wallet_balance_ngn + ?, {stat_col} = {stat_col} + 1 WHERE id = ?",
                        (price, row["helper_id"]),
                    )
                    conn.execute(
                        """
                        INSERT INTO wallet_transactions (user_id, request_id, tx_type, amount_ngn, note, provider, created_at)
                        VALUES (?, ?, 'payout', ?, ?, 'QuadDrop Instant Payout', ?)
                        """,
                        (row["helper_id"], req_id, price, f"Earned from: {row['title']}", ts),
                    )
                    if deposit > 0:
                        conn.execute(
                            """
                            INSERT INTO wallet_transactions (user_id, request_id, tx_type, amount_ngn, note, provider, created_at)
                            VALUES (?, ?, 'deposit_refund', ?, ?, 'Safe Hold Refund', ?)
                            """,
                            (row["requester_id"], req_id, deposit, f"Safety hold returned: {row['title']}", ts),
                        )
                    if fee > 0:
                        conn.execute(
                            """
                            INSERT INTO platform_revenue (source_type, user_id, request_id, amount_ngn, note, created_at)
                            VALUES ('buyer_fee', ?, ?, ?, ?, ?)
                            """,
                            (row["requester_id"], req_id, fee, f"₦{fee} protection fee: {row['title']}", ts),
                        )
                    done_msg = (
                        f"Return confirmed! ₦{price:,} paid to lender and ₦{deposit:,} safety hold returned."
                        if deposit > 0
                        else f"Delivery confirmed! ₦{price:,} instantly paid to helper."
                    )

                conn.execute(
                    "INSERT INTO messages (request_id, sender_id, body, is_system, created_at) VALUES (?, ?, ?, 1, ?)",
                    (req_id, user["id"], done_msg, ts),
                )
                _, updated = get_request_by_id(conn, req_id, user["id"])
                fresh_user = conn.execute("SELECT * FROM users WHERE id = ?", (user["id"],)).fetchone()
                return self.send_json(200, {"request": updated, "user": db.serialize_user(fresh_user)})

        m = re.fullmatch(r"/api/requests/(\d+)/messages", path)
        if m:
            req_id = int(m.group(1))
            text = str(body.get("body", "")).strip()
            if not text or len(text) > 500:
                raise APIError(400, "Message must be between 1 and 500 characters.")
            with db.get_conn() as conn:
                user = self.get_current_user(conn, required=True)
                row, _ = get_request_by_id(conn, req_id, user["id"])
                if not user["is_admin"] and user["id"] not in (row["requester_id"], row["helper_id"]):
                    raise APIError(403, "Reserve or accept first to chat directly.")
                ts = db.now_ts()
                cur = conn.execute(
                    "INSERT INTO messages (request_id, sender_id, body, is_system, created_at) VALUES (?, ?, ?, 0, ?)",
                    (req_id, user["id"], text, ts),
                )
                msg = conn.execute(
                    """
                    SELECT m.*, u.full_name AS sender_name, u.avatar_initials AS sender_initials,
                           u.avatar_color AS sender_color
                    FROM messages m JOIN users u ON u.id = m.sender_id
                    WHERE m.id = ?
                    """,
                    (cur.lastrowid,),
                ).fetchone()
                return self.send_json(201, {"message": dict(msg)})

        m = re.fullmatch(r"/api/requests/(\d+)/review", path)
        if m:
            req_id = int(m.group(1))
            try:
                stars = int(body.get("stars", 5))
            except (TypeError, ValueError):
                raise APIError(400, "Stars must be 1 to 5.")
            comment = str(body.get("comment", "")).strip()[:240]
            if stars < 1 or stars > 5:
                raise APIError(400, "Rating must be between 1 and 5 stars.")

            with db.get_conn() as conn:
                user = self.get_current_user(conn, required=True)
                row, _ = get_request_by_id(conn, req_id, user["id"])
                if row["status"] != "completed":
                    raise APIError(400, "Complete the meetup before rating.")
                if user["id"] == row["requester_id"]:
                    reviewee_id = row["helper_id"]
                elif user["id"] == row["helper_id"]:
                    reviewee_id = row["requester_id"]
                else:
                    raise APIError(403, "Only participants can rate.")

                existing = conn.execute(
                    "SELECT id FROM reviews WHERE request_id = ? AND reviewer_id = ?",
                    (req_id, user["id"]),
                ).fetchone()
                if existing:
                    raise APIError(409, "You already rated this transaction.")

                conn.execute(
                    """
                    INSERT INTO reviews (request_id, reviewer_id, reviewee_id, stars, comment, created_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (req_id, user["id"], reviewee_id, stars, comment, db.now_ts()),
                )
                conn.execute(
                    "UPDATE users SET rating_sum = rating_sum + ?, rating_count = rating_count + 1 WHERE id = ?",
                    (stars, reviewee_id),
                )
                return self.send_json(201, {"ok": True})

        if path == "/api/payments/paystack/init":
            try:
                amount = int(body.get("amount_ngn", 0))
            except (TypeError, ValueError):
                raise APIError(400, "Enter a valid whole Naira amount.")
            if amount < 500 or amount > 500000:
                raise APIError(400, "Top-up must be between ₦500 and ₦500,000.")
            with db.get_conn() as conn:
                user = self.get_current_user(conn, required=True)
                if not check_rate_limit(conn, "ps_init", f"{client_ip}:{user['id']}", max_hits=10, window_secs=900):
                    raise APIError(429, "Too many payment attempts. Wait a few minutes.")
                record_rate_hit(conn, "ps_init", f"{client_ip}:{user['id']}")
                ref = f"QD-PS-{secrets.token_hex(6).upper()}"
                req_host = (
                    self.headers.get("X-Forwarded-Host")
                    or self.headers.get("Host")
                    or "quaddrop-oau.vercel.app"
                ).split(",")[0].strip()
                scheme = "https" if self.is_https() else "http"
                callback_url = f"{scheme}://{req_host}/app?paystack_ref={ref}"
                ps_resp = paystack_api_call(
                    "POST",
                    "/transaction/initialize",
                    {
                        "email": user["email"],
                        "amount": amount * 100,
                        "currency": "NGN",
                        "reference": ref,
                        "callback_url": callback_url,
                        "channels": ["card", "bank", "ussd", "bank_transfer", "mobile_money"],
                        "metadata": {
                            "user_id": user["id"],
                            "full_name": user["full_name"],
                            "source": "quaddrop_oau_wallet",
                        },
                    },
                )
                if not ps_resp.get("status") or not ps_resp.get("data"):
                    raise APIError(502, ps_resp.get("message") or "Could not start Paystack checkout.")
                pdata = ps_resp["data"]
                auth_url = str(pdata.get("authorization_url") or "")
                access_code = str(pdata.get("access_code") or "")
                conn.execute(
                    """
                    INSERT INTO payment_intents (
                        reference, user_id, amount_ngn, provider, bachs_session_id,
                        checkout_url, status, created_at
                    ) VALUES (?, ?, ?, 'Paystack', ?, ?, 'pending', ?)
                    """,
                    (ref, user["id"], amount, access_code, auth_url, db.now_ts()),
                )
            return self.send_json(
                201,
                {
                    "reference": ref,
                    "authorization_url": auth_url,
                    "access_code": access_code,
                    "amount_ngn": amount,
                },
            )

        if path == "/api/payments/paystack/verify":
            ref = str(body.get("reference", "")).strip()[:64]
            if not ref or not re.fullmatch(r"[A-Za-z0-9_-]+", ref):
                raise APIError(400, "Invalid payment reference.")
            with db.get_conn() as conn:
                user = self.get_current_user(conn, required=True)
                intent = conn.execute(
                    "SELECT * FROM payment_intents WHERE reference = ? AND user_id = ?",
                    (ref, user["id"]),
                ).fetchone()
                if not intent:
                    raise APIError(404, "Payment reference not found.")
                if intent["status"] == "completed":
                    fresh = conn.execute("SELECT * FROM users WHERE id = ?", (user["id"],)).fetchone()
                    return self.send_json(
                        200,
                        {
                            "ok": True,
                            "already_credited": True,
                            "amount_ngn": intent["amount_ngn"],
                            "user": db.serialize_user(fresh),
                        },
                    )
            ps_resp = paystack_api_call("GET", f"/transaction/verify/{ref}")
            pdata = ps_resp.get("data") or {}
            if not ps_resp.get("status") or pdata.get("status") != "success":
                raise APIError(400, f"Payment not completed yet (status: {pdata.get('status', 'unknown')}).")
            if str(pdata.get("currency") or "").upper() != "NGN":
                raise APIError(400, "Unsupported payment currency.")
            paid_kobo = int(pdata.get("amount") or 0)
            channel = str(pdata.get("channel") or "Paystack")
            with db.get_conn() as conn:
                credited, updated_intent = credit_payment_intent(conn, ref, paid_kobo, channel)
                fresh = conn.execute("SELECT * FROM users WHERE id = ?", (user["id"],)).fetchone()
            return self.send_json(
                200,
                {
                    "ok": True,
                    "already_credited": not credited,
                    "amount_ngn": updated_intent["amount_ngn"] if updated_intent else paid_kobo // 100,
                    "user": db.serialize_user(fresh),
                },
            )

        m = re.fullmatch(r"/api/admin/payouts/(\d+)/process", path)
        if m:
            payout_id = int(m.group(1))
            action = str(body.get("action", "")).strip()
            note = str(body.get("admin_note", "")).strip()[:240]
            if action not in ("mark_paid", "reject"):
                raise APIError(400, "Action must be 'mark_paid' or 'reject'.")
            ts = db.now_ts()
            with db.get_conn() as conn:
                self.require_admin(conn)
                prow = conn.execute("SELECT * FROM payout_requests WHERE id = ?", (payout_id,)).fetchone()
                if not prow:
                    raise APIError(404, "Withdrawal request not found.")
                if prow["status"] != "pending":
                    raise APIError(400, "Withdrawal request has already been processed.")
                if action == "mark_paid":
                    conn.execute(
                        "UPDATE payout_requests SET status = 'paid', admin_note = ?, processed_at = ? WHERE id = ?",
                        (note or "Paid by Founder Admin", ts, payout_id),
                    )
                else:
                    conn.execute(
                        "UPDATE payout_requests SET status = 'rejected', admin_note = ?, processed_at = ? WHERE id = ?",
                        (note or "Rejected & refunded to wallet", ts, payout_id),
                    )
                    conn.execute(
                        "UPDATE users SET wallet_balance_ngn = wallet_balance_ngn + ? WHERE id = ?",
                        (prow["amount_ngn"], prow["user_id"]),
                    )
                    conn.execute(
                        """
                        INSERT INTO wallet_transactions (user_id, request_id, tx_type, amount_ngn, note, provider, created_at)
                        VALUES (?, NULL, 'refund', ?, ?, 'Withdrawal Refund', ?)
                        """,
                        (
                            prow["user_id"],
                            prow["amount_ngn"],
                            f"Withdrawal refunded ({prow['reference']}): {note or 'Invalid account details'}",
                            ts,
                        ),
                    )
                fresh_p = conn.execute("SELECT * FROM payout_requests WHERE id = ?", (payout_id,)).fetchone()
            return self.send_json(200, {"ok": True, "payout": dict(fresh_p)})

        if path == "/api/wallet/topup":
            if db.PRODUCTION_MODE:
                raise APIError(403, "Demo top-ups are disabled in Production. Use Paystack Checkout.")
            try:
                amount = int(body.get("amount_ngn", 0))
            except (TypeError, ValueError):
                raise APIError(400, "Enter a valid Naira amount.")
            provider = str(body.get("provider", "OPay")).strip() or "OPay"
            if amount < 500 or amount > 500000:
                raise APIError(400, "Top-up must be between ₦500 and ₦500,000.")
            with db.get_conn() as conn:
                user = self.get_current_user(conn, required=True)
                ts = db.now_ts()
                conn.execute(
                    "UPDATE users SET wallet_balance_ngn = wallet_balance_ngn + ? WHERE id = ?",
                    (amount, user["id"]),
                )
                conn.execute(
                    """
                    INSERT INTO wallet_transactions (user_id, request_id, tx_type, amount_ngn, note, provider, created_at)
                    VALUES (?, NULL, 'topup', ?, ?, ?, ?)
                    """,
                    (user["id"], amount, f"Added money via {provider}", provider, ts),
                )
                fresh = conn.execute("SELECT * FROM users WHERE id = ?", (user["id"],)).fetchone()
                return self.send_json(200, {"user": db.serialize_user(fresh)})

        if path == "/api/wallet/withdraw":
            try:
                amount = int(body.get("amount_ngn", 0))
            except (TypeError, ValueError):
                raise APIError(400, "Enter a valid Naira amount.")
            bank_name = str(body.get("bank_name") or body.get("bank_label") or "OPay").strip()[:80]
            account_number = re.sub(r"\D", "", str(body.get("account_number", "")))[:12]
            account_name = str(body.get("account_name", "")).strip()[:100]
            if amount < 500:
                raise APIError(400, "Minimum withdrawal is ₦500.")
            if db.PRODUCTION_MODE and (len(account_number) != 10 or len(account_name) < 2):
                raise APIError(400, "Enter your 10-digit Nigerian bank/OPay account number and account name.")
            with db.get_conn() as conn:
                user = self.get_current_user(conn, required=True)
                if user["wallet_balance_ngn"] < amount:
                    raise APIError(400, "Insufficient available Naira balance.")
                ts = db.now_ts()
                ref = f"QD-WD-{secrets.token_hex(4).upper()}"
                acc_num_save = account_number or "0000000000"
                acc_name_save = account_name or user["full_name"]
                conn.execute(
                    "UPDATE users SET wallet_balance_ngn = wallet_balance_ngn - ? WHERE id = ?",
                    (amount, user["id"]),
                )
                conn.execute(
                    """
                    INSERT INTO payout_requests (
                        reference, user_id, amount_ngn, bank_name, account_number,
                        account_name, status, bachs_payout_id, admin_note, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, 'pending', '', '', ?)
                    """,
                    (ref, user["id"], amount, bank_name, acc_num_save, acc_name_save, ts),
                )
                conn.execute(
                    """
                    INSERT INTO wallet_transactions (user_id, request_id, tx_type, amount_ngn, note, provider, created_at)
                    VALUES (?, NULL, 'withdraw', ?, ?, ?, ?)
                    """,
                    (user["id"], -amount, f"Withdrawal requested ({ref}) -> {bank_name} {acc_num_save}", bank_name, ts),
                )
                fresh = conn.execute("SELECT * FROM users WHERE id = ?", (user["id"],)).fetchone()
                return self.send_json(200, {"user": db.serialize_user(fresh), "reference": ref})

        raise APIError(404, "API endpoint not found.")


def run():
    db.init_db()
    port = int(os.environ.get("PORT", "3000"))
    host = os.environ.get("HOST", "0.0.0.0")
    mode = "PRODUCTION" if db.PRODUCTION_MODE else "DEMO/DEV"
    server = ThreadingHTTPServer((host, port), QuadDropHandler)
    print(f"QuadDrop OAU ({mode}) running at http://localhost:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down QuadDrop OAU server...")
    finally:
        server.server_close()


if __name__ == "__main__":
    run()
