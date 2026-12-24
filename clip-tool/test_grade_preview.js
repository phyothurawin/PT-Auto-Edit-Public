// Run with node --test test_grade_preview.js from clip-tool.
const {test} = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

function setup() {
  const requests = [], draws = [], timers = [];
  const context = {
    D: null, URLSearchParams,
    document: {createElement: () => new EventTarget()},
    createGradeRenderer: canvas => (...args) => {draws.push(args); return canvas;},
    setTimeout: callback => timers.push(callback),
    requestAnimationFrame: () => 1,
    fetch: async url => {
      requests.push(JSON.parse(new URL(url, "http://localhost").searchParams.get("recipe")));
      return {ok: true, arrayBuffer: async () => new ArrayBuffer(33**3*3)};
    },
  };
  const script = ["color-preview.js","layer-styles.js"].map(name => fs.readFileSync(path.join(__dirname,name), "utf8")).join("\n");
  const preview = vm.runInNewContext(script + "\nColorPreview", context);
  const source = Object.assign(new EventTarget(), {currentSrc: "proxy.mp4", videoWidth: 1280,
    videoHeight: 720, currentTime: 2, paused: false});
  return {preview, source, requests, draws, timers};
}

test("camera and screen share a graded picture until the frame or look changes", () => {
  const {preview, source, draws} = setup();
  const render = (look, id) => preview.picture(source, look, id, source.currentTime);
  render({sharpen: 20}, "camera");
  render({sharpen: 20, detail: 0}, "screen");
  assert.equal(draws.length, 1);
  source.currentTime += .04;
  render({sharpen: 20}, "screen");
  render({detail: 35}, "camera");
  assert.equal(draws.length, 3);
  source.dispatchEvent(new Event("seeked"));
  render({detail: 35}, "camera");
  assert.equal(draws.length, 4);
  assert.equal(render({}, "screen"), source);
});

test("a scrub requests the latest tone for each layer and reuses it across detail edits", async () => {
  const {preview, requests, timers} = setup();
  for(let temperature=1; temperature<=40; temperature++)preview.lookup({temperature}, "screen");
  preview.lookup({tint: -5, sharpen: 18}, "camera");
  assert.equal(timers.length, 1);
  timers.shift()();
  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(requests, [{temperature: 40}, {tint: -5}]);
  const table = preview.lookup({tint: -5}, "camera");
  assert.ok(table);
  assert.equal(preview.lookup({detail: 64, tint: -5}, "camera"), table);
  assert.equal(timers.length, 0);
});
