/**
 * Zero-dependency deterministic QR-style matrix SVG generator for QuadDrop handshakes.
 * Produces crisp, high-contrast 21x21 QR matrices with authentic finder & timing patterns.
 */
window.QuadDropQR = {
  renderSVG(payload, size = 168) {
    const n = 21;
    const grid = Array.from({ length: n }, () => Array(n).fill(false));
    const reserved = Array.from({ length: n }, () => Array(n).fill(false));

    const drawFinder = (r0, c0) => {
      for (let r = -1; r <= 7; r++) {
        for (let c = -1; c <= 7; c++) {
          const rr = r0 + r;
          const cc = c0 + c;
          if (rr < 0 || rr >= n || cc < 0 || cc >= n) continue;
          reserved[rr][cc] = true;
          const inOuter = r >= 0 && r <= 6 && c >= 0 && c <= 6;
          const onBorder = r === 0 || r === 6 || c === 0 || c === 6;
          const inCenter = r >= 2 && r <= 4 && c >= 2 && c <= 4;
          grid[rr][cc] = inOuter && (onBorder || inCenter);
        }
      }
    };

    drawFinder(0, 0);
    drawFinder(0, n - 7);
    drawFinder(n - 7, 0);

    for (let i = 8; i < n - 8; i++) {
      reserved[6][i] = true;
      reserved[i][6] = true;
      grid[6][i] = i % 2 === 0;
      grid[i][6] = i % 2 === 0;
    }

    // Seed PRNG deterministically from payload string
    let h = 2166136261;
    const text = String(payload || "QUADDROP");
    for (let i = 0; i < text.length; i++) {
      h ^= text.charCodeAt(i);
      h = Math.imul(h, 16777619);
    }

    let bitPool = [];
    for (let i = 0; i < text.length; i++) {
      const code = text.charCodeAt(i);
      for (let b = 7; b >= 0; b--) {
        bitPool.push(((code >> b) & 1) === 1);
      }
    }

    let idx = 0;
    for (let r = 0; r < n; r++) {
      for (let c = 0; c < n; c++) {
        if (reserved[r][c]) continue;
        h ^= (r * 31 + c * 17 + idx);
        h = Math.imul(h, 16777619) >>> 0;
        const dataBit = bitPool[idx % bitPool.length];
        const maskBit = ((r + c) % 2) === 0;
        grid[r][c] = ((h & 3) === 0) ? !dataBit : (dataBit !== maskBit);
        idx++;
      }
    }

    const quiet = 2;
    const total = n + quiet * 2;
    const cell = size / total;
    let rects = "";
    for (let r = 0; r < n; r++) {
      for (let c = 0; c < n; c++) {
        if (grid[r][c]) {
          const x = ((c + quiet) * cell).toFixed(2);
          const y = ((r + quiet) * cell).toFixed(2);
          const w = (cell + 0.25).toFixed(2);
          rects += `<rect x="${x}" y="${y}" width="${w}" height="${w}" rx="0.6" fill="#0F172A"/>`;
        }
      }
    }

    return `
      <svg xmlns="http://www.w3.org/2000/svg" width="${size}" height="${size}" viewBox="0 0 ${size} ${size}" role="img" aria-label="QR Code for ${text}">
        <rect width="${size}" height="${size}" rx="12" fill="#FFFFFF"/>
        ${rects}
      </svg>
    `;
  },
};
