const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const intake = fs.readFileSync(path.join(__dirname,"clip-intake.js"),"utf8");

function setup(job) {
  const controls = new Map(), node = sel => {
    if (!controls.has(sel)) controls.set(sel,{});
    return controls.get(sel);
  };
  const root = {classList:{add(){}},querySelector:node,querySelectorAll:()=>[]};
  const listing = {source:"video.mp4",options:[{id:"plan.json",mode:"vertical"}],job};
  const env = {window:{addEventListener(){}},OUT:"project",SET:{words:true,proxy:false},$:()=>root,
    location:{search:""},EditorExport:{toolbar(){},hasRun:async()=>false},URLSearchParams,
    choosePlanFile(){},copyChatGPT(){},clearTimeout(){},setTimeout(){},esc:String,api:async url=>{
      if(url.startsWith("/api/intake-preview"))return {rows:[{title:"A",seconds:4}],mode:"vertical",seconds:4,warnings:[]};
      if(url.startsWith("/api/intake-status"))return job;
      return listing;
    }};
  return {app:vm.runInNewContext(intake+"\nClipIntake",env),root,node};
}

test("new setup ignores a saved transcription preference and a completed job's choice",async()=>{
  const {app,root,node}=setup({state:"done",words:true,choice:"plan.json",mode:"vertical"});
  await app.open();
  assert.match(root.innerHTML,/data-words\s*>/);
  assert.match(root.innerHTML,/data-transcript-note hidden/);
  node("[data-words]").onchange({target:{checked:true}});
  assert.equal(node("[data-transcript-note]").hidden,false);
  node("[data-words]").onchange({target:{checked:false}});
  assert.equal(node("[data-transcript-note]").hidden,true);
  assert.match(root.innerHTML,/<label data-hint="[^"]*lighter video[^"]*"><input[^>]*data-proxy/);
  assert.match(root.innerHTML,/<label data-hint="[^"]*word captions[^"]*"><input[^>]*data-words/);
});
test("a job already running displays its real, locked transcription choice",async()=>{
  const {app,root}=setup({state:"running",words:true,choice:"plan.json",mode:"vertical"});
  await app.open();
  assert.match(root.innerHTML,/<fieldset disabled>/);
  assert.match(root.innerHTML,/data-words checked/);
  assert.doesNotMatch(root.innerHTML,/data-transcript-note hidden/);
});
