// Size: 900x1000
// Name: UI: Visits → sales
// A glass funnel: hundreds of glowing particles pour in at the top, a few fall out of the spout, and a counter rolls up.
export function initMotion(host) {
  const value_text_content = "600";
  const unit_text_content = "sales";
  const visit_color = "#3b82f6";
  const sale_color = "#22c55e";

  const ctx = UI.stage(host), tl = gsap.timeline(), rnd = UI.rand(5), C = 450;
  const glass = UI.grad(ctx, [[0, "#ffffff", .85], [.6, "#dbe9ff", .7], [1, visit_color, .35]]);
  const body = `M${C - 300} 230 C${C - 290} 330 ${C - 70} 420 ${C - 34} 560 L${C - 22} 650 L${C + 22} 650 L${C + 34} 560 C${C + 70} 420 ${C + 290} 330 ${C + 300} 230 Z`;
  const funnel = UI.g(ctx.g);
  UI.path(funnel, body, {fill: glass, stroke: "#ffffff", "stroke-width": 4, filter: ctx.shadow});
  UI.el(funnel, "ellipse", {cx: C, cy: 230, rx: 300, ry: 62, fill: "#eef5ff", stroke: "#ffffff", "stroke-width": 5, opacity: .9});
  UI.el(funnel, "ellipse", {cx: C, cy: 236, rx: 270, ry: 46, fill: visit_color, opacity: .1});
  UI.path(funnel, `M${C - 230} 300 C${C - 170} 360 ${C - 80} 420 ${C - 50} 520`, {stroke: "#ffffff", "stroke-width": 10, "stroke-linecap": "round", opacity: .7});

  const parts = UI.g(ctx.g);
  for (let i = 0; i < 140; i++) {
    const sale = i % 9 == 0, r = 4 + rnd() * 4, at = .2 + rnd() * 2.2, sx = C - 330 + rnd() * 660, mx = C + (rnd() - .5) * 420;
    const p = UI.circle(parts, 0, 0, r, sale ? sale_color : visit_color, {opacity: 0});
    tl.fromTo(p, {x: sx, y: -60 - rnd() * 160, opacity: 0}, {x: mx, y: 240 + rnd() * 30, opacity: .9, duration: .55, ease: "power1.in"}, at);
    tl.to(p, {x: C + (rnd() - .5) * 30, y: 560, duration: .45, ease: "power2.in"}, at + .55);
    if (sale) tl.to(p, {y: 700 + rnd() * 40, opacity: 0, duration: .45, ease: "power1.in"}, at + 1.0);
    else tl.to(p, {opacity: 0, duration: .15}, at + .95);
  }

  const pill = UI.card(ctx.g, ctx, C - 210, 700, 420, 150, {r: 44});
  const num = UI.text(pill, value_text_content, C + 40, 808, {size: 112, weight: 800, anchor: "end", ls: -3});
  UI.text(pill, unit_text_content, C + 56, 808, {size: 38, weight: 700, fill: sale_color});

  tl.from(funnel, {y: 40, opacity: 0, duration: .6, ease: "power3.out"}, 0);
  tl.from(pill, {y: 40, opacity: 0, duration: .6, ease: "power3.out"}, .15);
  UI.count(tl, num, value_text_content, 1.2, 2.0, {ease: "power1.inOut"});
  return tl;
}
