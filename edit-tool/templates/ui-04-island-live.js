// Size: 900x1000
// Name: UI: Island → live
// A phone's camera island grows into a card, counts down 3-2-1 and goes LIVE.
export function initMotion(host) {
  const top_text_content = "Starting in";
  const live_text_content = "LIVE";
  const sub_text_content = "Webinar starts now";
  const live_color = "#ff3b30";
  const wallpaper_color = "#ffd6cc";

  const ctx = UI.stage(host), tl = gsap.timeline();
  const ph = UI.phone(ctx.g, ctx, 250, 60, 400, 860, UI.grad(ctx, [[0, wallpaper_color], [.55, "#fff4ef"], [1, "#ffffff"]]));
  const s = ph.screen, L = ph.sx + 22, W = ph.sw - 44, T = ph.sy + 22;
  UI.text(s, "9:41", ph.sx + 40, ph.sy + 52, {size: 22, weight: 700});
  const icons = [["#ff7a45", "#ffffff"], ["#1f2026", "#ff9f0a"], ["#f2f2f7", "#34c759"], ["#ff453a", "#ffffff"]];
  icons.forEach(([bg, fg], i) => { const x = ph.sx + 34 + i * 82; UI.rect(s, x, ph.sy + ph.sh - 130, 64, 64, 17, bg, {filter: ctx.small}); UI.circle(s, x + 32, ph.sy + ph.sh - 98, 12, fg); });

  const isl = ph.island, x0 = +isl.getAttribute("x"), y0 = +isl.getAttribute("y"), w0 = +isl.getAttribute("width"), h0 = +isl.getAttribute("height");
  const content = UI.g(ph.g, {opacity: 0});
  UI.rect(content, L + 22, T + 26, 44, 44, 12, "#ff7a45");
  UI.path(content, `M${L + 38} ${T + 38} L${L + 54} ${T + 48} L${L + 38} ${T + 58} Z`, {fill: "#ffffff"});
  const pre = UI.text(content, top_text_content, L + 80, T + 56, {size: 22, weight: 500, fill: "#6b7280"});
  const nums = ["3", "2", "1"].map(n => UI.text(content, n, L + W / 2, T + 170, {size: 110, weight: 800, anchor: "middle", op: 0}));
  const live = UI.g(content, {opacity: 0});
  const dot = UI.circle(live, L + W / 2 - 118, T + 138, 18, live_color);
  UI.text(live, live_text_content, L + W / 2 - 84, T + 160, {size: 72, weight: 800});
  UI.text(live, sub_text_content, L + W / 2, T + 205, {size: 22, weight: 500, fill: "#6b7280", anchor: "middle"});

  tl.from(ph.g, {y: 60, opacity: 0, duration: .7, ease: "power3.out"}, 0);
  tl.to(isl, {attr: {x: L, y: T, width: W, height: 250, rx: 44}, duration: .7, ease: "back.out(1.3)"}, .8);
  tl.to(isl, {attr: {fill: "#ffffff"}, duration: .35}, 1.0);
  tl.set(isl, {attr: {filter: ctx.shadow}}, 1.0);
  tl.to(content, {opacity: 1, duration: .3}, 1.25);
  nums.forEach((n, i) => {
    const at = 1.4 + i * .55;
    tl.fromTo(n, {opacity: 0, scale: 1.5, transformOrigin: "50% 60%"}, {opacity: 1, scale: 1, duration: .3, ease: "back.out(2)"}, at);
    tl.to(n, {opacity: 0, scale: .7, duration: .2}, at + .4);
  });
  tl.to(pre, {opacity: 0, duration: .2}, 3.0);
  UI.pop(tl, live, 3.05, {from: .7});
  tl.to(dot, {opacity: .25, duration: .4, yoyo: true, repeat: 3, ease: "sine.inOut"}, 3.5);
  return tl;
}
