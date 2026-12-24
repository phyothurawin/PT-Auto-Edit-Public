// Size: 900x720
// Name: UI: 0 → number
// A glass widget: every digit rolls like a mechanical counter from 0 to the number, with blur on the fast digits, then a chip springs in.
export function initMotion(host) {
  const label_text_content = "Subscribers";
  const value_text_content = "12,480";
  const chip_text_content = "+18% this month";
  const accent_color = "#2f7cf6";
  const chip_color = "#22c55e";

  const ctx = UI.stage(host), tl = gsap.timeline();
  const glow = UI.blur(ctx); glow.node.setAttribute("stdDeviation", "60");
  const halo = UI.g(ctx.g, {filter: glow.url});
  UI.circle(halo, 170, 170, 150, accent_color, {opacity: .45});
  UI.circle(halo, 740, 570, 150, chip_color, {opacity: .35});
  const card = UI.card(ctx.g, ctx, 100, 120, 700, 470, {r: 60});
  UI.rect(card, 160, 180, 64, 64, 18, accent_color);
  UI.circle(card, 192, 203, 11, "#ffffff");
  UI.path(card, "M172 232 C176 216 208 216 212 232", {fill: "#ffffff"});
  UI.text(card, label_text_content, 242, 224, {size: 32, weight: 500, fill: "#5b6270"});
  const live = UI.circle(card, 740, 212, 10, chip_color), pulse = UI.circle(card, 740, 212, 10, chip_color, {opacity: .4});
  const odo = UI.odometer(card, ctx, value_text_content, 160, 420, {size: 156, weight: 750});
  const chip = UI.g(card), cw = 60 + chip_text_content.length * 15.5;
  UI.rect(chip, 160, 462, cw, 60, 30, chip_color, {opacity: .14});
  UI.circle(chip, 192, 492, 15, chip_color);
  UI.path(chip, "M192 500 L192 484 M185 490 L192 483 L199 490", {stroke: "#ffffff", "stroke-width": 4, "stroke-linecap": "round", "stroke-linejoin": "round"});
  UI.text(chip, chip_text_content, 218, 502, {size: 26, weight: 600, fill: "#178a40"});

  tl.from(halo, {opacity: 0, duration: .8}, 0);
  tl.from(card, {y: 50, opacity: 0, duration: .6, ease: "power3.out"}, 0);
  odo.roll(tl, .4, 2.0);
  UI.pop(tl, chip, 2.4, {ease: "elastic.out(1, .55)", dur: .9});
  [0, 1].forEach(i => tl.fromTo(pulse, {scale: 1, opacity: .45, transformOrigin: "50% 50%"}, {scale: 2.8, opacity: 0, duration: .9, ease: "power2.out", immediateRender: false}, .6 + i * 1.2));
  return tl;
}
