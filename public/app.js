/* QuadDrop OAU — Marketplace First + Borrows & Favors Side Attractions */

const state = {
  meta: null,
  user: null,
  activeTab: "radar",
  requests: [],
  myRuns: [],
  wallet: null,
  filters: {
    type: "market", // Primary attraction = OAU Marketplace!
    category: "all",
    building: "all",
    q: "",
    sort: "newest",
  },
  openRequestId: null,
  openRequestDetail: null,
  serverTimeOffset: 0,
  pollTimer: null,
  countdownTimer: null,
  draftImageData: "",
};

const QUICK_SELL_TEMPLATES = [
  {
    label: "🔋 Power Bank",
    category: "gadgets",
    condition: "Brand New",
    title: "Oraimo 20,000mAh Power Bank (Fast Charge)",
    description: "Sealed box with Type-C cable. Inspect in person before confirming!",
    building: "Awolowo Hall (Awo)",
    exact_spot: "Awo Main Gate",
    price_ngn: 16000,
  },
  {
    label: "📚 Past Questions",
    category: "books",
    condition: "Neatly Used",
    title: "MTH / CSC Past Questions + Solutions",
    description: "Clean pages, no missing sheets. Super helpful for upcoming tests.",
    building: "BOOC / Science",
    exact_spot: "BOOC Front Steps",
    price_ngn: 3000,
  },
  {
    label: "🍨 Parfait / Snacks",
    category: "snacks",
    condition: "Freshly Made",
    title: "Chilled Greek Yoghurt Parfait (500ml)",
    description: "Freshly made today with granola, fruits & honey. Pick up or hall drop.",
    building: "Moremi Hall",
    exact_spot: "Moremi Car Park",
    price_ngn: 3000,
  },
  {
    label: "🏠 Hostel Gear",
    category: "hostel",
    condition: "Neatly Used",
    title: "Electric Kettle / Reading Lamp",
    description: "Works 100%, selling because I'm clearing my hostel room.",
    building: "Angola Hall",
    exact_spot: "Angola Gate",
    price_ngn: 9500,
  },
];

const QUICK_SIDE_TEMPLATES = [
  {
    label: "⚡ Borrow Power Bank",
    type: "rental",
    category: "power",
    title: "Borrow: Oraimo Power Bank + Type-C (3 hrs)",
    description: "Light went off and my battery is low before class. Clean return guaranteed!",
    building: "H.O.L (Main Library)",
    exact_spot: "Reading Room 2",
    price_ngn: 700,
    deposit_ngn: 3000,
    duration_mins: 180,
  },
  {
    label: "🧮 Borrow Calculator",
    type: "rental",
    category: "academics",
    title: "Borrow: Casio fx-991EX Calculator (2 hrs)",
    description: "Forgot mine in hostel and test starts soon at BOOC!",
    building: "BOOC / Science",
    exact_spot: "BOOC Front Steps",
    price_ngn: 1000,
    deposit_ngn: 4000,
    duration_mins: 120,
  },
  {
    label: "🍛 New Buka Food Run",
    type: "favor",
    category: "food",
    title: "Bring Jollof Rice & Turkey from New Buka",
    description: "Stuck finishing assignment! I'll reimburse food cost on arrival + this tip.",
    building: "Awolowo Hall (Awo)",
    exact_spot: "Awo Annex Gate",
    price_ngn: 600,
    deposit_ngn: 0,
    duration_mins: 35,
  },
  {
    label: "🖨️ Print & Bind at SUB",
    type: "favor",
    category: "printing",
    title: "Print 12-page PDF at SUB & drop at Hostel",
    description: "I'll drop the PDF inside chat right after you accept.",
    building: "Moremi Hall",
    exact_spot: "Moremi Main Gate",
    price_ngn: 500,
    deposit_ngn: 0,
    duration_mins: 35,
  },
];

function esc(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function formatNaira(amount) {
  const num = Number(amount || 0);
  const abs = Math.abs(num).toLocaleString("en-NG");
  return num < 0 ? `-₦${abs}` : `₦${abs}`;
}

function nowSec() {
  return Math.floor(Date.now() / 1000) + state.serverTimeOffset;
}

function formatCountdown(expiresAt) {
  const diff = expiresAt - nowSec();
  if (diff <= 0) return "Ending soon";
  const mins = Math.floor(diff / 60);
  const secs = diff % 60;
  if (mins >= 60) {
    const hrs = Math.floor(mins / 60);
    return `${hrs}h ${mins % 60}m left`;
  }
  return `${mins}m ${String(secs).padStart(2, "0")}s left`;
}

function formatTimeAgo(ts) {
  const diff = Math.max(1, nowSec() - ts);
  if (diff < 60) return "just now";
  if (diff < 3600) return `${Math.floor(diff / 60)}m ago`;
  if (diff < 86400) return `${Math.floor(diff / 3600)}h ago`;
  return `${Math.floor(diff / 86400)}d ago`;
}

function categoryIcon(catId) {
  const found = (state.meta?.categories || []).find((c) => c.id === catId);
  return found ? found.icon : "🛍️";
}

function friendlyStatus(status, type) {
  if (status === "disputed") return "Frozen · Dispute";
  if (type === "market") {
    const m = {
      open: "Available",
      in_progress: "Reserved · Inspect",
      completed: "Sold & Paid ✓",
      cancelled: "Removed",
    };
    return m[status] || status;
  }
  const map = {
    open: "Open",
    accepted: "On The Way",
    in_progress: "Happening Now",
    completed: "Done & Paid ✓",
    cancelled: "Cancelled",
  };
  return map[status] || status;
}

function toast(msg, kind = "default") {
  const wrap = document.getElementById("toast-container");
  const el = document.createElement("div");
  el.className = `toast ${kind}`;
  el.textContent = msg;
  wrap.appendChild(el);
  setTimeout(() => el.remove(), 3400);
}

async function api(url, options = {}) {
  const res = await fetch(url, {
    credentials: "same-origin",
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data.error || "Something went wrong. Please try again.");
  }
  return data;
}

/* Modal Helpers */
function openModal(html) {
  const backdrop = document.getElementById("modal-backdrop");
  const sheet = document.getElementById("modal-sheet");
  sheet.innerHTML = html;
  backdrop.classList.remove("hidden");
}

function closeModal() {
  document.getElementById("modal-backdrop").classList.add("hidden");
  document.getElementById("modal-sheet").innerHTML = "";
  state.openRequestId = null;
  state.openRequestDetail = null;
  state.draftImageData = "";
}

/* Data Loaders */
async function loadMeta() {
  state.meta = await api("/api/meta");
  renderDesktopRail();
}

async function loadMe() {
  const data = await api("/api/auth/me");
  state.user = data.user;
  updateHeader();
  renderDesktopRail();
}

async function loadRadar() {
  const params = new URLSearchParams({
    scope: "radar",
    type: state.filters.type,
    category: state.filters.type === "market" ? state.filters.category : "all",
    building: state.filters.building,
    q: state.filters.q,
    sort: state.filters.sort,
  });
  const data = await api(`/api/requests?${params.toString()}`);
  state.serverTimeOffset = data.server_time - Math.floor(Date.now() / 1000);
  state.requests = data.requests;
}

async function loadMyRuns() {
  if (!state.user) {
    state.myRuns = [];
    updateRunsBadge();
    return;
  }
  const data = await api("/api/requests?scope=mine");
  state.myRuns = data.requests;
  updateRunsBadge();
}

async function loadWallet() {
  if (!state.user) {
    state.wallet = null;
    return;
  }
  state.wallet = await api("/api/wallet");
  state.user.wallet_balance_ngn = state.wallet.wallet_balance_ngn;
  state.user.held_balance_ngn = state.wallet.held_balance_ngn;
  updateHeader();
}

function updateHeader() {
  const balEl = document.getElementById("header-balance");
  const campusEl = document.getElementById("header-campus");
  if (state.user) {
    balEl.textContent = formatNaira(state.user.wallet_balance_ngn);
    campusEl.textContent = `OAU · Hi, ${state.user.full_name.split(" ")[0]}`;
  } else {
    balEl.textContent = "Sign In";
    campusEl.textContent = "OAU Ile-Ife · Verified Only";
  }
}

function updateRunsBadge() {
  const badge = document.getElementById("runs-badge");
  const activeCount = state.myRuns.filter((r) =>
    ["accepted", "in_progress"].includes(r.status)
  ).length;
  if (activeCount > 0) {
    badge.textContent = String(activeCount);
    badge.classList.remove("hidden");
  } else {
    badge.classList.add("hidden");
  }
}

function renderDesktopRail() {
  if (!state.meta) return;
  const mEl = document.getElementById("rail-market-count");
  const revEl = document.getElementById("rail-rev-count");
  if (mEl) mEl.textContent = String(state.meta.campus_stats.market_items);
  if (revEl) revEl.textContent = state.user?.is_admin ? "Admin" : String(state.meta.campus_stats.side_requests);

  const railRevBtn = document.getElementById("rail-revenue-btn");
  if (railRevBtn) railRevBtn.classList.toggle("hidden", !state.user?.is_admin);

  const demoCard = document.getElementById("rail-demo-card");
  const demos = state.meta.demo_accounts || [];
  if (demoCard) demoCard.classList.toggle("hidden", state.meta.production_mode || demos.length === 0);

  const list = document.getElementById("rail-demo-switcher");
  if (!list) return;
  list.innerHTML = demos
    .map((acc) => {
      const isCurrent = state.user && state.user.id === acc.id;
      return `
        <button class="demo-btn ${isCurrent ? "current" : ""}" data-demo-id="${acc.id}" type="button">
          <div class="user-mini">
            <span class="avatar" style="background:${esc(acc.avatar_color)}">${esc(acc.avatar_initials)}</span>
            <div>
              <div class="user-mini-name">
                ${esc(acc.full_name)}
                ${isCurrent ? '<span class="oau-tag">YOU</span>' : acc.seller_pass_active ? '<span class="oau-tag">SELLER</span>' : '<span class="oau-tag" style="background:#edf2fa;color:#647496;">BUYER</span>'}
              </div>
              <div class="user-mini-sub">${esc(acc.department)}</div>
            </div>
          </div>
          <strong class="ui-money" style="font-size:12.5px;color:#153e90">${formatNaira(acc.wallet_balance_ngn)}</strong>
        </button>
      `;
    })
    .join("");

  list.querySelectorAll("[data-demo-id]").forEach((btn) => {
    btn.addEventListener("click", () => switchDemoUser(Number(btn.dataset.demoId)));
  });
}

async function switchDemoUser(userId) {
  try {
    const res = await api("/api/auth/demo", {
      method: "POST",
      body: JSON.stringify({ user_id: userId }),
    });
    state.user = res.user;
    toast(`Switched to ${res.user.full_name}`, "success");
    closeModal();
    await refreshAll();
  } catch (err) {
    toast(err.message, "error");
  }
}

/* Tab Navigation */
function setTab(tab) {
  state.activeTab = tab;
  document.querySelectorAll(".nav-item").forEach((el) => {
    el.classList.toggle("active", el.dataset.tab === tab);
  });
  renderCurrentTab();
}

async function renderCurrentTab() {
  const container = document.getElementById("app-content");
  if (state.activeTab === "radar") {
    renderMarketAndSideView(container);
  } else if (state.activeTab === "runs") {
    await loadMyRuns();
    renderRunsView(container);
  } else if (state.activeTab === "wallet") {
    await loadWallet();
    renderWalletView(container);
  } else if (state.activeTab === "profile") {
    renderProfileView(container);
  }
}

/* 2-Column Marketplace Product Card */
function renderMarketProductCard(item) {
  const isOwn = state.user && item.requester_id === state.user.id;
  const visual = item.image_data
    ? `<img src="${esc(item.image_data)}" alt="${esc(item.title)}" />`
    : `<span>${categoryIcon(item.category)}</span>`;

  return `
    <article class="product-card" data-req-id="${item.id}">
      <div class="product-visual cat-${esc(item.category)}">
        ${visual}
        ${item.condition ? `<span class="cond-badge">${esc(item.condition)}</span>` : ""}
      </div>
      <div class="product-body">
        <div class="product-price">${formatNaira(item.price_ngn)}</div>
        <h3 class="product-title">${esc(item.title)}</h3>
        <div class="product-loc">📍 ${esc(item.building)}</div>
        <div class="product-seller">
          <span>${isOwn ? "Your Listing" : esc(item.requester.full_name.split(" ")[0])} ✓</span>
          <span style="color:#d97706;">★ ${item.requester.rating}</span>
        </div>
      </div>
    </article>
  `;
}

/* Side-Attraction Card (2-Hr Borrows & Quick Favors + Orders List) */
function renderSideOrOrderCard(req, isMineView = false) {
  const isMarket = req.type === "market";
  const isRental = req.type === "rental";
  const isOwn = state.user && req.requester_id === state.user.id;
  const actionLabel = isMineView
    ? "Open →"
    : isOwn
      ? "Your Post"
      : isMarket
        ? `Buy ${formatNaira(req.price_ngn)}`
        : `Earn ${formatNaira(req.price_ngn)}`;

  return `
    <article class="req-card" data-req-id="${req.id}">
      <div class="req-card-top">
        <div class="badge-row">
          <span class="type-badge ${req.type}">
            ${categoryIcon(req.category)} ${
              isMarket
                ? "Marketplace"
                : isRental
                  ? `Borrow · ${Math.round((req.duration_mins / 60) * 10) / 10}h`
                  : "Quick Favor"
            }
          </span>
          ${
            req.status === "open" && !isMarket
              ? `<span class="timer-badge" data-expires="${req.expires_at}">${formatCountdown(req.expires_at)}</span>`
              : `<span class="status-pill ${req.status}">${friendlyStatus(req.status, req.type)}</span>`
          }
        </div>
        <div class="price-col">
          <div class="price-main">${formatNaira(req.price_ngn)}</div>
          <div class="price-sub">${
            isMarket
              ? esc(req.condition || "Safe Buy ✓")
              : req.deposit_ngn > 0
                ? `+${formatNaira(req.deposit_ngn)} hold`
                : "Money safe ✓"
          }</div>
        </div>
      </div>

      <h3 class="req-title">${esc(req.title)}</h3>
      <p class="req-desc">${esc(req.description)}</p>

      <div class="req-loc">
        <span>📍</span>
        <span>${esc(req.building)} · ${esc(req.exact_spot)}</span>
      </div>

      <div class="req-footer">
        <div class="user-mini">
          <span class="avatar" style="background:${esc(req.requester.avatar_color)}">${esc(req.requester.avatar_initials)}</span>
          <div>
            <div class="user-mini-name">
              ${esc(req.requester.full_name)}
              <span class="verified-dot">✓</span>
              <span style="color:#d97706;font-size:11px">★ ${req.requester.rating}</span>
            </div>
            <div class="user-mini-sub">${esc(req.requester.department)}</div>
          </div>
        </div>

        <button class="btn btn-sm ${isOwn && !isMineView ? "btn-soft" : "btn-primary"}" type="button">
          ${actionLabel}
        </button>
      </div>
    </article>
  `;
}

function renderMarketAndSideView(container) {
  const isMarket = state.filters.type === "market";
  const buildings = ["all", ...(state.meta?.buildings || [])];
  const marketCats = [{ id: "all", label: "All Items", icon: "🛍️" }, ...(state.meta?.market_categories || [])];

  const freeLaunch = Boolean(state.meta?.free_launch_month);
  container.innerHTML = `
    <div class="hero-banner" style="background:url('/img/weave-texture.webp') 0 0/96px 96px, #1f45c4;">
      <div class="hero-top">
        <span class="hero-eyebrow">${isMarket ? (freeLaunch ? "🎉 LAUNCH MONTH · FREE SELLING" : "OAU CAMPUS MARKETPLACE") : "CAMPUS SIDE PERKS · GREAT IFE"}</span>
        <span class="live-pulse"><span class="pulse-dot"></span> ${state.requests.length} LIVE</span>
      </div>
      <h2 class="hero-title">${
        isMarket
          ? "See it before you pay for it."
          : state.filters.type === "rental"
            ? "Need something for 2 hours? Borrow from a classmate."
            : "Quick OAU favors — earn ₦ between classes."
      }</h2>
      <p class="hero-sub">${
        isMarket
          ? freeLaunch
            ? "First month of selling is FREE for all OAU students (₦0 Seller Pass, 0% commission)! Inspect first before paying."
            : "Verified OAU sellers (₦1,000/mo unlimited listings, 0% commission). Inspect first before paying."
          : "Power banks, calculators, New Buka runs & SUB printing — verified OAU students only."
      }</p>
      <div class="hero-actions">
        <button class="hero-btn-gold" id="hero-sell-btn" type="button">${isMarket ? "+ Sell an Item" : "+ Post Request"}</button>
        <button class="hero-btn-glass" id="hero-switch-btn" type="button">${isMarket ? "🔄 2-Hr Borrows" : "🛍️ Back to Market"}</button>
      </div>
    </div>

    <!-- Primary Attraction (Market) + Side Attractions (Borrows & Favors) -->
    <div class="segmented">
      <button class="seg-btn ${state.filters.type === "market" ? "active" : ""}" data-type="market" type="button">🛍️ Market</button>
      <button class="seg-btn ${state.filters.type === "rental" ? "active" : ""}" data-type="rental" type="button">🔄 Borrows</button>
      <button class="seg-btn ${state.filters.type === "favor" ? "active" : ""}" data-type="favor" type="button">⚡ Favors</button>
    </div>

    <div class="search-row">
      <div class="search-input-wrap">
        <svg class="search-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
          <circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>
        </svg>
        <input id="radar-search" class="search-input" type="search" placeholder="${
          isMarket ? "Search power bank, kettle, parfait, books..." : "Search calculator, New Buka, H.O.L..."
        }" value="${esc(state.filters.q)}" />
      </div>
      <select id="radar-sort" class="sort-select" aria-label="Sort">
        <option value="newest" ${state.filters.sort === "newest" ? "selected" : ""}>Newest</option>
        <option value="lowest" ${state.filters.sort === "lowest" ? "selected" : ""}>Lowest ₦</option>
        <option value="highest" ${state.filters.sort === "highest" ? "selected" : ""}>Highest ₦</option>
      </select>
    </div>

    ${
      isMarket
        ? `<div class="chips-scroll" style="margin-bottom:6px;">
            ${marketCats
              .map(
                (c) => `
                <button class="chip ${state.filters.category === c.id ? "active" : ""}" data-cat="${esc(c.id)}" type="button">
                  ${c.icon} ${esc(c.label)}
                </button>`
              )
              .join("")}
          </div>`
        : ""
    }

    <div class="chips-scroll">
      ${buildings
        .map(
          (b) => `
          <button class="chip ${state.filters.building === b ? "active" : ""}" data-bldg="${esc(b)}" type="button">
            ${b === "all" ? "All OAU Halls" : esc(b)}
          </button>`
        )
        .join("")}
    </div>

    ${
      state.requests.length
        ? isMarket
          ? `<div class="market-grid">${state.requests.map((r) => renderMarketProductCard(r)).join("")}</div>`
          : `<div class="feed-list">${state.requests.map((r) => renderSideOrOrderCard(r, false)).join("")}</div>`
        : `<div class="empty-state">
             <div style="font-size:34px">${isMarket ? "🛍️" : "📍"}</div>
             <h3>Nothing listed here yet</h3>
             <p>${isMarket ? "Have gadgets, textbooks, or hostel gear to sell on OAU? Listing is ₦0!" : "Post a quick request and nearby OAU students will see it right away."}</p>
             <button class="btn btn-primary" id="empty-post-btn" type="button">${isMarket ? "+ Sell an Item Free" : "+ Post Request"}</button>
           </div>`
    }
  `;

  container.querySelector("#hero-sell-btn").addEventListener("click", () => openPostModal(state.filters.type));
  container.querySelector("#hero-switch-btn").addEventListener("click", async () => {
    state.filters.type = isMarket ? "rental" : "market";
    state.filters.category = "all";
    await loadRadar();
    renderMarketAndSideView(container);
  });

  let searchDebounce = null;
  container.querySelector("#radar-search").addEventListener("input", (e) => {
    state.filters.q = e.target.value;
    clearTimeout(searchDebounce);
    searchDebounce = setTimeout(async () => {
      await loadRadar();
      renderMarketAndSideView(container);
    }, 220);
  });

  container.querySelector("#radar-sort").addEventListener("change", async (e) => {
    state.filters.sort = e.target.value;
    await loadRadar();
    renderMarketAndSideView(container);
  });

  container.querySelectorAll("[data-type]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      state.filters.type = btn.dataset.type;
      state.filters.category = "all";
      await loadRadar();
      renderMarketAndSideView(container);
    });
  });

  container.querySelectorAll("[data-cat]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      state.filters.category = btn.dataset.cat;
      await loadRadar();
      renderMarketAndSideView(container);
    });
  });

  container.querySelectorAll("[data-bldg]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      state.filters.building = btn.dataset.bldg;
      await loadRadar();
      renderMarketAndSideView(container);
    });
  });

  container.querySelectorAll("[data-req-id]").forEach((card) => {
    card.addEventListener("click", () => openRequestDetail(Number(card.dataset.reqId)));
  });

  const emptyPost = container.querySelector("#empty-post-btn");
  if (emptyPost) emptyPost.addEventListener("click", () => openPostModal(state.filters.type));
}

function renderRunsView(container) {
  if (!state.user) {
    container.innerHTML = `
      <div class="empty-state">
        <div style="font-size:36px">📦</div>
        <h3>Sign in to see your orders &amp; listings</h3>
        <p>Track items you're selling, safe purchases, borrows, meetup QR codes, and chats here.</p>
        <button class="btn btn-primary" id="runs-signin-btn" type="button">Sign In Now</button>
      </div>
    `;
    container.querySelector("#runs-signin-btn").addEventListener("click", () => openAuthModal("login"));
    return;
  }

  container.innerHTML = `
    <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:12px;">
      <div>
        <h2 style="margin:0;font-size:19px;color:#0b1530;">My Orders &amp; Listings</h2>
        <div style="font-size:12px;color:#647496;">Tap any item to chat or confirm meetup QR</div>
      </div>
      <button class="btn btn-sm btn-primary" id="runs-new-btn" type="button">+ Sell</button>
    </div>

    <div class="feed-list">
      ${
        state.myRuns.length
          ? state.myRuns.map((r) => renderSideOrOrderCard(r, true)).join("")
          : `<div class="empty-state">
               <div style="font-size:34px">🛍️</div>
               <h3>No orders or listings yet</h3>
               <p>Browse the OAU Marketplace to buy safely, or list something you want to sell for ₦0!</p>
               <button class="btn btn-primary" id="runs-go-radar" type="button">Browse OAU Market</button>
             </div>`
      }
    </div>
  `;

  container.querySelector("#runs-new-btn").addEventListener("click", () => openPostModal("market"));
  const goRadar = container.querySelector("#runs-go-radar");
  if (goRadar) goRadar.addEventListener("click", () => setTab("radar"));
  container.querySelectorAll("[data-req-id]").forEach((card) => {
    card.addEventListener("click", () => openRequestDetail(Number(card.dataset.reqId)));
  });
}

function renderWalletView(container) {
  if (!state.user || !state.wallet) {
    container.innerHTML = `
      <div class="empty-state">
        <div style="font-size:36px">💳</div>
        <h3>Your OAU Naira Wallet (₦)</h3>
        <p>Add money once via OPay, PalmPay, or bank transfer to shop safely with Safe Buy protection and instant payouts.</p>
        <button class="btn btn-primary" id="wallet-signin-btn" type="button">Sign In to Open Wallet</button>
      </div>
    `;
    container.querySelector("#wallet-signin-btn").addEventListener("click", () => openAuthModal("login"));
    return;
  }

  const w = state.wallet;
  container.innerHTML = `
    <div class="wallet-card">
      <div class="wallet-label">Available to Shop or Withdraw</div>
      <div class="wallet-amount">${formatNaira(w.wallet_balance_ngn)}</div>

      <div class="wallet-mini-stats">
        <div class="wallet-mini-box">
          <span>Safe Buy / Active Holds</span>
          <strong>${formatNaira(w.held_balance_ngn)}</strong>
        </div>
        <div class="wallet-mini-box">
          <span>Total Earned on OAU</span>
          <strong>${formatNaira(w.total_earned_ngn)}</strong>
        </div>
      </div>

      <div class="wallet-actions">
        <button class="hero-btn-gold" id="btn-topup" type="button">+ Add Money (₦)</button>
        <button class="hero-btn-glass" id="btn-withdraw" type="button">Send to Bank</button>
      </div>
    </div>

    <h3 style="margin:0 0 10px;font-size:15.5px;color:#0b1530;">Recent Money History</h3>
    <div class="tx-list">
      ${
        w.transactions.length
          ? w.transactions
              .map((tx) => {
                const isPos = tx.amount_ngn > 0;
                return `
                  <div class="tx-item">
                    <div>
                      <div class="tx-note">${esc(tx.note)}</div>
                      <div class="tx-sub">${esc(tx.provider)} · ${formatTimeAgo(tx.created_at)}</div>
                    </div>
                    <div class="tx-amt ${isPos ? "pos" : "neg"}">
                      ${isPos ? "+" : ""}${formatNaira(tx.amount_ngn)}
                    </div>
                  </div>
                `;
              })
              .join("")
          : `<div class="empty-state"><p>No wallet activity yet.</p></div>`
      }
    </div>
  `;

  container.querySelector("#btn-topup").addEventListener("click", () => openWalletActionModal("topup"));
  container.querySelector("#btn-withdraw").addEventListener("click", () => openWalletActionModal("withdraw"));
}

function renderProfileView(container) {
  const demos = state.meta?.production_mode ? [] : (state.meta?.demo_accounts || []);
  if (!state.user) {
    container.innerHTML = `
      <div class="profile-card" style="text-align:center;">
        <div style="font-size:40px;margin-bottom:6px;">🎓</div>
        <h2 style="margin:0 0 6px;color:#0b1530;">Great Ife Student Profile</h2>
        <p style="font-size:13px;color:#3b4b70;margin:0 0 14px;">
          Sign in with your email &amp; OAU matric number to buy, sell, and chat safely on campus.
        </p>
        <button class="btn btn-primary btn-block" id="profile-auth-btn" type="button">Sign In / Join QuadDrop OAU</button>
        <div style="margin-top:12px;">
          <a href="/safety" style="font-size:12.5px;font-weight:700;color:#153e90;text-decoration:none;">🛡️ Read OAU Safe Meetup Rules &amp; Terms</a>
        </div>
      </div>

      ${
        demos.length
          ? `<div class="profile-card">
               <div class="rail-card-title">1-Tap Demo OAU Students</div>
               <div class="demo-switcher-list" id="mobile-demo-list"></div>
             </div>`
          : ""
      }
    `;
    container.querySelector("#profile-auth-btn").addEventListener("click", () => openAuthModal("login"));
  } else {
    const u = state.user;
    container.innerHTML = `
      <div class="profile-card">
        <div class="profile-top">
          <div class="avatar-lg" style="background:${esc(u.avatar_color)}">${esc(u.avatar_initials)}</div>
          <div>
            <h2 style="margin:0;font-size:18.5px;color:#0b1530;">${esc(u.full_name)} <span class="verified-dot">✓</span></h2>
            <div style="font-size:12.5px;color:#3b4b70;font-weight:600;">${esc(u.department)}</div>
            <div style="font-size:11.5px;color:#1d4ed8;font-weight:800;margin-top:2px;">
              ${u.is_admin ? "🛡️ Founder Admin Account" : `OAU Verified · Matric: ${esc(u.matric_no)}`}
            </div>
          </div>
        </div>

        <div class="profile-stats">
          <div class="p-stat"><strong>★ ${u.rating}</strong><span>Rating</span></div>
          <div class="p-stat"><strong>${u.completed_sales || 0}</strong><span>Items Sold</span></div>
          <div class="p-stat"><strong>${(u.completed_favors || 0) + (u.completed_rentals || 0)}</strong><span>Borrows/Favors</span></div>
        </div>

        <div class="safe-box" style="margin-top:14px;margin-bottom:10px;">
          ${
            u.seller_pass_active
              ? `<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
                   <div><strong>✓ OAU Monthly Seller Pass Active</strong><br/><span>${u.seller_pass_days_left} days left · Unlimited listings · 0% sales commission</span></div>
                   <button class="btn btn-sm btn-soft" id="btn-renew-pass" type="button">+30d (₦1k)</button>
                 </div>`
              : `<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
                   <div><strong>Want to sell on OAU Market?</strong><br/><span>Unlock unlimited listings for <strong>₦1,000 / month</strong></span></div>
                   <button class="btn btn-sm btn-primary" id="btn-unlock-pass" type="button">Unlock ₦1k</button>
                 </div>`
          }
        </div>

        <div style="display:flex;flex-direction:column;gap:8px;">
          ${u.is_admin ? `<button class="btn btn-navy btn-block" id="btn-open-revenue" type="button">🛡️ Open Founder Admin Console</button>` : ""}
          <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
            <a href="/safety" class="btn btn-soft btn-sm" style="text-decoration:none;">🛡️ Safety &amp; Terms</a>
            <button class="btn btn-soft btn-sm" id="btn-logout" type="button">Sign Out</button>
          </div>
        </div>
      </div>

      ${
        demos.length
          ? `<div class="profile-card">
               <div class="rail-card-title">Switch Demo Account (Dev Mode)</div>
               <div class="demo-switcher-list" id="mobile-demo-list"></div>
             </div>`
          : ""
      }
    `;
    container.querySelector("#btn-logout").addEventListener("click", async () => {
      await api("/api/auth/logout", { method: "POST" });
      state.user = null;
      state.wallet = null;
      toast("Signed out.");
      await refreshAll();
    });
    const unlockBtn = container.querySelector("#btn-unlock-pass");
    if (unlockBtn) unlockBtn.addEventListener("click", openSellerPassModal);
    const renewBtn = container.querySelector("#btn-renew-pass");
    if (renewBtn) renewBtn.addEventListener("click", openSellerPassModal);
    const revBtn = container.querySelector("#btn-open-revenue");
    if (revBtn) revBtn.addEventListener("click", () => openAdminConsole("revenue"));
  }

  const list = container.querySelector("#mobile-demo-list");
  if (list) {
    list.innerHTML = demos
      .map((acc) => {
        const isCurrent = state.user && state.user.id === acc.id;
        return `
          <button class="demo-btn ${isCurrent ? "current" : ""}" data-demo-id="${acc.id}" type="button">
            <div class="user-mini">
              <span class="avatar" style="background:${esc(acc.avatar_color)}">${esc(acc.avatar_initials)}</span>
              <div>
                <div class="user-mini-name">${esc(acc.full_name)} ${isCurrent ? '<span class="oau-tag">YOU</span>' : ""}</div>
                <div class="user-mini-sub">${esc(acc.department)}</div>
              </div>
            </div>
            <strong class="ui-money" style="font-size:12.5px;color:#153e90">${formatNaira(acc.wallet_balance_ngn)}</strong>
          </button>
        `;
      })
      .join("");
    list.querySelectorAll("[data-demo-id]").forEach((btn) => {
      btn.addEventListener("click", () => switchDemoUser(Number(btn.dataset.demoId)));
    });
  }
}

/* Sign In / Join Modal */
function openAuthModal(defaultMode = "login") {
  const demos = state.meta?.production_mode ? [] : (state.meta?.demo_accounts || []);

  openModal(`
    <div class="modal-header">
      <h2 class="modal-title">Welcome to QuadDrop OAU 🎓</h2>
      <button class="icon-close" id="close-modal-btn" type="button">✕</button>
    </div>

    <div class="segmented" style="grid-template-columns:1fr 1fr;">
      <button class="seg-btn ${defaultMode === "login" ? "active" : ""}" data-auth-mode="login" type="button">Sign In</button>
      <button class="seg-btn ${defaultMode === "signup" ? "active" : ""}" data-auth-mode="signup" type="button">New OAU Student</button>
    </div>

    <form id="auth-form-login" class="${defaultMode === "login" ? "" : "hidden"}">
      <div class="field">
        <label>Email Address</label>
        <input class="input" name="email" type="email" required placeholder="yourname@gmail.com" />
      </div>
      <div class="field">
        <label>Password</label>
        <input class="input" name="password" type="password" required placeholder="Enter your password" />
      </div>
      <button class="btn btn-primary btn-block" type="submit">Sign In</button>
      <div style="text-align:center;margin-top:10px;">
        <button id="open-forgot-pw-btn" type="button" style="background:none;border:none;color:#1f45c4;font-weight:700;font-size:13px;cursor:pointer;text-decoration:underline;">
          Forgot your password? Reset with 6-digit code
        </button>
      </div>

      ${
        demos.length
          ? `<div style="margin-top:16px;padding-top:14px;border-top:1px solid #e2e8f4;">
               <div class="rail-card-title">Or Tap a Demo OAU Account (Dev Mode)</div>
               <div class="demo-switcher-list">
                 ${demos
                   .map(
                     (acc) => `
                   <button class="demo-btn" data-demo-id="${acc.id}" type="button">
                     <div class="user-mini">
                       <span class="avatar" style="background:${esc(acc.avatar_color)}">${esc(acc.avatar_initials)}</span>
                       <div>
                         <div class="user-mini-name">${esc(acc.full_name)}</div>
                         <div class="user-mini-sub">${esc(acc.department)}</div>
                       </div>
                     </div>
                     <strong class="ui-money" style="font-size:12.5px;color:#153e90">${formatNaira(acc.wallet_balance_ngn)}</strong>
                   </button>`
                   )
                   .join("")}
               </div>
             </div>`
          : ""
      }
    </form>

    <form id="auth-form-signup" class="${defaultMode === "signup" ? "" : "hidden"}">
      <div class="field">
        <label>Your Full Name</label>
        <input class="input" name="full_name" required placeholder="e.g. Adebayo Kolade" />
      </div>
      <div class="form-grid-2">
        <div class="field">
          <label>Email (Gmail or OAU)</label>
          <input class="input" name="email" type="email" required placeholder="yourname@gmail.com" />
        </div>
        <div class="field">
          <label>WhatsApp Number</label>
          <input class="input" name="whatsapp" type="tel" required placeholder="0801 234 5678" />
        </div>
      </div>
      <input type="hidden" name="university" value="Obafemi Awolowo University (OAU)" />
      <div class="field">
        <label>OAU Hall / Hostel</label>
        <select class="select" name="hostel_zone">
          <option value="Awolowo Hall (Awo)">Awolowo Hall (Awo)</option>
          <option value="Moremi Hall">Moremi Hall</option>
          <option value="Fajuyi Hall (Faj)">Fajuyi Hall (Faj)</option>
          <option value="Angola Hall">Angola Hall</option>
          <option value="Mozambique Hall (Moz)">Mozambique Hall (Moz)</option>
          <option value="ETF Hall">ETF Hall</option>
          <option value="Akintola Hall">Akintola Hall</option>
          <option value="Alumni Hall">Alumni Hall</option>
          <option value="Ojaja Hostel">Ojaja Hostel</option>
          <option value="Oak House">Oak House</option>
          <option value="Awo Varsity">Awo Varsity</option>
          <option value="Saderin Hostel">Saderin Hostel</option>
          <option value="Nice Care">Nice Care</option>
          <option value="Agnes Hostel">Agnes Hostel</option>
          <option value="Off-Campus / Town">Off-Campus / Town</option>
        </select>
      </div>
      <div class="form-grid-2">
        <div class="field">
          <label>Level &amp; Dept</label>
          <input class="input" name="department" required placeholder="300L Computer Science" />
        </div>
        <div class="field">
          <label>Matric / Reg Number</label>
          <input class="input" name="matric_no" required placeholder="CSC/2022/048" />
        </div>
      </div>
      <div class="field">
        <label>Create Password (at least 6 chars)</label>
        <input class="input" name="password" type="password" minlength="6" required placeholder="Create password" />
      </div>
      <div style="font-size:12px;color:#647496;margin-bottom:12px;">
        By joining, you agree to the <a href="/safety" target="_blank" style="color:#1d4ed8;font-weight:700;">OAU Safe Meetup Rules &amp; Terms</a>.
      </div>
      <button class="btn btn-primary btn-block" type="submit">Join QuadDrop OAU</button>
    </form>
  `);

  document.getElementById("close-modal-btn").addEventListener("click", closeModal);
  const forgotBtn = document.getElementById("open-forgot-pw-btn");
  if (forgotBtn) forgotBtn.addEventListener("click", () => openForgotPasswordModal());
  document.querySelectorAll("[data-auth-mode]").forEach((btn) => {
    btn.addEventListener("click", () => openAuthModal(btn.dataset.authMode));
  });
  document.querySelectorAll("#modal-sheet [data-demo-id]").forEach((btn) => {
    btn.addEventListener("click", () => switchDemoUser(Number(btn.dataset.demoId)));
  });

  document.getElementById("auth-form-login").addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    try {
      const res = await api("/api/auth/login", {
        method: "POST",
        body: JSON.stringify(Object.fromEntries(fd)),
      });
      state.user = res.user;
      toast(`Welcome back, ${res.user.full_name.split(" ")[0]}!`, "success");
      closeModal();
      if (state.meta?.waitlist_only && window.location.pathname === "/admin") {
        if (state.user?.is_admin) {
          updateHeaderWallet();
          openAdminConsole("waitlist");
        } else {
          window.location.replace("/waitlist");
        }
        return;
      }
      await refreshAll();
    } catch (err) {
      toast(err.message, "error");
    }
  });

  document.getElementById("auth-form-signup").addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    try {
      const res = await api("/api/auth/signup", {
        method: "POST",
        body: JSON.stringify(Object.fromEntries(fd)),
      });
      state.user = res.user;
      const daysMsg = res.free_days_awarded
        ? ` 🎉 ${res.free_days_awarded} days FREE Seller Pass activated!`
        : "";
      toast(`Welcome to QuadDrop OAU!${daysMsg}`, "success");
      closeModal();
      await refreshAll();
      if (!res.user.email_verified && res.otp_sent) {
        openVerifyEmailModal();
      }
    } catch (err) {
      toast(err.message, "error");
    }
  });
}

/* Compress uploaded photo cleanly on client canvas (1080px JPEG) before Vercel Blob upload */
function compressImageFile(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const img = new Image();
      img.onload = () => {
        const maxSide = 1080;
        const scale = Math.min(1, maxSide / Math.max(img.width, img.height));
        const canvas = document.createElement("canvas");
        canvas.width = Math.max(1, Math.round(img.width * scale));
        canvas.height = Math.max(1, Math.round(img.height * scale));
        const ctx = canvas.getContext("2d");
        ctx.fillStyle = "#ffffff";
        ctx.fillRect(0, 0, canvas.width, canvas.height);
        ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
        resolve(canvas.toDataURL("image/jpeg", 0.84));
      };
      img.onerror = () => reject(new Error("Could not read image. Pick a JPG, PNG, or WebP photo."));
      img.src = reader.result;
    };
    reader.onerror = () => reject(new Error("Could not load file."));
    reader.readAsDataURL(file);
  });
}

function openPhotoLightbox(url, title) {
  const existing = document.getElementById("qd-photo-lightbox");
  if (existing) existing.remove();
  const overlay = document.createElement("div");
  overlay.id = "qd-photo-lightbox";
  overlay.className = "photo-lightbox";
  overlay.innerHTML = `
    <button type="button" class="photo-lightbox-close" aria-label="Close photo">✕</button>
    <img src="${esc(url)}" alt="${esc(title || "Item photo")}" />
    ${title ? `<div class="photo-lightbox-caption">${esc(title)}</div>` : ""}
  `;
  overlay.addEventListener("click", (e) => {
    if (e.target === overlay || e.target.classList.contains("photo-lightbox-close")) {
      overlay.remove();
    }
  });
  document.body.appendChild(overlay);
}

/* Sell / Post Modal (Marketplace First + Borrows & Favors Tabs) */
function openPostModal(defaultType = "market") {
  if (!state.user) {
    toast("Sign in first so OAU classmates know it's really you!", "error");
    openAuthModal("login");
    return;
  }

  state.draftImageData = "";
  const buildings = state.meta?.buildings || [];
  const marketCats = state.meta?.market_categories || [];
  const sideCats = state.meta?.side_categories || [];

  openModal(`
    <div class="modal-header">
      <h2 class="modal-title" id="post-modal-heading">Sell on OAU Market 🛍️</h2>
      <button class="icon-close" id="close-modal-btn" type="button">✕</button>
    </div>

    <div class="segmented">
      <button class="seg-btn ${defaultType === "market" ? "active" : ""}" data-post-type="market" type="button">🛍️ Sell Item</button>
      <button class="seg-btn ${defaultType === "rental" ? "active" : ""}" data-post-type="rental" type="button">🔄 Borrow</button>
      <button class="seg-btn ${defaultType === "favor" ? "active" : ""}" data-post-type="favor" type="button">⚡ Favor</button>
    </div>

    <div id="seller-gate-box" class="hidden" style="background:linear-gradient(135deg,#0f2152,#1d4ed8);color:#fff;border-radius:20px;padding:18px;margin-bottom:14px;">
      <span class="oau-tag" style="background:rgba(251,191,36,0.2);color:#fbbf24;">MONTHLY SELLER PASS · ₦1,000 / MO</span>
      <h3 style="margin:8px 0 6px;font-size:19px;">Unlock Selling on OAU Marketplace</h3>
      <p style="margin:0 0 12px;font-size:13px;color:rgba(226,232,240,0.9);">
        Pay <strong>₦1,000/month</strong> to post unlimited gadgets, textbooks, hostel gear &amp; food across OAU. Keep <strong>100% of every sale</strong> with zero commission.
      </p>
      <div style="font-size:12.5px;margin-bottom:14px;display:flex;flex-direction:column;gap:5px;color:#fef3c7;">
        <span>✓ Unlimited marketplace listings for 30 days</span>
        <span>✓ Gold Verified OAU Seller badge on your items</span>
        <span>✓ Instant Safe Buy payouts straight to your Naira wallet</span>
      </div>
      <button class="hero-btn-gold" id="inline-buy-pass-btn" type="button" style="width:100%;padding:12px;">
        Activate Seller Pass · ₦1,000 / month
      </button>
    </div>

    <div id="tpl-wrap" class="template-strip"></div>

    <form id="post-form">
      <input type="hidden" name="type" value="${esc(defaultType)}" />

      <div class="field" id="photo-field">
        <label>Real Item Photo <span style="color:#46527e;font-weight:500;">(Snap from phone camera — sells 3× faster)</span></label>
        <div class="photo-upload-box" id="photo-upload-box">
          <img id="photo-preview" class="photo-thumb hidden" alt="Preview" />
          <div class="photo-upload-meta">
            <label for="photo-input" class="btn btn-sm btn-soft" id="photo-pick-label" style="cursor:pointer;display:inline-flex;align-items:center;gap:6px;">
              📷 Snap / Pick Photo
            </label>
            <input id="photo-input" type="file" accept="image/jpeg,image/png,image/webp,image/*" style="display:none;" />
            <span id="photo-status" class="photo-status-text">JPG, PNG, or WebP · Fast campus upload</span>
          </div>
          <button id="photo-clear-btn" type="button" class="photo-clear-btn hidden" aria-label="Remove photo">✕</button>
        </div>
      </div>

      <div class="field">
        <label id="lbl-title">Item Name</label>
        <input class="input" name="title" required placeholder="e.g. Oraimo 20,000mAh Power Bank" />
      </div>

      <div class="form-grid-2">
        <div class="field">
          <label>Category</label>
          <select class="select" name="category" id="post-cat-select"></select>
        </div>
        <div class="field" id="condition-field">
          <label>Condition</label>
          <select class="select" name="condition">
            <option value="Brand New">Brand New</option>
            <option value="Neatly Used" selected>Neatly Used</option>
            <option value="Freshly Made">Freshly Made (Food)</option>
          </select>
        </div>
        <div class="field hidden" id="duration-field">
          <label>Borrow Duration</label>
          <select class="select" name="duration_mins">
            <option value="60">1 hour</option>
            <option value="120" selected>2 hours</option>
            <option value="180">3 hours</option>
            <option value="240">4 hours</option>
          </select>
        </div>
      </div>

      <div class="form-grid-2">
        <div class="field">
          <label>Where on OAU?</label>
          <select class="select" name="building">
            ${buildings.map((b) => `<option value="${esc(b)}">${esc(b)}</option>`).join("")}
          </select>
        </div>
        <div class="field">
          <label>Exact Pickup Spot</label>
          <input class="input" name="exact_spot" required placeholder="e.g. Awo Gate / SUB" />
        </div>
      </div>

      <div class="field">
        <label>Short Description</label>
        <textarea class="textarea" name="description" rows="2" placeholder="Condition, specs, or when you're free to meet on campus..."></textarea>
      </div>

      <div class="form-grid-2">
        <div class="field">
          <label id="lbl-price">Selling Price (₦)</label>
          <input class="input" name="price_ngn" type="number" min="200" step="100" value="5000" required />
        </div>
        <div class="field hidden" id="deposit-field">
          <label>Refundable Safety Hold (₦)</label>
          <input class="input" name="deposit_ngn" type="number" min="0" step="500" value="3000" />
        </div>
        <div class="field hidden" id="expiry-field">
          <label>Urgency Window</label>
          <select class="select" name="expires_in_mins">
            <option value="20">Within 20 mins</option>
            <option value="45" selected>Within 45 mins</option>
            <option value="90">Within 90 mins</option>
          </select>
        </div>
      </div>

      <div class="safe-box" id="escrow-summary"></div>

      <button class="btn btn-primary btn-block" id="post-submit-btn" type="submit">List on OAU Market (Free)</button>
    </form>
  `);

  document.getElementById("close-modal-btn").addEventListener("click", closeModal);
  const form = document.getElementById("post-form");
  const catSelect = document.getElementById("post-cat-select");
  const tplWrap = document.getElementById("tpl-wrap");

  let photoUploading = false;
  const photoInput = document.getElementById("photo-input");
  const photoPreview = document.getElementById("photo-preview");
  const photoStatus = document.getElementById("photo-status");
  const photoClearBtn = document.getElementById("photo-clear-btn");
  const photoPickLabel = document.getElementById("photo-pick-label");

  photoClearBtn.addEventListener("click", () => {
    state.draftImageData = "";
    photoInput.value = "";
    photoPreview.src = "";
    photoPreview.classList.add("hidden");
    photoClearBtn.classList.add("hidden");
    photoPickLabel.textContent = "📷 Snap / Pick Photo";
    photoStatus.textContent = "JPG, PNG, or WebP · Fast campus upload";
    photoStatus.style.color = "";
  });

  photoInput.addEventListener("change", async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    photoUploading = true;
    photoStatus.textContent = "Compressing & uploading photo…";
    photoStatus.style.color = "#1f45c4";
    try {
      const compressed = await compressImageFile(file);
      photoPreview.src = compressed;
      photoPreview.classList.remove("hidden");
      photoClearBtn.classList.remove("hidden");
      const up = await api("/api/uploads/photo", {
        method: "POST",
        body: JSON.stringify({ image_data: compressed }),
      });
      state.draftImageData = up.url || compressed;
      photoPickLabel.textContent = "📷 Change Photo";
      photoStatus.textContent =
        up.storage === "vercel_blob"
          ? "✓ Saved to QuadDrop CDN"
          : "✓ Photo ready";
      photoStatus.style.color = "#0f766e";
    } catch (err) {
      state.draftImageData = "";
      photoPreview.classList.add("hidden");
      photoClearBtn.classList.add("hidden");
      photoStatus.textContent = "Upload failed — try again";
      photoStatus.style.color = "#c4301c";
      toast(err.message, "error");
    } finally {
      photoUploading = false;
    }
  });

  function syncTypeUI(type) {
    form.elements.type.value = type;
    document.querySelectorAll("[data-post-type]").forEach((b) =>
      b.classList.toggle("active", b.dataset.postType === type)
    );
    const isMarket = type === "market";
    const isRental = type === "rental";

    document.getElementById("post-modal-heading").textContent = isMarket
      ? "Sell on OAU Market 🛍️"
      : isRental
        ? "Borrow an Item (2–3 Hrs) 🔄"
        : "Ask for a Quick Favor ⚡";
    document.getElementById("lbl-title").textContent = isMarket ? "Item Name" : "What do you need?";
    document.getElementById("lbl-price").textContent = isMarket
      ? "Selling Price (₦)"
      : isRental
        ? "Borrow Fee (₦)"
        : "Helper Tip (₦)";
    document.getElementById("post-submit-btn").textContent = isMarket
      ? "List on OAU Market Now"
      : "Post Live on OAU Now";

    const needsPass = isMarket && !state.user.seller_pass_active;
    document.getElementById("seller-gate-box").classList.toggle("hidden", !needsPass);
    form.classList.toggle("hidden", needsPass);
    tplWrap.classList.toggle("hidden", needsPass);

    document.getElementById("photo-field").classList.toggle("hidden", !(isMarket || isRental));
    document.getElementById("condition-field").classList.toggle("hidden", !isMarket);
    document.getElementById("duration-field").classList.toggle("hidden", !isRental);
    document.getElementById("deposit-field").classList.toggle("hidden", !isRental);
    document.getElementById("expiry-field").classList.toggle("hidden", isMarket);

    const cats = isMarket ? marketCats : sideCats;
    catSelect.innerHTML = cats.map((c) => `<option value="${esc(c.id)}">${c.icon} ${esc(c.label)}</option>`).join("");

    const tpls = isMarket ? QUICK_SELL_TEMPLATES : QUICK_SIDE_TEMPLATES.filter((t) => t.type === type);
    tplWrap.innerHTML = tpls
      .map((t, idx) => `<button class="template-pill" data-tpl="${idx}" type="button">${esc(t.label)}</button>`)
      .join("");
    tplWrap.querySelectorAll("[data-tpl]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const tpl = tpls[Number(btn.dataset.tpl)];
        form.elements.title.value = tpl.title;
        form.elements.description.value = tpl.description;
        form.elements.category.value = tpl.category;
        form.elements.building.value = tpl.building;
        form.elements.exact_spot.value = tpl.exact_spot;
        form.elements.price_ngn.value = tpl.price_ngn;
        if (tpl.condition) form.elements.condition.value = tpl.condition;
        if (tpl.deposit_ngn !== undefined) form.elements.deposit_ngn.value = tpl.deposit_ngn;
        if (tpl.duration_mins) form.elements.duration_mins.value = tpl.duration_mins;
        updateSafeBox();
      });
    });

    if (isMarket && Number(form.elements.price_ngn.value) < 1000) form.elements.price_ngn.value = 5000;
    if (!isMarket && Number(form.elements.price_ngn.value) > 3000) form.elements.price_ngn.value = isRental ? 800 : 600;
    updateSafeBox();
  }

  function updateSafeBox() {
    const type = form.elements.type.value;
    const price = Number(form.elements.price_ngn.value || 0);
    const buyerFee = state.meta?.pricing?.buyer_fee_ngn ?? 50;
    if (type === "market") {
      document.getElementById("escrow-summary").innerHTML = `
        <div class="safe-row"><span>OAU Seller Pass Status</span><strong>✓ Active (${state.user.seller_pass_days_left}d left)</strong></div>
        <div class="safe-row"><span>Sales Commission</span><strong>0% (You keep 100%)</strong></div>
        <div class="safe-row total"><span>You earn when sold</span><span class="ui-money">${formatNaira(price)}</span></div>
      `;
      return;
    }
    const isRental = type === "rental";
    const dep = isRental ? Number(form.elements.deposit_ngn.value || 0) : 0;
    const total = price + dep + buyerFee;
    const bal = state.user.wallet_balance_ngn;
    document.getElementById("escrow-summary").innerHTML = `
      <div class="safe-row"><span>${isRental ? "Borrow Fee" : "Helper Tip"}</span><strong>${formatNaira(price)}</strong></div>
      ${isRental ? `<div class="safe-row"><span>Refundable Safety Hold (comes right back!)</span><strong>${formatNaira(dep)}</strong></div>` : ""}
      <div class="safe-row"><span>Safe Protection Fee</span><strong>+${formatNaira(buyerFee)}</strong></div>
      <div class="safe-row total"><span>Total Held Safely (Wallet: ${formatNaira(bal)})</span><span>${formatNaira(total)}</span></div>
    `;
  }

  document.getElementById("inline-buy-pass-btn").addEventListener("click", async () => {
    try {
      const res = await api("/api/seller-pass/subscribe", { method: "POST" });
      state.user = res.user;
      toast("OAU Monthly Seller Pass activated! You can now list unlimited items.", "success");
      await refreshAll();
      openPostModal("market");
    } catch (err) {
      toast(err.message, "error");
    }
  });

  document.querySelectorAll("[data-post-type]").forEach((btn) => {
    btn.addEventListener("click", () => syncTypeUI(btn.dataset.postType));
  });
  form.elements.price_ngn.addEventListener("input", updateSafeBox);
  form.elements.deposit_ngn.addEventListener("input", updateSafeBox);

  syncTypeUI(defaultType);

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (photoUploading) {
      toast("Photo is still uploading — give it a second!", "error");
      return;
    }
    const payload = Object.fromEntries(new FormData(form));
    if ((payload.type === "market" || payload.type === "rental") && state.draftImageData) {
      payload.image_data = state.draftImageData;
    }
    try {
      const res = await api("/api/requests", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      state.user = res.user;
      toast(
        payload.type === "market"
          ? "Listed live on OAU Marketplace!"
          : "Posted live! Nearby OAU students can see it now.",
        "success"
      );
      closeModal();
      state.filters.type = payload.type;
      await refreshAll();
      openRequestDetail(res.request.id);
    } catch (err) {
      toast(err.message, "error");
    }
  });
}

/* Item / Task Detail + Safe Buy + Meetup QR + Chat */
async function openRequestDetail(reqId, silent = false) {
  state.openRequestId = reqId;
  try {
    const detail = await api(`/api/requests/${reqId}`);
    state.openRequestDetail = detail;
    renderRequestDetailSheet(detail);
  } catch (err) {
    if (!silent) toast(err.message, "error");
  }
}

function renderRequestDetailSheet(detail) {
  const req = detail.request;
  const msgs = detail.messages || [];
  const isMarket = req.type === "market";
  const isRental = req.type === "rental";
  const role = req.viewer_role;

  let handshakeHtml = "";
  if (req.status === "disputed" && detail.dispute) {
    handshakeHtml = `
      <div class="dispute-banner">
        <strong>🚨 Funds Frozen — Dispute Under Admin Review</strong>
        <div style="margin-top:4px;">Opened by <strong>${esc(detail.dispute.opened_by_name)}</strong> · Reason: ${esc(detail.dispute.reason)}</div>
        <div style="margin-top:4px;color:#7f1d1d;">"${esc(detail.dispute.details)}"</div>
        ${
          state.user?.is_admin
            ? `<button class="btn btn-navy btn-sm" id="btn-goto-admin-dispute" type="button" style="margin-top:10px;">🛡️ Resolve in Admin Console</button>`
            : `<div style="margin-top:6px;font-size:12px;">The Founder Admin will review chat history and resolve within 24 hours.</div>`
        }
      </div>
    `;
  } else if (!isMarket && req.status === "accepted" && (role === "requester" || role === "helper")) {
    const qrSvg = window.QuadDropQR.renderSVG(req.pickup_code, 148);
    handshakeHtml = `
      <div class="qr-card">
        <div style="font-size:13px;font-weight:800;color:#153e90;">Step 1: Meet Up &amp; Confirm Code</div>
        <p style="font-size:12.5px;color:#3b4b70;margin:4px 0 10px;">
          Meet in a public OAU spot (<a href="/safety" target="_blank" style="color:#1d4ed8;font-weight:700;">Safe Meetup Rules</a>) and confirm when you connect.
        </p>
        <div class="qr-svg-wrap">${qrSvg}</div>
        <div><span class="qr-code-badge">${esc(req.pickup_code)}</span></div>
        <div class="verify-row">
          <input id="pickup-code-input" class="input" value="${esc(req.pickup_code)}" />
          <button class="btn btn-primary" id="btn-verify-pickup" type="button">Confirm Meetup</button>
        </div>
        <button class="btn btn-danger-soft btn-sm" id="btn-open-dispute" type="button" style="margin-top:10px;">🚨 Report Issue / Freeze Funds</button>
      </div>
    `;
  } else if (req.status === "in_progress" && (role === "requester" || role === "helper")) {
    const qrSvg = window.QuadDropQR.renderSVG(req.return_code, 148);
    handshakeHtml = `
      <div class="qr-card" style="border-color:#d97706;">
        <div style="font-size:13px;font-weight:800;color:#92400e;">
          ${
            isMarket
              ? "Inspect Item in Person & Confirm Purchase QR"
              : isRental
                ? "Step 2: Confirm Item Returned & Release Hold"
                : "Step 2: Confirm Delivered & Pay ₦"
          }
        </div>
        <p style="font-size:12.5px;color:#3b4b70;margin:4px 0 10px;">
          ${
            isMarket
              ? `Meet at <strong>${esc(req.building)}</strong>, check the item, then confirm this code to send <strong>${formatNaira(req.price_ngn)}</strong> straight to ${esc(req.requester.full_name)}.`
              : `Confirming sends <strong>${formatNaira(req.price_ngn)}</strong> to ${esc(req.helper?.full_name || "helper")}${
                  req.deposit_ngn > 0 ? ` and returns the <strong>${formatNaira(req.deposit_ngn)}</strong> safety hold.` : "."
                }`
          }
        </p>
        <div class="qr-svg-wrap">${qrSvg}</div>
        <div><span class="qr-code-badge">${esc(req.return_code)}</span></div>
        <div class="verify-row">
          <input id="return-code-input" class="input" value="${esc(req.return_code)}" />
          <button class="btn btn-primary" id="btn-verify-complete" type="button">${isMarket ? "Confirm & Pay Seller" : "Confirm & Pay ₦"}</button>
        </div>
        <div style="display:flex;justify-content:center;gap:8px;flex-wrap:wrap;margin-top:10px;">
          ${isMarket ? `<button class="btn btn-soft btn-sm" id="btn-cancel-req" type="button">Cancel &amp; Refund</button>` : ""}
          <button class="btn btn-danger-soft btn-sm" id="btn-open-dispute" type="button">🚨 Report Issue / Freeze Funds</button>
        </div>
      </div>
    `;
  } else if (req.status === "completed") {
    handshakeHtml = `
      <div class="safe-box" style="text-align:center;">
        <strong>🎉 ${isMarket ? "Sold & Paid Safely!" : "All Done & Paid!"}</strong><br/>
        ${formatNaira(req.price_ngn)} was sent to ${esc(isMarket ? req.requester.full_name : req.helper?.full_name || "helper")}${
          req.deposit_ngn > 0 ? ` and ${formatNaira(req.deposit_ngn)} safety hold was returned.` : "."
        }
      </div>
    `;
  }

  let reviewHtml = "";
  if (req.status === "completed" && (role === "requester" || role === "helper") && !detail.has_reviewed) {
    reviewHtml = `
      <div class="profile-card" style="margin-top:12px;text-align:center;">
        <div style="font-size:13.5px;font-weight:800;color:#0b1530;">Rate your OAU classmate</div>
        <div class="stars-row" id="stars-row">
          ${[1, 2, 3, 4, 5].map((s) => `<button class="star-btn lit" data-star="${s}" type="button">★</button>`).join("")}
        </div>
        <div style="display:flex;gap:8px;margin-top:8px;">
          <input id="review-comment" class="input" placeholder="e.g. Clean item & fast meetup!" />
          <button class="btn btn-navy" id="btn-submit-review" type="button">Send</button>
        </div>
      </div>
    `;
  }

  let chatHtml = "";
  if (role === "requester" || role === "helper") {
    chatHtml = `
      <div class="chat-box">
        <div style="font-size:12.5px;font-weight:800;margin-bottom:8px;color:#0b1530;">💬 Direct Campus Chat</div>
        <div class="chat-messages" id="chat-messages">
          ${
            msgs.length
              ? msgs
                  .map((m) => {
                    if (m.is_system) return `<div class="chat-msg system">${esc(m.body)}</div>`;
                    const mine = state.user && m.sender_id === state.user.id;
                    return `
                      <div class="chat-msg ${mine ? "mine" : "theirs"}">
                        <div class="chat-sender">${esc(m.sender_name.split(" ")[0])}</div>
                        <div>${esc(m.body)}</div>
                      </div>
                    `;
                  })
                  .join("")
              : `<div class="chat-msg system">Coordinate meetup time &amp; exact spot here.</div>`
          }
        </div>
        ${
          req.status !== "cancelled"
            ? `<form class="chat-form" id="chat-form">
                 <input class="input" name="body" placeholder="Message classmate..." required />
                 <button class="btn btn-primary btn-sm" type="submit">Send</button>
               </form>`
            : ""
        }
      </div>
    `;
  }

  let actionBar = "";
  if (req.status === "open") {
    if (!state.user) {
      actionBar = `<button class="btn btn-primary btn-block" id="detail-signin-btn" type="button">${
        isMarket ? `Sign In to Buy Safely · ${formatNaira(req.price_ngn)}` : `Sign In to Help & Earn ${formatNaira(req.price_ngn)}`
      }</button>`;
    } else if (role === "requester") {
      actionBar = `
        <div style="display:flex;flex-direction:column;gap:8px;">
          <div style="font-size:12px;color:#647496;text-align:center;">
            This is your listing. Tip: Switch to another OAU student on the left (or in <strong>Me</strong>) to test buying &amp; confirming QR!
          </div>
          <button class="btn btn-danger-soft btn-block" id="btn-cancel-req" type="button">${
            isMarket ? "Remove Listing" : `Cancel & Get Back ${formatNaira(req.price_ngn + req.deposit_ngn)}`
          }</button>
        </div>
      `;
    } else {
      const buyerFee = req.buyer_fee_ngn ?? 50;
      const totalPay = req.price_ngn + buyerFee;
      actionBar = `
        <div style="display:flex;flex-direction:column;gap:8px;">
          ${
            isMarket
              ? `<div class="safe-box" style="margin-bottom:4px;">
                   <div class="safe-row"><span>Item Price</span><strong class="ui-money">${formatNaira(req.price_ngn)}</strong></div>
                   <div class="safe-row"><span>Safe Buy Protection Fee</span><strong class="ui-money">+${formatNaira(buyerFee)}</strong></div>
                   <div class="safe-row total"><span>Total Held Until Inspection</span><span class="ui-money">${formatNaira(totalPay)}</span></div>
                 </div>`
              : ""
          }
          <button class="btn btn-primary btn-block" id="btn-accept-req" type="button">${
            isMarket ? `Buy Safely · ${formatNaira(totalPay)}` : `Accept & Earn ${formatNaira(req.price_ngn)}`
          }</button>
        </div>
      `;
    }
  }

  openModal(`
    <div class="modal-header">
      <div class="badge-row">
        <span class="type-badge ${req.type}">${categoryIcon(req.category)} ${
          isMarket ? "OAU Market" : isRental ? "2-Hr Borrow" : "Quick Favor"
        }</span>
        ${req.condition ? `<span class="oau-tag">${esc(req.condition)}</span>` : ""}
        <span class="status-pill ${req.status}">${friendlyStatus(req.status, req.type)}</span>
      </div>
      <button class="icon-close" id="close-modal-btn" type="button">✕</button>
    </div>

    ${
      isMarket || req.image_data
        ? `<div class="detail-photo-stage cat-${esc(req.category)} ${req.image_data ? "has-photo" : ""}" id="detail-photo-stage">
            ${req.image_data ? `<img src="${esc(req.image_data)}" alt="${esc(req.title)}" /><span class="photo-zoom-hint">Tap to zoom</span>` : `<span>${categoryIcon(req.category)}</span>`}
          </div>`
        : ""
    }

    <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:12px;margin-bottom:8px;">
      <h2 style="margin:0;font-size:19px;color:#0b1530;">${esc(req.title)}</h2>
      <div class="price-col">
        <div class="price-main" style="font-size:20px;">${formatNaira(req.price_ngn)}</div>
        ${req.deposit_ngn > 0 ? `<div class="price-sub">+${formatNaira(req.deposit_ngn)} hold</div>` : ""}
      </div>
    </div>

    <p style="margin:0 0 12px;font-size:13.5px;color:#3b4b70;">${esc(req.description)}</p>

    <div class="req-loc" style="margin-bottom:12px;">
      <span>📍</span>
      <span><strong>${esc(req.building)}</strong> — ${esc(req.exact_spot)}</span>
    </div>

    <div style="display:flex;justify-content:space-between;align-items:center;padding:10px 12px;background:#edf2fa;border-radius:14px;margin-bottom:10px;">
      <div class="user-mini">
        <span class="avatar" style="background:${esc(req.requester.avatar_color)}">${esc(req.requester.avatar_initials)}</span>
        <div>
          <div class="user-mini-name">${esc(req.requester.full_name)} <span class="verified-dot">✓</span></div>
          <div class="user-mini-sub">${isMarket ? "Seller" : "Asking"} · ${esc(req.requester.department)} · ★ ${req.requester.rating}</div>
        </div>
      </div>
    </div>

    ${
      req.helper
        ? `<div style="display:flex;justify-content:space-between;align-items:center;padding:10px 12px;background:#f0f6ff;border:1px solid #bfdbfe;border-radius:14px;margin-bottom:12px;">
            <div class="user-mini">
              <span class="avatar" style="background:${esc(req.helper.avatar_color)}">${esc(req.helper.avatar_initials)}</span>
              <div>
                <div class="user-mini-name">${esc(req.helper.full_name)} <span class="verified-dot">✓</span></div>
                <div class="user-mini-sub">${isMarket ? "Buyer (Safe Buy Active)" : "Helping"} · ${esc(req.helper.department)} · ★ ${req.helper.rating}</div>
              </div>
            </div>
          </div>`
        : ""
    }

    ${actionBar}
    ${handshakeHtml}
    ${reviewHtml}
    ${chatHtml}
  `);

  document.getElementById("close-modal-btn").addEventListener("click", closeModal);

  const photoStage = document.getElementById("detail-photo-stage");
  if (photoStage && req.image_data) {
    photoStage.addEventListener("click", () => openPhotoLightbox(req.image_data, req.title));
  }

  const signinBtn = document.getElementById("detail-signin-btn");
  if (signinBtn) signinBtn.addEventListener("click", () => openAuthModal("login"));

  const acceptBtn = document.getElementById("btn-accept-req");
  if (acceptBtn) {
    acceptBtn.addEventListener("click", async () => {
      try {
        const res = await api(`/api/requests/${req.id}/accept`, { method: "POST" });
        if (res.user) state.user = res.user;
        toast(
          isMarket
            ? `Reserved safely! Meet at ${req.building}, inspect, then confirm the QR code.`
            : `Accepted! Head to ${req.building} and confirm meetup.`,
          "success"
        );
        await refreshAll();
        await openRequestDetail(req.id);
      } catch (err) {
        toast(err.message, "error");
      }
    });
  }

  const cancelBtn = document.getElementById("btn-cancel-req");
  if (cancelBtn) {
    cancelBtn.addEventListener("click", async () => {
      try {
        const res = await api(`/api/requests/${req.id}/cancel`, { method: "POST" });
        if (res.user) state.user = res.user;
        toast("Cancelled & refunded!", "success");
        closeModal();
        await refreshAll();
      } catch (err) {
        toast(err.message, "error");
      }
    });
  }

  const openDisputeBtn = document.getElementById("btn-open-dispute");
  if (openDisputeBtn) {
    openDisputeBtn.addEventListener("click", () => openDisputeModal(req));
  }

  const gotoAdminDispute = document.getElementById("btn-goto-admin-dispute");
  if (gotoAdminDispute) {
    gotoAdminDispute.addEventListener("click", () => openAdminConsole("disputes"));
  }

  const verifyPickupBtn = document.getElementById("btn-verify-pickup");
  if (verifyPickupBtn) {
    verifyPickupBtn.addEventListener("click", async () => {
      const code = document.getElementById("pickup-code-input").value.trim();
      try {
        await api(`/api/requests/${req.id}/verify-pickup`, {
          method: "POST",
          body: JSON.stringify({ code }),
        });
        toast("Meetup confirmed!", "success");
        await refreshAll();
        await openRequestDetail(req.id);
      } catch (err) {
        toast(err.message, "error");
      }
    });
  }

  const verifyCompleteBtn = document.getElementById("btn-verify-complete");
  if (verifyCompleteBtn) {
    verifyCompleteBtn.addEventListener("click", async () => {
      const code = document.getElementById("return-code-input").value.trim();
      try {
        const res = await api(`/api/requests/${req.id}/verify-complete`, {
          method: "POST",
          body: JSON.stringify({ code }),
        });
        if (res.user) state.user = res.user;
        toast(`Done! ${formatNaira(req.price_ngn)} paid out instantly.`, "success");
        await refreshAll();
        await openRequestDetail(req.id);
      } catch (err) {
        toast(err.message, "error");
      }
    });
  }

  const chatForm = document.getElementById("chat-form");
  if (chatForm) {
    const box = document.getElementById("chat-messages");
    if (box) box.scrollTop = box.scrollHeight;
    chatForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const input = chatForm.elements.body;
      const bodyText = input.value.trim();
      if (!bodyText) return;
      try {
        await api(`/api/requests/${req.id}/messages`, {
          method: "POST",
          body: JSON.stringify({ body: bodyText }),
        });
        input.value = "";
        await openRequestDetail(req.id, true);
      } catch (err) {
        toast(err.message, "error");
      }
    });
  }

  let selectedStars = 5;
  document.querySelectorAll("#stars-row .star-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      selectedStars = Number(btn.dataset.star);
      document.querySelectorAll("#stars-row .star-btn").forEach((b) => {
        b.classList.toggle("lit", Number(b.dataset.star) <= selectedStars);
      });
    });
  });

  const reviewBtn = document.getElementById("btn-submit-review");
  if (reviewBtn) {
    reviewBtn.addEventListener("click", async () => {
      const comment = document.getElementById("review-comment").value.trim();
      try {
        await api(`/api/requests/${req.id}/review`, {
          method: "POST",
          body: JSON.stringify({ stars: selectedStars, comment }),
        });
        toast("Rating saved! Thanks for keeping Great Ife safe.", "success");
        await openRequestDetail(req.id, true);
      } catch (err) {
        toast(err.message, "error");
      }
    });
  }
}

/* Wallet Top-Up (Paystack Checkout) / Bank Withdraw Modal */
function openWalletActionModal(mode) {
  const isTopup = mode === "topup";
  const usePaystack = Boolean(state.meta?.paystack_enabled || state.meta?.production_mode);
  openModal(`
    <div class="modal-header">
      <h2 class="modal-title">${isTopup ? "Add Money to Wallet (₦)" : "Withdraw to Bank / OPay"}</h2>
      <button class="icon-close" id="close-modal-btn" type="button">✕</button>
    </div>

    <form id="wallet-action-form">
      <div class="template-strip">
        ${[2000, 5000, 10000, 20000]
          .map((amt) => `<button class="template-pill" data-amt="${amt}" type="button">${formatNaira(amt)}</button>`)
          .join("")}
      </div>

      <div class="field">
        <label>Amount (₦)</label>
        <input class="input" name="amount_ngn" type="number" min="500" step="100" value="5000" required />
      </div>

      ${
        isTopup
          ? usePaystack
            ? `<div class="safe-box" style="margin-bottom:14px;">
                 🔒 Secured by <strong>Paystack</strong> — pay instantly with <strong>Bank Transfer, OPay, Debit Card, or USSD</strong>. Your QuadDrop wallet credits automatically.
               </div>`
            : `<div class="field">
                 <label>Pay Using (Dev Demo Mode)</label>
                 <select class="select" name="provider">
                   <option value="OPay">OPay Instant</option>
                   <option value="PalmPay">PalmPay</option>
                   <option value="Paystack Transfer">Bank Transfer (Paystack)</option>
                   <option value="Kuda Bank">Kuda Microfinance Bank</option>
                   <option value="GTBank / Access Bank">GTBank / Access Bank</option>
                 </select>
               </div>`
          : `<div class="field">
               <label>Bank / Fintech</label>
               <select class="select" name="bank_name" required>
                 <option value="OPay">OPay</option>
                 <option value="PalmPay">PalmPay</option>
                 <option value="Moniepoint MFB">Moniepoint MFB</option>
                 <option value="Kuda Bank">Kuda Bank</option>
                 <option value="GTBank">GTBank</option>
                 <option value="Access Bank">Access Bank</option>
                 <option value="UBA">UBA</option>
                 <option value="Zenith Bank">Zenith Bank</option>
                 <option value="First Bank">First Bank</option>
                 <option value="Fidelity Bank">Fidelity Bank</option>
                 <option value="Wema Bank / ALAT">Wema Bank / ALAT</option>
                 <option value="Sterling Bank">Sterling Bank</option>
               </select>
             </div>
             <div class="field">
               <label>10-Digit Account Number</label>
               <input class="input ui-money" name="account_number" inputmode="numeric" pattern="[0-9]{10}" maxlength="10" required placeholder="e.g. 8012345678" />
             </div>
             <div class="field">
               <label>Account Name</label>
               <input class="input" name="account_name" required minlength="2" maxlength="100" value="${esc(state.user?.full_name || "")}" placeholder="Name on your bank account" />
             </div>
             <div class="safe-box" style="margin-bottom:14px;">
               Your Naira is reserved immediately and sent directly to your bank/OPay account by QuadDrop OAU.
             </div>`
      }

      <button class="btn btn-primary btn-block" id="wallet-submit-btn" type="submit">
        ${isTopup ? (usePaystack ? "Continue to Paystack Checkout →" : "Add Naira Now") : "Request Bank Withdrawal"}
      </button>
    </form>
  `);

  document.getElementById("close-modal-btn").addEventListener("click", closeModal);
  const form = document.getElementById("wallet-action-form");
  document.querySelectorAll("[data-amt]").forEach((btn) => {
    btn.addEventListener("click", () => {
      form.elements.amount_ngn.value = btn.dataset.amt;
    });
  });

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const submitBtn = document.getElementById("wallet-submit-btn");
    const payload = Object.fromEntries(new FormData(form));
    submitBtn.disabled = true;
    try {
      if (isTopup && usePaystack) {
        submitBtn.textContent = "Opening Paystack…";
        const res = await api("/api/payments/paystack/init", {
          method: "POST",
          body: JSON.stringify({ amount_ngn: Number(payload.amount_ngn) }),
        });
        if (res.authorization_url) {
          window.location.href = res.authorization_url;
          return;
        }
        throw new Error("Could not open Paystack checkout.");
      }

      const res = await api(isTopup ? "/api/wallet/topup" : "/api/wallet/withdraw", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      state.user = res.user;
      toast(
        isTopup
          ? `Added ${formatNaira(payload.amount_ngn)} to your wallet!`
          : `Withdrawal requested (${res.reference || ""})! Sent to your bank queue.`,
        "success"
      );
      closeModal();
      await refreshAll();
    } catch (err) {
      toast(err.message, "error");
      submitBtn.disabled = false;
      submitBtn.textContent = isTopup
        ? usePaystack
          ? "Continue to Paystack Checkout →"
          : "Add Naira Now"
        : "Request Bank Withdrawal";
    }
  });
}

async function refreshAll() {
  await Promise.all([loadMeta(), loadRadar(), loadMyRuns()]);
  if (state.activeTab === "wallet") {
    await loadWallet();
  }
  updateHeader();
  renderCurrentTab();
}

/* Email OTP Verification Modal (via Resend) */
function openVerifyEmailModal() {
  if (!state.user) return openAuthModal("login");
  openModal(`
    <div class="modal-header">
      <h2 class="modal-title">Verify Your OAU Email ✉️</h2>
      <button class="icon-close" id="close-modal-btn" type="button">✕</button>
    </div>
    <p style="font-size:13.5px;color:#46527e;margin:0 0 14px;">
      Enter the 6-digit verification code sent to <strong>${esc(state.user.email)}</strong>.
    </p>
    <form id="verify-otp-form">
      <div class="field">
        <label>6-Digit Verification Code</label>
        <input class="input ui-money" name="code" inputmode="numeric" pattern="[0-9]{6}" maxlength="6" required placeholder="123456" style="font-size:22px;letter-spacing:6px;text-align:center;" />
      </div>
      <button class="btn btn-primary btn-block" type="submit">Verify Email</button>
    </form>
    <button id="resend-otp-btn" class="btn btn-soft btn-block" type="button" style="margin-top:10px;">Resend 6-Digit Code</button>
  `);
  document.getElementById("close-modal-btn").addEventListener("click", closeModal);
  document.getElementById("resend-otp-btn").addEventListener("click", async () => {
    try {
      const r = await api("/api/auth/request-otp", { method: "POST" });
      toast(r.dev_code ? `Dev OTP: ${r.dev_code}` : "New 6-digit code sent to your email!", "success");
    } catch (err) {
      toast(err.message, "error");
    }
  });
  document.getElementById("verify-otp-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const code = new FormData(e.target).get("code");
    try {
      const r = await api("/api/auth/verify-email", { method: "POST", body: JSON.stringify({ code }) });
      state.user = r.user;
      toast("OAU email verified! ✓", "success");
      closeModal();
      await refreshAll();
    } catch (err) {
      toast(err.message, "error");
    }
  });
}

/* Forgot Password & Reset Modal (via Resend OTP) */
function openForgotPasswordModal(prefillEmail = "") {
  openModal(`
    <div class="modal-header">
      <h2 class="modal-title">Reset Password 🔑</h2>
      <button class="icon-close" id="close-modal-btn" type="button">✕</button>
    </div>
    <form id="forgot-step1" class="${prefillEmail ? "hidden" : ""}">
      <p style="font-size:13.5px;color:#46527e;margin:0 0 14px;">Enter your registered email and we'll send a 6-digit password reset code.</p>
      <div class="field">
        <label>Registered Email</label>
        <input class="input" name="email" type="email" required value="${esc(prefillEmail)}" placeholder="name@student.oauife.edu.ng" />
      </div>
      <button class="btn btn-primary btn-block" type="submit">Send 6-Digit Reset Code</button>
    </form>
    <form id="forgot-step2" class="${prefillEmail ? "" : "hidden"}">
      <p style="font-size:13.5px;color:#46527e;margin:0 0 14px;">Enter the 6-digit code sent to your email and choose a new password (min 8 characters).</p>
      <input type="hidden" name="email" id="reset-email-hidden" value="${esc(prefillEmail)}" />
      <div class="field">
        <label>6-Digit Code</label>
        <input class="input ui-money" name="code" inputmode="numeric" pattern="[0-9]{6}" maxlength="6" required placeholder="123456" style="font-size:20px;letter-spacing:5px;text-align:center;" />
      </div>
      <div class="field">
        <label>New Password (8+ chars)</label>
        <input class="input" name="new_password" type="password" minlength="8" required placeholder="Create strong new password" />
      </div>
      <button class="btn btn-primary btn-block" type="submit">Update Password</button>
    </form>
  `);
  document.getElementById("close-modal-btn").addEventListener("click", closeModal);
  document.getElementById("forgot-step1").addEventListener("submit", async (e) => {
    e.preventDefault();
    const email = String(new FormData(e.target).get("email") || "").trim();
    try {
      const r = await api("/api/auth/forgot-password", { method: "POST", body: JSON.stringify({ email }) });
      document.getElementById("reset-email-hidden").value = email;
      document.getElementById("forgot-step1").classList.add("hidden");
      document.getElementById("forgot-step2").classList.remove("hidden");
      toast(r.dev_code ? `Dev Reset Code: ${r.dev_code}` : "Check your email for the 6-digit code!", "success");
    } catch (err) {
      toast(err.message, "error");
    }
  });
  document.getElementById("forgot-step2").addEventListener("submit", async (e) => {
    e.preventDefault();
    const payload = Object.fromEntries(new FormData(e.target));
    try {
      await api("/api/auth/reset-password", { method: "POST", body: JSON.stringify(payload) });
      toast("Password updated! Sign in with your new password.", "success");
      openAuthModal("login");
    } catch (err) {
      toast(err.message, "error");
    }
  });
}

/* Monthly Seller Pass Modal (Supports Free First Month Launch Promo!) */
function openSellerPassModal() {
  if (!state.user) {
    openAuthModal("login");
    return;
  }
  const active = state.user.seller_pass_active;
  const freePromo = Boolean(state.meta?.free_launch_month) && !state.user.free_promo_claimed;
  openModal(`
    <div class="modal-header">
      <h2 class="modal-title">${freePromo ? "🎉 Free Launch Month Seller Pass" : "OAU Monthly Seller Pass ✨"}</h2>
      <button class="icon-close" id="close-modal-btn" type="button">✕</button>
    </div>

    <div class="wallet-card" style="margin-bottom:14px;">
      <div class="wallet-label">${freePromo ? "LAUNCH PROMO · FIRST MONTH FREE" : active ? `ACTIVE · ${state.user.seller_pass_days_left} DAYS LEFT` : "UNLOCK UNLIMITED SELLING"}</div>
      <div class="wallet-amount">${freePromo ? `₦0 <span style="font-size:15px;font-weight:600;opacity:0.85;">first month (then ₦1,000/mo)</span>` : `₦1,000 <span style="font-size:15px;font-weight:600;opacity:0.85;">/ month</span>`}</div>
      <div style="font-size:13px;color:#e2e8f0;display:flex;flex-direction:column;gap:6px;">
        <span>✓ Unlimited marketplace items for 30 days (Top 10 referrers get 60 days!)</span>
        <span>✓ 0% sales commission — keep 100% of every sale</span>
        <span>✓ Gold Verified OAU Seller badge on all your items</span>
        <span>✓ Instant Naira payouts once buyer confirms QR</span>
      </div>
    </div>

    <div class="safe-box">
      Your Wallet Balance: <strong class="ui-money">${formatNaira(state.user.wallet_balance_ngn)}</strong> ·
      ${freePromo ? "Claim your Free Launch Month Pass now for ₦0!" : active ? "Renewing adds +30 extra days onto your current pass." : "Instant activation from your Naira wallet."}
    </div>

    <button class="btn btn-primary btn-block" id="confirm-pass-btn" type="button">
      ${freePromo ? "Claim Free Launch Month Pass · ₦0" : active ? "Extend Seller Pass (+30 Days) · ₦1,000" : "Pay ₦1,000 & Unlock Selling Now"}
    </button>
  `);

  document.getElementById("close-modal-btn").addEventListener("click", closeModal);
  document.getElementById("confirm-pass-btn").addEventListener("click", async () => {
    try {
      const res = await api("/api/seller-pass/subscribe", { method: "POST" });
      state.user = res.user;
      toast(
        res.free_promo
          ? `🎉 ${res.days_granted || 30} days FREE Seller Pass activated!`
          : "₦1,000 Monthly Seller Pass active! Start listing unlimited items.",
        "success"
      );
      closeModal();
      await refreshAll();
    } catch (err) {
      toast(err.message, "error");
    }
  });
}

/* Open Dispute / Freeze Funds Modal */
function openDisputeModal(req) {
  const reasons = state.meta?.dispute_reasons || [
    { id: "item_not_as_described", label: "Item not as described / faulty" },
    { id: "no_show", label: "Classmate didn't show up at meetup" },
    { id: "late_return", label: "Borrowed item not returned on time" },
    { id: "other", label: "Other safety or payment issue" },
  ];
  openModal(`
    <div class="modal-header">
      <h2 class="modal-title">🚨 Freeze Funds &amp; Report Issue</h2>
      <button class="icon-close" id="close-modal-btn" type="button">✕</button>
    </div>

    <div class="dispute-banner" style="margin-top:0;">
      Opening a dispute immediately <strong>freezes all held Naira</strong> on <strong>${esc(req.title)}</strong> so nobody can withdraw or force payout until the Founder Admin reviews it.
    </div>

    <form id="dispute-form">
      <div class="field">
        <label>What went wrong?</label>
        <select class="select" name="reason">
          ${reasons.map((r) => `<option value="${esc(r.id)}">${esc(r.label)}</option>`).join("")}
        </select>
      </div>
      <div class="field">
        <label>Explain what happened (for Admin review)</label>
        <textarea class="textarea" name="details" rows="3" required minlength="6" placeholder="e.g. Met at Awo Gate, power bank didn't charge when tested..."></textarea>
      </div>
      <button class="btn btn-danger-soft btn-block" type="submit" style="background:#b42318;color:#fff;">
        Freeze Funds &amp; Submit Dispute
      </button>
    </form>
  `);

  document.getElementById("close-modal-btn").addEventListener("click", () => openRequestDetail(req.id));
  document.getElementById("dispute-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const payload = Object.fromEntries(new FormData(e.target));
    try {
      await api(`/api/requests/${req.id}/dispute`, {
        method: "POST",
        body: JSON.stringify(payload),
      });
      toast("Funds frozen! Dispute sent to Founder Admin.", "success");
      await refreshAll();
      await openRequestDetail(req.id);
    } catch (err) {
      toast(err.message, "error");
    }
  });
}

/* Founder Admin Console (Admin-Only: Revenue, Disputes, Waitlist CSV, Top Referrers) */
async function openAdminConsole(activeSection = "revenue", winnersOnly = false) {
  if (!state.user?.is_admin) {
    toast("Founder Admin sign-in required.", "error");
    return;
  }
  try {
    const [rev, wl, disp] = await Promise.all([
      api("/api/revenue"),
      api("/api/waitlist/list"),
      api("/api/admin/disputes"),
    ]);
    const entries = wl.entries || [];
    const summary = wl.summary || {};
    const disputes = disp.disputes || [];

    const rankedReferrers = [...entries]
      .sort((a, b) => (b.referral_count - a.referral_count) || (a.id - b.id))
      .filter((w) => (winnersOnly ? w.referral_count >= 3 : w.referral_count > 0));
    const winnersCount = summary.winners_count ?? entries.filter((w) => w.referral_count >= 3).length;
    const isPg = (rev.database_engine || summary.database_engine) === "postgresql";
    const isProd = Boolean(rev.production_mode ?? summary.production_mode);

    const toWaLink = (phone, name, refs) => {
      const digits = String(phone || "").replace(/\D/g, "");
      const intl = digits.startsWith("0") ? "234" + digits.slice(1) : digits;
      const msg = refs >= 3
        ? `Hi ${name}! Congrats from QuadDrop OAU — you referred ${refs} friends and unlocked your 1st Month Seller Pass (₦1,000) FREE!`
        : `Hi ${name}! Thanks for joining the QuadDrop OAU waitlist.`;
      return `https://wa.me/${intl}?text=${encodeURIComponent(msg)}`;
    };

    openModal(`
      <div class="modal-header">
        <h2 class="modal-title">🛡️ Founder Admin Console</h2>
        <button class="icon-close" id="close-modal-btn" type="button">✕</button>
      </div>

      <div style="display:flex;flex-wrap:wrap;gap:6px;margin:-4px 0 12px;">
        <span style="font-size:11px;font-weight:800;padding:4px 10px;border-radius:999px;background:${isPg ? "#dcfce7" : "#fef3c7"};color:${isPg ? "#166534" : "#92400e"};">
          ${isPg ? "🟢 Permanent Cloud Postgres" : "⚠️ Temporary SQLite"}
        </span>
        <span style="font-size:11px;font-weight:800;padding:4px 10px;border-radius:999px;background:${isProd ? "#dbeafe" : "#f1f5f9"};color:${isProd ? "#1e40af" : "#475569"};">
          ${isProd ? "🔒 Production Mode" : "🧪 Demo/Dev Mode"}
        </span>
      </div>

      <div class="segmented" style="grid-template-columns:repeat(4,1fr);">
        <button class="seg-btn ${activeSection === "revenue" ? "active" : ""}" data-adm-tab="revenue" type="button">₦ Rev</button>
        <button class="seg-btn ${activeSection === "waitlist" ? "active" : ""}" data-adm-tab="waitlist" type="button">📋 List (${entries.length})</button>
        <button class="seg-btn ${activeSection === "referrers" ? "active" : ""}" data-adm-tab="referrers" type="button">🏆 Refs (${winnersCount})</button>
        <button class="seg-btn ${activeSection === "disputes" ? "active" : ""}" data-adm-tab="disputes" type="button">🚨 (${rev.open_disputes})</button>
      </div>

      <div class="${activeSection === "revenue" ? "" : "hidden"}">
        <div class="wallet-card" style="margin-bottom:14px;">
          <div class="wallet-label">TOTAL QUADDROP OAU PLATFORM REVENUE</div>
          <div class="wallet-amount">${formatNaira(rev.total_revenue_ngn)}</div>
          <div class="wallet-mini-stats" style="margin-bottom:0;">
            <div class="wallet-mini-box">
              <span>Seller Passes (₦1k/mo)</span>
              <strong>${formatNaira(rev.seller_pass_revenue_ngn)} (${rev.active_sellers})</strong>
            </div>
            <div class="wallet-mini-box">
              <span>Buyer Fees (₦50/order)</span>
              <strong>${formatNaira(rev.buyer_fee_revenue_ngn)} (${rev.paid_orders})</strong>
            </div>
          </div>
        </div>
        <div class="tx-list">
          ${
            rev.recent.length
              ? rev.recent
                  .map(
                    (r) => `
                <div class="tx-item">
                  <div>
                    <div class="tx-note">${esc(r.note)}</div>
                    <div class="tx-sub">${r.source_type === "seller_pass" ? "Monthly Seller Subscription" : "Buyer Safe-Buy Fee"} · ${formatTimeAgo(r.created_at)}</div>
                  </div>
                  <div class="tx-amt pos">+${formatNaira(r.amount_ngn)}</div>
                </div>`
                  )
                  .join("")
              : `<div class="empty-state"><p>No revenue recorded yet.</p></div>`
          }
        </div>
      </div>

      <div class="${activeSection === "disputes" ? "" : "hidden"}">
        ${
          disputes.length
            ? disputes
                .map(
                  (d) => `
              <div class="admin-dispute-card">
                <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;">
                  <strong style="font-size:14px;color:#0b1530;">#${d.id} · ${esc(d.req_title)}</strong>
                  <span class="status-pill ${d.status === "open" ? "disputed" : "completed"}">${esc(d.status.replace("_", " "))}</span>
                </div>
                <div style="font-size:12px;color:#3b4b70;margin-bottom:4px;">
                  Opened by <strong>${esc(d.opened_by_name)}</strong> (${esc(d.reason)}) · Held: <strong class="ui-money">${formatNaira(d.price_ngn + d.deposit_ngn + d.buyer_fee_ngn)}</strong>
                </div>
                <div style="font-size:12.5px;background:#f7f9fc;padding:8px 10px;border-radius:10px;margin-bottom:8px;">"${esc(d.details)}"</div>
                ${
                  d.status === "open"
                    ? `<div style="display:flex;flex-wrap:wrap;gap:6px;">
                         <button class="btn btn-sm btn-primary" data-resolve-id="${d.id}" data-action="refund" type="button">Refund Payer</button>
                         <button class="btn btn-sm btn-navy" data-resolve-id="${d.id}" data-action="release" type="button">Release to Seller</button>
                         ${d.deposit_ngn > 0 ? `<button class="btn btn-sm btn-danger-soft" data-resolve-id="${d.id}" data-action="forfeit_deposit" type="button">Award Deposit to Lender</button>` : ""}
                       </div>`
                    : `<div style="font-size:11.5px;color:#15803d;font-weight:700;">Resolved: ${esc(d.resolution_note)}</div>`
                }
              </div>`
                )
                .join("")
            : `<div class="empty-state"><div style="font-size:28px;">✅</div><h3>Zero open disputes</h3><p>All OAU campus transactions are running smoothly.</p></div>`
        }
      </div>

      <div class="${activeSection === "waitlist" ? "" : "hidden"}">
        <div style="display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:8px;margin:0 0 10px;">
          <strong style="font-size:14px;color:#0b1530;">${entries.length} OAU Waitlist Leads</strong>
          <div style="display:flex;gap:6px;">
            <a href="/api/waitlist/export.csv" download="quaddrop-oau-waitlist.csv" class="btn btn-primary btn-sm" style="text-decoration:none;">⬇ Download CSV</a>
            <button class="btn btn-soft btn-sm" id="copy-wl-csv" type="button">Copy CSV</button>
          </div>
        </div>
        <div class="tx-list" style="max-height:360px;overflow-y:auto;">
          ${
            entries.length
              ? entries
                  .map(
                    (w) => `
                <div class="tx-item">
                  <div>
                    <div class="tx-note">${esc(w.full_name)} <span class="oau-tag">${esc(w.role.toUpperCase())}</span></div>
                    <div class="tx-sub">${esc(w.hall)} · ${esc(w.email)} · ${esc(w.whatsapp)} · ${w.referral_count} refs</div>
                  </div>
                  <div style="text-align:right;flex-shrink:0;">
                    <div style="font-size:11px;font-weight:700;color:#153e90;">${esc(w.referral_code)}</div>
                    <a href="${toWaLink(w.whatsapp, w.full_name, w.referral_count)}" target="_blank" rel="noopener" style="font-size:11px;font-weight:700;color:#15803d;text-decoration:none;">WhatsApp ↗</a>
                  </div>
                </div>`
                  )
                  .join("")
              : `<div class="empty-state"><p>No waitlist leads yet.</p></div>`
          }
        </div>
      </div>

      <div class="${activeSection === "referrers" ? "" : "hidden"}">
        <div style="display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:8px;margin:0 0 10px;">
          <div>
            <strong style="font-size:14px;color:#0b1530;">🏆 Referral Leaderboard</strong>
            <div style="font-size:11.5px;color:#647496;">${winnersCount} student(s) unlocked Free Seller Pass (3+ invites)</div>
          </div>
          <button class="btn btn-sm ${winnersOnly ? "btn-primary" : "btn-soft"}" id="toggle-winners-btn" type="button">
            ${winnersOnly ? "Showing 3+ Winners ✓" : "Filter: 3+ Winners"}
          </button>
        </div>
        <div class="tx-list" style="max-height:360px;overflow-y:auto;">
          ${
            rankedReferrers.length
              ? rankedReferrers
                  .map((w, idx) => {
                    const medal = idx === 0 ? "🥇" : idx === 1 ? "🥈" : idx === 2 ? "🥉" : `#${idx + 1}`;
                    return `
                <div class="tx-item">
                  <div>
                    <div class="tx-note">${medal} ${esc(w.full_name)} ${w.referral_count >= 3 ? `<span class="oau-tag" style="background:#dcfce7;color:#166534;">🎁 FREE PASS</span>` : ""}</div>
                    <div class="tx-sub">${esc(w.hall)} · ${esc(w.whatsapp)} · ${esc(w.email)}</div>
                  </div>
                  <div style="text-align:right;flex-shrink:0;">
                    <div class="tx-amt pos">${w.referral_count} ${w.referral_count === 1 ? "ref" : "refs"}</div>
                    <a href="${toWaLink(w.whatsapp, w.full_name, w.referral_count)}" target="_blank" rel="noopener" style="font-size:11px;font-weight:700;color:#15803d;text-decoration:none;">DM Winner ↗</a>
                  </div>
                </div>`;
                  })
                  .join("")
              : `<div class="empty-state"><p>${winnersOnly ? "No students have reached 3+ referrals yet." : "No referrals tracked yet."}</p></div>`
          }
        </div>
      </div>
    `);

    document.getElementById("close-modal-btn").addEventListener("click", closeModal);
    document.querySelectorAll("[data-adm-tab]").forEach((btn) => {
      btn.addEventListener("click", () => openAdminConsole(btn.dataset.admTab, winnersOnly));
    });
    const toggleWin = document.getElementById("toggle-winners-btn");
    if (toggleWin) {
      toggleWin.addEventListener("click", () => openAdminConsole("referrers", !winnersOnly));
    }
    document.querySelectorAll("[data-resolve-id]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        try {
          await api(`/api/admin/disputes/${btn.dataset.resolveId}/resolve`, {
            method: "POST",
            body: JSON.stringify({ action: btn.dataset.action, resolution_note: "Resolved by Founder Admin" }),
          });
          toast("Dispute resolved & funds settled!", "success");
          await refreshAll();
          openAdminConsole("disputes");
        } catch (err) {
          toast(err.message, "error");
        }
      });
    });
    const csvBtn = document.getElementById("copy-wl-csv");
    if (csvBtn) {
      csvBtn.addEventListener("click", () => {
        const header = "Name,Email,WhatsApp,Hall,Role,ReferralCode,ReferredBy,Referrals,FreePassUnlocked";
        const rows = entries.map((w) =>
          [w.full_name, w.email, w.whatsapp, w.hall, w.role, w.referral_code, w.referred_by, w.referral_count, w.referral_count >= 3 ? "YES" : "NO"]
            .map((v) => `"${String(v ?? "").replace(/"/g, '""')}"`)
            .join(",")
        );
        navigator.clipboard?.writeText([header, ...rows].join("\n")).catch(() => {});
        toast(`Copied ${entries.length} OAU waitlist leads as CSV!`, "success");
      });
    }
  } catch (err) {
    toast(err.message, "error");
  }
}

/* Bootstrapping */
async function init() {
  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("/sw.js").catch(() => {});
  }

  const urlParams = new URLSearchParams(window.location.search);
  const initialType = urlParams.get("type");
  const initialCat = urlParams.get("category");
  const initialBuilding = urlParams.get("building");
  if (initialType && ["market", "rental", "favor"].includes(initialType)) {
    state.filters.type = initialType;
  }
  if (initialCat) state.filters.category = initialCat;
  if (initialBuilding) state.filters.building = initialBuilding;

  document.querySelectorAll(".nav-item").forEach((btn) => {
    btn.addEventListener("click", () => setTab(btn.dataset.tab));
  });

  document.getElementById("open-post-btn").addEventListener("click", () => openPostModal(state.filters.type));
  const railRevBtn = document.getElementById("rail-revenue-btn");
  if (railRevBtn) railRevBtn.addEventListener("click", () => openAdminConsole("revenue"));
  const railFounderLogin = document.getElementById("rail-founder-login");
  if (railFounderLogin) railFounderLogin.addEventListener("click", () => openAuthModal("login"));
  document.getElementById("header-wallet-btn").addEventListener("click", () => {
    if (!state.user) openAuthModal("login");
    else setTab("wallet");
  });

  document.getElementById("modal-backdrop").addEventListener("click", (e) => {
    if (e.target.id === "modal-backdrop") closeModal();
  });

  try {
    await Promise.all([loadMeta(), loadMe()]);
    const isAdminRoute = window.location.pathname === "/admin";
    if (state.meta?.waitlist_only && !isAdminRoute && !state.user?.is_admin) {
      window.location.replace("/waitlist");
      return;
    }
    if (state.meta?.waitlist_only && isAdminRoute) {
      const container = document.getElementById("app-content");
      if (container) {
        container.innerHTML = `
          <div class="empty-state" style="margin-top:24px;">
            <div style="font-size:40px;">🛡️</div>
            <h2>QuadDrop OAU Founder Admin</h2>
            <p>Marketplace is currently in <strong>Waitlist-Only Pre-Launch Mode</strong>. Only you can access the Waitlist CSV, Top Referrers &amp; Revenue dashboard here.</p>
            <div style="display:flex;flex-wrap:wrap;gap:10px;justify-content:center;margin-top:14px;">
              <button class="btn btn-primary" id="admin-portal-open" type="button">${state.user?.is_admin ? "Open Admin Console" : "Founder Admin Sign In"}</button>
              <a href="/waitlist" class="btn btn-soft" style="text-decoration:none;">View Public Waitlist ↗</a>
            </div>
          </div>
        `;
        document.getElementById("admin-portal-open").addEventListener("click", () => {
          if (state.user?.is_admin) openAdminConsole("waitlist");
          else openAuthModal("login");
        });
      }
      if (state.user?.is_admin) {
        openAdminConsole("waitlist");
      } else {
        openAuthModal("login");
      }
      return;
    }
    await Promise.all([loadRadar(), loadMyRuns()]);
    const psRef = urlParams.get("paystack_ref") || urlParams.get("reference") || urlParams.get("trxref");
    if (psRef && state.user) {
      try {
        const vr = await api("/api/payments/paystack/verify", {
          method: "POST",
          body: JSON.stringify({ reference: psRef }),
        });
        if (vr.user) state.user = vr.user;
        toast(`✓ ${formatNaira(vr.amount_ngn)} credited to your wallet via Paystack!`, "success");
        state.activeTab = "wallet";
        await loadWallet();
      } catch (err) {
        toast(err.message, "error");
      }
      window.history.replaceState({}, "", window.location.pathname);
    }
    renderCurrentTab();
  } catch (err) {
    toast("Could not connect to QuadDrop OAU server.", "error");
  }

  state.countdownTimer = setInterval(() => {
    document.querySelectorAll("[data-expires]").forEach((el) => {
      el.textContent = formatCountdown(Number(el.dataset.expires));
    });
  }, 1000);

  state.pollTimer = setInterval(async () => {
    try {
      if (state.openRequestId) {
        const activeInput = document.activeElement;
        const isTyping = activeInput && (activeInput.tagName === "INPUT" || activeInput.tagName === "TEXTAREA");
        if (!isTyping) await openRequestDetail(state.openRequestId, true);
      } else if (state.activeTab === "radar") {
        const activeInput = document.activeElement;
        if (!activeInput || activeInput.id !== "radar-search") {
          await loadRadar();
          renderMarketAndSideView(document.getElementById("app-content"));
        }
      }
    } catch (_) {}
  }, 6000);
}

init();
