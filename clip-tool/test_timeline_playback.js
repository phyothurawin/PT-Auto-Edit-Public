const test=require("node:test");
const assert=require("node:assert/strict");
const fs=require("node:fs"),path=require("node:path"),vm=require("node:vm");
const read=file=>fs.readFileSync(path.join(__dirname,file),"utf8");
const playback=read("timeline-playback.js"),ui=read("ui.html"),batch=read("batch.html");
function section(src,start,end) {
  const a=src.indexOf(start),b=src.indexOf(end,a);
  assert.ok(a>=0 && b>a);
  return src.slice(a,b);
}
function harness(storage=new Map(),search="") {
  const nodes=new Map();
  const $=id=>{
    if(!nodes.has(id))nodes.set(id,{dataset:{},setAttribute(k,v){this[k]=v;},getBoundingClientRect(){return {width:100};}});
    return nodes.get(id);
  };
  const video={currentTime:1,paused:true,ended:false,seeking:false,play(){this.paused=false;this.ended=false;return Promise.resolve();},pause(){this.paused=true;}};
  const clips={late:[[18,21]],skip:[[12,14]],current:[[1,3],[5,7]],empty:[],middle:[[9,11]]};

  const ctx=vm.createContext({$,location:{search},URLSearchParams,V:()=>video,OUT:"A",CUR:"current",D:{p:{duration:30}},MODE:"sel",PLAY:null,
    inc:c=>c!=="skip",names:()=>Object.keys(clips),flow:c=>clips[c].map(([s,e])=>({s,e})),SourceRuler:{leave(){}},
    localStorage:{getItem:k=>storage.get(k),setItem:(k,v)=>storage.set(k,v)},parkVersion:0,frameNavigation:0,
    selectClip:c=>{ctx.CUR=c;},say:()=>{},parent:{},tlRange:()=>({a:0,b:30,w:30}),timelineTime:x=>x,
    kept:c=>clips[c].map(([s,e])=>({s,e})),parkAtEdge:()=>{throw Error("unexpected edge");}});
  const api=vm.runInContext(playback+"\nTimelinePlayback",ctx);
  vm.runInContext(section(ui,"function parkAt(time","function timelineTime(")+section(ui,"function parkTimelineAt(","async function parkAtEdge"),ctx);
  function boundary(native=false){video.currentTime=ctx.PLAY.R[ctx.PLAY.k][1];video.ended=native;video.paused=native;api.advance(native);}
  return {ctx,api,video,boundary,storage,$};
}
test("Whole Video seeks with Auto Play on or off and ignores a stored Loop one",()=>{
  const {ctx,api,video,$}=harness();
  api.cycleLoop();api.cycleLoop();api.whole();
  assert.equal($("#timeline-loop").disabled,true);
  ctx.parkTimelineAt(13,13);assert.equal(video.paused,true);assert.equal(video.currentTime,13);
  api.toggleAuto();
  ctx.parkTimelineAt(16,16);assert.equal(video.paused,true);
  api.whole();ctx.parkTimelineAt(19,19);assert.equal(video.paused,false);assert.equal(video.currentTime,19);
  video.ended=true;video.paused=true;api.advance(true);assert.equal(video.paused,true);
});
test("Selected Parts seeks into kept speech, skips gaps, and ends or repeats complete clips",()=>{
  const {ctx,api,video,boundary}=harness();
  api.toggleAuto();api.selected();ctx.parkTimelineAt(4,4);
  assert.equal(video.currentTime,5);assert.equal(ctx.PLAY.k,1);
  boundary();assert.equal(video.paused,true);
  api.cycleLoop();api.cycleLoop();api.selected(-1);
  boundary();assert.equal(video.currentTime,5);
  boundary(true);assert.equal(ctx.CUR,"current");assert.equal(video.currentTime,1);assert.equal(video.paused,false);
  api.toggleAuto();ctx.parkTimelineAt(6,6);assert.equal(video.paused,true);assert.equal(ctx.PLAY,null);
});
test("Loop all moves in timeline order, skips excluded or empty clips and wraps",()=>{
  const {ctx,api,boundary}=harness();
  api.cycleLoop();api.selected(-1);
  boundary();boundary();assert.equal(ctx.CUR,"middle");
  boundary();assert.equal(ctx.CUR,"late");
  boundary(true);assert.equal(ctx.CUR,"current");
  ctx.inc=()=>false;boundary();boundary();assert.equal(ctx.PLAY,null);
});
test("motion and cut auditions keep their own ending even with Loop all",()=>{
  const {ctx,api,video,boundary}=harness();
  api.cycleLoop();ctx.PLAY={k:0,R:[[1,2],[3,4]],returnAt:6};
  video.play();boundary();assert.equal(video.currentTime,3);
  boundary(true);assert.equal(video.paused,true);assert.equal(video.currentTime,6);
});
test("Batch scrub resumes only a gesture that began during playback with Auto Play on",()=>{
  const {ctx,api,video}=harness();ctx.Adjustment={pick(){}};
  const h={},lane={setPointerCapture(){},releasePointerCapture(){},hasPointerCapture(){return true;},addEventListener(n,f){h[n]=e=>f({...e,type:n});}};
  api.batchScrub(lane);
  const ev=x=>({isPrimary:true,pointerId:5,button:0,clientX:x,target:{closest(){return null;}},preventDefault(){}});
  api.whole();api.toggleAuto();h.pointerdown(ev(8));h.pointermove(ev(12));h.pointerup(ev(13));
  assert.equal(video.currentTime,13);assert.equal(video.paused,false);
  video.pause();h.pointerdown(ev(8));h.pointerup(ev(14));assert.equal(video.paused,true);
  api.whole();h.pointerdown(ev(8));h.pointercancel(ev(8));assert.equal(video.paused,true);
});
test("Batch Loop all transfers once to the next checked video and wraps the queue",async()=>{
  const moves=[],wrapper=vm.createContext({window:{},busy:false,index:2,loadedOut:"C",excluded:new Set([1]),
    batch:{items:["A","B","C"].map(out=>({out}))},guard:fn=>moves.push(fn()),
    go:async i=>{wrapper.index=i;wrapper.loadedOut=wrapper.batch.items[i].out;}});
  vm.runInContext(section(batch,"let loopDestination=null;","window.batchStep="),wrapper);
  const parent=wrapper.window,h=harness();
  h.ctx.D.p.batch=true;h.ctx.OUT="C";h.ctx.parent=parent;
  h.api.cycleLoop();h.api.selected(-1);h.boundary();h.boundary(true);
  await Promise.all(moves);
  assert.equal(wrapper.index,0);assert.equal(parent.takeBatchLoop("C"),false);assert.equal(parent.takeBatchLoop("A"),true);
  assert.equal(parent.takeBatchLoop("A"),false);
  assert.equal(parent.batchLoopTarget("A"),"C");
  wrapper.excluded.add(2);assert.equal(parent.batchLoopTarget("A"),"A");
  wrapper.excluded.add(0);assert.equal(parent.batchLoopTarget("A"),null);
});
test("both editors put one playback group below the preview timecode, before the timeline",()=>{
  const preview=section(ui,'<div class="xport">','<div id="batchNav"');
  const controls=section(preview,'<div id="ctrl"','<div id="clip-review-actions"');
  const timeline=section(ui,'<section id="TLP"', '<div class="lanes tl-ruler">');
  assert.ok(preview.indexOf('id="tc"')<preview.indexOf('id="ctrl"'));
  const order=["timeline-whole","timeline-selected","timeline-autoplay","timeline-loop"];
  assert.deepEqual([...controls.matchAll(/id="(timeline-[a-z]+)"/g)].map(m=>m[1]),order);
  for(const id of order){
    assert.ok(controls.includes('id="'+id+'"'));
    assert.equal(ui.split('id="'+id+'"').length,2);
    assert.ok(!timeline.includes('id="'+id+'"'));
  }
  for(const id of ["timeline-autoplay","timeline-loop"])
    assert.match(controls,new RegExp('<button[^>]+id="'+id+'"[^>]*><svg[\\s\\S]+?</svg></button>'));
  const hidden=ui.match(/\.batch-editor :is\(([^)]*)\)\{display:none!important/)[1].split(",");
  assert.ok(!hidden.includes("#ctrl") && hidden.includes("#clip-review-actions") && hidden.includes("#clip-review-nav"));
  assert.match(timeline,/data-no-hover-tips/);
  assert.doesNotMatch(ui,/playJoins\(|▶ Around cuts/);
  assert.match(batch,/batchItem:"1"/);
  assert.match(ui,/parent.takeBatchLoop\?\.\(OUT\)/);
});
test("timeline tips are suppressed for the waveform and new tracks, with help outside the timeline intact",()=>{
  const help=read("../pt_shared/page-help.js");
  class Target {
    constructor(text,title,quiet) {
      this.nodeType=1;this.textContent=this.innerText=text;this.attrs={title};this.dataset={};this.quiet=quiet;this.children=[];
    }
    hasAttribute(k){return Object.hasOwn(this.attrs,k);}
    getAttribute(k){return this.attrs[k]??null;}
    setAttribute(k,v){this.attrs[k]=v;}
    removeAttribute(k){delete this.attrs[k];}
    closest(s){return s==="[data-no-hover-tips]"?(this.quiet?region:null):this;}
    querySelectorAll(){return this.children.filter(c=>c.hasAttribute("title"));}
  }
  const region=new Target("","","yes"),wave=new Target("","Audio waveform of the visible range","yes");
  region.children.push(wave);
  const elsewhere=new Target("Settings","Adjust settings",false);
  let observer,timer;const handlers={};
  const ctx=vm.createContext({document:{querySelectorAll:()=>[region],addEventListener:(n,f)=>handlers[n]=f},
    MutationObserver:class{constructor(f){observer=f;}observe(){}},
    setTimeout:f=>{timer=f;return 1;},clearTimeout:()=>{timer=null;},hint:{hidden:true,matches(){return false;}},
    named:{},toolnames:{}});
  vm.runInContext('let active=null,timer=0,oldTitle="",description=null;const selector="button";\n'+
    section(help,"  function quietTitle(","})();"),ctx);
  assert.equal(wave.hasAttribute("title"),false);
  assert.match(wave.getAttribute("aria-label"),/Audio waveform/);
  const added=new Target("SFX","Drag to trim",true);
  observer([{type:"childList",addedNodes:[added]}]);assert.equal(added.hasAttribute("title"),false);
  added.setAttribute("title","New range");observer([{type:"attributes",target:added}]);
  assert.equal(added.getAttribute("aria-description"),"New range");
  handlers.pointerover({target:added});assert.equal(timer,undefined);
  handlers.pointerover({target:elsewhere});assert.equal(typeof timer,"function");
  handlers.pointerover({target:added});assert.equal(timer,null);
  assert.equal(elsewhere.getAttribute("title"),"Adjust settings");
});
test("source ruler drops resume in the chosen mode and paused drags keep their exact time",()=>{
  const h=harness(),events={},classes=new Set();
  const small={textContent:"",hidden:false,style:{},setAttribute(){}};
  const ruler={id:"source-ruler",getBoundingClientRect:()=>({left:0,width:30}),querySelector:()=>small,
    addEventListener:(n,f)=>events[n]=f,focus(){},setPointerCapture(){},hasPointerCapture:()=>false,setAttribute(){}};
  const stage={classList:{add:s=>classes.add(s),remove:s=>classes.delete(s)},addEventListener(){}};
  const original=h.ctx.$;
  h.ctx.$=s=>({"#source-ruler":ruler,"#source-ruler-label":small,"#ruler-return":small,".stage":stage})[s]??original(s);
  Object.assign(h.ctx,{document:{querySelectorAll:()=>[],addEventListener(){}},musicPlayer:{pause(){}},LocalMusic:{pause(){}},
    paintMotions(){},layFrame(){},layCard(){},invalidatePreviewFrame(){},ResizeObserver:class{observe(){}},
    requestAnimationFrame:()=>1,cancelAnimationFrame(){},tlRange:()=>({a:0,b:30,w:30})});
  vm.runInContext(read("source-ruler.js")+"\nSourceRuler.install()",h.ctx);
  h.ctx.D.p.resolved={current:{}};
  function drag(start,finish) {
    const e={isPrimary:true,button:0,pointerId:1,preventDefault(){}};
    events.pointerdown({...e,type:"pointerdown",clientX:start});
    events.pointermove({...e,type:"pointermove",clientX:finish});
    events.pointerup({...e,type:"pointerup",clientX:finish});
  }
  h.api.whole();h.api.toggleAuto();drag(9,13);
  assert.equal(h.video.paused,false);assert.equal(h.video.currentTime,13);
  h.api.selected(-1);drag(2,4);
  assert.equal(h.video.paused,false);assert.equal(h.video.currentTime,5);assert.equal(h.ctx.PLAY.k,1);
  h.video.pause();drag(10,14);assert.equal(h.video.paused,true);assert.equal(h.video.currentTime,14);assert.equal(h.ctx.CUR,"current");
});

test("reopening Clip Tool restores the last transport choices without starting playback",()=>{
  const storage=new Map(),first=harness(storage);
  first.api.toggleAuto();first.api.cycleLoop();first.api.cycleLoop();first.api.whole();
  const batch=harness(storage,"?batchItem=1");batch.api.selected();batch.api.cycleLoop();
  const reopened=harness(storage);reopened.ctx.MODE=reopened.api.lastMode();reopened.api.controls();
  assert.equal(reopened.ctx.MODE,"whole");assert.equal(reopened.video.paused,true);
  assert.equal(reopened.$("#timeline-autoplay")["aria-pressed"],"true");
  assert.equal(reopened.$("#timeline-loop").dataset.repeat,"one");
  assert.equal(reopened.$("#timeline-loop").disabled,true);
  reopened.api.selected();
  assert.equal(harness(storage).api.lastMode(),"sel");
});

function followHarness(storage=new Map(),search="") {
  const h=harness(storage,search);
  Object.assign(h.ctx,{VIEW:null,followClipZoom:false,drawStrip(){},clipTimelineRange:()=>[1,8]});
  h.ctx.D.p.duration=200;
  vm.runInContext(section(ui,"function playheadWindow(","function drawR("),h.ctx);
  return {...h,view:()=>h.ctx.VIEW && Array.from(h.ctx.VIEW),page:()=>h.ctx.pageWithPlayback(h.video)};
}

test("Playhead finds the actual offscreen frame, follows by pages, and stops following in place",()=>{
  const h=followHarness();
  h.ctx.VIEW=[10,30];h.video.currentTime=110;h.ctx.zoomTo("head");
  assert.deepEqual(h.view(),[100,120]);assert.ok(h.video.paused);
  h.video.paused=false;h.video.currentTime=119.9;
  assert.equal(h.page(),false);assert.deepEqual(h.view(),[100,120]);
  h.video.currentTime=120;assert.equal(h.page(),true);assert.deepEqual(h.view(),[118,138]);
  h.video.currentTime=132;assert.equal(h.page(),false);
  h.video.currentTime=187.5;assert.ok(h.page());assert.deepEqual(h.view(),[180,200]);
  h.video.currentTime=200;assert.equal(h.page(),false);
  h.video.currentTime=4;assert.ok(h.page());assert.deepEqual(h.view(),[2,22]);
  h.ctx.zoomTo("head");assert.equal(h.api.followsHead(),false);
  h.video.currentTime=80;assert.equal(h.page(),false);assert.deepEqual(h.view(),[2,22]);
});

test("paused wheel and ruler pans stay free; renewed playback pages at the current zoom",()=>{
  const h=followHarness();h.ctx.zoomTo("head");
  vm.runInContext(section(ui,"function tlWheel(","function rulerPan("),h.ctx);
  h.ctx.tlRange=()=>{const [a,b]=h.ctx.VIEW||[0,200];return {a,b,T:200,w:b-a};};
  h.ctx.scheduleTimelineDraw=()=>{};
  h.ctx.$=id=>id==="#C"?{classList:{contains:()=>false}}:{clientHeight:100,getBoundingClientRect:()=>({left:0,width:100})};
  h.ctx.tlWheel({deltaMode:0,deltaX:200,deltaY:0,preventDefault(){}});
  assert.deepEqual(h.view(),[40,60]);assert.equal(h.page(),false);
  h.ctx.zoomTo("in");assert.deepEqual(h.view(),[45,55]);
  assert.ok(h.api.followsHead());assert.equal(h.page(),false);
  h.video.currentTime=90;h.video.paused=false;h.video.seeking=true;assert.equal(h.page(),false);
  h.video.seeking=false;assert.ok(h.page());assert.deepEqual(h.view(),[89,99]);
  h.ctx.zoomTo("clip");assert.equal(h.api.followsHead(),false);assert.deepEqual(h.view(),[1,8]);
  h.ctx.zoomTo("head");h.ctx.zoomTo("all");assert.equal(h.api.followsHead(),false);assert.equal(h.view(),null);
});

test("Playhead on a short source fits its duration and stores its toggle independently per tool",()=>{
  const prefs=new Map(),clip=followHarness(prefs);clip.ctx.D.p.duration=5;clip.video.currentTime=4;
  clip.ctx.zoomTo("head");assert.equal(clip.view(),null);clip.video.paused=false;assert.equal(clip.page(),false);
  assert.ok(followHarness(prefs).api.followsHead());assert.equal(followHarness(prefs,"?batchItem=1").api.followsHead(),false);
});

test("selecting a different visible main clip or waveform keeps the range and opens Clips",()=>{
  const h=harness(),ctx=h.ctx;
  let tab="adjust",parked,committed=false;const restored=[];
  Object.assign(ctx,{document:{activeElement:{id:"main-volume",blur(){committed=true;}}},VIEW:[10,20],followClipZoom:true,DRAGGED:false,
    Styles:{clearComparison(){}}, Covers:{enabled:()=>true}, Adjustment:{clips(){tab="clips";},pick(){tab="adjust";}},
    ScreenEdit:{clearSelection(){}},SourceViews:{reset(){}},draw(){},restoreVideoPanel(){restored.push(ctx.CUR);},invalidatePreviewFrame(){},
    clipTimelineRange:()=>[6,23],parkTimelineAt:(x,time)=>{parked=time;},
    kept:c=>({current:[{s:5,e:11}],late:[{s:18,e:24}]}[c]||[]),names:()=>["current","late"]});
  vm.runInContext(section(ui,"function selectClip(","function toggleTheme(")
    +section(ui,"function stripClick(","document.querySelector(\"#TLP\").addEventListener")
    +section(ui,"function waveClick(","function seekFrac("),ctx);
  const range=ctx.VIEW;
  ctx.stripClick({clientX:18.3,stopPropagation(){}},"late");
  assert.equal(committed,true);assert.equal(tab,"clips");assert.equal(ctx.CUR,"late");assert.equal(parked,18.3);assert.equal(ctx.VIEW,range);
  ctx.waveClick({clientX:10.3});
  assert.equal(tab,"clips");assert.equal(ctx.CUR,"current");assert.equal(parked,10.3);assert.equal(ctx.VIEW,range);
  ctx.waveClick({clientX:10.5});assert.equal(tab,"adjust");
  assert.deepEqual(restored,["late","current"]);
});

test("Clips list advances by pages only when selection crosses its visible bounds",()=>{
  const reveal=vm.runInNewContext(section(ui,"function revealClipRow(","function drawL()")+"\nrevealClipRow");
  let row=450;
  const list={scrollTop:400,clientHeight:200,clientTop:0,getBoundingClientRect:()=>({top:25}),
    querySelector:()=>({getBoundingClientRect:()=>({top:25+row-list.scrollTop,bottom:65+row-list.scrollTop})})};
  reveal(list);assert.equal(list.scrollTop,400);
  row=580;reveal(list);assert.equal(list.scrollTop,580);
  row=620;reveal(list);assert.equal(list.scrollTop,580);
  row=540;reveal(list);assert.equal(list.scrollTop,380);
  row=280;list.clientHeight=0;reveal(list);assert.equal(list.scrollTop,380);
});
test("Next and Previous start from the first kept frame only with Auto Play",()=>{
  for(const mode of ["sel","whole"]){
    const {ctx,api,video}=harness();
    ctx.MODE=mode;ctx.visible=()=>["current","middle","late"];
    ctx.TimelinePlayback=api;
    ctx.selectClip=(clip,keepTime,options)=>{
      ctx.CUR=clip;ctx.PLAY=null;
      if(!keepTime)ctx.parkAt(ctx.kept(clip)[0].s);
    };
    vm.runInContext(ui.match(/function stepClip\(d\) [^\n]*/)[0],ctx);
    video.play();ctx.stepClip(1);
    assert.equal(video.paused,true);assert.equal(video.currentTime,9);
    api.toggleAuto();ctx.stepClip(1);
    assert.equal(video.paused,false);assert.equal(video.currentTime,18);
    assert.equal(!!ctx.PLAY,mode==="sel");
    video.currentTime=20;ctx.stepClip(1);assert.equal(video.currentTime,20);
    ctx.stepClip(-1);assert.equal(video.currentTime,9);assert.equal(video.paused,false);
    assert.equal(ctx.MODE,mode);
  }
});
test("Batch navigation transfers Auto Play mode just once to the requested video",async()=>{
  const tasks=[],w=vm.createContext({window:{},index:0,loadedOut:"A",batch:{items:[{out:"A"},{out:"B"}]},
    guard:fn=>tasks.push(fn()),go:async i=>{w.index=i;w.loadedOut=w.batch.items[i].out;}});
  vm.runInContext(section(batch,"let stepRequest=null;","function syncBatchNav()"),w);
  const {batchStep,takeBatchStep}=w.window;
  batchStep(1,"whole");await tasks.pop();
  assert.equal(takeBatchStep("A"),null);assert.equal(takeBatchStep("B"),"whole");assert.equal(takeBatchStep("B"),null);
  batchStep(-1,null);await tasks.pop();assert.equal(takeBatchStep("A"),null);
  batchStep(1,"sel");await tasks.pop();assert.equal(takeBatchStep("B"),"sel");
});
