// Smoke test for the editor page: opens the real page in Chrome, checks the layers, subtitles and the timeline, takes a screenshot.
const puppeteer = require("puppeteer");
const proj = process.argv[2], out = process.argv[3] || "editor.png", port = process.argv[4] || "8766";
(async () => {
  const b = await puppeteer.launch({headless: "new", executablePath: process.env.CHROME || "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe", args: ["--no-sandbox", "--autoplay-policy=no-user-gesture-required"]});
  const p = await b.newPage(); await p.setViewport({width: 1500, height: 900});
  const errs = []; p.on("pageerror", e => errs.push(String(e))); p.on("console", m => m.type() == "error" && !m.text().startsWith("Failed to load resource") && errs.push(m.text())); p.on("response", r => r.status() >= 400 && !r.url().includes("favicon") && errs.push(r.status() + " " + decodeURIComponent(r.url()).slice(0, 250)));
  await p.goto(`http://localhost:${port}/editor#proj=${encodeURIComponent(proj)}`, {waitUntil: "networkidle0"});
  await p.waitForFunction(() => document.querySelector("#vid").readyState >= 2, {timeout: 20000});
  await p.evaluate(() => { document.querySelector("#vid").currentTime = 5.2; });
  await new Promise(r => setTimeout(r, 1500));
  const r = await p.evaluate(() => ({
    layers: P.layers.length, bars: document.querySelectorAll(".bar.text,.bar.image").length, subBars: document.querySelectorAll(".bar.subs").length,
    sub: (document.querySelector("#sub") || {}).innerText || null, items: document.querySelectorAll("#ov .it").length, visibleItems: [...document.querySelectorAll("#ov .it")].filter(e => e.style.display != "none").length,
    imgOk: [...document.querySelectorAll("#ov .it img")].map(i => i.naturalWidth > 0),
  }));
  console.log(JSON.stringify(r));
  await p.click("#addAsset"); await p.click("#apText"); await new Promise(r => setTimeout(r, 800));
  console.log("after +Text layers:", await p.evaluate(() => P.layers.length), "panel:", await p.evaluate(() => document.querySelector("#side h3").textContent));
  // Phase 2: Video lane, cut / delete / uncut, B-roll playback, settings popup
  const n0 = await p.evaluate(() => { P.segs = [[0, P.duration]]; P.layers = P.layers.filter(l => l.type != "text"); selSeg = selGap = null; renderTL(); return P.segs.length; });
  await p.evaluate(() => { document.querySelector("#vid").currentTime = 3; }); await new Promise(r => setTimeout(r, 600));
  await p.click("#cutBtn"); const afterCut = await p.evaluate(() => P.segs.length);
  await p.evaluate(() => { document.querySelector("#vid").currentTime = 3.5; }); await new Promise(r => setTimeout(r, 400));
  await p.click("#delSeg"); const afterDel = await p.evaluate(() => ({segs: JSON.stringify(P.segs), gaps: document.querySelectorAll(".gap").length, vbars: document.querySelectorAll(".bar.video").length, label: document.querySelector("#time").textContent}));
  await p.click("#undelBtn"); const afterUn = await p.evaluate(() => P.segs.length);
  await p.evaluate(() => { document.querySelector("#vid").currentTime = 3.1; }); await new Promise(r => setTimeout(r, 400));
  await p.click("#uncutBtn"); const afterJoin = await p.evaluate(() => P.segs.length);
  await p.click("#undoBtn"); const afterUndo = await p.evaluate(() => P.segs.length);
  await p.click("#redoBtn"); const afterRedo = await p.evaluate(() => P.segs.length);
  await p.click("#undoBtn");
  await p.evaluate(() => { document.querySelector("#vid").currentTime = 6; }); await new Promise(r => setTimeout(r, 400));
  await p.keyboard.press("ArrowUp"); const up = await p.evaluate(() => +document.querySelector("#vid").currentTime.toFixed(2));
  await p.keyboard.press("ArrowDown"); const down = await p.evaluate(() => +document.querySelector("#vid").currentTime.toFixed(2));
  await p.evaluate(() => { document.querySelector("#vid").currentTime = 8; }); await new Promise(r => setTimeout(r, 400));
  await p.keyboard.press("c"); const keyCut = await p.evaluate(() => P.segs.length);
  await p.keyboard.down("Control"); await p.keyboard.press("z"); await p.keyboard.up("Control"); const keyUndo = await p.evaluate(() => P.segs.length);
  const z0 = await p.evaluate(() => ZOOM);
  await p.evaluate(() => document.querySelector("#scroll").dispatchEvent(new WheelEvent("wheel", {deltaY: -100, ctrlKey: true, bubbles: true, cancelable: true, clientX: 300})));
  await p.click("#zin"); const z1 = await p.evaluate(() => ZOOM);
  await p.evaluate(() => { document.querySelector("#zoom").value = 1; document.querySelector("#zoom").dispatchEvent(new Event("input")); });
  const sel0 = await p.evaluate(() => { const r = document.createRange(); r.selectNodeContents(document.querySelector("#ruler")); getSelection().removeAllRanges(); return getComputedStyle(document.querySelector("#tl")).userSelect; });
  console.log("phase2b:", JSON.stringify({afterJoin, afterUndo, afterRedo, up, down, keyCut, keyUndo, z0, z1, sel0}));
  if (afterJoin != 1 || afterUndo != 2 || afterRedo != 1 || !(up < 6) || !(down > 6) || keyCut != 3 || keyUndo != 2 || !(z1 > z0 * 1.2) || sel0 != "none") errs.push("phase2b checks failed");
  await p.evaluate(async () => { if (!P.layers.some(l => l.type == "broll")) { const c = (await get("/api/ed/brolls")).clips[0]; P.layers.push({type: "broll", path: c.path, track: 1, t0: 8, t1: 11, in: 0, x: .5, y: .5, w: 1}); await flush(); } });
  await p.evaluate(() => { P.layers = P.layers.filter(l => l.type == "broll").slice(0, 1); const L = P.layers[0]; L.t0 = 8; L.t1 = 11; L.w = 1; renderTL(); document.querySelector("#vid").currentTime = 9; }); await new Promise(r => setTimeout(r, 1500));
  const br = await p.evaluate(() => { const v = document.querySelector("#bro .it.bro video"); return v ? {ready: v.readyState, muted: v.muted, time: +v.currentTime.toFixed(2)} : null; });
  await p.click("#editorTools summary"); await p.click("#setBtn"); await p.waitForSelector("#sx",{visible:true});
  const st = await p.evaluate(() => ({open: getComputedStyle(document.querySelector("#pop")).display, fields: document.querySelectorAll("#card [data-s]").length}));
  await p.evaluate(() => document.querySelector("#sx").click());
  await p.evaluate(() => { addBrollClip(); }); await new Promise(r => setTimeout(r, 2500));
  const grp = await p.evaluate(() => ({chips: document.querySelectorAll("#card .chips button").length, secs: [...document.querySelectorAll("#card .sec")].slice(0, 6).map(s => s.textContent.trim())}));
  await p.screenshot({path: out.replace(".png", "-broll.png")});
  await p.evaluate(() => document.querySelector("#bdx").click());
  console.log("brollgroups:", JSON.stringify(grp)); if (grp.chips < 2 || !grp.secs.length) errs.push("broll grouping failed");
  console.log("phase2:", JSON.stringify({n0, afterCut, afterDel, afterUn, br, st}));
  if (afterCut != 2 || afterDel.vbars != 1 || afterDel.gaps != 1 || afterUn != 2 || !br || br.muted || br.ready < 2 || st.fields != 3) errs.push("phase2 checks failed");
  // Phase 3: Effects tab, nesting, effect layer
  await p.evaluate(() => { P.layers = P.layers.filter(l => l.type == "broll").slice(0, 1); select(null); vid.currentTime=2; renderTL(); });
  const fx0 = await p.evaluate(() => ({tabs: document.querySelectorAll("[data-tab]").length, motionBtn: !!document.querySelector("#createBtn"), fxCards: document.querySelectorAll("#fxbar .fxc").length, locked: document.querySelectorAll(".bar.lock").length, videoBars: document.querySelectorAll(".bar.video").length, brollBars: document.querySelectorAll(".bar.broll").length}));
  await p.evaluate(() => { document.querySelector("#fxbar [data-fx=vignette]").click(); });
  await new Promise(r => setTimeout(r, 300));
  const fx1 = await p.evaluate(() => { const L = P.layers.find(l => l.type == "fx"); return {has: !!L, whole: L && L.t0 == P.segs[0][0] && L.t1 == P.segs[0][1], bar: document.querySelectorAll(".bar.fx").length, panel: document.querySelector("#side h3").textContent}; });
  await p.evaluate(() => { document.querySelector("#vid").currentTime = 2; }); await new Promise(r => setTimeout(r, 500));
  const fx2 = await p.evaluate(() => { const e = document.querySelector("#ov .fxl"); return e ? {on: e.style.display != "none", bg: e.style.background.slice(0, 40)} : null; });
  await p.evaluate(() => { const L = P.layers.find(l => l.type == "fx"); L.kind = "blur"; renderSide(); drawOv(); });
  await p.screenshot({path: out.replace(".png", "-fx.png")});
  const segsBefore = await p.evaluate(() => P.segs.length); await p.evaluate(() => { document.querySelector("#vid").currentTime = 12; }); await new Promise(r => setTimeout(r, 400)); await p.keyboard.press("c");
  const segsFx = await p.evaluate(() => P.segs.length);
  const fx3 = await p.evaluate(() => ({locked: document.querySelectorAll(".bar.lock").length, fxBars: document.querySelectorAll(".bar.fx").length, videoBars: document.querySelectorAll(".bar.video").length, cutVisible: getComputedStyle(document.querySelector("#cutBtn")).display}));
  console.log("phase3:", JSON.stringify({fx0, fx1, fx2, segsFx, fx3}));
  if (fx0.tabs != 0 || !fx0.motionBtn || fx0.fxCards < 10 || fx0.locked != 0 || fx0.videoBars < 1 || fx0.brollBars != 1) errs.push("fx tab should show every row, nothing locked");
  if (!fx1.has || !fx1.whole || fx1.bar != 1 || fx1.panel != "Effect") errs.push("add effect failed");
  if (!fx2 || !fx2.on) errs.push("effect preview not showing");
  if (segsFx != segsBefore + 1) errs.push("cutting should work on the Effects tab");
  if (fx3.locked != 0 || fx3.fxBars != 1 || fx3.videoBars < 2 || fx3.cutVisible == "none") errs.push("edit tab nesting failed");
  // timed effect added at the start of the clip under the red line
  const tm = await p.evaluate(async () => { const b = P.layers.find(l => l.type == "broll"); select(b); vid.currentTime = b.t0 + .5; document.querySelector("#fxbar [data-fx=flash]").click(); const L = sel; return {kind: L.kind, t0: L.t0, bt0: b.t0, len: +(L.t1 - L.t0).toFixed(2)}; });
  console.log("timed:", JSON.stringify(tm)); if (tm.kind != "flash" || Math.abs(tm.t0 - tm.bt0) > .02 || tm.len != 3) errs.push("timed effect should start at the clip");
  await p.evaluate(() => { P.layers = P.layers.filter(l => l.type != "fx"); renderTL(); });
  // live preview of timed effects: zoom moves the picture, shake moves it, chroma sets a filter, flash lights up
  const lv = await p.evaluate(() => {
    const out = {}, sc = document.querySelector("#scene");
    for (const kind of ["zoomin", "shake", "chroma", "flash", "lensblur", "burn"]) {
      P.layers = [{type: "fx", kind, strength: .8, size: .6, t0: 2, t1: 4}]; vid.currentTime = 3; drawOv();
      const f = document.querySelector("#ov .fxl");
      out[kind] = {tf: sc.style.transform, fl: sc.style.filter, op: f ? f.style.opacity : "", bf: f ? f.style.backdropFilter : ""};
    }
    P.layers = []; drawOv(); out.none = sc.style.transform; return out;
  });
  console.log("live:", JSON.stringify(lv));
  if (!/scale\(1\.[0-9]*[1-9]/.test(lv.zoomin.tf) || !lv.shake.tf || !lv.chroma.fl.includes("fxchroma") || !(+lv.flash.op > 0) || !lv.lensblur.bf || !(+lv.burn.op > 0) || lv.none) errs.push("live preview of timed effects not working");
  // Motion tab: add a text animation, it plays in the preview
  const mo = await p.evaluate(async () => {
    P.layers = []; document.querySelector("#createBtn").click();
    document.querySelector('[data-crt="text"]').click();
    const cards = document.querySelectorAll("#crList .crc[data-id]").length;
    document.querySelector("#crList .crc[data-id=pop]").click();
    const L = CRDOC.pieces.at(-1);
    L.rt0 = 1; L.rt1 = 4; L.text = "Hello"; CRT = 1.05; crDraw();
    const el = CREL.get(L), chars = [...el.querySelectorAll(".mt span")].filter(s => !s.children.length);
    const early = +getComputedStyle(chars[0]).opacity;
    CRT = 3.5; crDraw(); const late = +getComputedStyle(chars[0]).opacity;
    document.querySelector('[data-crt="library"]').click();
    const lib = document.querySelectorAll("#crMid .mli").length;
    document.querySelector("#crBack").click();
    select(null); return {chars: chars.length, early, late, lib, cards, popShut: !CROPEN, type: L.type};
  });
  console.log("motion:", JSON.stringify(mo));
  if (mo.type != "motion" || mo.chars != 5 || !(mo.early < .5) || !(mo.late > .95) || mo.lib < 11 || mo.cards < 11 || !mo.popShut) errs.push("motion button/library failed");
  // Custom After Effects-style presets (ffx-presets.js) play in the preview too
  const ff = await p.evaluate(async () => {
    P.layers = []; const out = {};
    for (const id of ["ffx-rightleft", "ffx-blurup", "ffx-blurwide", "ffx-chroma", "ffx-pop"]) {
      const L = {...defText(),type:"motion",anim:id,x:.5,y:.5,d:1,t0:1,t1:4,text:"Hello there"}; P.layers=[L];
      vid.currentTime = 1.0; drawOv(); const el = document.querySelector("#ov .it.mo"), a = el.querySelector(".mt").style.cssText + "|" + (el.querySelector(".mt span") ? el.querySelector(".mt span").style.cssText : "");
      vid.currentTime = 3.5; drawOv(); const b = el.querySelector(".mt").style.cssText + "|" + (el.querySelector(".mt span") ? el.querySelector(".mt span").style.cssText : "");
      out[id] = {moved: a != b, err: Object.keys(MOERR).length}; P.layers = []; drawOv();
    }
    P.layers = []; select(null); return out;
  });
  console.log("ffx:", JSON.stringify(ff));
  for (const k in ff) if (!ff[k].moved || ff[k].err) errs.push("ffx preset " + k + " not animating");
  await p.evaluate(() => document.querySelector('#createBtn').click()); await new Promise(r => setTimeout(r, 900)); await p.screenshot({path: out.replace('.png', '-mo.png')}); await p.evaluate(() => document.querySelector('#crBack').click());
  const foc = [];
  for (const sel of ["#zout", "#zoom", "#fxbar [data-fx=vignette]"]) {
    await p.evaluate(() => { P.layers = []; select(null); vid.pause(); });
    await p.click(sel); await p.keyboard.press("Space"); await new Promise(r => setTimeout(r, 300));
    foc.push(await p.evaluate(() => ({active: document.activeElement.tagName, playing: !vid.paused})));
    await p.keyboard.press("Space");
  }
  console.log("focus:", JSON.stringify(foc));
  if (foc.some(f => f.active != "BODY" || !f.playing)) errs.push("space should play the video right after clicking a button or slider");
  const fxl = await p.evaluate(() => { const f = document.querySelector("#fxbar").getBoundingClientRect(), s = document.querySelector("#stage").getBoundingClientRect(); return {fxRight: f.right, stageLeft: s.left, fxBottom: f.bottom, tlTop: document.querySelector("#tl").getBoundingClientRect().top}; });
  console.log("fxbar:", JSON.stringify(fxl)); if (fxl.fxRight > fxl.stageLeft || fxl.fxBottom > fxl.tlTop) errs.push("effect cards overlap the video or the timeline");
  await p.screenshot({path: out}); console.log("errors:", JSON.stringify(errs)); await b.close();
  process.exit(errs.length ? 1 : 0);
})();

