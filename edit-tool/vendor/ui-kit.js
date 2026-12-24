/* ui-kit.js: SVG drawing helpers for the clean UI motion templates (text scenes whose code calls UI.*).
   The editor preview and the export renderer both load it, so a template looks the same in both. Units are the scene's own (its "// Size:" header). */
(function () {
  const NS = "http://www.w3.org/2000/svg", FONT = "Inter, 'Segoe UI', system-ui, sans-serif";
  let uid = 0;
  const UI = window.UI = {
    FONT,
    el(p, tag, a = {}, txt) {
      const n = document.createElementNS(NS, tag);
      for (const k in a) if (a[k] != null) n.setAttribute(k, a[k]);
      if (txt != null) n.textContent = txt;
      if (p) p.appendChild(n);
      return n;
    },
    id(p = "u") { return "ui" + p + ++uid; },
    // The scene's drawing group plus its own filters (soft shadow), made once per scene.
    stage(host) {
      const g = host.querySelector(".main-group"), svg = g.ownerSVGElement, defs = UI.el(null, "defs"), sh = UI.id("sh"), sm = UI.id("sm");
      svg.insertBefore(defs, svg.firstChild);
      defs.innerHTML = `<filter id="${sh}" x="-40%" y="-40%" width="180%" height="190%"><feDropShadow dx="0" dy="22" stdDeviation="26" flood-color="#0b1a33" flood-opacity=".18"/></filter>`
        + `<filter id="${sm}" x="-40%" y="-40%" width="180%" height="190%"><feDropShadow dx="0" dy="6" stdDeviation="8" flood-color="#0b1a33" flood-opacity=".2"/></filter>`;
      return {g, svg, defs, shadow: `url(#${sh})`, small: `url(#${sm})`};
    },
    grad(ctx, stops, {x1 = 0, y1 = 0, x2 = 0, y2 = 1, radial = false} = {}) {
      const id = UI.id("g"), n = UI.el(ctx.defs, radial ? "radialGradient" : "linearGradient", radial ? {id, cx: .35, cy: .3, r: .75} : {id, x1, y1, x2, y2});
      stops.forEach(([o, c, op]) => UI.el(n, "stop", {offset: o, "stop-color": c, "stop-opacity": op ?? 1}));
      return `url(#${id})`;
    },
    blur(ctx) {  // a blur that a timeline can turn up and down: returns {url, node}
      const id = UI.id("b"), f = UI.el(ctx.defs, "filter", {id, x: "-20%", y: "-40%", width: "140%", height: "180%"}), node = UI.el(f, "feGaussianBlur", {stdDeviation: "0 0"});
      return {url: `url(#${id})`, node};
    },
    clip(ctx, draw) { const id = UI.id("c"), c = UI.el(ctx.defs, "clipPath", {id}); draw(c); return `url(#${id})`; },
    g(p, a = {}) { return UI.el(p, "g", a); },
    rect(p, x, y, w, h, r, fill, a = {}) { return UI.el(p, "rect", {x, y, width: w, height: h, rx: r, fill, ...a}); },
    circle(p, cx, cy, r, fill, a = {}) { return UI.el(p, "circle", {cx, cy, r, fill, ...a}); },
    path(p, d, a = {}) { return UI.el(p, "path", {d, fill: "none", ...a}); },
    text(p, s, x, y, {size = 40, weight = 600, fill = "#14161a", anchor = "start", ls = null, op = null} = {}) {
      return UI.el(p, "text", {x, y, "font-size": size, "font-weight": weight, fill, "text-anchor": anchor, "font-family": FONT, "letter-spacing": ls, opacity: op}, s);
    },
    // A white card with rounded corners and a soft shadow. Returns its group.
    card(p, ctx, x, y, w, h, {r = 48, fill = "#ffffff", stroke = "rgba(20,30,50,.06)"} = {}) {
      const g = UI.g(p); UI.rect(g, x, y, w, h, r, fill, {filter: ctx.shadow, stroke, "stroke-width": 2}); return g;
    },
    width(node, fallback) { try { return node.getComputedTextLength() || fallback; } catch (e) { return fallback; } },
    rand(seed = 7) { let s = seed % 2147483647 || 1; return () => (s = s * 16807 % 2147483647) / 2147483647; },
    // "+12,480%" -> its number and how to write it back with the same prefix, commas, decimals and suffix
    num(str) {
      const m = /^(\D*?)(-?[\d,]*\.?\d+)(.*)$/.exec(String(str).trim()) || ["", "", "0", ""];
      const body = m[2], dec = (body.split(".")[1] || "").length;
      return {pre: m[1], n: parseFloat(body.replace(/,/g, "")) || 0, suf: m[3], fmt: v => m[1] + (body.includes(",") ? v.toLocaleString("en-US", {minimumFractionDigits: dec, maximumFractionDigits: dec}) : v.toFixed(dec)) + m[3]};
    },
    // Counts a text node up to the number in `str` (keeps its prefix / suffix).
    count(tl, node, str, at, dur, {from = 0, ease = "power2.out"} = {}) {
      const f = UI.num(str), o = {v: from}; node.textContent = f.fmt(from);
      tl.to(o, {v: f.n, duration: dur, ease, onUpdate: () => { node.textContent = f.fmt(o.v); }}, at);
    },
    // A number that rolls like a mechanical counter, every digit on its own wheel; letters and commas stay still.
    // Returns {g, width, roll(tl, at, dur)}; the wheels start on 0.
    odometer(p, ctx, str, x, y, {size = 120, weight = 700, fill = "#14161a", anchor = "start", ls = -0.02} = {}) {
      const g = UI.g(p), chars = [...String(str)], lh = size * 1.18, bl = UI.blur(ctx);
      // each wheel is as wide as the digit it stops on, so the finished number is spaced like normal text
      const ws = chars.map(c => { const t = UI.text(g, c, 0, -9999, {size, weight}), w = UI.width(t, size * (c == "," || c == "." ? .26 : .6)); t.remove(); return w; });
      const sp = ls * size, total = ws.reduce((a, b) => a + b + sp, -sp), x0 = anchor == "middle" ? x - total / 2 : anchor == "end" ? x - total : x;
      const wheels = UI.g(g, {"clip-path": UI.clip(ctx, c => UI.rect(c, x0 - size, y - size * .98, total + size * 2, size * 1.3, 0, "#000")), filter: bl.url});
      const cols = []; let cx = x0, k = 0; const nd = chars.filter(c => /\d/.test(c)).length;
      chars.forEach((c, i) => {
        if (/\d/.test(c)) {
          const col = UI.g(wheels), turns = 1 + Math.floor(2 * k / Math.max(1, nd)), n = turns * 10 + +c;
          for (let j = 0; j <= n; j++) UI.text(col, String(j % 10), cx + ws[i] / 2, y + j * lh, {size, weight, fill, anchor: "middle"});
          cols.push({col, n, k: k++});
        } else UI.text(g, c, cx, y, {size, weight, fill});
        cx += ws[i] + sp;
      });
      return {g, width: total, x0, roll(tl, at = 0, dur = 1.6) {
        cols.forEach(({col, n, k}) => tl.fromTo(col, {y: 0}, {y: -n * lh, duration: dur * (.75 + .25 * k / Math.max(1, nd - 1)), ease: "power3.inOut"}, at));
        tl.fromTo(bl.node, {attr: {stdDeviation: "0 0"}}, {attr: {stdDeviation: `0 ${(size * .07).toFixed(1)}`}, duration: dur * .35, ease: "power1.in"}, at)
          .to(bl.node, {attr: {stdDeviation: "0 0"}, duration: dur * .45, ease: "power2.out"}, at + dur * .5);
      }};
    },
    // A round badge with a tick that draws itself: {g, tick}. draw(tl, tick, ...) animates it.
    check(p, cx, cy, r, fill, {stroke = "#ffffff", w = null} = {}) {
      const g = UI.g(p, {transform: `translate(${cx} ${cy})`}); UI.circle(g, 0, 0, r, fill);
      const tick = UI.path(g, `M${-r * .42} ${r * .02} L${-r * .12} ${r * .32} L${r * .44} ${-r * .3}`, {stroke, "stroke-width": w || r * .2, "stroke-linecap": "round", "stroke-linejoin": "round"});
      return {g, tick};
    },
    // Draws a stroke from its start to its end.
    draw(tl, path, at, dur, ease = "power2.inOut") {
      let n = 0; try { n = path.getTotalLength(); } catch (e) {}
      n = n || 3000; path.setAttribute("stroke-dasharray", `${n} ${n}`);
      tl.fromTo(path, {attr: {"stroke-dashoffset": n}}, {attr: {"stroke-dashoffset": 0}, duration: dur, ease}, at);
    },
    pop(tl, node, at, {from = .3, dur = .6, ease = "back.out(2.2)"} = {}) {
      tl.fromTo(node, {scale: from, opacity: 0, transformOrigin: "50% 50%"}, {scale: 1, opacity: 1, duration: dur, ease}, at);
    },
    // A mouse pointer, tip at (0,0) of its group.
    cursor(p, ctx) {
      const g = UI.g(p);
      UI.path(g, "M0 0 L0 46 L12 35 L20 54 L29 50 L21 32 L37 32 Z", {fill: "#111318", stroke: "#ffffff", "stroke-width": 4, "stroke-linejoin": "round", filter: ctx.small});
      return g;
    },
    // A phone: dark frame, a screen group clipped to the glass, the camera island. {g, screen, island, sx, sy, sw, sh}
    phone(p, ctx, x, y, w, h, wallpaper = "#ffffff") {
      const g = UI.g(p), b = w * .045, sx = x + b, sy = y + b, sw = w - 2 * b, sh = h - 2 * b, r = w * .15;
      UI.rect(g, x, y, w, h, r, "#16181d", {filter: ctx.shadow});
      const screen = UI.g(g, {"clip-path": UI.clip(ctx, c => UI.rect(c, sx, sy, sw, sh, r - b, "#000"))});
      UI.rect(screen, sx, sy, sw, sh, 0, wallpaper);
      const island = UI.rect(g, x + w / 2 - w * .14, sy + w * .035, w * .28, w * .085, w * .0425, "#050505");
      return {g, screen, island, sx, sy, sw, sh};
    }
  };
})();
