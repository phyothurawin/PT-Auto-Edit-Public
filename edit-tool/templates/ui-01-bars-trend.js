// Size: 900x760
// Name: UI: Bars → trend
// A chart card: bars grow, a trend line draws over them and the headline number counts up.
export function initMotion(host) {
  const label_text_content = "Weekly sign-ups";
  const value_text_content = "+200%";
  const bar_color = "#2f7cf6";
  const trend_color = "#22c55e";
  const card_color = "#ffffff";

  const ctx = UI.stage(host), tl = gsap.timeline();
  const card = UI.card(ctx.g, ctx, 100, 100, 700, 560, {r: 56, fill: card_color});
  const icon = UI.g(card);
  UI.rect(icon, 160, 158, 52, 52, 14, bar_color);
  [[172, 190, 8], [184, 180, 18], [196, 170, 28]].forEach(([x, y, h]) => UI.rect(icon, x, y, 7, h, 3, "#ffffff"));
  UI.text(card, label_text_content, 228, 194, {size: 28, weight: 500, fill: "#5b6270"});
  const value = UI.text(card, value_text_content, 160, 296, {size: 84, weight: 800, fill: trend_color, ls: -2});

  const hs = [.22, .3, .27, .42, .48, .6, .74, .92], base = 610, maxH = 270, bars = [], tops = [];
  const bg = UI.grad(ctx, [[0, bar_color, .75], [1, bar_color, 1]]);
  hs.forEach((h, i) => {
    const x = 160 + i * 76, bh = h * maxH;
    bars.push(UI.rect(card, x, base - bh, 52, bh, 14, bg));
    tops.push([x + 26, base - bh - 26]);
  });
  const d = tops.map(([x, y], i) => (i ? "L" : "M") + x + " " + y).join(" ");
  const glow = UI.path(card, d, {stroke: trend_color, "stroke-width": 22, "stroke-linecap": "round", "stroke-linejoin": "round", opacity: .18});
  const line = UI.path(card, d, {stroke: trend_color, "stroke-width": 8, "stroke-linecap": "round", "stroke-linejoin": "round"});
  const [ex, ey] = tops[tops.length - 1];
  const ring = UI.circle(card, ex, ey, 22, trend_color, {opacity: .25}), dot = UI.circle(card, ex, ey, 12, trend_color, {stroke: "#ffffff", "stroke-width": 5});

  tl.from(card, {y: 50, opacity: 0, duration: .6, ease: "power3.out"}, 0);
  bars.forEach((b, i) => tl.from(b, {scaleY: 0, transformOrigin: "50% 100%", duration: .7, ease: "back.out(1.6)"}, .35 + i * .07));
  UI.draw(tl, glow, 1.15, 1.0);
  UI.draw(tl, line, 1.15, 1.0);
  UI.pop(tl, dot, 2.05);
  tl.fromTo(ring, {scale: .4, opacity: .5, transformOrigin: "50% 50%"}, {scale: 2.2, opacity: 0, duration: .9, ease: "power2.out"}, 2.1);
  UI.count(tl, value, value_text_content, 1.1, 1.3);
  return tl;
}
