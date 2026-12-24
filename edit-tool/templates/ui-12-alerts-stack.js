// Size: 900x1060
// Name: UI: Alerts → stack
// A lock screen: notifications drop in with a spring and pile up, the badge counts up, and the pile becomes one big total.
export function initMotion(host) {
  const time_text_content = "10:24";
  const label_text_content = "New order";
  const amount1_text_content = "£42";
  const amount2_text_content = "£96";
  const amount3_text_content = "£28";
  const total_text_content = "12";
  const total_label_text_content = "new orders";
  const wallpaper_color = "#1d6bf3";
  const app_color = "#22c55e";

  const ctx = UI.stage(host), tl = gsap.timeline();
  const ph = UI.phone(ctx.g, ctx, 240, 40, 420, 900, UI.grad(ctx, [[0, wallpaper_color], [1, "#9cc8ff"]]));
  const s = ph.screen, cx = ph.sx + ph.sw / 2, NW = ph.sw - 50, NH = 112, NX = cx - NW / 2, NY = ph.sy + 300;
  UI.text(s, time_text_content, cx, ph.sy + 200, {size: 104, weight: 700, fill: "#ffffff", anchor: "middle", ls: -3});

  const note = (amount, g = UI.g(ph.g)) => {
    UI.rect(g, NX, NY, NW, NH, 30, "#ffffff", {opacity: .97, filter: ctx.small});
    UI.rect(g, NX + 20, NY + 26, 60, 60, 16, app_color);
    UI.path(g, `M${NX + 36} ${NY + 46} H${NX + 64} L${NX + 61} ${NY + 72} H${NX + 39} Z M${NX + 43} ${NY + 46} C${NX + 43} ${NY + 34} ${NX + 57} ${NY + 34} ${NX + 57} ${NY + 46}`, {fill: "#ffffff", stroke: "#ffffff", "stroke-width": 3, "stroke-linejoin": "round"});
    UI.text(g, label_text_content, NX + 96, NY + 64, {size: 22, weight: 500, fill: "#6b7280"});
    UI.text(g, amount, NX + NW - 26, NY + 72, {size: 46, weight: 800, anchor: "end", ls: -1});
    return g;
  };
  const ghosts = [0, 1, 2].map(i => UI.rect(ph.g, NX + 14 + i * 12, NY + NH - 10 + i * 12, NW - 28 - i * 24, 30, 14, "#ffffff", {opacity: 0}));
  const notes = [amount1_text_content, amount2_text_content, amount3_text_content].map(a => note(a));
  const badge = UI.g(ph.g, {opacity: 0});
  UI.circle(badge, NX + NW - 6, NY + 4, 24, app_color, {stroke: "#ffffff", "stroke-width": 4});
  const count = UI.text(badge, "2", NX + NW - 6, NY + 14, {size: 26, weight: 800, fill: "#ffffff", anchor: "middle"});

  const big = UI.g(ph.g, {opacity: 0});
  UI.rect(big, NX, NY - 40, NW, 300, 44, "#ffffff", {filter: ctx.shadow});
  UI.rect(big, NX + 28, NY - 12, 48, 48, 13, app_color);
  UI.text(big, total_text_content, cx, NY + 160, {size: 150, weight: 800, anchor: "middle", ls: -5});
  UI.text(big, total_label_text_content, cx, NY + 214, {size: 32, weight: 500, fill: "#8a909c", anchor: "middle"});

  tl.from(ph.g, {y: 60, opacity: 0, duration: .7, ease: "power3.out"}, 0);
  notes.forEach((n, i) => {
    const at = .7 + i * .55;
    tl.fromTo(n, {y: -260, opacity: 0}, {y: 0, opacity: 1, duration: .7, ease: "elastic.out(1, .7)"}, at);
    notes.slice(0, i).forEach((p, k) => tl.to(p, {y: (i - k) * 14, scale: 1 - (i - k) * .05, opacity: 1 - (i - k) * .25, transformOrigin: "50% 100%", duration: .35, ease: "power2.out"}, at + .1));
  });
  tl.to(ghosts, {opacity: .55, duration: .3, stagger: .15}, 2.0);
  tl.to(badge, {opacity: 1, duration: .2}, 1.3);
  tl.to(count, {opacity: 1, duration: .01}, 1.3);
  UI.count(tl, count, "11", 1.9, 1.1, {from: 2, ease: "power1.in"});
  tl.to([...notes, ...ghosts, badge], {opacity: 0, duration: .25}, 3.1);
  tl.fromTo(big, {scale: .7, opacity: 0, transformOrigin: "50% 50%"}, {scale: 1, opacity: 1, duration: .7, ease: "elastic.out(1, .65)"}, 3.15);
  return tl;
}
