// Size: 900x1060
// Name: UI: Sketch → app
// A pencil wireframe of an app screen; a wipe handle sweeps across and reveals the finished, coloured app.
export function initMotion(host) {
  const title_text_content = "Daily Focus";
  const value_text_content = "86";
  const stat1_text_content = "Deep work";
  const value1_text_content = "3h 40m";
  const stat2_text_content = "Streak";
  const value2_text_content = "12";
  const accent_color = "#2f7cf6";
  const streak_color = "#22c55e";

  const ctx = UI.stage(host), tl = gsap.timeline();
  const ph = UI.phone(ctx.g, ctx, 240, 40, 420, 900, "#ffffff"), s = ph.screen, X = ph.sx, Y = ph.sy, W = ph.sw, cx = X + W / 2, cy = Y + 330, R = 120;
  const pen = {fill: "none", stroke: "#9aa1ab", "stroke-width": 3, "stroke-linecap": "round"};
  const screenUI = (g, sketch) => {
    const txt = (str, x, y, o) => { const t = UI.text(g, str, x, y, o); if (sketch) { t.setAttribute("fill", "none"); t.setAttribute("stroke", "#9aa1ab"); t.setAttribute("stroke-width", 1.6); } return t; };
    txt(title_text_content, X + 30, Y + 120, {size: 36, weight: 800});
    if (sketch) UI.circle(g, X + W - 52, Y + 108, 20, "none", pen); else { UI.circle(g, X + W - 52, Y + 108, 20, accent_color); UI.path(g, `M${X + W - 52} ${Y + 98} V${Y + 118} M${X + W - 62} ${Y + 108} H${X + W - 42}`, {stroke: "#fff", "stroke-width": 4, "stroke-linecap": "round"}); }
    if (sketch) { UI.circle(g, cx, cy, R, "none", {...pen, "stroke-dasharray": "6 10"}); UI.circle(g, cx, cy, R - 30, "none", pen); }
    else { UI.circle(g, cx, cy, R, "none", {stroke: accent_color, "stroke-width": 30, opacity: .15}); }
    txt(value_text_content, cx + 10, cy + 30, {size: 92, weight: 800, anchor: "end", ls: -3});
    txt("%", cx + 14, cy + 30, {size: 36, weight: 700, fill: "#8a909c"});
    [[X + 26, stat1_text_content, value1_text_content], [X + W / 2 + 8, stat2_text_content, value2_text_content]].forEach(([x, a, b], i) => {
      const cw = W / 2 - 34, y = Y + 520;
      UI.rect(g, x, y, cw, 170, 26, sketch ? "none" : "#f2f4f8", sketch ? pen : {});
      txt(a, x + 20, y + 44, {size: 22, weight: 500, fill: "#7b818c"});
      txt(b, x + 20, y + 96, {size: 40, weight: 800});
      if (i == 0) { UI.rect(g, x + 20, y + 128, cw - 40, 10, 5, sketch ? "none" : "#dde3ec", sketch ? pen : {}); if (!sketch) UI.rect(g, x + 20, y + 128, (cw - 40) * .62, 10, 5, accent_color); }
      else for (let k = 0; k < 7; k++) UI.circle(g, x + 28 + k * 21, y + 133, 7, sketch ? "none" : streak_color, sketch ? pen : {});
    });
  };
  const sketch = UI.g(s); UI.rect(sketch, X, Y, W, ph.sh, 0, "#fbfbfa"); screenUI(sketch, true);
  const cid = UI.id("rv"), clip = UI.el(ctx.defs, "clipPath", {id: cid}), rv = UI.rect(clip, X, Y, 0, ph.sh, 0, "#000");
  const app = UI.g(s, {"clip-path": `url(#${cid})`}); UI.rect(app, X, Y, W, ph.sh, 0, "#ffffff"); screenUI(app, false);
  const arc = UI.path(app, `M${cx} ${cy - R} A${R} ${R} 0 1 1 ${cx - .01} ${cy - R}`, {stroke: accent_color, "stroke-width": 30, "stroke-linecap": "round"});
  const handle = UI.g(ctx.g);
  UI.rect(handle, X - 3, Y, 6, ph.sh, 3, "#ffffff", {opacity: .9});
  UI.circle(handle, X, Y + ph.sh * .4, 34, "#ffffff", {filter: ctx.small});
  UI.path(handle, `M${X - 8} ${Y + ph.sh * .4 - 10} l-10 10 l10 10 M${X + 8} ${Y + ph.sh * .4 - 10} l10 10 l-10 10`, {stroke: "#3c4048", "stroke-width": 4, "stroke-linecap": "round", "stroke-linejoin": "round"});

  let n = 0; try { n = arc.getTotalLength(); } catch (e) {} n = n || 2 * Math.PI * R;
  arc.setAttribute("stroke-dasharray", `${n} ${n}`); arc.setAttribute("stroke-dashoffset", n);
  tl.from(ph.g, {y: 60, opacity: 0, duration: .7, ease: "power3.out"}, 0);
  tl.fromTo(handle, {x: 0, opacity: 0}, {opacity: 1, duration: .2}, .7);
  tl.to(rv, {attr: {width: W}, duration: 1.6, ease: "power2.inOut"}, .9).to(handle, {x: W, duration: 1.6, ease: "power2.inOut"}, .9);
  tl.to(handle, {opacity: 0, duration: .25}, 2.5);
  tl.to(arc, {attr: {"stroke-dashoffset": n * (1 - (parseFloat(value_text_content) || 0) / 100)}, duration: 1.4, ease: "power2.out"}, 1.3);
  return tl;
}
