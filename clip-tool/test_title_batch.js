const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs"), path = require("node:path"), vm = require("node:vm");

function harness(allowClipboard = true) {
  class Element {
    constructor() { this.fields = {}; this.listeners = {}; this.children = []; this.textContent = ""; this.value = ""; }
    querySelector(s) { return this.fields[s] ||= new Element(); }
    append(...v) { this.children.push(...v); }
    replaceChildren(...v) { this.children = v; }
    addEventListener(k, f) { this.listeners[k] = f; }
    removeEventListener(k) { delete this.listeners[k]; }
    setAttribute() {} remove() {} focus() {} select() { this.selected = true; }
    showModal() { this.open = true; } close() { this.open = false; this.listeners.close?.(); }
  }
  const body = new Element(), calls = [], spoken = [];
  let copied;
  const projects = {Shorts:{keys:["B","A"],titles:["Old B","Old A"],stamp:"abc"}};
  const ctx = {document:{body, createElement:() => new Element()}, OUT:"Shorts", CUR:"A",
    names:() => ["B","Ignored","A"], inc:k => k !== "Ignored", say:m => spoken.push(m), load(){},
    navigator:{clipboard:{writeText:async text => { if (!allowClipboard) throw Error("Blocked"); copied = text; }}},
    api:async (url, data = {}) => {
      calls.push(JSON.parse(JSON.stringify([url,data])));
      if (data.action === "prepare") return {text:"Prompt\n\nVideo 1\nBeta\n\nVideo 2\nAlpha", keys:data.keys, stamp:"abc"};
      if (data.action === "targets") return projects[data.out];
      if (data.action === "apply") return {count:2,warnings:[]};
      return {};
    }};
  return {api:vm.runInNewContext(fs.readFileSync(path.join(__dirname, "title-batch.js"),"utf8")+"\nTitleBatch",ctx),
    calls, body, spoken, readCopy:() => copied};
}

test("export copies only selected clips, then records the clipboard order", async () => {
  const h = harness();
  const btn = {textContent:"Copy All Captions"};
  await h.api.copy(btn);
  assert.match(h.readCopy(), /Video 1\nBeta\n\nVideo 2\nAlpha$/);
  assert.deepEqual(h.calls.map(x => [x[1].action, x[1].keys]), [["prepare",["B","A"]],["remember",["B","A"]]]);
  assert.match(h.spoken[0], /2 videos.*characters/);
  assert.equal(btn.disabled,false);
});

test("when Windows/browser clipboard access fails manual copy preserves the complete packet", async () => {
  const h = harness(false);
  await h.api.copy({});
  const modal = h.body.children[0], text = modal.querySelector("textarea");
  assert.equal(text.selected,true);
  assert.match(text.value,/Video 2\nAlpha$/);
  assert.equal(h.calls.length,1);
  await modal.querySelector("[data-done]").onclick();
  assert.equal(h.calls[1][1].action,"remember");
  assert.equal(modal.open,false);
});

test("paste compares every line before Apply and keeps meaningful title numbers", async () => {
  const h = harness();
  await h.api.paste();
  const modal = h.body.children[0], input = modal.querySelector("textarea"), apply = modal.querySelector("[data-apply]");
  input.value = "One only";
  input.oninput();
  assert.equal(apply.disabled,true);
  input.value = "3 Ways to Save\r\n\r\nA Better Demo";
  input.oninput();
  assert.equal(apply.disabled,false);
  const table = modal.querySelector("tbody");
  assert.deepEqual(table.children.map(r => r.children.map(c => c.textContent)), [["1","Old B","3 Ways to Save"],["2","Old A","A Better Demo"]]);
  await apply.onclick();
  assert.deepEqual(h.calls.find(x => x[1].action === "apply")[1],{out:"Shorts",action:"apply",clip:"A",stamp:"abc",originals:["Old B","Old A"],titles:["3 Ways to Save","A Better Demo"]});
});

test("both tools use the shared clipboard title dialog", () => {
  const html = fs.readFileSync(path.join(__dirname,"ui.html"),"utf8");
  assert.match(html,/<script src="\/title-batch.js"><\/script>/);
  assert.match(html,/<button[^>]*type="button".*?onclick="TitleBatch.copy\(this\)"[^>]*>Copy All Captions/);
  const batch = fs.readFileSync(path.join(__dirname,"batch.html"),"utf8");
  assert.match(html,/Paste new titles[^\n]+TitleBatch.paste\(\)/);
  assert.doesNotMatch(html,/New titles file…/);
  assert.match(batch,/window.batchSelectedItems=/);
  assert.match(batch,/Export SRT only/);
  assert.doesNotMatch(batch,/Copy all video subtitle/i);
  assert.match(html.slice(html.indexOf("function drawCard()"),html.indexOf("function drawExport()")),/Copy All Captions/);
  assert.doesNotMatch(html.slice(html.indexOf("function drawExport()")),/TitleBatch.copy/);
  assert.match(batch,/w.batchCoverGallery\(\)/);
  assert.doesNotMatch(html,/if\(D.p.batch\)return opener/);
  for (const [,source] of batch.matchAll(/<script>([\s\S]*?)<\/script>/g)) new vm.Script(source);
  for (const [,source] of html.matchAll(/<script>([\s\S]*?)<\/script>/g)) new vm.Script(source);
});


// PT_SUBTITLE_TOOLS_V1
