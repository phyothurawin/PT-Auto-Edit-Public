const test=require("node:test"),assert=require("node:assert/strict");
const fs=require("node:fs"),path=require("node:path"),vm=require("node:vm");
test("takeover passes the open project and selected plan to the chat without starting a render",()=>{
  const calls=[],ctx={OUT:"Source Project",TakeoverChat:{bind:(...args)=>calls.push(args)},fetch:()=>assert.fail("Unexpected render request")};
  const editor=vm.runInNewContext(fs.readFileSync(path.join(__dirname,"editor-export.js"),"utf8")+"\nEditorExport",ctx);
  const options={choice:"planShorts.json",mode:"vertical",version:"stamp"};
  editor.toolbar(null);editor.toolbar(options);
  assert.deepEqual(calls,[["Source Project",null],["Source Project",options]]);
});

test("one green takeover control sits beside Projects in the shared Clip Tool toolbar",()=>{
  const html=fs.readFileSync(path.join(__dirname,"ui.html"),"utf8");
  const intake=fs.readFileSync(path.join(__dirname,"clip-intake.js"),"utf8");
  assert.match(html,/Projects<\/button><button[^>]+id="ai-takeover"[^>]*><svg[^>]+aria-hidden="true"[\s\S]*?<\/svg>Let AI take over<\/button>/);
  assert.match(html,/#ai-takeover\{[^}]*background:#b8ef9c/);
  assert.match(html,/EditorExport.toolbar\(\{choice:"@project",mode:d.p.mode\}\)/);
  assert.match(intake,/preview && !locked\?\{choice,mode,version:preview.version\}:null/);
  assert.doesNotMatch(html+intake,/Edit and export with AI|data-editor-ai/);
});

test("Watch live loads footage only after opening, plays kept sections and releases the player on close",async()=>{
  class Element{
    constructor(){this.fields=new Map();this.children=[];this.readyState=1;this.paused=true;this.open=false;}
    querySelector(s){if(!this.fields.has(s))this.fields.set(s,new Element());return this.fields.get(s);}
    setAttribute(){} removeAttribute(k){delete this[k];} append(...items){this.children.push(...items);}
    replaceChildren(...items){this.children=items;} remove(){} showModal(){this.open=true;}
    load(){} pause(){this.paused=true;} play(){this.paused=false;return Promise.resolve();}
  }
  let dialog, requests=[];
  const view={clip:"first",title:"Clear Demo",cuts:[[8,11],[2,5]],cover:"coverkey",events:[[100,"Cuts verified"]],
    finished:{clip:"completed clip",title:"Finished Demo"}};
  const st={id:"run",state:"running",total:2,exported:1,skipped:0,issues:[],processed:1};
  const document={body:{append:d=>dialog=d},querySelector:()=>null,createElement:()=>new Element(),createTextNode:s=>s};
  const ctx={OUT:"Project",document,JSON,URLSearchParams,setTimeout,clearTimeout,localStorage:{getItem:()=>""},
    fetch:async(url,o)=>{const body=JSON.parse(o.body);requests.push(body);return {ok:true,json:async()=>body.watch?{...st,live:view}:st};}};
  const editor=vm.runInNewContext(fs.readFileSync(path.join(__dirname,"editor-export.js"),"utf8")+"\nEditorExport",ctx);
  await editor.last();
  const panel=dialog.querySelector("[data-watch]"),player=dialog.querySelector("[data-source]");
  assert.equal(player.src,undefined);assert.equal(requests[0].watch,undefined);
  panel.open=true;panel.ontoggle();await new Promise(resolve=>setImmediate(resolve));
  assert.equal(requests[1].watch,true);assert.match(player.src,/kind=source/);
  player.onloadedmetadata();assert.equal(player.currentTime,8);assert.equal(player.paused,false);
  player.currentTime=11;player.ontimeupdate();assert.equal(player.currentTime,2);
  assert.match(dialog.querySelector("[data-live-cover]").src,/kind=cover/);
  assert.match(dialog.querySelector("[data-finished]").href,/key=completed\+clip/);
  panel.open=false;panel.ontoggle();assert.equal(player.src,undefined);assert.equal(player.paused,true);
  dialog.onclose();
});
