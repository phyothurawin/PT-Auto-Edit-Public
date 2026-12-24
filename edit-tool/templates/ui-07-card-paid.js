// Size: 900x800
// Name: UI: Card → paid
// A bank card taps down onto a Pay button, which turns green and says Paid.
export function initMotion(host) {
  const number_text_content = "•••• 4417";
  const pay_text_content = "Pay £4,850";
  const paid_text_content = "Paid";
  const card_color = "#2f7cf6";
  const paid_color = "#22c55e";

  const ctx = UI.stage(host), tl = gsap.timeline(), C = 450;
  const card = UI.g(ctx.g);
  UI.rect(card, C - 230, 110, 460, 280, 34, UI.grad(ctx, [[0, "#7db7ff"], [.5, card_color], [1, card_color]], {x2: 1, y2: 1}), {filter: ctx.shadow});
  UI.rect(card, C - 230, 110, 460, 140, 34, "#ffffff", {opacity: .12});
  UI.rect(card, C - 180, 160, 70, 52, 10, "#ffffff", {opacity: .55});
  [16, 28, 40].forEach(r => UI.path(card, `M${C + 150} ${186 - r * .7} A${r} ${r} 0 0 1 ${C + 150} ${186 + r * .7}`, {stroke: "#ffffff", "stroke-width": 5, "stroke-linecap": "round", opacity: .85}));
  UI.text(card, number_text_content, C - 180, 330, {size: 32, weight: 600, fill: "#ffffff", ls: 2});

  const btn = UI.g(ctx.g), H = 128;
  const bg = UI.rect(btn, C - 260, 450, 520, H, H / 2, card_color, {filter: ctx.shadow});
  UI.rect(btn, C - 260, 450, 520, H / 2, H / 4, "#ffffff", {opacity: .15});
  const pay = UI.text(btn, pay_text_content, C, 533, {size: 52, weight: 700, fill: "#ffffff", anchor: "middle"});
  const paid = UI.g(btn, {opacity: 0});
  const ck = UI.check(paid, C - 92, 514, 26, "#ffffff", {stroke: paid_color, w: 7});
  UI.text(paid, paid_text_content, C - 52, 533, {size: 54, weight: 700, fill: "#ffffff"});

  tl.from(card, {y: -80, opacity: 0, duration: .7, ease: "power3.out"}, 0);
  tl.from(btn, {y: 60, opacity: 0, duration: .6, ease: "power3.out"}, .15);
  tl.to(card, {y: 60, scale: .96, transformOrigin: "50% 100%", duration: .35, ease: "power2.in"}, 1.1);
  tl.to(btn, {scale: .95, transformOrigin: "50% 50%", duration: .12, yoyo: true, repeat: 1}, 1.42);
  tl.to(card, {y: 0, scale: 1, duration: .6, ease: "back.out(1.8)"}, 1.5);
  tl.to(bg, {attr: {fill: paid_color}, duration: .35}, 1.55);
  tl.to(pay, {opacity: 0, y: -16, duration: .25}, 1.55);
  tl.fromTo(paid, {opacity: 0, y: 16}, {opacity: 1, y: 0, duration: .35, ease: "back.out(2)"}, 1.75);
  UI.draw(tl, ck.tick, 1.85, .35, "power2.out");
  return tl;
}
