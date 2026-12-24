// Size: 900x820
// Name: UI: Monthly → yearly
// A Monthly | Yearly switch over a price card: the pill slides with a spring, the price rolls and a badge springs in.
export function initMotion(host) {
  const left_text_content = "Monthly";
  const right_text_content = "Yearly";
  const plan_text_content = "Pro";
  const from_text_content = "£29";
  const to_text_content = "£290";
  const badge_text_content = "2 months free";
  const accent_color = "#2f7cf6";
  const badge_color = "#22c55e";

  const ctx = UI.stage(host), tl = gsap.timeline();
  const sw = UI.g(ctx.g);
  UI.rect(sw, 270, 90, 360, 76, 38, "#e9ecf1", {filter: ctx.small});
  const pill = UI.rect(sw, 278, 98, 172, 60, 30, accent_color);
  const tL = UI.text(sw, left_text_content, 364, 138, {size: 27, weight: 600, fill: "#ffffff", anchor: "middle"});
  const tR = UI.text(sw, right_text_content, 540, 138, {size: 27, weight: 600, fill: "#6b7280", anchor: "middle"});

  const card = UI.card(ctx.g, ctx, 150, 220, 600, 470, {r: 60});
  UI.rect(card, 205, 275, 64, 64, 18, accent_color);
  UI.path(card, "M237 292 L255 307 L237 324 L219 307 Z", {fill: "#ffffff"});
  UI.text(card, plan_text_content, 286, 320, {size: 38, weight: 700});
  const badge = UI.g(card);
  UI.rect(badge, 500, 284, 205, 48, 24, badge_color);
  UI.text(badge, badge_text_content, 602, 316, {size: 22, weight: 700, fill: "#ffffff", anchor: "middle"});

  const oldP = UI.text(card, from_text_content, 450, 560, {size: 180, weight: 750, anchor: "middle", ls: -6});
  const bl = UI.blur(ctx); oldP.setAttribute("filter", bl.url);
  const odo = UI.odometer(card, ctx, to_text_content, 450, 560, {size: 180, weight: 750, anchor: "middle"});

  tl.from(sw, {y: -30, opacity: 0, duration: .5, ease: "power3.out"}, 0);
  tl.from(card, {y: 50, opacity: 0, duration: .6, ease: "power3.out"}, .1);
  tl.set(odo.g, {opacity: 0}, 0);
  tl.set(badge, {opacity: 0}, 0);
  tl.to(pill, {x: 180, duration: .7, ease: "back.out(1.5)"}, 1.0);
  tl.to(tL, {attr: {fill: "#6b7280"}, duration: .3}, 1.05).to(tR, {attr: {fill: "#ffffff"}, duration: .3}, 1.1);
  tl.to(oldP, {y: -70, opacity: 0, duration: .4, ease: "power2.in"}, 1.1).to(bl.node, {attr: {stdDeviation: "0 14"}, duration: .4}, 1.1);
  tl.set(odo.g, {opacity: 1}, 1.35);
  odo.roll(tl, 1.35, 1.3);
  UI.pop(tl, badge, 2.4, {ease: "elastic.out(1, .5)", dur: .9});
  return tl;
}
