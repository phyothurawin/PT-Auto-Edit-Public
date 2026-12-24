const {test} = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

test("Opening a disabled Batch cover reads it once and leaves it disabled", async () => {
  let open=true;
  const writes=[],plans=[],box={dataset:{},hasChildNodes:()=>false};
  const ctx={OUT:"Batch",CUR:"first",D:{p:{mode:"vertical",batch:"batch"},cover_revision:"before"},
    dec:()=>({cover:{enabled:false}}),flow:()=>[{}],featureIsOpen:()=>open,$:id=>id==="#cover-options"?box:null,
    decide:(...data)=>writes.push(data),api:async url=>{plans.push(url);return {cfg:{enabled:false},end:.1};},
    URLSearchParams,paintOpening:()=>{},paintCaptions:()=>{},esc:String,say:()=>{}};
  const covers=vm.runInNewContext(fs.readFileSync(path.join(__dirname,"short-covers.js"),"utf8")+"\nCovers",ctx);
  covers.activate();await Promise.all([covers.mount(),covers.mount()]);
  assert.equal(plans.length,1);assert.deepEqual(writes,[]);assert.equal(covers.enabled("first"),false);
  open=false;covers.mount();open=true;covers.activate();await covers.mount();
  assert.equal(plans.length,1);assert.deepEqual(writes,[]);
});

test("livestream preview and cover inspector only read settings for a missing cover", async () => {
  let open=false;
  const writes=[],plans=[],box={dataset:{},hasChildNodes:()=>false};
  const ctx={OUT:"Shorts",CUR:"First",D:{p:{mode:"vertical",cover_default:{enabled:true}},saved_covers:{First:false}},
    dec:()=>({}),flow:()=>[{}],featureIsOpen:()=>open,$:id=>id==="#cover-options"?box:null,
    decide:(...args)=>writes.push(args),api:async url=>{plans.push(url);return {cfg:{enabled:true},end:.1};},
    URLSearchParams,paintOpening:()=>{},paintCaptions:()=>{},esc:String,say:()=>{}};
  const covers=vm.runInNewContext(fs.readFileSync(path.join(__dirname,"short-covers.js"),"utf8")+"\nCovers",ctx);
  covers.mount();assert.equal(plans.length,0);
  open=true;covers.activate();await covers.mount();
  assert.deepEqual(writes,[]);assert.equal(covers.enabled("First"),false);
  assert.equal(plans.length,1);assert.match(plans[0],/^\/api\/cover-plan/);
  assert.doesNotMatch(box.innerHTML,/<img src=/);
});

test("one-second timing works independently of the opening cover and bulk copies just timing", async () => {
  const writes=[],box={dataset:{},hasChildNodes:()=>false};
  const ctx={OUT:"Shorts",CUR:"First",D:{p:{mode:"vertical",fps:30},saved_covers:{First:true},cover_revision:"r1"},
    dec:()=>({cover:{enabled:false,at_one_second:true}}),flow:()=>[{}],featureIsOpen:()=>true,
    $:id=>id==="#cover-options"?box:null,URLSearchParams,esc:String,paintOpening(){},paintCaptions(){},say(){},
    api:async()=>({cfg:{enabled:false,at_one_second:true},end:.1,pick_end:3}),
    decide:async(action,data)=>{writes.push({action,...data});return {cover_timing:{clips:40,locked:0,missing:0,short:0}};}};
  const covers=vm.runInNewContext(fs.readFileSync(path.join(__dirname,"short-covers.js"),"utf8")+"\nCovers",ctx);
  covers.activate();await covers.mount();
  assert.match(box.innerHTML,/data-second-cover checked/);
  assert.match(box.innerHTML,/Apply to all/);
  assert.equal(covers.opening(0),false);
  assert.equal(covers.opening(1),true);
  assert.equal(covers.opening(1+1/30),false);
  await covers.timing(false,true);
  assert.deepEqual(writes,[{action:"coversecond",clip:"First",out:"Shorts",value:false,all:true}]);
});

test("Capture saves a manual thumbnail even with timing off and never opens Adjust", async () => {
  const writes=[],video={readyState:4,currentTime:4,paused:true,pause(){}};
  const meter={hidden:true},box={dataset:{},querySelector:()=>meter,querySelectorAll:()=>[]};
  const ctx={OUT:"Shorts",CUR:"First",D:{p:{mode:"vertical"},saved_covers:{},cover_revision:"a"},
    dec:()=>({}),featureIsOpen:()=>true,$:id=>id==="#cover-options"?box:null,V:()=>video,
    activePanel:"",esc:String,URLSearchParams,paintOpening(){},paintCaptions(){},flow:()=>[],brollPreviewTime:()=>2,
    api:async()=>({cfg:{enabled:false},end:.1,pick_end:12}),crypto:{randomUUID:()=>"id"},
    CoverPreviewFrame:{waitForPicture:async()=>{},picture:async()=>({})},SourceRuler:{inspecting:()=>true},
    fetch:async()=>({ok:true,json:async()=>({capture:"abc",source_time:4})}),say:assert.fail,
    decide:async(action,data)=>{writes.push({action,...data});ctx.D.saved_covers.First=true;ctx.D.cover_revision="b";}};
  const covers=vm.runInNewContext(fs.readFileSync(path.join(__dirname,"short-covers.js"),"utf8")+"\nCovers",ctx);
  await covers.mount();
  await Promise.all([covers.capture(),covers.capture()]);
  assert.equal(writes.length,1);
  assert.equal(writes[0].manual,true);
  assert.equal(writes[0].value.capture,"abc");
  assert.equal(writes[0].value.snapshot,null);
  assert.equal("enabled" in writes[0].value,false);
  assert.equal(covers.enabled("First"),false);
  assert.match(box.innerHTML,/img src="\/api\/cover-thumb/);
  assert.equal(box.innerHTML.match(/Covers.expand\(\)/g).length,1);
});
