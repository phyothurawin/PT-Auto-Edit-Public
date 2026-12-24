// Size: 900x900
// Name: UI: Ring → closed
// An activity ring sweeps round with a glowing tip, closes with a little burst, and the goal lands big in the centre.
export function initMotion(host) {
  const line1_text_content = "Goal";
  const line2_text_content = "hit";
  const ring_color = "#22c55e";

  const ctx = UI.stage(host), tl = gsap.timeline(), C = 450, R = 270, SW = 74;
  const disc = UI.circle(ctx.g, C, C, R - SW / 2 - 6, "#ffffff", {filter: ctx.shadow});
  UI.circle(ctx.g, C, C, R, "none", {stroke: ring_color, "stroke-width": SW, opacity: .16});
  const arc = UI.circle(ctx.g, C, C, R, "none", {stroke: UI.grad(ctx, [[0, ring_color, .75], [1, ring_color]], {x2: 1, y2: 1}), "stroke-width": SW, "stroke-linecap": "round", transform: `rotate(-90 ${C} ${C})`});
  const n = 2 * Math.PI * R; arc.setAttribute("stroke-dasharray", `${n} ${n}`); arc.setAttribute("stroke-dashoffset", n);
  const tipG = UI.g(ctx.g), glowB = UI.blur(ctx); glowB.node.setAttribute("stdDeviation", "14");
  UI.circle(tipG, C, C - R, SW * .55, "#ffffff", {opacity: .8, filter: glowB.url});
  UI.circle(tipG, C, C - R, SW * .32, "#ffffff");
  const burst = UI.g(ctx.g, {opacity: 0});
  for (let i = 0; i < 12; i++) { const a = i / 12 * Math.PI * 2; UI.path(burst, `M${C + Math.cos(a) * (R + 62)} ${C + Math.sin(a) * (R + 62)} L${C + Math.cos(a) * (R + 92)} ${C + Math.sin(a) * (R + 92)}`, {stroke: ring_color, "stroke-width": 10, "stroke-linecap": "round"}); }
  const words = UI.g(ctx.g), bl = UI.blur(ctx); words.setAttribute("filter", bl.url);
  UI.text(words, line1_text_content, C, C - 10, {size: 150, weight: 800, anchor: "middle", ls: -5});
  UI.text(words, line2_text_content, C, C + 130, {size: 150, weight: 800, anchor: "middle", ls: -5});

  tl.from(disc, {scale: .85, opacity: 0, transformOrigin: "50% 50%", duration: .6, ease: "back.out(1.8)"}, 0);
  tl.to(arc, {attr: {"stroke-dashoffset": 0}, duration: 1.7, ease: "power2.inOut"}, .4);
  tl.fromTo(tipG, {rotation: 0, svgOrigin: `${C} ${C}`, opacity: 0}, {rotation: 360, opacity: 1, duration: 1.7, ease: "power2.inOut"}, .4);
  tl.to(tipG, {opacity: 0, duration: .3}, 2.1);
  tl.fromTo(burst, {opacity: 1, scale: .85, transformOrigin: "50% 50%"}, {opacity: 0, scale: 1.12, duration: .7, ease: "power2.out", immediateRender: false}, 2.1);
  tl.fromTo([arc, disc], {scale: 1, transformOrigin: "50% 50%"}, {scale: 1.04, duration: .15, yoyo: true, repeat: 1, immediateRender: false}, 2.1);
  tl.fromTo(words, {opacity: 0, scale: 1.35, transformOrigin: "50% 50%"}, {opacity: 1, scale: 1, duration: .6, ease: "back.out(1.6)"}, 2.05);
  tl.fromTo(bl.node, {attr: {stdDeviation: "18"}}, {attr: {stdDeviation: "0"}, duration: .5, ease: "power2.out"}, 2.05);
  return tl;
}
