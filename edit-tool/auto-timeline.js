const AutoTimeline=(()=>{
  const $=id=>document.getElementById(id), route="/api/ed/auto/";
  let session,project,path,state,selected,at=0,zoom=1,rules,choices={},playRevision="",epoch=0,ticket=0,exportTicket=0;
  const video=()=>$("studioVideo"), tell=s=>$("message").textContent=s||"";
  async function req(action,body,query={}){
    const param={id:session||"",project:project||"",...query};
    const r=await fetch(route+action+(body===undefined?"?"+new URLSearchParams(param):""),body===undefined?{}:{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({...param,revision:state?.revision,...body})});
    const result=await r.json();if(!r.ok)throw Error(result.error||"Request failed.");return result;
  }
  const run=fn=>async(...args)=>{try{tell("");await fn(...args);}catch(e){tell(e.message);}};
  const clock=n=>Math.floor(n/60)+":"+(n%60).toFixed(2).padStart(5,"0");
  function outputTime(source){let total=0;for(const [a,b] of state.segs){if(source<=b)return total+Math.max(0,source-a);total+=b-a;}return total;}
  function sourceTime(out){for(const [a,b] of state.segs){if(out<b-a-.00001)return a+out;out-=b-a;}return state.segs.at(-1)[1];}
  function needle(t){at=Math.max(0,Math.min(t,state.duration));$("tracks").style.setProperty("--needle",at/state.duration*100+"%");$("clock").textContent=clock(at);}
  function seek(t){if(!state)return;needle(t);const v=video();if(v.readyState)v.currentTime=playRevision?outputTime(at):at;}
  function sourcePreview(){const v=video();ticket++;playRevision="";v.pause();v.src=route+"source?"+new URLSearchParams({id:session});v.onloadedmetadata=()=>{v.currentTime=at;};$("playEdit").disabled=false;$("monitorProgress").hidden=true;$("monitorStatus").textContent="Source frame";$("playEdit").textContent="▶ Play edit";}
  function setupMode(editing){document.body.classList.toggle("editing",editing);$("result").hidden=!editing;$("resumeTimeline").hidden=editing||!state;if(!editing)video().pause();}
  async function open(id,result){
    session=id;path=result.project;project=path.split(/[\\/]/).pop();const n=++epoch;
    const [next,menu]=await Promise.all([req("timeline"),req("choices")]);if(epoch!==n)return;
    selected=null;state=next;choices=menu;at=state.segs[0][0];zoom=1;
    $("addTemplate").replaceChildren(...menu.templates.map(v=>new Option(v,v)));
    $("exportInfo").textContent="";$("openOutput").hidden=true;exportTicket++;$("exportEdit").disabled=false;
    ExportSettings.mount($("auto-routing"),()=>({proj:path,tool:"Auto Edit"}));
    sourcePreview();setupMode(true);draw();inspect();
  }
  function update(next){
    const changed=next.revision!==state.revision;state=next;
    if(changed){sourcePreview();$("monitorStatus").textContent="Saved · preview on play";}
    draw();inspect();
  }
  async function commit(body,action="timeline-change"){const n=epoch;const next=await req(action,body);if(n===epoch)update(next);}
  function track(title,cls=""){
    const row=document.createElement("div"),lab=document.createElement("span"),bed=document.createElement("div");row.className="track "+cls;lab.className="track-label";lab.textContent=title;bed.className="track-bed";row.append(lab,bed);$("tracks").append(row);return bed;
  }
  function draw(){
    const tracks=$("tracks");tracks.replaceChildren();tracks.style.width=zoom*100+"%";
    const ruler=track("Source time","ruler");
    const ideal=state.duration/Math.max(3,Math.floor(Math.max(350,$("trackScroll").clientWidth*zoom-79)/75));
    const step=[.1,.25,.5,1,2,5,10,15,30,60,120,300,600,1200].find(v=>v>=ideal)||3600;
    for(let t=0;t<state.duration;t+=step){const s=document.createElement("span");s.className="tick-time";s.textContent=clock(t);s.style.left=t/state.duration*100+"%";ruler.append(s);}
    ruler.onpointerdown=e=>{video().pause();const move=ev=>{const r=ruler.getBoundingClientRect();seek((ev.clientX-r.left)/r.width*state.duration);};ruler.setPointerCapture(e.pointerId);move(e);ruler.onpointermove=move;ruler.onlostpointercapture=()=>ruler.onpointermove=null;};
    const groups=new Map();
    for(const l of state.layers){const label=l.aiCard?"Graphic Design":({caption:"Captions",video:"Video",template:"Motions",motion:"Motions",screen:"Graphics",text:"Text",image:"Pictures",broll:"B-roll",fx:"Effects",sound:"Sound"})[l.kind]||l.kind;
      if(!groups.has(label))groups.set(label,[]);groups.get(label).push(l);}
    for(const label of [...groups.keys()].filter(k=>k!=="Video").concat("Video")){
      const lanes=[];for(const l of (groups.get(label)||[]).sort((a,b)=>a.start-b.start)){
        let lane=l.aiCard?null:lanes.find(x=>x.until<=l.start+.00001);if(!lane){lane={bed:track(lanes.length && !l.aiCard?"":label,l.kind==="video"?"video":""),until:0};lanes.push(lane);}
        lane.until=l.end;addBlock(l,lane.bed);
      }
    }
    const bed=document.createElement("div");bed.className="needle-bed";bed.innerHTML='<div class="needle"></div>';tracks.append(bed);needle(at);
  }
  function locate(block,a,b){block.style.left=a/state.duration*100+"%";block.style.width=(b-a)/state.duration*100+"%";}
  function addBlock(l,bed){
    const block=document.createElement("button");block.type="button";block.className="block"+(l.off?" off":"");block.dataset.kind=l.aiCard?"graphic":l.kind;block.dataset.id=l.id;
    block.setAttribute("aria-pressed",selected===l.id);block.setAttribute("aria-label",l.name+" "+clock(l.start)+" to "+clock(l.end));block.dataset.hint="Select this layer or drag either end to trim.";
    const label=document.createElement("span");label.textContent=l.name;
    const left=document.createElement("i"),right=document.createElement("i");block.append(left,label,right);bed.append(block);locate(block,l.start,l.end);
    const select=()=>{selected=l.id;document.querySelectorAll(".block").forEach(b=>b.setAttribute("aria-pressed",b.dataset.id===selected));inspect();};
    block.onclick=select;
    for(const [handle,start] of [[left,true],[right,false]])handle.onpointerdown=e=>{
      e.preventDefault();e.stopPropagation();select();video().pause();handle.setPointerCapture(e.pointerId);
      const x=e.clientX,w=bed.clientWidth;let a=l.start,b=l.end;const fps=state.fps||30;
      handle.onpointermove=ev=>{const delta=(ev.clientX-x)/w*state.duration;
        if(start)a=Math.max(0,Math.min(b-1/fps,Math.round((l.start+delta)*fps)/fps));
        else b=Math.min(state.duration,Math.max(a+1/fps,Math.round((l.end+delta)*fps)/fps));
        if(l.kind==="caption"){a=Math.max(a,l.limitStart);b=Math.min(b,l.limitEnd);}
        locate(block,a,b);$("clock").textContent=clock(start?a:b);
      };
      handle.onpointercancel=()=>{handle.onpointermove=null;locate(block,l.start,l.end);needle(at);};
      handle.onpointerup=run(async()=>{handle.onpointermove=null;handle.releasePointerCapture(e.pointerId);try{if(a!==l.start||b!==l.end)await commit({item:l.id,start:a,end:b});}finally{locate(block,l.start,l.end);needle(at);}});
    };
  }
  function inspect(){
    const l=state?.layers.find(x=>x.id===selected),box=$("adjustments");box.replaceChildren();box.className="fields";
    $("selectionName").textContent=l?l.name+(l.kind==="caption"?" · style applies to all captions":""):"Select a block on the timeline.";
    $("saveBlock").hidden=!l;$("editBlock").hidden=!l?.aiCard;if(!l)return;
    const inputs={};
    function field(k,name,value,type="number",step=.01){
      const wrap=document.createElement("label");wrap.textContent=name;const input=document.createElement(type==="font"?"select":"input");inputs[k]=input;
      if(type==="font")input.replaceChildren(...[...new Set([value,...choices.fonts])].filter(Boolean).map(x=>new Option(x,x)));
      else input.type=type;
      if(type==="checkbox")input.checked=value;else input.value=value;
      if(type==="number"){input.step=step;input.onpointerdown=e=>{const x=e.clientX,n=+input.value;let moving=false;
        const move=ev=>{if(moving||Math.abs(ev.clientX-x)>3){moving=true;input.value=(n+(ev.clientX-x)*step*(ev.shiftKey?.1:1)).toFixed(3);}};
        const stop=()=>{window.removeEventListener("pointermove",move);window.removeEventListener("pointerup",stop);};window.addEventListener("pointermove",move);window.addEventListener("pointerup",stop);};}
      wrap.append(input);box.append(wrap);
    }
    field("start","In (s)",l.start);field("end","Out (s)",l.end);
    if(l.kind!=="video"){
      field("off","Hide",l.off,"checkbox");for(const [k,n] of [["x","Center X"],["y","Center Y"],["size","Text scale"],["w","Layer width"]])if(k in l && !(k==="w"&&l.aiCard))field(k,n,l[k]);
      if("color" in l)field("color","Color",l.color,"color");if("font" in l||l.kind==="caption")field("font","Font",l.font||choices.fonts[0],"font");
    }
    $("saveBlock").onclick=run(async()=>{const b={item:l.id};for(const [k,input] of Object.entries(inputs)){let value=input.type==="number"?input.valueAsNumber:input.type==="checkbox"?input.checked:input.value;if(value!==l[k]&&value!==""&&value!=null)b[k]=value;}await commit(b);tell("Timeline saved.");});
  }
  const sleep=ms=>new Promise(resolve=>setTimeout(resolve,ms));
  async function play(){
    const v=video();if(playRevision===state.revision){if(v.paused)await v.play();else v.pause();return;}
    const n=++ticket,rev=state.revision;v.pause();$("playEdit").disabled=true;$("monitorProgress").hidden=false;
    try{let r=await req("monitor",{});
      while(r.state==="running" && ticket===n){
        $("monitorStatus").textContent="Rendering preview · "+Math.round(r.pct||0)+"%";$("monitorProgress").value=r.pct||0;
        await sleep(450);if(ticket!==n)return;r=await req("monitor-status");
        if(r.revision!==rev&&r.state!=="running")r=await req("monitor",{});
      }
      if(ticket!==n)return;if(r.state!=="done"||r.revision!==rev)throw Error(r.error||"Preview unavailable.");
      playRevision=rev;v.onloadedmetadata=()=>{v.currentTime=outputTime(at);v.play().catch(e=>tell(e.message));};
      v.src=route+"monitor?"+new URLSearchParams({id:session,project,revision:rev});$("monitorStatus").textContent="Edited preview";
    }finally{if(ticket===n){$("playEdit").disabled=false;$("monitorProgress").hidden=true;}}
  }
  function card(edit=false){
    const l=edit?state.layers.find(x=>x.id===selected):null,n=epoch;
    const v=document.createElement("video");v.muted=true;v.src=route+"source?"+new URLSearchParams({id:session});v.currentTime=at;
    const item=l?{recipe:l.aiCard,start:l.start,end:l.end,file:l.path,name:l.name}:null;
    const write=(b)=>{if(n!==epoch)throw Error("Reopen the original timeline.");return commit({...b,item:l?.id},"timeline-card");};
    AIStudio.compose({context:{proj:path},item,video:v,now:()=>at,size:[state.width,state.height],max:state.duration,apply:result=>write({result}),remove:l?()=>write({remove:true}):null}).then(d=>d?.addEventListener("close",()=>{v.removeAttribute("src");v.load();},{once:true})).catch(e=>tell(e.message));
  }
  $("addCardTimeline").onclick=()=>card();$("editBlock").onclick=()=>card(true);
  document.querySelectorAll("[data-add]").forEach(b=>b.onclick=run(async()=>{$("addMenu").open=false;await commit({kind:b.dataset.add,template:$("addTemplate").value,at},"add-layer");}));
  $("zoomLess").onclick=()=>{zoom=Math.max(1,zoom/1.5);draw();};$("zoomMore").onclick=()=>{zoom=Math.min(32,zoom*1.5);draw();};
  $("playEdit").onclick=run(play);video().ontimeupdate=()=>{if(state&&playRevision)needle(sourceTime(video().currentTime));};
  video().onplay=()=>$("playEdit").textContent="Ⅱ Pause";video().onpause=()=>$("playEdit").textContent="▶ Play edit";
  $("backSetup").onclick=()=>setupMode(false);$("resumeTimeline").onclick=()=>setupMode(true);
  $("exportEdit").onclick=run(async()=>{const n=++exportTicket;$("exportEdit").disabled=true;$("openOutput").hidden=true;
    try{const dest=await ExportSettings.destination();if(!dest || n!==exportTicket)return;await req("export",{dest});window.ptExportProgress?.("edit",path);while(n===exportTicket){const r=await fetch("/api/ed/exportstatus?"+new URLSearchParams({proj:path}));const s=await r.json();if(!r.ok)throw Error(s.error);
      if(n!==exportTicket)return;const j=s.jobs.export||{};if(j.state==="error")throw Error(j.error);if(j.state==="done"){$("exportInfo").textContent=j.file;$("openOutput").hidden=false;break;}
      $("exportInfo").textContent="Exporting · "+Math.round(j.pct||0)+"%";await sleep(550);}
    }finally{if(n===exportTicket)$("exportEdit").disabled=false;}});
  $("openOutput").onclick=run(()=>req("open-output",{}));
  $("studioSettings").onclick=run(async()=>{rules=await req("rules");$("ruleText").value=rules.text;$("contract").textContent=rules.contract;$("ruleStatus").textContent="";$("sentRules").hidden=!state;$("sentRules").open=false;$("rulesDialog").showModal();});
  $("sentRules").ontoggle=run(async()=>{if($("sentRules").open){const d=await req("instructions");$("sentPrompt").textContent=d.requests.map(r=>r.task+" · "+r.revision+"\n"+r.prompt).join("\n\n")||"This timeline used the local recipe."; }});
  $("closeRules").onclick=()=>$("rulesDialog").close();$("resetRules").onclick=()=>{$("ruleText").value=rules.default;$("ruleStatus").textContent="Original rules loaded. Save to use them.";};
  $("saveRules").onclick=async()=>{try{rules=await req("rules",{text:$("ruleText").value,revision:rules.revision});$("ruleStatus").textContent="Saved for future director requests.";}catch(e){$("ruleStatus").textContent=e.message;}};
  $("ruleKeys").onclick=()=>AIStudio.settings();
  return {open,seek};
})();
