// Size: 900x600
// Name: UI: Click → done
// A cursor clicks a button; it shrinks to a spinner, then opens out green with a tick.
export function initMotion(host) {
  const button_text_content = "Publish";
  const done_text_content = "Published";
  const button_color = "#2f7cf6";
  const done_color = "#22c55e";

  const ctx = UI.stage(host), tl = gsap.timeline(), C = 450, Y = 300, H = 124;
  const btn = UI.g(ctx.g);
  const bg = UI.rect(btn, C - 200, Y - H / 2, 400, H, H / 2, button_color, {filter: ctx.shadow});
  const shine = UI.rect(btn, C - 200, Y - H / 2, 400, H / 2, H / 4, "#ffffff", {opacity: .16});
  const label = UI.text(btn, button_text_content, C, Y + 19, {size: 54, weight: 700, fill: "#ffffff", anchor: "middle"});
  const spin = UI.path(btn, `M${C} ${Y - 28} A28 28 0 1 1 ${C - 28} ${Y}`, {stroke: "#ffffff", "stroke-width": 9, "stroke-linecap": "round", opacity: 0});
  const done = UI.g(btn, {opacity: 0});
  const ck = UI.check(done, C - 140, Y, 26, "#ffffff", {stroke: done_color, w: 7});
  UI.text(done, done_text_content, C - 96, Y + 19, {size: 54, weight: 700, fill: "#ffffff"});
  const cur = UI.cursor(ctx.g, ctx);

  const width = (w, at, dur, ease) => { tl.to(bg, {attr: {x: C - w / 2, width: w}, duration: dur, ease}, at); tl.to(shine, {attr: {x: C - w / 2, width: w}, duration: dur, ease}, at); };
  tl.from(btn, {scale: .8, opacity: 0, transformOrigin: "50% 50%", duration: .6, ease: "back.out(2)"}, 0);
  tl.fromTo(cur, {x: 760, y: 560, opacity: 0}, {x: C + 70, y: Y + 10, opacity: 1, duration: .8, ease: "power3.out"}, .3);
  tl.to(cur, {scale: .85, duration: .1, yoyo: true, repeat: 1, transformOrigin: "0 0"}, 1.15);
  tl.to(btn, {scale: .94, transformOrigin: "50% 50%", duration: .1, yoyo: true, repeat: 1}, 1.15);
  tl.to(cur, {x: 800, y: 620, opacity: 0, duration: .6, ease: "power2.in"}, 1.45);
  tl.to(label, {opacity: 0, duration: .15}, 1.3);
  width(H, 1.35, .45, "power3.inOut");
  tl.to(spin, {opacity: 1, duration: .15}, 1.75);
  tl.fromTo(spin, {rotation: 0, svgOrigin: `${C} ${Y}`}, {rotation: 540, duration: 1.0, ease: "power1.inOut"}, 1.75);
  tl.to(spin, {opacity: 0, duration: .15}, 2.65);
  tl.to(bg, {attr: {fill: done_color}, duration: .3}, 2.65);
  width(420, 2.7, .6, "back.out(1.6)");
  tl.to(done, {opacity: 1, duration: .25}, 2.85);
  UI.draw(tl, ck.tick, 2.9, .35, "power2.out");
  return tl;
}
