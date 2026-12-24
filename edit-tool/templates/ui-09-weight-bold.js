// Size: 900x760
// Name: UI: Weight → bold
// Big words go from hairline to heavy while a Weight slider slides along under them.
export function initMotion(host) {
  const line1_text_content = "Make it";
  const line2_text_content = "move";
  const slider_text_content = "Weight";
  const accent_color = "#2f7cf6";

  const ctx = UI.stage(host), tl = gsap.timeline();
  const card = UI.card(ctx.g, ctx, 110, 100, 680, 560, {r: 56});
  const t1 = UI.text(card, line1_text_content, 180, 300, {size: 140, weight: 900, ls: -5});
  const t2 = UI.text(card, line2_text_content, 180, 440, {size: 140, weight: 900, ls: -5});
  const dot = UI.circle(card, 180 + UI.width(t2, 340) + 24, 428, 17, accent_color);
  UI.text(card, slider_text_content, 180, 548, {size: 24, weight: 500, fill: "#8a909c"});
  const val = UI.text(card, "100", 720, 548, {size: 24, weight: 600, fill: "#5b6270", anchor: "end"});
  UI.rect(card, 180, 572, 540, 8, 4, "#e6e9ef");
  const fill = UI.rect(card, 180, 572, 540, 8, 4, accent_color);
  const knob = UI.circle(card, 180, 576, 17, "#ffffff", {stroke: accent_color, "stroke-width": 5, filter: ctx.small});

  const w = {v: 100}, set = () => { const n = Math.round(w.v / 100) * 100; [t1, t2].forEach(t => t.setAttribute("font-weight", n)); val.textContent = Math.round(w.v); };
  w.v = 100; set();
  tl.from(card, {y: 50, opacity: 0, duration: .6, ease: "power3.out"}, 0);
  tl.to(w, {v: 900, duration: 2.0, ease: "power2.inOut", onUpdate: set}, .6);
  tl.fromTo(fill, {scaleX: 0, transformOrigin: "0% 50%"}, {scaleX: 1, duration: 2.0, ease: "power2.inOut"}, .6);
  tl.fromTo(knob, {x: 0}, {x: 540, duration: 2.0, ease: "power2.inOut"}, .6);
  UI.pop(tl, dot, 2.55, {ease: "elastic.out(1, .45)", dur: .9});
  return tl;
}
