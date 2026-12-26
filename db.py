import hashlib
import os
import re
import secrets
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

DATABASE_URL = (
    os.environ.get("DATABASE_URL")
    or os.environ.get("POSTGRES_URL")
    or ""
).strip()
IS_POSTGRES = DATABASE_URL.startswith(("postgres://", "postgresql://"))
DATABASE_ENGINE = "postgresql" if IS_POSTGRES else "sqlite"

if os.environ.get("DB_PATH"):
    DB_PATH = Path(os.environ["DB_PATH"])
elif os.environ.get("VERCEL"):
    DB_PATH = Path("/tmp/quaddrop.db")
else:
    DB_PATH = Path(__file__).parent / "quaddrop.db"

SELLER_PASS_PRICE_NGN = 1000
SELLER_PASS_DAYS = 30
BUYER_FEE_NGN = 50
TOP_REFERRER_SLOTS = 10

PRODUCTION_MODE = os.environ.get("PRODUCTION_MODE", "false").strip().lower() in ("1", "true", "yes")
WAITLIST_ONLY = os.environ.get("WAITLIST_ONLY", "false").strip().lower() in ("1", "true", "yes")
FREE_LAUNCH_MONTH = os.environ.get("FREE_LAUNCH_MONTH", "true").strip().lower() in ("1", "true", "yes")
ADMIN_EMAIL = os.environ.get("ADMIN_EMAIL", "founder@student.oauife.edu.ng").strip().lower()
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "QuadDropFounder2026!")

PAYSTACK_SECRET_KEY = os.environ.get("PAYSTACK_SECRET_KEY", "").strip()
PAYSTACK_PUBLIC_KEY = os.environ.get("PAYSTACK_PUBLIC_KEY", "").strip()
PAYSTACK_ENABLED = bool(PAYSTACK_SECRET_KEY)
PAYSTACK_TEST_MODE = PAYSTACK_SECRET_KEY.startswith("sk_test_")

RESEND_API_KEY = os.environ.get("RESEND_API_KEY", "").strip()
RESEND_FROM_EMAIL = os.environ.get("RESEND_FROM_EMAIL", "QuadDrop OAU <onboarding@resend.dev>").strip()

BLOB_READ_WRITE_TOKEN = os.environ.get("BLOB_READ_WRITE_TOKEN", "").strip()
BLOB_ENABLED = bool(BLOB_READ_WRITE_TOKEN)

NIGERIAN_UNIVERSITIES = [
    "Obafemi Awolowo University (OAU)",
]

CAMPUS_BUILDINGS = [
    "Awolowo Hall (Awo)",
    "Moremi Hall",
    "H.O.L (Main Library)",
    "SUB (Students' Union)",
    "Angola Hall",
    "Mozambique Hall (Moz)",
    "Fajuyi Hall (Faj)",
    "ETF Hall",
    "Akintola Hall",
    "Alumni Hall",
    "Ojaja Hostel",
    "Oak House",
    "Awo Varsity",
    "Saderin Hostel",
    "Nice Care",
    "Agnes Hostel",
    "New Buka",
    "BOOC / Science",
    "White House / Tech",
    "Spider / Humanities",
    "Oduduwa Hall / Law",
    "Campus Gate",
]

MARKET_CATEGORIES = [
    {"id": "gadgets", "label": "Gadgets & Power", "icon": "🔋"},
    {"id": "books", "label": "Books & Past Qs", "icon": "📚"},
    {"id": "hostel", "label": "Hostel Essentials", "icon": "🏠"},
    {"id": "snacks", "label": "Food & Treats", "icon": "🍨"},
    {"id": "fashion", "label": "Fashion & Thrift", "icon": "👟"},
]

SIDE_CATEGORIES = [
    {"id": "power", "label": "Power & Chargers", "icon": "⚡"},
    {"id": "food", "label": "New Buka Food Run", "icon": "🍛"},
    {"id": "academics", "label": "Calculators & Lab Coats", "icon": "🧮"},
    {"id": "queue", "label": "Queue Holding", "icon": "⏳"},
    {"id": "printing", "label": "SUB Print & Bind", "icon": "🖨️"},
    {"id": "wardrobe", "label": "Defense Formalwear", "icon": "🧥"},
]

CATEGORIES = MARKET_CATEGORIES + SIDE_CATEGORIES

DISPUTE_REASONS = [
    {"id": "item_not_as_described", "label": "Item not as described / faulty"},
    {"id": "no_show", "label": "Classmate didn't show up at meetup"},
    {"id": "late_return", "label": "Borrowed item not returned on time"},
    {"id": "damaged_item", "label": "Borrowed item returned damaged"},
    {"id": "other", "label": "Other safety or payment issue"},
]


def now_ts() -> int:
    return int(time.time())


def hash_password(password: str, salt: str | None = None) -> tuple[str, str]:
    if salt is None:
        salt = secrets.token_hex(16)
    dk = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt.encode("utf-8"),
        n=16384,
        r=8,
        p=1,
        dklen=32,
    )
    return dk.hex(), salt


def verify_password(password: str, expected_hash: str, salt: str) -> bool:
    computed, _ = hash_password(password, salt)
    return secrets.compare_digest(computed, expected_hash)


def make_code(prefix: str) -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    token = "".join(secrets.choice(alphabet) for _ in range(6))
    return f"OAU-{prefix}-{token}"


def make_referral_code(name: str) -> str:
    first = "".join(ch for ch in name.strip().split()[0].upper() if ch.isalnum())[:6] or "IFE"
    digits = "".join(secrets.choice("23456789ABCDEFGHJKLMNPQRSTUVWXYZ") for _ in range(3))
    return f"OAU-{first}-{digits}"


def make_initials(name: str) -> str:
    parts = [p for p in name.strip().split() if p]
    if not parts:
        return "ST"
    if len(parts) == 1:
        return parts[0][:2].upper()
    return (parts[0][0] + parts[-1][0]).upper()


EMAIL_RE = re.compile(r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$")


def is_valid_email(email: str) -> bool:
    email = (email or "").strip().lower()
    if len(email) < 5 or len(email) > 120:
        return False
    return bool(EMAIL_RE.match(email))


def is_valid_campus_email(email: str) -> bool:
    """Any valid student or personal email (Gmail, Yahoo, OAU email, etc.) is accepted with OAU Matric No."""
    return is_valid_email(email)


def _translate_sql_for_pg(sql: str) -> tuple[str, bool]:
    """Translate SQLite-style SQL (? placeholders, scalar MAX(0, ...)) to PostgreSQL."""
    # Replace ? placeholders outside single-quoted string literals with %s
    out = []
    in_quote = False
    i = 0
    n = len(sql)
    while i < n:
        ch = sql[i]
        if ch == "'":
            out.append(ch)
            if in_quote and i + 1 < n and sql[i + 1] == "'":
                out.append("'")
                i += 2
                continue
            in_quote = not in_quote
        elif ch == "?" and not in_quote:
            out.append("%s")
        else:
            out.append(ch)
        i += 1
    pg_sql = "".join(out)

    # SQLite scalar MAX(0, expr) -> PostgreSQL GREATEST(0, expr)
    pg_sql = re.sub(r"\bMAX\s*\(\s*0\s*,", "GREATEST(0,", pg_sql, flags=re.IGNORECASE)

    # Auto-add RETURNING id for INSERTs on tables with serial id PK (all except sessions)
    stripped = pg_sql.strip().rstrip(";")
    upper = stripped.upper()
    wants_id = False
    if upper.startswith("INSERT INTO ") and "RETURNING " not in upper:
        m = re.match(r"INSERT\s+INTO\s+([a-zA-Z_][a-zA-Z0-9_]*)", stripped, flags=re.IGNORECASE)
        if m and m.group(1).lower() != "sessions":
            pg_sql = stripped + " RETURNING id"
            wants_id = True
    return pg_sql, wants_id


class PgCursorWrapper:
    def __init__(self, cur, lastrowid: int | None = None):
        self._cur = cur
        self.lastrowid = lastrowid

    def fetchone(self):
        return self._cur.fetchone()

    def fetchall(self):
        return self._cur.fetchall()


class PgConnectionWrapper:
    def __init__(self, raw_conn):
        self._conn = raw_conn

    def execute(self, sql: str, params=()):
        import psycopg2.extras

        pg_sql, wants_id = _translate_sql_for_pg(sql)
        cur = self._conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        cur.execute(pg_sql, tuple(params) if params is not None else ())
        lastrowid = None
        if wants_id:
            row = cur.fetchone()
            if row and "id" in row:
                lastrowid = row["id"]
        return PgCursorWrapper(cur, lastrowid)


PG_SCHEMA_STATEMENTS = [
    """
    CREATE TABLE IF NOT EXISTS users (
        id SERIAL PRIMARY KEY,
        full_name TEXT NOT NULL,
        email TEXT NOT NULL UNIQUE,
        password_hash TEXT NOT NULL,
        salt TEXT NOT NULL,
        university TEXT NOT NULL,
        department TEXT NOT NULL,
        matric_no TEXT NOT NULL,
        hostel_zone TEXT NOT NULL DEFAULT 'Awolowo Hall (Awo)',
        avatar_initials TEXT NOT NULL,
        avatar_color TEXT NOT NULL DEFAULT '#1d4ed8',
        wallet_balance_ngn INTEGER NOT NULL DEFAULT 0,
        held_balance_ngn INTEGER NOT NULL DEFAULT 0,
        seller_pass_until BIGINT NOT NULL DEFAULT 0,
        is_admin INTEGER NOT NULL DEFAULT 0,
        rating_sum DOUBLE PRECISION NOT NULL DEFAULT 5.0,
        rating_count INTEGER NOT NULL DEFAULT 1,
        completed_sales INTEGER NOT NULL DEFAULT 0,
        completed_favors INTEGER NOT NULL DEFAULT 0,
        completed_rentals INTEGER NOT NULL DEFAULT 0,
        verified_edu INTEGER NOT NULL DEFAULT 1,
        created_at BIGINT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS sessions (
        token TEXT PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        expires_at BIGINT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS requests (
        id SERIAL PRIMARY KEY,
        type TEXT NOT NULL CHECK(type IN ('market', 'favor', 'rental')),
        title TEXT NOT NULL,
        description TEXT NOT NULL,
        category TEXT NOT NULL,
        condition TEXT NOT NULL DEFAULT '',
        image_data TEXT NOT NULL DEFAULT '',
        building TEXT NOT NULL,
        exact_spot TEXT NOT NULL,
        price_ngn INTEGER NOT NULL CHECK(price_ngn > 0),
        buyer_fee_ngn INTEGER NOT NULL DEFAULT 50 CHECK(buyer_fee_ngn >= 0),
        deposit_ngn INTEGER NOT NULL DEFAULT 0 CHECK(deposit_ngn >= 0),
        duration_mins INTEGER NOT NULL DEFAULT 60,
        status TEXT NOT NULL DEFAULT 'open'
            CHECK(status IN ('open', 'accepted', 'in_progress', 'disputed', 'completed', 'cancelled')),
        requester_id INTEGER NOT NULL REFERENCES users(id),
        helper_id INTEGER REFERENCES users(id),
        pickup_code TEXT NOT NULL,
        return_code TEXT NOT NULL,
        expires_at BIGINT NOT NULL,
        accepted_at BIGINT,
        picked_up_at BIGINT,
        completed_at BIGINT,
        created_at BIGINT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS messages (
        id SERIAL PRIMARY KEY,
        request_id INTEGER NOT NULL REFERENCES requests(id) ON DELETE CASCADE,
        sender_id INTEGER NOT NULL REFERENCES users(id),
        body TEXT NOT NULL,
        is_system INTEGER NOT NULL DEFAULT 0,
        created_at BIGINT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS wallet_transactions (
        id SERIAL PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        request_id INTEGER REFERENCES requests(id) ON DELETE SET NULL,
        tx_type TEXT NOT NULL,
        amount_ngn INTEGER NOT NULL,
        note TEXT NOT NULL,
        provider TEXT NOT NULL DEFAULT 'QuadDrop Wallet',
        created_at BIGINT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS platform_revenue (
        id SERIAL PRIMARY KEY,
        source_type TEXT NOT NULL CHECK(source_type IN ('seller_pass', 'buyer_fee')),
        user_id INTEGER NOT NULL REFERENCES users(id),
        request_id INTEGER REFERENCES requests(id) ON DELETE SET NULL,
        amount_ngn INTEGER NOT NULL,
        note TEXT NOT NULL,
        created_at BIGINT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS disputes (
        id SERIAL PRIMARY KEY,
        request_id INTEGER NOT NULL UNIQUE REFERENCES requests(id) ON DELETE CASCADE,
        opened_by INTEGER NOT NULL REFERENCES users(id),
        reason TEXT NOT NULL,
        details TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'open'
            CHECK(status IN ('open', 'resolved_refund', 'resolved_release', 'resolved_forfeit_deposit')),
        resolution_note TEXT NOT NULL DEFAULT '',
        resolved_by INTEGER REFERENCES users(id),
        created_at BIGINT NOT NULL,
        resolved_at BIGINT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS reviews (
        id SERIAL PRIMARY KEY,
        request_id INTEGER NOT NULL REFERENCES requests(id) ON DELETE CASCADE,
        reviewer_id INTEGER NOT NULL REFERENCES users(id),
        reviewee_id INTEGER NOT NULL REFERENCES users(id),
        stars INTEGER NOT NULL CHECK(stars BETWEEN 1 AND 5),
        comment TEXT NOT NULL DEFAULT '',
        created_at BIGINT NOT NULL,
        UNIQUE(request_id, reviewer_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS waitlist (
        id SERIAL PRIMARY KEY,
        full_name TEXT NOT NULL,
        email TEXT NOT NULL UNIQUE,
        whatsapp TEXT NOT NULL,
        hall TEXT NOT NULL,
        role TEXT NOT NULL CHECK(role IN ('buyer', 'seller', 'both')),
        referral_code TEXT NOT NULL UNIQUE,
        referred_by TEXT NOT NULL DEFAULT '',
        referral_count INTEGER NOT NULL DEFAULT 0,
        created_at BIGINT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS rate_limits (
        id SERIAL PRIMARY KEY,
        bucket TEXT NOT NULL,
        client_key TEXT NOT NULL,
        created_at BIGINT NOT NULL
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_rate_limits_lookup
    ON rate_limits (bucket, client_key, created_at)
    """,
    """
    CREATE TABLE IF NOT EXISTS payment_intents (
        id SERIAL PRIMARY KEY,
        reference TEXT NOT NULL UNIQUE,
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        amount_ngn INTEGER NOT NULL CHECK(amount_ngn > 0),
        provider TEXT NOT NULL DEFAULT 'Bachs',
        bachs_session_id TEXT NOT NULL DEFAULT '',
        checkout_url TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending', 'completed', 'failed', 'expired')),
        created_at BIGINT NOT NULL,
        completed_at BIGINT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS payout_requests (
        id SERIAL PRIMARY KEY,
        reference TEXT NOT NULL UNIQUE,
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        amount_ngn INTEGER NOT NULL CHECK(amount_ngn > 0),
        bank_name TEXT NOT NULL,
        account_number TEXT NOT NULL,
        account_name TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending', 'paid', 'rejected')),
        bachs_payout_id TEXT NOT NULL DEFAULT '',
        admin_note TEXT NOT NULL DEFAULT '',
        created_at BIGINT NOT NULL,
        processed_at BIGINT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS admin_withdrawals (
        id SERIAL PRIMARY KEY,
        reference TEXT NOT NULL UNIQUE,
        admin_id INTEGER NOT NULL REFERENCES users(id),
        amount_ngn INTEGER NOT NULL CHECK(amount_ngn > 0),
        destination TEXT NOT NULL DEFAULT '',
        bank_label TEXT NOT NULL,
        bachs_payout_id TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL DEFAULT 'completed' CHECK(status IN ('pending', 'completed', 'failed')),
        note TEXT NOT NULL DEFAULT '',
        created_at BIGINT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS email_otps (
        id SERIAL PRIMARY KEY,
        email TEXT NOT NULL,
        purpose TEXT NOT NULL CHECK(purpose IN ('verify_email', 'reset_password')),
        code_hash TEXT NOT NULL,
        expires_at BIGINT NOT NULL,
        used INTEGER NOT NULL DEFAULT 0,
        created_at BIGINT NOT NULL
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_email_otps_lookup
    ON email_otps (email, purpose, created_at)
    """,
    "ALTER TABLE users ADD COLUMN IF NOT EXISTS email_verified INTEGER NOT NULL DEFAULT 0",
    "ALTER TABLE users ADD COLUMN IF NOT EXISTS free_promo_claimed INTEGER NOT NULL DEFAULT 0",
    "ALTER TABLE users ADD COLUMN IF NOT EXISTS whatsapp TEXT NOT NULL DEFAULT ''",
]


@contextmanager
def get_conn():
    if IS_POSTGRES:
        import psycopg2

        dsn = DATABASE_URL
        if dsn.startswith("postgres://"):
            dsn = "postgresql://" + dsn[len("postgres://") :]
        raw_conn = psycopg2.connect(dsn, connect_timeout=10)
        wrapper = PgConnectionWrapper(raw_conn)
        try:
            yield wrapper
            raw_conn.commit()
        except Exception:
            raw_conn.rollback()
            raise
        finally:
            raw_conn.close()
        return

    conn = sqlite3.connect(DB_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db():
    with get_conn() as conn:
        if IS_POSTGRES:
            for stmt in PG_SCHEMA_STATEMENTS:
                conn.execute(stmt)
        else:
            conn.executescript(
                """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                full_name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                salt TEXT NOT NULL,
                university TEXT NOT NULL,
                department TEXT NOT NULL,
                matric_no TEXT NOT NULL,
                hostel_zone TEXT NOT NULL DEFAULT 'Awolowo Hall (Awo)',
                avatar_initials TEXT NOT NULL,
                avatar_color TEXT NOT NULL DEFAULT '#1d4ed8',
                wallet_balance_ngn INTEGER NOT NULL DEFAULT 0,
                held_balance_ngn INTEGER NOT NULL DEFAULT 0,
                seller_pass_until INTEGER NOT NULL DEFAULT 0,
                is_admin INTEGER NOT NULL DEFAULT 0,
                rating_sum REAL NOT NULL DEFAULT 5.0,
                rating_count INTEGER NOT NULL DEFAULT 1,
                completed_sales INTEGER NOT NULL DEFAULT 0,
                completed_favors INTEGER NOT NULL DEFAULT 0,
                completed_rentals INTEGER NOT NULL DEFAULT 0,
                verified_edu INTEGER NOT NULL DEFAULT 1,
                created_at INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sessions (
                token TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                expires_at INTEGER NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS requests (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                type TEXT NOT NULL CHECK(type IN ('market', 'favor', 'rental')),
                title TEXT NOT NULL,
                description TEXT NOT NULL,
                category TEXT NOT NULL,
                condition TEXT NOT NULL DEFAULT '',
                image_data TEXT NOT NULL DEFAULT '',
                building TEXT NOT NULL,
                exact_spot TEXT NOT NULL,
                price_ngn INTEGER NOT NULL CHECK(price_ngn > 0),
                buyer_fee_ngn INTEGER NOT NULL DEFAULT 50 CHECK(buyer_fee_ngn >= 0),
                deposit_ngn INTEGER NOT NULL DEFAULT 0 CHECK(deposit_ngn >= 0),
                duration_mins INTEGER NOT NULL DEFAULT 60,
                status TEXT NOT NULL DEFAULT 'open'
                    CHECK(status IN ('open', 'accepted', 'in_progress', 'disputed', 'completed', 'cancelled')),
                requester_id INTEGER NOT NULL,
                helper_id INTEGER,
                pickup_code TEXT NOT NULL,
                return_code TEXT NOT NULL,
                expires_at INTEGER NOT NULL,
                accepted_at INTEGER,
                picked_up_at INTEGER,
                completed_at INTEGER,
                created_at INTEGER NOT NULL,
                FOREIGN KEY (requester_id) REFERENCES users(id),
                FOREIGN KEY (helper_id) REFERENCES users(id)
            );

            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                request_id INTEGER NOT NULL,
                sender_id INTEGER NOT NULL,
                body TEXT NOT NULL,
                is_system INTEGER NOT NULL DEFAULT 0,
                created_at INTEGER NOT NULL,
                FOREIGN KEY (request_id) REFERENCES requests(id) ON DELETE CASCADE,
                FOREIGN KEY (sender_id) REFERENCES users(id)
            );

            CREATE TABLE IF NOT EXISTS wallet_transactions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                request_id INTEGER,
                tx_type TEXT NOT NULL,
                amount_ngn INTEGER NOT NULL,
                note TEXT NOT NULL,
                provider TEXT NOT NULL DEFAULT 'QuadDrop Wallet',
                created_at INTEGER NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
                FOREIGN KEY (request_id) REFERENCES requests(id) ON DELETE SET NULL
            );

            CREATE TABLE IF NOT EXISTS platform_revenue (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_type TEXT NOT NULL CHECK(source_type IN ('seller_pass', 'buyer_fee')),
                user_id INTEGER NOT NULL,
                request_id INTEGER,
                amount_ngn INTEGER NOT NULL,
                note TEXT NOT NULL,
                created_at INTEGER NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(id),
                FOREIGN KEY (request_id) REFERENCES requests(id) ON DELETE SET NULL
            );

            CREATE TABLE IF NOT EXISTS disputes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                request_id INTEGER NOT NULL UNIQUE,
                opened_by INTEGER NOT NULL,
                reason TEXT NOT NULL,
                details TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'open'
                    CHECK(status IN ('open', 'resolved_refund', 'resolved_release', 'resolved_forfeit_deposit')),
                resolution_note TEXT NOT NULL DEFAULT '',
                resolved_by INTEGER,
                created_at INTEGER NOT NULL,
                resolved_at INTEGER,
                FOREIGN KEY (request_id) REFERENCES requests(id) ON DELETE CASCADE,
                FOREIGN KEY (opened_by) REFERENCES users(id),
                FOREIGN KEY (resolved_by) REFERENCES users(id)
            );

            CREATE TABLE IF NOT EXISTS reviews (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                request_id INTEGER NOT NULL,
                reviewer_id INTEGER NOT NULL,
                reviewee_id INTEGER NOT NULL,
                stars INTEGER NOT NULL CHECK(stars BETWEEN 1 AND 5),
                comment TEXT NOT NULL DEFAULT '',
                created_at INTEGER NOT NULL,
                UNIQUE(request_id, reviewer_id),
                FOREIGN KEY (request_id) REFERENCES requests(id) ON DELETE CASCADE,
                FOREIGN KEY (reviewer_id) REFERENCES users(id),
                FOREIGN KEY (reviewee_id) REFERENCES users(id)
            );

            CREATE TABLE IF NOT EXISTS waitlist (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                full_name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE,
                whatsapp TEXT NOT NULL,
                hall TEXT NOT NULL,
                role TEXT NOT NULL CHECK(role IN ('buyer', 'seller', 'both')),
                referral_code TEXT NOT NULL UNIQUE,
                referred_by TEXT NOT NULL DEFAULT '',
                referral_count INTEGER NOT NULL DEFAULT 0,
                created_at INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS rate_limits (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                bucket TEXT NOT NULL,
                client_key TEXT NOT NULL,
                created_at INTEGER NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_rate_limits_lookup
            ON rate_limits (bucket, client_key, created_at);

            CREATE TABLE IF NOT EXISTS payment_intents (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                reference TEXT NOT NULL UNIQUE,
                user_id INTEGER NOT NULL,
                amount_ngn INTEGER NOT NULL CHECK(amount_ngn > 0),
                provider TEXT NOT NULL DEFAULT 'Bachs',
                bachs_session_id TEXT NOT NULL DEFAULT '',
                checkout_url TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending', 'completed', 'failed', 'expired')),
                created_at INTEGER NOT NULL,
                completed_at INTEGER,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS payout_requests (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                reference TEXT NOT NULL UNIQUE,
                user_id INTEGER NOT NULL,
                amount_ngn INTEGER NOT NULL CHECK(amount_ngn > 0),
                bank_name TEXT NOT NULL,
                account_number TEXT NOT NULL,
                account_name TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending', 'paid', 'rejected')),
                bachs_payout_id TEXT NOT NULL DEFAULT '',
                admin_note TEXT NOT NULL DEFAULT '',
                created_at INTEGER NOT NULL,
                processed_at INTEGER,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS admin_withdrawals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                reference TEXT NOT NULL UNIQUE,
                admin_id INTEGER NOT NULL,
                amount_ngn INTEGER NOT NULL CHECK(amount_ngn > 0),
                destination TEXT NOT NULL DEFAULT '',
                bank_label TEXT NOT NULL,
                bachs_payout_id TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'completed' CHECK(status IN ('pending', 'completed', 'failed')),
                note TEXT NOT NULL DEFAULT '',
                created_at INTEGER NOT NULL,
                FOREIGN KEY (admin_id) REFERENCES users(id)
            );

            CREATE TABLE IF NOT EXISTS email_otps (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                email TEXT NOT NULL,
                purpose TEXT NOT NULL CHECK(purpose IN ('verify_email', 'reset_password')),
                code_hash TEXT NOT NULL,
                expires_at INTEGER NOT NULL,
                used INTEGER NOT NULL DEFAULT 0,
                created_at INTEGER NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_email_otps_lookup
            ON email_otps (email, purpose, created_at);
            """
            )
            cols = {r["name"] for r in conn.execute("PRAGMA table_info(users)").fetchall()}
            if "email_verified" not in cols:
                conn.execute("ALTER TABLE users ADD COLUMN email_verified INTEGER NOT NULL DEFAULT 0")
            if "free_promo_claimed" not in cols:
                conn.execute("ALTER TABLE users ADD COLUMN free_promo_claimed INTEGER NOT NULL DEFAULT 0")
            if "whatsapp" not in cols:
                conn.execute("ALTER TABLE users ADD COLUMN whatsapp TEXT NOT NULL DEFAULT ''")

        ensure_founder_admin(conn)

        if PRODUCTION_MODE:
            purge_sample_waitlist_data(conn)
        else:
            non_admin_count = conn.execute(
                "SELECT COUNT(*) AS c FROM users WHERE is_admin = 0"
            ).fetchone()["c"]
            if non_admin_count == 0:
                seed_demo_data(conn)
            wl_existing = conn.execute("SELECT COUNT(*) AS c FROM waitlist").fetchone()["c"]
            if wl_existing == 0:
                seed_waitlist_data(conn)


def ensure_founder_admin(conn):
    existing = conn.execute(
        "SELECT id, password_hash, salt FROM users WHERE email = ?", (ADMIN_EMAIL,)
    ).fetchone()
    if existing:
        if not verify_password(ADMIN_PASSWORD, existing["password_hash"], existing["salt"]):
            pw_hash, salt = hash_password(ADMIN_PASSWORD)
            conn.execute(
                "UPDATE users SET is_admin = 1, password_hash = ?, salt = ? WHERE id = ?",
                (pw_hash, salt, existing["id"]),
            )
        else:
            conn.execute("UPDATE users SET is_admin = 1 WHERE id = ?", (existing["id"],))
        return
    ts = now_ts()
    pw_hash, salt = hash_password(ADMIN_PASSWORD)
    conn.execute(
        """
        INSERT INTO users (
            full_name, email, password_hash, salt, university, department,
            matric_no, hostel_zone, avatar_initials, avatar_color,
            wallet_balance_ngn, held_balance_ngn, seller_pass_until, is_admin,
            rating_sum, rating_count, completed_sales, completed_favors,
            completed_rentals, verified_edu, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'QD', '#09132e', 50000, 0, ?, 1, 5.0, 1, 0, 0, 0, 1, ?)
        """,
        (
            "QuadDrop Founder",
            ADMIN_EMAIL,
            pw_hash,
            salt,
            "Obafemi Awolowo University (OAU)",
            "Founder & Admin",
            "ADMIN/OAU/001",
            "Main Campus",
            ts + 365 * 86400,
            ts,
        ),
    )


SAMPLE_WAITLIST_EMAILS = (
    "seyi.o@student.oauife.edu.ng",
    "temi.afolabi@student.oauife.edu.ng",
    "dami.akin@student.oauife.edu.ng",
    "favour.eze@student.oauife.edu.ng",
    "yusuf.a@student.oauife.edu.ng",
    "precious.n@student.oauife.edu.ng",
    "bolu.dada@student.oauife.edu.ng",
    "aisha.l@student.oauife.edu.ng",
    "emma.ojo@student.oauife.edu.ng",
    "kemi.b@student.oauife.edu.ng",
    "tochi.obi@student.oauife.edu.ng",
    "ola.bakare@student.oauife.edu.ng",
    "chisom.n@student.oauife.edu.ng",
    "farouk.s@student.oauife.edu.ng",
)


def purge_sample_waitlist_data(conn):
    placeholders = ", ".join("?" for _ in SAMPLE_WAITLIST_EMAILS)
    conn.execute(
        f"DELETE FROM waitlist WHERE email IN ({placeholders})",
        SAMPLE_WAITLIST_EMAILS,
    )


def seed_waitlist_data(conn: sqlite3.Connection):
    ts = now_ts()
    entries = [
        ("Seyi Ogunleye", "seyi.o@student.oauife.edu.ng", "08031124509", "Awolowo Hall (Awo)", "both", 4),
        ("Temilade Afolabi", "temi.afolabi@student.oauife.edu.ng", "08145520911", "Moremi Hall", "seller", 3),
        ("Damilola Akintola", "dami.akin@student.oauife.edu.ng", "07062281904", "Awolowo Hall (Awo)", "buyer", 2),
        ("Favour Eze", "favour.eze@student.oauife.edu.ng", "09038814420", "Moremi Hall", "both", 3),
        ("Yusuf Abdullahi", "yusuf.a@student.oauife.edu.ng", "08123349012", "Fajuyi Hall (Faj)", "seller", 1),
        ("Precious Nwachukwu", "precious.n@student.oauife.edu.ng", "08094412388", "Mozambique Hall (Moz)", "both", 2),
        ("Boluwatife Dada", "bolu.dada@student.oauife.edu.ng", "08167732019", "Awolowo Hall (Awo)", "seller", 1),
        ("Aisha Lawal", "aisha.l@student.oauife.edu.ng", "09051128834", "Moremi Hall", "buyer", 0),
        ("Emmanuel Ojo", "emma.ojo@student.oauife.edu.ng", "08029914450", "Angola Hall", "both", 1),
        ("Kemi Balogun", "kemi.b@student.oauife.edu.ng", "08134459921", "Mozambique Hall (Moz)", "seller", 2),
        ("Tochukwu Obi", "tochi.obi@student.oauife.edu.ng", "07038821104", "Fajuyi Hall (Faj)", "buyer", 0),
        ("Olamide Bakare", "ola.bakare@student.oauife.edu.ng", "08106673412", "Off-Campus / Town", "both", 1),
        ("Chisom Nwosu", "chisom.n@student.oauife.edu.ng", "09072231845", "Awolowo Hall (Awo)", "buyer", 0),
        ("Farouk Suleiman", "farouk.s@student.oauife.edu.ng", "08053319044", "ETF Hall", "seller", 1),
    ]
    for i, (name, email, wa, hall, role, refs) in enumerate(entries):
        conn.execute(
            """
            INSERT INTO waitlist (full_name, email, whatsapp, hall, role, referral_code, referred_by, referral_count, created_at)
            VALUES (?, ?, ?, ?, ?, ?, '', ?, ?)
            """,
            (name, email, wa, hall, role, make_referral_code(name), refs, ts - (len(entries) - i) * 3600),
        )


def seed_demo_data(conn: sqlite3.Connection):
    ts = now_ts()
    month_until = ts + SELLER_PASS_DAYS * 86400

    demo_users = [
        (
            "Tunde Adeyemi",
            "tunde.adeyemi@student.oauife.edu.ng",
            "greatife123",
            "Obafemi Awolowo University (OAU)",
            "300L Computer Science",
            "CSC/2022/048",
            "Awolowo Hall (Awo)",
            "#1d4ed8",
            32500,
            month_until,
            24.5,
            5,
            12,
            7,
            4,
        ),
        (
            "Chidinma Okafor",
            "chidinma.okafor@student.oauife.edu.ng",
            "greatife123",
            "Obafemi Awolowo University (OAU)",
            "400L Elect/Elect Eng.",
            "EEE/2021/092",
            "Moremi Hall",
            "#0f2152",
            41200,
            month_until,
            30.0,
            6,
            18,
            9,
            6,
        ),
        (
            "Ibrahim Musa",
            "ibrahim.musa@student.oauife.edu.ng",
            "greatife123",
            "Obafemi Awolowo University (OAU)",
            "200L Medicine & Surgery",
            "CLI/2023/115",
            "Fajuyi Hall (Faj)",
            "#d97706",
            28400,
            0,
            19.2,
            4,
            0,
            5,
            3,
        ),
        (
            "Zainab Bello",
            "zainab.bello@student.oauife.edu.ng",
            "greatife123",
            "Obafemi Awolowo University (OAU)",
            "400L Law",
            "LAW/2021/034",
            "Mozambique Hall (Moz)",
            "#153e90",
            36800,
            month_until,
            24.5,
            5,
            15,
            6,
            5,
        ),
    ]

    user_ids = []
    for (
        full_name,
        email,
        pw,
        uni,
        dept,
        matric,
        hostel,
        color,
        bal,
        pass_until,
        r_sum,
        r_cnt,
        c_sales,
        c_fav,
        c_ren,
    ) in demo_users:
        pw_hash, salt = hash_password(pw)
        cur = conn.execute(
            """
            INSERT INTO users (
                full_name, email, password_hash, salt, university, department,
                matric_no, hostel_zone, avatar_initials, avatar_color,
                wallet_balance_ngn, held_balance_ngn, seller_pass_until, is_admin,
                rating_sum, rating_count, completed_sales, completed_favors,
                completed_rentals, verified_edu, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, 0, ?, ?, ?, ?, ?, 1, ?)
            """,
            (
                full_name,
                email,
                pw_hash,
                salt,
                uni,
                dept,
                matric,
                hostel,
                make_initials(full_name),
                color,
                bal,
                pass_until,
                r_sum,
                r_cnt,
                c_sales,
                c_fav,
                c_ren,
                ts - 86400 * 7,
            ),
        )
        uid = cur.lastrowid
        user_ids.append(uid)
        conn.execute(
            """
            INSERT INTO wallet_transactions (user_id, request_id, tx_type, amount_ngn, note, provider, created_at)
            VALUES (?, NULL, 'topup', ?, 'Added money via OPay', 'OPay', ?)
            """,
            (uid, bal + (SELLER_PASS_PRICE_NGN if pass_until > 0 else 0), ts - 86400 * 3),
        )
        if pass_until > 0:
            conn.execute(
                """
                INSERT INTO wallet_transactions (user_id, request_id, tx_type, amount_ngn, note, provider, created_at)
                VALUES (?, NULL, 'seller_pass', ?, 'OAU Monthly Seller Pass (30 Days)', 'QuadDrop Subscription', ?)
                """,
                (uid, -SELLER_PASS_PRICE_NGN, ts - 86400 * 2),
            )
            conn.execute(
                """
                INSERT INTO platform_revenue (source_type, user_id, request_id, amount_ngn, note, created_at)
                VALUES ('seller_pass', ?, NULL, ?, ?, ?)
                """,
                (uid, SELLER_PASS_PRICE_NGN, f"Monthly Seller Pass — {full_name}", ts - 86400 * 2),
            )

    tunde, chidinma, ibrahim, zainab = user_ids

    market_listings = [
        (
            "Oraimo 20,000mAh Traveller 4 Power Bank",
            "Brand new sealed box with fast Type-C & dual USB output. Built for OAU light-out nights! Inspect before paying.",
            "gadgets",
            "Brand New",
            "Awolowo Hall (Awo)",
            "Awo Hall Main Gate",
            16500,
            chidinma,
        ),
        (
            "MTH 101, 102 & 201 Past Questions Bundle",
            "Complete neatly solved past questions + key formulas booklet from 2018–2025. Zero torn pages, super clean.",
            "books",
            "Neatly Used",
            "BOOC / Science",
            "BOOC Front Steps",
            3500,
            tunde,
        ),
        (
            "Creamy Greek Yoghurt & Granola Parfait (500ml)",
            "Freshly chilled today with crunchy granola, grapes, coconut flakes & honey drizzle. Pick up at Moremi or SUB!",
            "snacks",
            "Freshly Made",
            "Moremi Hall",
            "Moremi Hall Car Park",
            3000,
            zainab,
        ),
        (
            "Rechargeable LED Reading Lamp + Mini Fan",
            "Lasts 8+ hours on full charge. Perfect for H.O.L night class or hostel reading when light goes off.",
            "hostel",
            "Neatly Used",
            "Fajuyi Hall (Faj)",
            "Fajuyi Cafeteria Walkway",
            7500,
            tunde,
        ),
        (
            "Original Casio fx-991EX ClassWiz Calculator",
            "Genuine solar + battery ClassWiz for Engineering, Science & Economics exams. Comes with hard slide cover.",
            "gadgets",
            "Brand New",
            "SUB (Students' Union)",
            "SUB Balcony / Bookshop Side",
            14000,
            chidinma,
        ),
        (
            "Binatone 1.7L Fast-Boil Electric Kettle",
            "Graduating soon so clearing my room! Boils noodles & tea water in 2 minutes. Clean inside, works 100%.",
            "hostel",
            "Neatly Used",
            "Angola Hall",
            "Angola Hall Entrance",
            11000,
            tunde,
        ),
        (
            "Clean White Air Force Sneakers (Size 43)",
            "Worn only twice for department dinner. Zero sole wear, crisp laces — test fit before confirming meetup code!",
            "fashion",
            "Neatly Used",
            "Awolowo Hall (Awo)",
            "Awo Annex Porter's Lodge",
            22000,
            chidinma,
        ),
        (
            "6kg Camp Gas Cylinder + Burner Head",
            "Half-filled with gas, strong burner head, zero leaks. Selling because I'm relocating off-campus after exams.",
            "hostel",
            "Neatly Used",
            "Mozambique Hall (Moz)",
            "Mozambique Front Gate",
            18500,
            zainab,
        ),
    ]

    for (title, desc, cat, cond, bldg, spot, price, seller_id) in market_listings:
        conn.execute(
            """
            INSERT INTO requests (
                type, title, description, category, condition, image_data,
                building, exact_spot, price_ngn, buyer_fee_ngn, deposit_ngn,
                duration_mins, status, requester_id, helper_id, pickup_code,
                return_code, expires_at, created_at
            ) VALUES ('market', ?, ?, ?, ?, '', ?, ?, ?, ?, 0, 0, 'open', ?, NULL, ?, ?, ?, ?)
            """,
            (
                title,
                desc,
                cat,
                cond,
                bldg,
                spot,
                price,
                BUYER_FEE_NGN,
                seller_id,
                make_code("M"),
                make_code("D"),
                ts + 86400 * 14,
                ts - secrets.randbelow(7200),
            ),
        )

    side_items = [
        (
            "rental",
            "Borrow: Oraimo 20,000mAh Power Bank (3 hrs)",
            "Light went off in Awo and my phone is at 6% before an online test! Clean return guaranteed.",
            "power",
            "H.O.L (Main Library)",
            "Reading Room 2, Window Side",
            700,
            3000,
            180,
            chidinma,
            45,
        ),
        (
            "rental",
            "Borrow: Casio fx-991EX Calculator (2 hrs)",
            "Forgot mine in Angola Hall and MTH 201 test starts in 20 mins at BOOC! Will return right after.",
            "academics",
            "BOOC / Science",
            "BOOC Front Steps",
            1000,
            4000,
            120,
            ibrahim,
            30,
        ),
        (
            "rental",
            "Borrow: Black Suit Jacket for Defense (3 hrs)",
            "Supervisor shifted my project defense to 2 PM today! Clean return in 3 hours guaranteed.",
            "wardrobe",
            "Oduduwa Hall / Law",
            "Law Car Park Walkway",
            2500,
            5000,
            180,
            zainab,
            55,
        ),
        (
            "favor",
            "Bring Jollof Rice & Turkey from New Buka",
            "Stuck finishing CSC 301 assignment! I'll reimburse food cost on drop-off + ₦600 tip.",
            "food",
            "Awolowo Hall (Awo)",
            "Awo Annex Entrance",
            600,
            0,
            35,
            tunde,
            35,
        ),
        (
            "favor",
            "Hold my spot in Clearance / Course Reg line",
            "Need someone to hold my place for 20 mins while I sprint to SUB to print one missing form.",
            "queue",
            "Spider / Humanities",
            "Ground Floor Registration Line",
            1000,
            0,
            20,
            zainab,
            25,
        ),
        (
            "favor",
            "Print 12-page PDF & bind at SUB",
            "I'll send the file right in chat once you accept. Bring to Moremi main gate please!",
            "printing",
            "Moremi Hall",
            "Moremi Main Gate",
            500,
            0,
            40,
            ibrahim,
            40,
        ),
    ]

    for (
        req_type,
        title,
        desc,
        cat,
        bldg,
        spot,
        price,
        deposit,
        duration,
        req_uid,
        exp_mins,
    ) in side_items:
        total_lock = price + deposit + BUYER_FEE_NGN
        cur = conn.execute(
            """
            INSERT INTO requests (
                type, title, description, category, condition, image_data,
                building, exact_spot, price_ngn, buyer_fee_ngn, deposit_ngn,
                duration_mins, status, requester_id, helper_id, pickup_code,
                return_code, expires_at, created_at
            ) VALUES (?, ?, ?, ?, '', '', ?, ?, ?, ?, ?, ?, 'open', ?, NULL, ?, ?, ?, ?)
            """,
            (
                req_type,
                title,
                desc,
                cat,
                bldg,
                spot,
                price,
                BUYER_FEE_NGN,
                deposit,
                duration,
                req_uid,
                make_code("P"),
                make_code("R"),
                ts + exp_mins * 60,
                ts - secrets.randbelow(900),
            ),
        )
        req_id = cur.lastrowid
        conn.execute(
            """
            UPDATE users
            SET wallet_balance_ngn = wallet_balance_ngn - ?,
                held_balance_ngn = held_balance_ngn + ?
            WHERE id = ?
            """,
            (total_lock, total_lock, req_uid),
        )
        conn.execute(
            """
            INSERT INTO wallet_transactions (user_id, request_id, tx_type, amount_ngn, note, provider, created_at)
            VALUES (?, ?, 'escrow_lock', ?, ?, 'Safe Payment Hold', ?)
            """,
            (req_uid, req_id, -total_lock, f"Held safely (+₦50 fee): {title}", ts - 300),
        )


def serialize_user(row: sqlite3.Row) -> dict:
    ts = now_ts()
    r_cnt = max(int(row["rating_count"]), 1)
    avg_rating = round(float(row["rating_sum"]) / r_cnt, 1)
    pass_until = int(row["seller_pass_until"] or 0)
    pass_active = pass_until > ts
    days_left = max(0, int((pass_until - ts + 86399) // 86400)) if pass_active else 0

    keys = row.keys() if hasattr(row, "keys") else ()
    return {
        "id": row["id"],
        "full_name": row["full_name"],
        "email": row["email"],
        "university": row["university"],
        "department": row["department"],
        "matric_no": row["matric_no"],
        "hostel_zone": row["hostel_zone"],
        "whatsapp": row["whatsapp"] if "whatsapp" in keys else "",
        "avatar_initials": row["avatar_initials"],
        "avatar_color": row["avatar_color"],
        "wallet_balance_ngn": row["wallet_balance_ngn"],
        "held_balance_ngn": row["held_balance_ngn"],
        "seller_pass_active": pass_active,
        "seller_pass_until": pass_until,
        "seller_pass_days_left": days_left,
        "is_admin": bool(row["is_admin"]),
        "rating": avg_rating,
        "rating_count": row["rating_count"],
        "completed_sales": row["completed_sales"],
        "completed_favors": row["completed_favors"],
        "completed_rentals": row["completed_rentals"],
        "verified_edu": bool(row["verified_edu"]),
        "email_verified": bool(row["email_verified"]) if "email_verified" in keys else False,
        "free_promo_claimed": bool(row["free_promo_claimed"]) if "free_promo_claimed" in keys else False,
    }


def serialize_request(row: sqlite3.Row, viewer_id: int | None = None) -> dict:
    is_requester = viewer_id is not None and row["requester_id"] == viewer_id
    is_helper = viewer_id is not None and row["helper_id"] == viewer_id
    can_see_codes = is_requester or is_helper

    return {
        "id": row["id"],
        "type": row["type"],
        "title": row["title"],
        "description": row["description"],
        "category": row["category"],
        "condition": row["condition"],
        "image_data": row["image_data"],
        "building": row["building"],
        "exact_spot": row["exact_spot"],
        "price_ngn": row["price_ngn"],
        "buyer_fee_ngn": row["buyer_fee_ngn"],
        "deposit_ngn": row["deposit_ngn"],
        "duration_mins": row["duration_mins"],
        "status": row["status"],
        "requester_id": row["requester_id"],
        "helper_id": row["helper_id"],
        "requester": {
            "id": row["requester_id"],
            "full_name": row["req_name"],
            "department": row["req_dept"],
            "university": row["req_uni"],
            "avatar_initials": row["req_initials"],
            "avatar_color": row["req_color"],
            "rating": round(float(row["req_rsum"]) / max(int(row["req_rcnt"]), 1), 1),
            "seller_pass_active": int(row["req_pass_until"] or 0) > now_ts(),
            "verified_edu": True,
        },
        "helper": (
            {
                "id": row["helper_id"],
                "full_name": row["hlp_name"],
                "department": row["hlp_dept"],
                "university": row["hlp_uni"],
                "avatar_initials": row["hlp_initials"],
                "avatar_color": row["hlp_color"],
                "rating": round(float(row["hlp_rsum"]) / max(int(row["hlp_rcnt"]), 1), 1),
                "verified_edu": True,
            }
            if row["helper_id"] is not None
            else None
        ),
        "pickup_code": row["pickup_code"] if can_see_codes else None,
        "return_code": row["return_code"] if can_see_codes else None,
        "expires_at": row["expires_at"],
        "accepted_at": row["accepted_at"],
        "picked_up_at": row["picked_up_at"],
        "completed_at": row["completed_at"],
        "created_at": row["created_at"],
        "viewer_role": (
            "requester" if is_requester else ("helper" if is_helper else "viewer")
        ),
    }


REQUEST_SELECT = """
    SELECT r.*,
           u1.full_name AS req_name, u1.department AS req_dept, u1.university AS req_uni,
           u1.avatar_initials AS req_initials, u1.avatar_color AS req_color,
           u1.rating_sum AS req_rsum, u1.rating_count AS req_rcnt,
           u1.seller_pass_until AS req_pass_until,
           u2.full_name AS hlp_name, u2.department AS hlp_dept, u2.university AS hlp_uni,
           u2.avatar_initials AS hlp_initials, u2.avatar_color AS hlp_color,
           u2.rating_sum AS hlp_rsum, u2.rating_count AS hlp_rcnt
    FROM requests r
    JOIN users u1 ON u1.id = r.requester_id
    LEFT JOIN users u2 ON u2.id = r.helper_id
"""
