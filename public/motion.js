/* QuadDrop motion layer. The page works without it.
 *
 * Several effects here are plain-JS adaptations of React Bits components
 * (DotGrid, ScrollVelocity, ClickSpark, CountUp, Magnet, TiltedCard,
 * VariableProximity, SplitText, BounceCards). https://reactbits.dev
 *
 * React Bits is MIT + Commons Clause, Copyright (c) 2026 David Haz.
 * Permission is granted, free of charge, to use, copy, modify, merge, publish
 * and distribute the Software as part of an application, website, or product,
 * provided this copyright and permission notice is included. The components may
 * not be sold, sublicensed or redistributed on their own, in a bundle, or as a
 * ported version. The Software is provided "as is", without warranty of any kind.
 * Full text: https://github.com/DavidHDev/react-bits/blob/main/LICENSE.md
 */
(() => {
  const calm = matchMedia("(prefers-reduced-motion: reduce)");
  if (calm.matches) return;
  const mouse = matchMedia("(hover: hover) and (pointer: fine)").matches;
  const all = (sel) => [...document.querySelectorAll(sel)];
  const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
  const EASE_OUT = "cubic-bezier(0.23, 1, 0.32, 1)";
  document.documentElement.classList.add("motion");

  /* Run fn(dt) each frame until it returns false. wake() restarts it. */
  const loop = (fn) => {
    let raf = 0, last = 0;
    const frame = (now) => {
      const dt = Math.min(0.032, (now - last) / 1000 || 0.016);
      last = now;
      raf = fn(dt, now) === false ? 0 : requestAnimationFrame(frame);
    };
    return () => { if (!raf) { last = performance.now(); raf = requestAnimationFrame(frame); } };
  };
  const whileVisible = (el, fn) => new IntersectionObserver((es) => fn(es[es.length - 1].isIntersecting)).observe(el);

  /* ---- First time on screen ---- */
  all("main h2").forEach((h) => {
    if (h.children.length) return;
    const words = h.textContent.trim().split(/\s+/);
    h.replaceChildren(...words.flatMap((w, i) => {
      const s = document.createElement("span");
      s.className = "w"; s.textContent = w; s.style.setProperty("--i", i);
      return i ? [" ", s] : [s];
    }));
  });
  const seen = new IntersectionObserver((es) => es.forEach((e) => {
    if (!e.isIntersecting) return;
    seen.unobserve(e.target);
    e.target.classList.add(e.target.matches(".tabs") ? "seen" : "in");
    if (e.target.matches(".tabs")) e.target.closest(".board").classList.add("rank-in");
    if (e.target.dataset.count) countUp(e.target);
  }), { rootMargin: "0px 0px -12% 0px" });
  all("main h2, .shelves li, .menus, .tabs, [data-count]").forEach((el) => seen.observe(el));

  /* ---- CountUp ---- */
  function countUp(el) {
    const to = Number(el.dataset.count), t0 = performance.now(), ms = 900;
    loop((_, now) => {
      const p = clamp((now - t0) / ms, 0, 1);
      el.textContent = Math.round(to * (1 - Math.pow(1 - p, 4))).toLocaleString("en-NG");
      return p < 1;
    })();
  }

  /* ---- Woven threads in the hero: they part around the pointer and ripple on a tap ---- */
  (() => {
    const canvas = document.querySelector(".threads");
    if (!canvas) return;
    const hero = canvas.parentElement, ctx = canvas.getContext("2d");
    const CELL = 32, REACH = 150, OMEGA = 11, ZETA = 0.42;
    let W = 0, H = 0, cols = 0, n = 0, ox, oy, vx, vy, visible = true;
    const p = { x: -999, y: -999, on: 0, want: 0 }, waves = [];

    const size = () => {
      const r = hero.getBoundingClientRect(), dpr = Math.min(devicePixelRatio || 1, 2);
      W = r.width; H = r.height;
      canvas.width = W * dpr; canvas.height = H * dpr;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      cols = Math.ceil(W / CELL) + 1;
      n = cols * (Math.ceil(H / CELL) + 1);
      [ox, oy, vx, vy] = [0, 0, 0, 0].map(() => new Float32Array(n));
      wake();
    };
    const draw = (dt, now) => {
      if (!visible) return false;
      p.on += (p.want - p.on) * (1 - Math.exp(-dt * 9));
      let busy = Math.abs(p.want - p.on) > 0.01 || waves.length > 0;
      for (let i = waves.length; i--;) if ((now - waves[i].t) / 1000 * 620 > waves[i].far + 200) waves.splice(i, 1);
      ctx.clearRect(0, 0, W, H);
      ctx.lineCap = "round"; ctx.lineWidth = 3.5;
      for (let i = 0; i < n; i++) {
        const cx = i % cols, cy = (i / cols) | 0, x = cx * CELL, y = cy * CELL;
        let tx = 0, ty = 0, lit = 0;
        const dx = x - p.x, dy = y - p.y, d = Math.hypot(dx, dy) || 1;
        if (d < REACH) { const k = (1 - d / REACH) ** 2 * p.on; tx = dx / d * k * 26; ty = dy / d * k * 26; lit = k; }
        for (const w of waves) {
          const wx = x - w.x, wy = y - w.y, wd = Math.hypot(wx, wy) || 1;
          const u = (wd - (now - w.t) / 1000 * 620) / 60, k = Math.exp(-u * u) * clamp(1 - wd / w.far, 0, 1);
          tx += wx / wd * k * 16; ty += wy / wd * k * 16; lit = Math.max(lit, k * 0.9);
        }
        vx[i] += ((tx - ox[i]) * OMEGA * OMEGA - 2 * ZETA * OMEGA * vx[i]) * dt;
        vy[i] += ((ty - oy[i]) * OMEGA * OMEGA - 2 * ZETA * OMEGA * vy[i]) * dt;
        ox[i] += vx[i] * dt; oy[i] += vy[i] * dt;
        if (Math.abs(vx[i]) + Math.abs(vy[i]) > 1) busy = true;
        lit = clamp(lit + Math.hypot(ox[i], oy[i]) / 60, 0, 1);
        const px = x + ox[i], py = y + oy[i], len = 6 + lit * 3;
        ctx.strokeStyle = `rgba(${lit > 0.02 ? `255,${Math.round(255 - 65 * lit)},${Math.round(255 - 229 * lit)}` : "255,255,255"},${0.045 + lit * 0.8})`;
        ctx.beginPath();
        if ((cx + cy) % 2) { ctx.moveTo(px - len, py); ctx.lineTo(px + len, py); }
        else { ctx.moveTo(px, py - len); ctx.lineTo(px, py + len); }
        ctx.stroke();
      }
      return busy;
    };
    const wake = loop(draw);
    const ripple = (x, y, far) => { waves.push({ x, y, far, t: performance.now() }); if (waves.length > 4) waves.shift(); wake(); };
    const at = (e) => { const r = hero.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };

    size();
    new ResizeObserver(() => { const r = hero.getBoundingClientRect(); if (Math.abs(r.width - W) > 1 || Math.abs(r.height - H) > 1) size(); }).observe(hero);
    whileVisible(hero, (v) => { visible = v; if (v) wake(); });
    if (mouse) {
      hero.addEventListener("pointermove", (e) => { [p.x, p.y] = at(e); p.want = 1; wake(); }, { passive: true });
      hero.addEventListener("pointerleave", () => { p.want = 0; wake(); });
    }
    hero.addEventListener("click", (e) => { if (e.detail) ripple(...at(e), 460); });
    /* one wave outwards from the people as they arrive */
    setTimeout(() => ripple(W * (W > 900 ? 0.74 : 0.5), H * 0.62, Math.max(W, H) * 0.95), 420);
  })();

  /* ---- Halls strip: scroll pushes it, friction stops it ---- */
  (() => {
    const run = document.querySelector(".halls-run");
    if (!run) return;
    let x = 0, v = 90, lastY = scrollY, visible = false, w = 0;
    const measure = () => { w = run.firstElementChild.getBoundingClientRect().width; };
    measure(); document.fonts?.ready.then(measure); addEventListener("resize", measure, { passive: true });
    const wake = loop((dt) => {
      if (!visible || !w) return false;
      v *= Math.exp(-dt * 1.5);
      x = ((x - v * dt) % w - w) % w;
      run.style.transform = `translate3d(${x}px,0,0)`;
      return Math.abs(v) > 3;
    });
    whileVisible(run, (on) => { visible = on; if (on) wake(); });
    addEventListener("scroll", () => {
      const dy = scrollY - lastY; lastY = scrollY;
      if (!visible) return;
      v = clamp(v + dy * 1.6, -900, 900); wake();
    }, { passive: true });
  })();

  /* ---- Pick an item up off the shelf; it swings back. On touch, a tap makes it hop. ---- */
  all(".stand img").forEach((img) => {
    img.draggable = false;
    let x = 0, y = 0, vx = 0, vy = 0, held = null;
    const paint = () => { img.style.transform = x || y ? `translate(${x}px,${y}px) rotate(${clamp(x / 9, -16, 16)}deg)` : ""; };
    const wake = loop((dt) => {
      if (held) return false;
      vx += (-260 * x - 15 * vx) * dt; vy += (-260 * y - 15 * vy) * dt;
      x += vx * dt; y += vy * dt;
      const done = Math.hypot(x, y) < 0.3 && Math.hypot(vx, vy) < 6;
      if (done) x = y = vx = vy = 0;
      paint();
      return !done;
    });
    if (!mouse) return img.addEventListener("click", () => { vy = -620; vx = (Math.random() - 0.5) * 160; wake(); });
    img.addEventListener("pointerdown", (e) => {
      if (e.button || held) return;
      held = { id: e.pointerId, sx: e.clientX - x, sy: e.clientY - y, t: e.timeStamp };
      vx = vy = 0; img.setPointerCapture(e.pointerId); img.classList.add("held");
    });
    img.addEventListener("pointermove", (e) => {
      if (!held || e.pointerId !== held.id) return;
      const dt = Math.max(1, e.timeStamp - held.t) / 1000, nx = e.clientX - held.sx, ny = e.clientY - held.sy;
      vx = vx * 0.6 + (nx - x) / dt * 0.4; vy = vy * 0.6 + (ny - y) / dt * 0.4;
      held.t = e.timeStamp; x = nx; y = Math.min(ny, 24); paint();
    });
    const drop = (e) => { if (!held || e.pointerId !== held.id) return; held = null; img.classList.remove("held"); vx = clamp(vx, -2500, 2500); vy = clamp(vy, -2500, 2500); wake(); };
    img.addEventListener("pointerup", drop);
    img.addEventListener("pointercancel", drop);
  });

  /* ---- ClickSpark: short threads fly off the gold buttons ---- */
  const bit = (css, frames, opts) => {
    const b = document.createElement("i");
    b.className = "bit"; b.style.cssText = css; b.setAttribute("aria-hidden", "true");
    document.body.append(b);
    b.animate(frames, { fill: "both", ...opts }).finished.finally(() => b.remove());
  };
  const spark = (x, y, count = 9, reach = 46) => {
    const cols = ["#ffbe1a", "#e4432d", "#ffffff", "#1f45c4"];
    for (let i = 0; i < count; i++) {
      const a = (i / count) * 360 + 10, r = reach * (0.8 + Math.random() * 0.4);
      const at = (d, s) => `translate(${x}px,${y}px) rotate(${a}deg) translateX(${d}px) scaleX(${s})`;
      bit(`width:14px;height:4px;margin:-2px 0 0;border-radius:2px;transform-origin:0 50%;background:${cols[i % 4]}`,
        [{ transform: at(12, 1) }, { transform: at(r, 0.1) }], { duration: 420, easing: EASE_OUT });
    }
  };
  document.addEventListener("click", (e) => {
    const btn = e.detail && e.target.closest?.(".btn:not(.btn-line, .hold)");
    if (btn) spark(e.clientX, e.clientY);
  });
  document.addEventListener("qd:spark", (e) => {
    const r = e.target.getBoundingClientRect();
    spark(r.left + r.width / 2, r.top + r.height / 2, 14, 74);
  });
  /* Joining: the logo's loose pane, many times over */
  document.addEventListener("qd:drop", (e) => {
    const r = e.target.getBoundingClientRect(), cols = ["#ffbe1a", "#ffbe1a", "#e4432d", "#1f45c4", "#12246b"];
    for (let i = 0; i < 26; i++) {
      const s = 10 + Math.random() * 14, x = r.left + Math.random() * r.width, y = clamp(r.top, 0, innerHeight), dx = (Math.random() - 0.5) * 160, up = 60 + Math.random() * 130, turn = (Math.random() - 0.5) * 700;
      bit(`width:${s}px;height:${s}px;border-radius:0 0 ${s / 4}px 0;background:${cols[i % 5]}`, [
        { transform: `translate(${x}px,${y}px) rotate(0deg)`, easing: "cubic-bezier(0.2,0.7,0.4,1)" },
        { transform: `translate(${x + dx * 0.4}px,${y - up}px) rotate(${turn * 0.35}deg)`, offset: 0.3, easing: "cubic-bezier(0.5,0,0.9,0.6)" },
        { transform: `translate(${x + dx}px,${innerHeight + 40}px) rotate(${turn}deg)` },
      ], { duration: 1300 + Math.random() * 500, delay: Math.random() * 140 });
    }
  });

  if (!mouse) return;

  /* ---- Magnet: the hero button leans towards the pointer ---- */
  all(".magnet").forEach((el) => {
    let x = 0, y = 0, tx = 0, ty = 0;
    const wake = loop((dt) => {
      const k = 1 - Math.exp(-dt * 12);
      x += (tx - x) * k; y += (ty - y) * k;
      const done = Math.hypot(tx - x, ty - y) < 0.1;
      el.style.translate = done && !tx && !ty ? "" : `${x.toFixed(2)}px ${y.toFixed(2)}px`;
      return !done;
    });
    el.closest("section").addEventListener("pointermove", (e) => {
      const r = el.getBoundingClientRect(), dx = e.clientX - (r.left - x + r.width / 2), dy = e.clientY - (r.top - y + r.height / 2);
      const near = Math.abs(dx) < r.width / 2 + 60 && Math.abs(dy) < r.height / 2 + 60;
      const [nx, ny] = near ? [dx * 0.16, dy * 0.22] : [0, 0];
      if (nx !== tx || ny !== ty) { tx = nx; ty = ny; wake(); }
    }, { passive: true });
    el.closest("section").addEventListener("pointerleave", () => { tx = ty = 0; wake(); });
  });

  /* ---- TiltedCard: the video tips towards the pointer until you play it ---- */
  all(".film video").forEach((el) => {
    let x = 0, y = 0, tx = 0, ty = 0;
    const wake = loop((dt) => {
      const k = 1 - Math.exp(-dt * 10);
      x += (tx - x) * k; y += (ty - y) * k;
      const done = Math.hypot(tx - x, ty - y) < 0.02;
      el.style.transform = done && !tx && !ty ? "" : `perspective(900px) rotateX(${x}deg) rotateY(${y}deg)`;
      return !done;
    });
    const flat = () => { tx = ty = 0; wake(); };
    el.addEventListener("pointermove", (e) => {
      if (!el.paused) return;
      const box = el.parentElement.getBoundingClientRect();
      ty = clamp((e.clientX - box.left) / el.offsetWidth - 0.5, -0.5, 0.5) * 13;
      tx = clamp((e.clientY - box.top) / el.offsetHeight - 0.5, -0.5, 0.5) * -10;
      wake();
    }, { passive: true });
    el.addEventListener("pointerleave", flat);
    el.addEventListener("play", flat);
  });

  /* ---- VariableProximity: footer letters widen under the pointer ---- */
  all(".wordmark").forEach((el) => {
    const letters = [...el.textContent].map((c) => { const s = document.createElement("span"); s.textContent = c; return s; });
    el.replaceChildren(...letters);
    const now = letters.map(() => 0), want = letters.map(() => 0);
    let mids = [];
    const measure = () => { mids = letters.map((l) => { const r = l.getBoundingClientRect(); return (r.left + r.right) / 2; }); };
    const wake = loop((dt) => {
      const k = 1 - Math.exp(-dt * 9); let busy = false;
      letters.forEach((l, i) => {
        now[i] += (want[i] - now[i]) * k;
        if (Math.abs(want[i] - now[i]) > 0.004) busy = true; else now[i] = want[i];
        l.style.fontVariationSettings = now[i] ? `"wdth" ${(62 + 30 * now[i]).toFixed(1)}, "wght" ${(900 - 260 * now[i]).toFixed(0)}` : "";
      });
      return busy;
    });
    el.addEventListener("pointerenter", () => { if (now.every((v) => !v)) measure(); });
    el.addEventListener("pointermove", (e) => {
      const reach = innerWidth * 0.2;
      mids.forEach((m, i) => { want[i] = clamp(1 - Math.abs(e.clientX - m) / reach, 0, 1) ** 1.4; });
      wake();
    }, { passive: true });
    el.addEventListener("pointerleave", () => { want.fill(0); wake(); });
  });
})();
