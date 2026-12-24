// Size: 900x900
// Name: UI: Map → route
// A tilted 3D map: pins drop in with a bounce, a glowing route draws between them and the result lands in a glass label.
// LAND is a made-up island; replace its path (and PINS, in the same 0-900 units) with your own country to make it real.
export function initMotion(host) {
  const count_text_content = "4";
  const line1_text_content = "new";
  const line2_text_content = "stores";
  const land_color = "#ffffff";
  const pin_color = "#2f7cf6";
  const route_color = "#2f7cf6";

  const LAND = "M300 120 C380 90 470 130 500 210 C530 280 610 300 650 380 C690 460 760 520 740 610 C720 700 600 760 500 740 C400 720 330 780 250 740 C170 700 200 600 170 520 C140 440 200 380 220 300 C240 220 230 150 300 120 Z";
  const PINS = [[330, 220], [450, 420], [360, 610], [640, 600]];
  const ctx = UI.stage(host), tl = gsap.timeline();
  const T = "translate(450 470) scale(1 .6) rotate(-30) translate(-450 -450)";  // the tilt; pins stand upright on top of it
  const at = ([x, y]) => { const a = -30 * Math.PI / 180, dx = x - 450, dy = y - 450, rx = dx * Math.cos(a) - dy * Math.sin(a), ry = dx * Math.sin(a) + dy * Math.cos(a); return [450 + rx, 470 + ry * .6]; };
  const map = UI.g(ctx.g);
  UI.path(map, LAND, {fill: "#cfd6e0", transform: `translate(0 26) ${T}`, filter: ctx.shadow});
  UI.path(map, LAND, {fill: land_color, stroke: "#e4e8ee", "stroke-width": 3, transform: T});
  const grid = UI.g(map, {transform: T, opacity: .5, "clip-path": UI.clip(ctx, c => UI.path(c, LAND, {fill: "#000", transform: T}))});
  for (let i = 0; i < 900; i += 60) { UI.path(grid, `M${i} 0 V900`, {stroke: "#e8ecf2", "stroke-width": 2}); UI.path(grid, `M0 ${i} H900`, {stroke: "#e8ecf2", "stroke-width": 2}); }

  const P = PINS.map(at), dd = P.map(([x, y], i) => i ? (() => { const [px, py] = P[i - 1]; return `Q${(px + x) / 2 + (y - py) * .25} ${(py + y) / 2 - (x - px) * .25} ${x} ${y}`; })() : `M${x} ${y}`).join(" ");
  const glow = UI.path(ctx.g, dd, {stroke: route_color, "stroke-width": 22, "stroke-linecap": "round", opacity: .2});
  const route = UI.path(ctx.g, dd, {stroke: route_color, "stroke-width": 8, "stroke-linecap": "round"});
  const pins = P.map(([x, y], i) => {
    const ring = UI.el(ctx.g, "ellipse", {cx: x, cy: y, rx: 30, ry: 16, fill: "none", stroke: pin_color, "stroke-width": 3, opacity: 0});
    const g = UI.g(ctx.g);
    UI.el(g, "ellipse", {cx: x, cy: y, rx: 12, ry: 6, fill: "#0b1a33", opacity: .2});
    UI.path(g, `M${x} ${y} C${x - 8} ${y - 22} ${x - 26} ${y - 36} ${x - 26} ${y - 56} A26 26 0 1 1 ${x + 26} ${y - 56} C${x + 26} ${y - 36} ${x + 8} ${y - 22} ${x} ${y} Z`, {fill: UI.grad(ctx, [[0, "#7db7ff"], [1, pin_color]]), filter: ctx.small});
    UI.circle(g, x, y - 56, 10, "#ffffff");
    return {g, ring, i};
  });
  const label = UI.card(ctx.g, ctx, 600, 90, 250, 140, {r: 36});
  UI.text(label, count_text_content, 630, 196, {size: 110, weight: 800, fill: pin_color, ls: -4});
  UI.text(label, line1_text_content, 712, 150, {size: 30, weight: 700});
  UI.text(label, line2_text_content, 712, 186, {size: 30, weight: 700});

  tl.from(map, {y: 50, opacity: 0, duration: .7, ease: "power3.out"}, 0);
  pins.forEach(({g, ring, i}) => {
    const t = .7 + i * .28;
    tl.fromTo(g, {y: -320, opacity: 0}, {y: 0, opacity: 1, duration: .7, ease: "bounce.out"}, t);
    tl.fromTo(ring, {scale: .3, opacity: .9, transformOrigin: "50% 50%"}, {scale: 2.2, opacity: 0, duration: .8, ease: "power2.out"}, t + .45);
  });
  UI.draw(tl, glow, 1.9, 1.2);
  UI.draw(tl, route, 1.9, 1.2);
  UI.pop(tl, label, 3.0, {from: .6, ease: "back.out(1.8)"});
  return tl;
}
