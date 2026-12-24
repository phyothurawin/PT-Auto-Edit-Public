// Size: 900x900
// Name: UI: Dots → logo
// Glossy spheres drift in from the edges, swirl once and snap together into a logo mark, which turns solid and catches a glint.
// The mark is a rounded square with a ring cut out of it; change MARK below to draw another shape out of dots.
export function initMotion(host) {
  const logo_color = "#2f7cf6";
  const mark_color = "#ffffff";

  const ctx = UI.stage(host), tl = gsap.timeline(), C = 450, R = 270, rnd = UI.rand(11);
  const inSquircle = (x, y) => Math.pow(Math.abs(x / R), 4) + Math.pow(Math.abs(y / R), 4) <= 1;
  const ring = (x, y) => { const d = Math.hypot(x, y), a = Math.atan2(y, x) * 180 / Math.PI; return d > 84 && d < 160 && !(a > -75 && a < -15); };
  const MARK = (x, y) => inSquircle(x, y) && !ring(x, y);  // dots go where this is true

  const sq = []; for (let i = 0; i < 72; i++) { const t = i / 72 * Math.PI * 2, c = Math.cos(t), s = Math.sin(t); sq.push([C + R * Math.sign(c) * Math.sqrt(Math.abs(c)), C + R * Math.sign(s) * Math.sqrt(Math.abs(s))]); }
  const sqPath = sq.map(([x, y], i) => (i ? "L" : "M") + x.toFixed(1) + " " + y.toFixed(1)).join(" ") + "Z";
  const ball = UI.grad(ctx, [[0, "#ffffff", .95], [.25, logo_color, 1], [1, logo_color, 1]], {radial: true});
  const dots = UI.g(ctx.g), pts = [], step = 30;
  for (let y = -R; y <= R; y += step) for (let x = -R; x <= R; x += step) if (MARK(x + step / 2, y + step / 2)) pts.push([C + x + step / 2, C + y + step / 2]);

  const solid = UI.g(ctx.g, {opacity: 0});
  UI.path(solid, sqPath, {fill: UI.grad(ctx, [[0, logo_color, .85], [1, logo_color, 1]]), filter: ctx.shadow});
  const a0 = -15 * Math.PI / 180, a1 = 285 * Math.PI / 180, rr = 122;
  UI.path(solid, `M${C + rr * Math.cos(a0)} ${C + rr * Math.sin(a0)} A${rr} ${rr} 0 1 1 ${C + rr * Math.cos(a1)} ${C + rr * Math.sin(a1)}`, {stroke: mark_color, "stroke-width": 76, "stroke-linecap": "round"});
  const glint = UI.rect(solid, C - 520, C - R, 120, 2 * R, 0, "#ffffff", {opacity: .35, transform: `rotate(20 ${C} ${C})`, "clip-path": UI.clip(ctx, c => UI.path(c, sqPath, {fill: "#000"}))});

  pts.forEach(([x, y], i) => {
    const a = rnd() * Math.PI * 2, d0 = 420 + rnd() * 160, d1 = 180 + rnd() * 160, sw = a + 1.6;
    const c = UI.circle(dots, 0, 0, 13, ball, {transform: `translate(${C + Math.cos(a) * d0} ${C + Math.sin(a) * d0})`});
    tl.fromTo(c, {x: C + Math.cos(a) * d0, y: C + Math.sin(a) * d0, opacity: 0, scale: .6 + rnd() * .8},
      {x: C + Math.cos(sw) * d1, y: C + Math.sin(sw) * d1, opacity: 1, scale: 1, duration: 1.2, ease: "sine.inOut"}, rnd() * .3);
    tl.to(c, {x, y, duration: .8, ease: "back.out(1.4)"}, 1.35 + Math.hypot(x - C, y - C) / R * .35);
  });
  tl.to(solid, {opacity: 1, duration: .35, ease: "power1.out"}, 2.55).fromTo(solid, {scale: .96, transformOrigin: "50% 50%"}, {scale: 1, duration: .6, ease: "back.out(2)", immediateRender: false}, 2.55);
  tl.to(dots, {opacity: 0, duration: .3}, 2.75);
  tl.fromTo(glint, {x: 0}, {x: 1000, duration: .9, ease: "power2.inOut"}, 3.0);
  return tl;
}
