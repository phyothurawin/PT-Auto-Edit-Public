const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

// Exercise the editor's drawing and hit-test coordinates together with its actual toggle.
const source = fs.readFileSync(path.join(__dirname, "short-covers.js"), "utf8");
function section(start, end) {
  const a = source.indexOf(start), b = source.indexOf(end, a);
  assert.ok(a >= 0 && b > a);
  return source.slice(a, b);
}
const editor = section("    const autoPosition=k", "    const number=") +
  section('    el("[data-overlap]").onchange=', '    el("[data-match]").onclick=') + "\ncanvasShape";
const lines = ["TEST OFFERS WITH", "SIMPLE", "LANDING PAGES"];
const keys = ["line0", "line1", "line2"];
function fixture(y) {
  const draft = {artwork:{x:0, y, scale:155}, layers:{}, overlap_lines:[]};
  const shapes = Object.fromEntries(keys.map((k,i) => [k, {x:50,y:16+4*i,scale:100,
    w:[.68,.45,.57][i],h:[.035,.063,.035][i],shadow:0}]));
  const toggle = {};
  const context = {draft,shapes,scene:{lines:[...lines],artwork_anchor:[50,18]},iconSlots:[],
    images:shapes,el:()=>toggle,fields(){},paint(){},record(){}};
  const get = vm.runInNewContext(editor, context);
  const rows = () => keys.map(key => get(key));
  return {draft,scene:context.scene,rows,setOverlap:checked => toggle.onchange({target:{checked}})};
}
function separated(rows) {
  let lastEnd = 2.5;
  for (const row of rows) {
    const half = row.scale*row.h/2;
    assert.ok(row.y-half >= lastEnd+.5-1e-8);
    lastEnd = row.y+half;
  }
  assert.ok(lastEnd <= 97+1e-8);
}
test("cover preview fits all rows together at both canvas edges", () => {
  for (const y of [-19, 85]) {
    const f = fixture(y);
    separated(f.rows());
    for (const key of keys) f.draft.layers[key]={y:18,scale:180};
    separated(f.rows());
  }
});
test("only a deliberate overlap on this title persists", () => {
  const f = fixture(-19);
  const initial = f.rows();
  f.setOverlap(true);
  f.rows().forEach((r,i) => assert.ok(Math.abs(initial[i].y-r.y)<1e-8));
  for (const key of keys) f.draft.layers[key].y=20;
  assert.ok(Math.abs(f.rows()[1].y-f.rows()[0].y)<1e-8);
  f.scene.lines[1]="NEW";
  separated(f.rows());
  f.scene.lines[1]=lines[1];
  f.setOverlap(false);
  separated(f.rows());
});
