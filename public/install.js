/* QuadDrop OAU — 1-Tap Android PWA Install Prompt & Service Worker Bootstrap */
(() => {
  if ("serviceWorker" in navigator) {
    window.addEventListener("load", () => {
      navigator.serviceWorker.register("/sw.js").catch(() => {});
    });
  }

  const isStandalone = () =>
    window.matchMedia("(display-mode: standalone)").matches ||
    window.navigator.standalone === true ||
    document.referrer.startsWith("android-app://");

  const ua = navigator.userAgent || "";
  const isAndroid = /Android/i.test(ua);
  const isIOS = /iPhone|iPad|iPod/i.test(ua);
  const isInAppBrowser = /(WhatsApp|FBAN|FBAV|Instagram|Line|Snapchat|Twitter|MicroMessenger|wv\))/i.test(ua);

  let deferredPrompt = null;
  const DISMISS_KEY = "qd_install_dismissed_at";

  function wasRecentlyDismissed() {
    try {
      const ts = Number(localStorage.getItem(DISMISS_KEY) || 0);
      return ts > 0 && Date.now() - ts < 7 * 86400 * 1000;
    } catch (_) {
      return false;
    }
  }

  function injectStyles() {
    if (document.getElementById("qd-install-styles")) return;
    const style = document.createElement("style");
    style.id = "qd-install-styles";
    style.textContent = `
      .qd-install-bar {
        position: fixed;
        left: 12px;
        right: 12px;
        bottom: max(12px, env(safe-area-inset-bottom, 12px));
        z-index: 950;
        max-width: 520px;
        margin: 0 auto;
        display: flex;
        align-items: center;
        gap: 12px;
        padding: 12px 14px;
        border-radius: 16px;
        background: #12246b;
        color: #ffffff;
        border: 2px solid #ffbe1a;
        box-shadow: 0 18px 40px rgba(12, 22, 66, 0.34);
        font-family: "Archivo", "Segoe UI", system-ui, sans-serif;
        animation: qdInstallRise 280ms cubic-bezier(0.23, 1, 0.32, 1) both;
      }
      @keyframes qdInstallRise {
        from { opacity: 0; transform: translateY(20px); }
        to { opacity: 1; transform: translateY(0); }
      }
      .qd-install-bar img {
        width: 44px;
        height: 44px;
        border-radius: 10px;
        flex-shrink: 0;
        display: block;
      }
      .qd-install-copy {
        flex: 1;
        min-width: 0;
      }
      .qd-install-copy strong {
        display: block;
        font-size: 15px;
        line-height: 1.2;
        color: #ffffff;
      }
      .qd-install-copy span {
        display: block;
        font-size: 12.5px;
        line-height: 1.3;
        color: rgba(255, 255, 255, 0.84);
        margin-top: 2px;
      }
      .qd-install-go {
        border: 0;
        border-radius: 10px;
        background: #ffbe1a;
        color: #12246b;
        font: 800 14px/1 "Archivo", "Segoe UI", system-ui, sans-serif;
        padding: 11px 15px;
        cursor: pointer;
        white-space: nowrap;
        flex-shrink: 0;
      }
      .qd-install-go:active { transform: scale(0.97); }
      .qd-install-x {
        border: 0;
        background: transparent;
        color: rgba(255, 255, 255, 0.72);
        font-size: 18px;
        line-height: 1;
        padding: 6px;
        cursor: pointer;
        flex-shrink: 0;
      }
      .qd-install-modal-bg {
        position: fixed;
        inset: 0;
        z-index: 9999;
        background: rgba(12, 22, 66, 0.76);
        display: grid;
        place-items: center;
        padding: 18px;
        font-family: "Archivo", "Segoe UI", system-ui, sans-serif;
      }
      .qd-install-modal {
        width: 100%;
        max-width: 420px;
        background: #ffffff;
        color: #15204d;
        border-radius: 18px;
        padding: 22px;
        box-shadow: 0 24px 60px rgba(12, 22, 66, 0.35);
      }
      .qd-install-modal-top {
        display: flex;
        align-items: center;
        gap: 12px;
        margin-bottom: 14px;
      }
      .qd-install-modal-top img {
        width: 48px;
        height: 48px;
        border-radius: 12px;
      }
      .qd-install-modal h3 {
        margin: 0;
        font-size: 20px;
        color: #12246b;
      }
      .qd-install-modal p {
        margin: 0 0 12px;
        font-size: 14.5px;
        line-height: 1.45;
        color: #46527e;
      }
      .qd-install-steps {
        margin: 0 0 18px;
        padding: 14px 16px;
        border-radius: 12px;
        background: #eaf0fe;
        display: grid;
        gap: 10px;
        font-size: 14.5px;
        color: #15204d;
      }
      .qd-install-steps div { display: flex; gap: 10px; align-items: flex-start; }
      .qd-install-steps b {
        width: 24px;
        height: 24px;
        border-radius: 999px;
        background: #1f45c4;
        color: #ffffff;
        display: inline-grid;
        place-items: center;
        font-size: 12.5px;
        flex-shrink: 0;
      }
      .qd-install-modal-close {
        width: 100%;
        min-height: 46px;
        border: 0;
        border-radius: 10px;
        background: #1f45c4;
        color: #ffffff;
        font: 700 15.5px/1 "Archivo", "Segoe UI", system-ui, sans-serif;
        cursor: pointer;
      }
      .qd-install-toast {
        position: fixed;
        left: 50%;
        bottom: 24px;
        transform: translateX(-50%);
        z-index: 9999;
        background: #12246b;
        color: #ffbe1a;
        padding: 12px 20px;
        border-radius: 999px;
        font: 700 14px/1.2 "Archivo", "Segoe UI", system-ui, sans-serif;
        box-shadow: 0 12px 30px rgba(12, 22, 66, 0.35);
        white-space: nowrap;
      }
    `;
    document.head.appendChild(style);
  }

  function showToast(msg) {
    injectStyles();
    const el = document.createElement("div");
    el.className = "qd-install-toast";
    el.textContent = msg;
    document.body.appendChild(el);
    setTimeout(() => el.remove(), 3600);
  }

  function hideBanner() {
    const bar = document.getElementById("qd-install-bar");
    if (bar) bar.remove();
  }

  function hideTriggerButtons() {
    document.querySelectorAll("[data-qd-install]").forEach((el) => {
      el.hidden = true;
    });
  }

  function openFallbackGuide() {
    injectStyles();
    const existing = document.getElementById("qd-install-modal-bg");
    if (existing) existing.remove();

    let subtitle = "Install QuadDrop OAU straight to your phone home screen — under 1 MB, no Play Store needed.";
    let stepsHtml = "";

    if (isInAppBrowser && isAndroid) {
      subtitle = "You opened this link inside WhatsApp/social browser. Switch to Chrome for 1-tap install:";
      stepsHtml = `
        <div><b>1</b><span>Tap the <strong>3 dots (⋮)</strong> at the top-right corner of this screen.</span></div>
        <div><b>2</b><span>Tap <strong>Open in Chrome</strong> (or Open in browser).</span></div>
        <div><b>3</b><span>Tap <strong>Install App</strong> — QuadDrop OAU appears right on your home screen!</span></div>
      `;
    } else if (isIOS) {
      subtitle = "Add QuadDrop OAU to your iPhone Home Screen in 2 taps:";
      stepsHtml = `
        <div><b>1</b><span>Tap the <strong>Share</strong> icon (square with arrow ↑) at the bottom of Safari.</span></div>
        <div><b>2</b><span>Scroll down and tap <strong>Add to Home Screen</strong>, then tap <strong>Add</strong>.</span></div>
      `;
    } else {
      stepsHtml = `
        <div><b>1</b><span>Tap the browser menu <strong>(⋮)</strong> at the top-right corner of Chrome / Edge / Samsung Internet.</span></div>
        <div><b>2</b><span>Tap <strong>Install app</strong> or <strong>Add to Home screen</strong>.</span></div>
        <div><b>3</b><span>Tap <strong>Install</strong> — QuadDrop OAU opens full-screen like a native Android app!</span></div>
      `;
    }

    const bg = document.createElement("div");
    bg.id = "qd-install-modal-bg";
    bg.className = "qd-install-modal-bg";
    bg.innerHTML = `
      <div class="qd-install-modal" role="dialog" aria-modal="true" aria-labelledby="qd-inst-title">
        <div class="qd-install-modal-top">
          <img src="/icons/icon-192.png" alt="QuadDrop OAU icon" />
          <div>
            <h3 id="qd-inst-title">Get the QuadDrop OAU App</h3>
            <span style="font-size:12.5px;color:#1f45c4;font-weight:700;">Free · Fast · &lt; 1 MB · No Play Store needed</span>
          </div>
        </div>
        <p>${subtitle}</p>
        <div class="qd-install-steps">${stepsHtml}</div>
        <button type="button" class="qd-install-modal-close" id="qd-inst-close">Got it</button>
      </div>
    `;
    bg.addEventListener("click", (e) => {
      if (e.target === bg || e.target.id === "qd-inst-close") bg.remove();
    });
    document.body.appendChild(bg);
  }

  async function triggerInstall() {
    if (isStandalone()) {
      showToast("QuadDrop OAU is already installed on your phone!");
      return;
    }
    if (deferredPrompt) {
      try {
        deferredPrompt.prompt();
        const choice = await deferredPrompt.userChoice;
        deferredPrompt = null;
        if (choice && choice.outcome === "accepted") {
          hideBanner();
          hideTriggerButtons();
          showToast("Installing QuadDrop OAU app…");
        }
        return;
      } catch (_) {}
    }
    openFallbackGuide();
  }

  function showBanner() {
    if (isStandalone() || wasRecentlyDismissed()) return;
    if (document.getElementById("qd-install-bar")) return;
    // On /app, avoid colliding with the fixed bottom navigation bar by placing slightly above it
    const onAppPage = location.pathname === "/app" || location.pathname === "/app.html";
    injectStyles();
    const bar = document.createElement("div");
    bar.id = "qd-install-bar";
    bar.className = "qd-install-bar";
    if (onAppPage) bar.style.bottom = "82px";
    bar.innerHTML = `
      <img src="/icons/icon-192.png" alt="" />
      <div class="qd-install-copy">
        <strong>Install QuadDrop OAU App</strong>
        <span>Fast Android app · &lt; 1 MB · 1-tap from home screen</span>
      </div>
      <button type="button" class="qd-install-go" id="qd-install-go-btn">Install</button>
      <button type="button" class="qd-install-x" id="qd-install-x-btn" aria-label="Dismiss install banner">✕</button>
    `;
    document.body.appendChild(bar);
    document.getElementById("qd-install-go-btn").addEventListener("click", triggerInstall);
    document.getElementById("qd-install-x-btn").addEventListener("click", () => {
      try { localStorage.setItem(DISMISS_KEY, String(Date.now())); } catch (_) {}
      hideBanner();
    });
  }

  window.addEventListener("beforeinstallprompt", (e) => {
    e.preventDefault();
    deferredPrompt = e;
    document.querySelectorAll("[data-qd-install]").forEach((el) => {
      el.hidden = false;
    });
    showBanner();
  });

  window.addEventListener("appinstalled", () => {
    deferredPrompt = null;
    hideBanner();
    hideTriggerButtons();
    showToast("QuadDrop OAU installed on your phone!");
  });

  document.addEventListener("DOMContentLoaded", () => {
    if (isStandalone()) {
      hideTriggerButtons();
      return;
    }
    document.querySelectorAll("[data-qd-install]").forEach((el) => {
      el.addEventListener("click", (e) => {
        e.preventDefault();
        triggerInstall();
      });
    });
    // On Android mobile (even inside WhatsApp browser where beforeinstallprompt won't fire),
    // show the subtle install banner after a short 3s delay so students can install right away!
    if (isAndroid && !wasRecentlyDismissed()) {
      setTimeout(() => {
        if (!isStandalone() && !document.getElementById("qd-install-bar")) {
          showBanner();
        }
      }, 3000);
    }
  });

  window.QuadDropInstall = { triggerInstall };
})();
