// Size: 900x900
// Name: UI: Card → 360°
// A product card turns all the way round: the back lists three features that tick themselves, then it lands facing front again.
export function initMotion(host) {
  const product_text_content = "Halo One";
  const price_text_content = "£129";
  const feature1_text_content = "Noise-cancelling";
  const feature2_text_content = "40h battery";
  const feature3_text_content = "Spatial audio";
  const product_color = "#2f7cf6";
  const tick_color = "#22c55e";

  const ctx = UI.stage(host), tl = gsap.timeline(), X = 230, Y = 100, W = 440, H = 680;
  const card = UI.g(ctx.g);
  UI.rect(card, X, Y, W, H, 56, "#ffffff", {filter: ctx.shadow, stroke: "rgba(20,30,50,.06)", "stroke-width": 2});
  const front = UI.g(card);
  UI.rect(front, X + 34, Y + 34, W - 68, 360, 40, UI.grad(ctx, [[0, "#eaf3ff"], [1, "#d6e7ff"]]));
  const cup = UI.grad(ctx, [[0, "#7db7ff"], [1, product_color]]), cx = X + W / 2;
  UI.path(front, `M${cx - 112} ${Y + 270} C${cx - 112} ${Y + 110} ${cx + 112} ${Y + 110} ${cx + 112} ${Y + 270}`, {stroke: product_color, "stroke-width": 30, "stroke-linecap": "round"});
  [-1, 1].forEach(s => { UI.rect(front, cx + s * 112 - 46, Y + 230, 92, 128, 34, cup, {filter: ctx.small}); UI.rect(front, cx + s * 112 - 30, Y + 244, 20, 70, 10, "#ffffff", {opacity: .35}); });
  UI.text(front, product_text_content, X + 44, Y + 470, {size: 28, weight: 500, fill: "#7b818c"});
  UI.text(front, price_text_content, X + 40, Y + 570, {size: 104, weight: 800, ls: -4});
  UI.circle(front, X + W - 80, Y + 536, 34, product_color);
  UI.path(front, `M${X + W - 80} ${Y + 520} V${Y + 552} M${X + W - 96} ${Y + 536} H${X + W - 64}`, {stroke: "#ffffff", "stroke-width": 6, "stroke-linecap": "round"});

  const back = UI.g(card, {opacity: 0});
  UI.rect(back, X + 40, Y + 40, 70, 70, 20, product_color);
  UI.path(back, `M${X + 58} ${Y + 86} C${X + 58} ${Y + 52} ${X + 92} ${Y + 52} ${X + 92} ${Y + 86}`, {stroke: "#ffffff", "stroke-width": 7, "stroke-linecap": "round"});
  const ticks = [feature1_text_content, feature2_text_content, feature3_text_content].map((f, i) => {
    const y = Y + 170 + i * 150, g = UI.g(back);
    UI.rect(g, X + 40, y, W - 80, 110, 30, "#ffffff", {filter: ctx.small, stroke: "rgba(20,30,50,.05)", "stroke-width": 2});
    const ck = UI.check(g, X + 98, y + 55, 26, tick_color, {w: 7});
    UI.text(g, f, X + 142, y + 65, {size: 30, weight: 600});
    return {g, ck};
  });
  const shine = UI.rect(card, X - 200, Y, 120, H, 0, "#ffffff", {opacity: .5, transform: `rotate(16 ${cx} ${Y + H / 2})`, "clip-path": UI.clip(ctx, c => UI.rect(c, X, Y, W, H, 56, "#000"))});

  const turn = (at, show, hide) => {  // a quarter turn to edge-on, swap faces, then out again
    tl.to(card, {scaleX: 0, skewY: 4, transformOrigin: "50% 50%", duration: .32, ease: "power2.in"}, at);
    tl.set(hide, {opacity: 0}, at + .32).set(show, {opacity: 1}, at + .32);
    tl.to(card, {scaleX: 1, skewY: 0, duration: .45, ease: "back.out(1.4)"}, at + .32);
    tl.fromTo(shine, {x: 0}, {x: W + 300, duration: .8, ease: "power2.inOut", immediateRender: false}, at);
  };
  tl.from(card, {y: 60, opacity: 0, duration: .6, ease: "power3.out"}, 0);
  turn(1.0, back, front);
  ticks.forEach(({g, ck}, i) => { tl.from(g, {x: 40, opacity: 0, duration: .35, ease: "power2.out"}, 1.7 + i * .2); UI.draw(tl, ck.tick, 1.85 + i * .2, .3, "power2.out"); });
  turn(3.1, front, back);
  return tl;
}
