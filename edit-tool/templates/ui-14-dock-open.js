// Size: 900x900
// Name: UI: Dock → open
// A dock of app icons: one bounces and opens into a report card with a big number and a line chart that draws itself.
export function initMotion(host) {
  const title_text_content = "Campaign report";
  const label_text_content = "Conversion";
  const value_text_content = "+38%";
  const accent_color = "#2f7cf6";
  const up_color = "#22c55e";

  const ctx = UI.stage(host), tl = gsap.timeline(), DY = 700, IS = 82;
  const dock = UI.g(ctx.g);
  UI.rect(dock, 150, DY, 600, 128, 40, "#ffffff", {opacity: .9, filter: ctx.shadow, stroke: "rgba(20,30,50,.06)", "stroke-width": 2});
  const looks = [["#eef2f8", accent_color], ["#e9ecf2", "#8a909c"], ["#1d1f24", "#ffffff"], [accent_color, "#ffffff"], ["#e8f7ee", up_color], ["#e9eefb", "#7aa2f7"]];
  const icons = looks.map(([bg, fg], i) => {
    const x = 182 + i * 92, g = UI.g(dock);
    UI.rect(g, x, DY + 23, IS, IS, 22, bg, {filter: ctx.small});
    if (i == 3) [[18, 50, 14], [32, 40, 24], [46, 28, 36], [60, 18, 46]].forEach(([dx, dy, h]) => UI.rect(g, x + dx - 4, DY + 23 + dy + 14, 9, h - 12, 4, fg));
    else if (i == 4) UI.path(g, `M${x + 26} ${DY + 64} L${x + 37} ${DY + 75} L${x + 58} ${DY + 52}`, {stroke: fg, "stroke-width": 7, "stroke-linecap": "round", "stroke-linejoin": "round"});
    else if (i == 2) UI.path(g, `M${x + 41} ${DY + 42} L${x + 47} ${DY + 58} L${x + 63} ${DY + 64} L${x + 47} ${DY + 70} L${x + 41} ${DY + 86} L${x + 35} ${DY + 70} L${x + 19} ${DY + 64} L${x + 35} ${DY + 58} Z`, {fill: fg});
    else UI.circle(g, x + 41, DY + 64, 15, fg, {opacity: .9});
    return g;
  });
  const target = icons[3], ox = 182 + 3 * 92 + IS / 2, oy = DY + 23 + IS / 2;

  const card = UI.card(ctx.g, ctx, 160, 110, 580, 520, {r: 52});
  UI.rect(card, 210, 160, 56, 56, 16, accent_color);
  UI.text(card, title_text_content, 282, 198, {size: 30, weight: 600});
  UI.text(card, label_text_content, 212, 280, {size: 24, weight: 500, fill: "#8a909c"});
  const val = UI.text(card, value_text_content, 210, 380, {size: 110, weight: 800, ls: -3});
  const upDot = UI.circle(card, 222 + UI.width(val, 250) + 26, 330, 18, up_color);
  const pts = [[212, 560], [270, 548], [330, 556], [390, 520], [450, 530], [510, 488], [570, 470], [630, 430], [690, 438]];
  const d = pts.map(([x, y], i) => (i ? "L" : "M") + x + " " + y).join(" ");
  const area = UI.path(card, d + " L690 590 L212 590 Z", {fill: UI.grad(ctx, [[0, accent_color, .25], [1, accent_color, 0]]), stroke: "none"});
  const line = UI.path(card, d, {stroke: accent_color, "stroke-width": 7, "stroke-linecap": "round", "stroke-linejoin": "round"});
  const cur = UI.cursor(ctx.g, ctx);

  tl.from(dock, {y: 60, opacity: 0, duration: .6, ease: "power3.out"}, 0);
  tl.fromTo(cur, {x: 800, y: 860, opacity: 0}, {x: ox + 10, y: oy + 12, opacity: 1, duration: .7, ease: "power3.out"}, .3);
  icons.forEach((ic, i) => { const k = Math.max(0, 1 - Math.abs(i - 3) * .45); if (k) tl.to(ic, {scale: 1 + .22 * k, y: -16 * k, transformOrigin: "50% 100%", duration: .3, ease: "power2.out"}, .75); });
  tl.to(target, {y: -60, duration: .25, ease: "power2.out", yoyo: true, repeat: 3}, 1.1);
  tl.to(cur, {x: 820, y: 900, opacity: 0, duration: .5, ease: "power2.in"}, 1.2);
  icons.forEach(ic => tl.to(ic, {scale: 1, y: 0, duration: .3}, 2.1));
  tl.fromTo(card, {scale: .1, opacity: 0, svgOrigin: `${ox} ${oy}`}, {scale: 1, opacity: 1, duration: .6, ease: "back.out(1.3)"}, 2.1);
  tl.from(area, {opacity: 0, duration: .6}, 2.8);
  UI.draw(tl, line, 2.6, 1.0);
  UI.count(tl, val, value_text_content, 2.5, 1.0);
  UI.pop(tl, upDot, 3.4, {ease: "elastic.out(1, .5)", dur: .8});
  return tl;
}
