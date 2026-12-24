// Size: 900x800
// Name: UI: Drag → booked
// A calendar: a cursor drags an event onto a day and time; it snaps into its slot, turns purple and gets its title and an avatar.
export function initMotion(host) {
  const day1_text_content = "Thu";
  const date1_text_content = "16";
  const day2_text_content = "Fri";
  const date2_text_content = "17";
  const event_text_content = "Call with Sam";
  const time_text_content = "11:00";
  const drag_color = "#2f7cf6";
  const booked_color = "#a855f7";

  const ctx = UI.stage(host), tl = gsap.timeline();
  const card = UI.card(ctx.g, ctx, 110, 90, 680, 620, {r: 48});
  [0, 1, 2].forEach(i => UI.circle(card, 160 + i * 24, 134, 7, "#d5d9e0"));
  UI.text(card, day1_text_content, 250, 214, {size: 26, weight: 500, fill: "#7b818c"});
  UI.text(card, date1_text_content, 310, 222, {size: 72, weight: 800, ls: -2});
  UI.text(card, day2_text_content, 520, 214, {size: 26, weight: 500, fill: "#b4b9c2"});
  UI.text(card, date2_text_content, 570, 222, {size: 72, weight: 700, fill: "#b4b9c2", ls: -2});
  ["10:00", "11:00", "12:00"].forEach((t, i) => { const y = 300 + i * 125; UI.text(card, t, 150, y + 8, {size: 20, weight: 500, fill: "#9aa1ab"}); UI.rect(card, 240, y, 510, 2, 1, "#eceef2"); });
  UI.rect(card, 495, 260, 2, 420, 1, "#eceef2");

  const ev = UI.g(ctx.g), EW = 230, EH = 112;
  const bg = UI.rect(ev, 0, 0, EW, EH, 20, drag_color, {filter: ctx.small});
  UI.rect(ev, 0, 0, EW, EH / 2, 20, "#ffffff", {opacity: .14});
  const times = ["10:00", "10:30", "11:00"].map((t, i) => UI.text(ev, t, 22, 46, {size: 30, weight: 700, fill: "#ffffff", op: i ? 0 : 1}));
  UI.rect(ev, EW / 2 - 22, EH - 16, 44, 5, 2.5, "#ffffff", {opacity: .7});
  const booked = UI.g(ev, {opacity: 0});
  UI.text(booked, event_text_content, 22, 44, {size: 28, weight: 700, fill: "#ffffff"});
  UI.text(booked, time_text_content, EW - 20, 92, {size: 22, weight: 600, fill: "#ffffff", anchor: "end", op: .85});
  const av = UI.g(booked);
  UI.circle(av, 44, 80, 20, "#ffffff"); UI.circle(av, 44, 80, 16, UI.grad(ctx, [[0, "#7db7ff"], [1, drag_color]]));
  UI.circle(av, 44, 75, 6, "#ffffff"); UI.path(av, "M34 90 C36 82 52 82 54 90", {fill: "#ffffff"});
  const cur = UI.cursor(ctx.g, ctx);
  const A = [515, 303], B = [255, 428];  // Fri 10:00 -> Thu 11:00 (the hour lines are at y 300, 425, 550)

  tl.from(card, {y: 50, opacity: 0, duration: .6, ease: "power3.out"}, 0);
  tl.fromTo(ev, {x: A[0], y: A[1], opacity: 0, scale: .9}, {opacity: 1, scale: 1, duration: .4, ease: "back.out(2)"}, .4);
  tl.fromTo(cur, {x: 760, y: 640, opacity: 0}, {x: A[0] + 150, y: A[1] + 70, opacity: 1, duration: .6, ease: "power3.out"}, .6);
  tl.to(ev, {scale: 1.06, rotation: -3, transformOrigin: "50% 50%", duration: .2}, 1.25);
  tl.to(ev, {x: B[0], y: B[1], duration: .9, ease: "power2.inOut"}, 1.35).to(cur, {x: B[0] + 150, y: B[1] + 70, duration: .9, ease: "power2.inOut"}, 1.35);
  tl.set(times[0], {opacity: 0}, 1.6).set(times[1], {opacity: 1}, 1.6).set(times[1], {opacity: 0}, 1.95).set(times[2], {opacity: 1}, 1.95);
  tl.to(ev, {scale: 1, rotation: 0, duration: .45, ease: "back.out(3)"}, 2.25);
  tl.to(cur, {x: 820, y: 720, opacity: 0, duration: .6, ease: "power2.in"}, 2.35);
  tl.to(bg, {attr: {fill: booked_color}, duration: .35}, 2.35);
  tl.to(times[2], {opacity: 0, duration: .2}, 2.4);
  tl.to(booked, {opacity: 1, duration: .25}, 2.5);
  tl.fromTo(av, {y: -40, opacity: 0}, {y: 0, opacity: 1, duration: .6, ease: "bounce.out"}, 2.6);
  return tl;
}
