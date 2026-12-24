// Visual review uses the composed video. Keep every decision local until Apply.
function linkBoxAt(box,motion,t){
  if(!motion?.length)return box;
  let lo=0,hi=motion.length;
  while(lo<hi){const mid=(lo+hi)>>1;if(motion[mid][0]<=t)lo=mid+1;else hi=mid;}
  const a=motion[Math.max(0,lo-1)],b=motion[Math.min(motion.length-1,lo)];
  const f=b[0]===a[0]?0:Math.max(0,Math.min(1,(t-a[0])/(b[0]-a[0])));
  const w=box[2]-box[0],h=box[3]-box[1];
  const x=Math.max(0,Math.min(1-w,box[0]+a[1]+(b[1]-a[1])*f));
  const y=Math.max(0,Math.min(1-h,box[1]+a[2]+(b[2]-a[2])*f));
  return [x,y,x+w,y+h];
}
const VisibleLinks=(()=>{
  let dialog,session=null,polling=0,maskKey="",batch=false;
  function paint(){
    EditorLinks.highlight();
    const layer=document.getElementById("visible-link-covers");
    if(!layer)return;
    const covers=CUR && D ? dec(CUR).link_covers : null;
    if(!covers?.length){if(!layer.hidden)layer.hidden=true;maskKey="";return;}
    const t=V().currentTime,part=EditorLinks.occurrence(t);
    const boxes=covers.filter(r=>r.start<=t && t<r.end && (!r.scope || part?.link_scope===r.scope));
    layer.hidden=!boxes.length;if(layer.hidden){maskKey="";return;}
    const st=layer.parentElement,[ow,oh]=ScreenEdit.output(),k=Math.min(st.clientWidth/ow,st.clientHeight/oh);
    const rects=boxes.map(r=>linkBoxAt(r.box,r.motion,t));
    const w=k*ow,h=k*oh,key=JSON.stringify([w,h,st.clientWidth,st.clientHeight,rects]);
    if(key===maskKey)return;maskKey=key;
    Object.assign(layer.style,{width:w+"px",height:h+"px",left:(st.clientWidth-w)/2+"px",top:(st.clientHeight-h)/2+"px"});
    layer.replaceChildren(...rects.map(([x,y,right,bottom])=>{
      const el=document.createElement("i");
      Object.assign(el.style,{left:x*100+"%",top:y*100+"%",width:(right-x)*100+"%",height:(bottom-y)*100+"%"});return el;
    }));
  }
  const field=id=>dialog.querySelector("[data-link="+id+"]");
  const message=text=>field("status").textContent=text;
  async function request(body){
    const res=await fetch("/api/link-review",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({out:OUT,...body})});
    const data=await res.json();if(!res.ok||data.error)throw Error(data.error||"Could not check links.");
    if(data.state==="ready" && body.action!=="frame")EditorLinks.received(data);
    return data;
  }
  function busy(value){
    for(const id of ["scan","all","clip","fine"])field(id).disabled=value;
    field("stop").hidden=!value;
  }
  function clear(){
    polling++;session=null;field("rows").replaceChildren();field("apply").disabled=true;
    const v=field("video");v.pause();v.removeAttribute("src");v.load();field("picture").hidden=true;field("bar").hidden=true;
  }
  function open(){
    if(!dialog){
      dialog=document.createElement("dialog");dialog.className="link-review-dialog";
      dialog.innerHTML='<header><h2>Visible links</h2><button type="button" aria-label="Close">×</button></header>'+
        '<p>Check the finished picture for written web addresses. Cut removes the marked time. Cover hides the address and keeps the audio.</p>'+
        '<div class="row"><label>Short <select data-link="clip"></select></label><label><input type="checkbox" data-link="fine"> Check every ¼ second</label></div>'+
        '<div class="row"><button type="button" class="go" data-link="scan">Scan Short</button><button type="button" data-link="all">Scan all checked Shorts</button><button type="button" data-link="stop" hidden>Stop scan</button></div>'+
        '<progress data-link="bar" hidden></progress><p data-link="status" role="status"></p>'+
        '<div data-link="summary" class="row"></div><div class="link-picture" data-link="picture" hidden><video data-link="video" controls playsinline></video><i data-link="outline" hidden></i></div>'+
        '<div data-link="rows"></div><div class="row"><button type="button" class="go" data-link="apply" disabled>Apply choices</button></div>'+
        '<details><summary>How the scan works</summary><p>Local OCR samples every half second. Online OCR samples every second. Fine mode uses quarter-second samples. The motion tracker checks intermediate frames. Small, stylized or briefly flashed addresses can be missed. The scan reads text. QR codes and spoken-only URLs need manual review.</p><p>For local scans install Tesseract OCR with English language data. <a href="https://tesseract-ocr.github.io/tessdoc/Installation.html#windows" target="_blank" rel="noopener">Windows setup</a></p></details>';
      const ocr=document.createElement("details");ocr.innerHTML="<summary>OCR provider & settings</summary>";dialog.append(ocr);EditorLinks.ocrControl(ocr);
      document.body.append(dialog);
      dialog.querySelector("header button").onclick=()=>dialog.close();
      dialog.onclose=()=>field("video").pause();
      field("clip").onchange=()=>{clear();message("Ready to scan this Short.");};
      field("fine").onchange=()=>{clear();message("Ready to scan.");};
      field("scan").onclick=()=>scan();field("all").onclick=scanAll;field("apply").onclick=apply;
      field("stop").onclick=async()=>{try{if(session){const s=await request({action:"stop",id:session.id});polling++;batch=false;show(s);}}catch(e){message(e.message);}};
    }
    if(dialog.dataset.project!==OUT||!dialog.querySelector("option")||(!session&&field("clip").value!==CUR)){
      clear();field("summary").replaceChildren();dialog.dataset.project=OUT;
      field("clip").replaceChildren(...names().filter(c=>flow(c).length).map(c=>new Option(nm(c),c)));
      if([...field("clip").options].some(o=>o.value===CUR))field("clip").value=CUR;
      busy(false);message("Ready to scan. Existing up-to-date exports are reused.");
    }
    dialog.showModal();
  }
  async function scan(){
    clear();busy(true);message("Preparing the composed Short…");field("bar").hidden=false;field("bar").removeAttribute("value");
    const n=polling,project=OUT;
    try{
      let data=await request({action:"start",clip:field("clip").value,fine:field("fine").checked});
      while(n===polling&&project===OUT){
        show(data);if(data.state!=="running")break;
        await new Promise(resolve=>setTimeout(resolve,700));
        if(n!==polling||project!==OUT)return;
        data=await request({action:"status",id:data.id});
      }
    }catch(e){if(n===polling){busy(false);field("bar").hidden=true;message(e.message);}}
  }
  async function scanAll(){
    const clips=names().filter(c=>inc(c)&&flow(c).length);
    if(!clips.length){message("Check at least one Short for export.");return;}
    clear();batch=true;busy(true);field("summary").replaceChildren();
    const project=OUT,n=polling,flagged=[];
    try{
      for(const [i,c] of clips.entries()){
        field("clip").value=c;field("bar").hidden=false;field("bar").removeAttribute("value");
        message("Preparing "+nm(c)+"…");
        let data=await request({action:"start",clip:c,fine:field("fine").checked});
        while(project===OUT && n===polling && data.state==="running"){
          session=data;
          message((i+1)+" / "+clips.length+" · "+nm(c)+" · "+data.message);
          if(data.total){field("bar").max=data.total;field("bar").value=data.done;}
          await new Promise(resolve=>setTimeout(resolve,700));
          if(project!==OUT||n!==polling)return;
          data=await request({action:"status",id:data.id});
        }
        if(project!==OUT||n!==polling)return;
        if(data.state!=="ready")throw Error(data.message||"Scan stopped.");
        if(data.rows.length){
          flagged.push(c);const b=document.createElement("button");
          b.textContent=nm(c)+" ("+data.rows.length+")";b.onclick=()=>{if(!batch){field("clip").value=c;scan();}};
          field("summary").append(b);
        }
      }
      message(flagged.length?flagged.length+" of "+clips.length+" Shorts have possible links. Choose a title to review.":"No written web addresses detected in the sampled frames of "+clips.length+" Shorts.");
    }catch(e){if(n===polling)message(e.message);}
    finally{if(n===polling){batch=false;busy(false);field("bar").hidden=true;session=null;}}
  }
  function show(data){
    session=data;const running=data.state==="running";
    busy(running);field("bar").hidden=!running;
    if(data.total){field("bar").max=data.total;field("bar").value=data.done;}
    if(data.state!=="ready"){message((data.message||"")+((running&&data.total)?" · "+data.done+" / "+data.total+" frames":""));return;}
    const rows=field("rows");rows.replaceChildren();field("apply").disabled=true;
    message(data.rows.length?data.rows.length+" possible link appearance"+(data.rows.length===1?"":"s")+". Preview each one and choose what to do.":"No written web address detected in the sampled frames.");
    const video=field("video"),picture=field("picture");picture.hidden=!data.rows.length;
    if(!data.rows.length)return;
    let selected=null;
    const outline=field("outline");
    function mark(){
      outline.hidden=!selected||video.currentTime<selected.start||video.currentTime>selected.end;
      if(outline.hidden)return;
      const [x,y,r,b]=linkBoxAt(selected.box,selected.motion,video.currentTime);
      Object.assign(outline.style,{left:x*100+"%",top:y*100+"%",width:(r-x)*100+"%",height:(b-y)*100+"%"});
    }
    function preview(row){selected=row;video.pause();video.currentTime=row.sample;mark();}
    video.onloadedmetadata=()=>preview(data.rows[0]);video.ontimeupdate=video.onseeked=mark;
    video.src="/api/link-review-video?"+new URLSearchParams({out:OUT,id:data.id});
    for(const r of data.rows){
      const item=document.createElement("fieldset");item.dataset.id=r.id;
      item.innerHTML='<legend></legend><div class="row"><button type="button">Preview</button><label>From (s) <input type="number" step=".01"></label><label>To (s) <input type="number" step=".01"></label>'+
        '<label>Action <select><option value="keep">Keep</option><option value="cover">Cover</option><option value="blur">Add Blur</option><option value="cut">Cut</option></select></label></div>';
      item.querySelector("legend").textContent=r.text+(r.uncertain?" · Check tracking":"");
      item.querySelector("button").onclick=()=>preview(r);
      const inputs=item.querySelectorAll("input");
      for(const [i,input] of inputs.entries()){input.min="0";input.max=String(data.length);input.value=String(i?r.end:r.start);}
      item.querySelector("select").onchange=()=>field("apply").disabled=![...rows.querySelectorAll("select")].some(e=>e.value!=="keep");
      rows.append(item);
    }
  }
  async function apply(){
    const data=session;if(!data||data.state!=="ready")return;
    const choices=[...field("rows").children].map(item=>{
      const [start,end]=[...item.querySelectorAll("input")].map(e=>e.valueAsNumber);
      return {id:item.dataset.id,mode:item.querySelector("select").value,start,end};
    }).filter(r=>r.mode!=="keep");
    if(!choices.length)return;
    if(choices.some(r=>!Number.isFinite(r.start)||!Number.isFinite(r.end)||r.start<0||r.start>=r.end||r.end>data.length+.00001)){message("Each time range must fit inside the Short.");return;}
    field("apply").disabled=true;
    try{await decide("linkreview",{clip:data.clip,id:data.id,choices});clear();busy(false);message("Changes applied. Use Undo to reverse them. Export the updated Short when ready.");}
    catch(e){field("apply").disabled=false;message(e.message);}
  }
  return {open,paint,request};
})();

// The editor timeline is in source seconds. OCR rows use the assembled Short's clock.
const EditorLinks=(()=>{
  let frameJob=null,scanning=null,fixing=false,selected=null,focused=null,notice=null;
  const available=()=>D?.p?.mode==="vertical" && !D.p.batch;
  const review=()=>available() && CUR ? dec(CUR).link_detection : null;
  const fresh=()=>!!D?.current_link_scans?.[CUR];
  const selection=()=>selected?.clip===CUR && selected.rev===review()?.id ? review()?.rows.find(r=>r.id===selected.id) : null;
  function focusPart(i){focused={clip:CUR,i};}
  function occurrence(t){
    const parts=flow(CUR),active=PLAY?.R?.[PLAY.k];
    if(active){
      const indexed=parts[PLAY.k];
      if(indexed && indexed.s===active[0] && indexed.e===active[1] && t>=indexed.s && t<indexed.e)return indexed;
      const match=parts.find(p=>p.s===active[0] && p.e===active[1] && t>=p.s && t<p.e);
      if(match)return match;
    }
    const matches=parts.filter(p=>p.s<=t && t<p.e);
    return matches.find(p=>focused?.clip===CUR && p.i===focused.i) || matches[0];
  }
  function pieces(row){
    let clock=0;const list=[];
    for(const part of flow(CUR)){
      const stop=clock+part.e-part.s,lo=Math.max(clock,row.start),hi=Math.min(stop,row.end);
      if(lo<hi)list.push({i:part.i,s:part.s+lo-clock,e:part.s+hi-clock,
        sample:row.sample>=lo && row.sample<hi?part.s+row.sample-clock:null});
      clock=stop;
    }
    return list;
  }
  function select(row,part=null){
    const parts=pieces(row),chosen=part || parts.find(p=>p.sample!=null) || parts[0];if(!chosen)return;
    selected={clip:CUR,rev:review().id,id:row.id};focusPart(chosen.i);
    PLAY=null;V().pause();V().currentTime=chosen.sample??(chosen.s+chosen.e)/2;
    dTab("links");const section=document.querySelector('[data-section="links"]');
    if(section.getBoundingClientRect().bottom>innerHeight || section.getBoundingClientRect().top<0)section.scrollIntoView({block:"nearest"});
    track(...(VIEW||[0,D.p.duration]));highlight();
  }
  function track(a,b){
    const lane=document.getElementById("link-track");lane.replaceChildren();
    const rows=fresh()?review()?.rows:null;
    lane.hidden=lane.previousElementSibling.hidden=!rows?.length;
    if(!rows?.length)return;
    const ranges=rows.flatMap(row=>pieces(row).map(part=>({row,part}))).sort((l,r)=>l.part.s-r.part.s);
    const ends=[];
    for(const {row,part} of ranges){
      const start=Math.max(a,part.s),end=Math.min(b,part.e);if(start>=end)continue;
      let level=ends.findIndex(x=>x<=start);if(level<0)level=ends.length;ends[level]=end;
      const marker=document.createElement("button");marker.type="button";
      marker.title=row.text+" · "+mt(part.s)+" – "+mt(part.e);marker.setAttribute("aria-label",marker.title);
      marker.setAttribute("aria-pressed",String(selection()?.id===row.id));marker.dataset.detection=row.id;
      Object.assign(marker.style,{left:100*(start-a)/(b-a)+"%",width:100*(end-start)/(b-a)+"%",top:(14*level)+"px"});
      marker.onclick=()=>select(row,part);lane.append(marker);
    }
    lane.style.height=Math.max(1,ends.length)*14+"px";
  }
  function highlight(){
    const box=document.getElementById("link-highlight");if(!box)return;
    const row=available() && CUR && appearanceVisible("links") && fresh() && selection();
    const t=V().currentTime;
    const show=row && !HIST && !PLANV && !PANEL && pieces(row).some(part=>part.s<=t && t<part.e && part.i===occurrence(t)?.i);
    box.hidden=!show;if(!show)return;
    const stage=box.parentElement,[ow,oh]=ScreenEdit.output();
    const part=occurrence(t);let clock=0;
    for(const p of flow(CUR)){if(p.i===part?.i)break;clock+=p.e-p.s;}
    const k=Math.min(stage.clientWidth/ow,stage.clientHeight/oh),w=k*ow,h=k*oh,[x,y,r,b]=linkBoxAt(row.box,row.motion,clock+t-part.s);
    Object.assign(box.style,{left:((stage.clientWidth-w)/2+x*w)+"px",top:((stage.clientHeight-h)/2+y*h)+"px",width:(r-x)*w+"px",height:(b-y)*h+"px"});
  }
  function received(data){
    if(!D?.p?.resolved?.[data.clip])return;
    D.p.decisions[data.clip]??={};
    D.p.decisions[data.clip].link_detection={id:data.id,rows:data.editor_rows??data.rows,length:data.length,step:data.step,tracking_version:data.tracking_version};
    (D.current_link_scans??={})[data.clip]=true;
    if(data.clip===CUR && !PANEL && !PLANV && !HIST){track(...(VIEW||[0,D.p.duration]));panel();}
  }
  function ocrControl(details){
    if(details.dataset.wired)return;
    details.dataset.wired="1";
    const body=document.createElement("div");
    body.innerHTML='<label>Detect links with <select data-provider><option value="local">Local · Tesseract</option><option value="cloud">Online · OCR.space</option></select></label><div data-cloud hidden><p>Online scans send sampled screenshots of the finished Short to OCR.space. Motion tracking runs on this computer. A 60-second Short can use about 60 requests, or 240 in fine mode. Identical samples reuse the earlier result.</p><label>OCR.space API key <input type="password" autocomplete="off" data-key placeholder="Enter API key"></label> <button data-test>Test with sample image</button></div><div data-local><p data-location></p><button data-folder>Select Tesseract OCR folder…</button> <button data-auto hidden>Use automatic detection</button></div><button data-save>Save OCR settings</button><p data-message role="status"></p>';
    details.append(body);
    const el=k=>body.querySelector("[data-"+k+"]");
    function showProvider(){
      el("cloud").hidden=el("provider").value!=="cloud";el("local").hidden=!el("cloud").hidden;
    }
    async function update(action){
      const fields=[...body.querySelectorAll("button,select,input")];
      fields.forEach(e=>e.disabled=true);
      el("message").textContent=action==="ocr-test"?"Checking the synthetic sample…":"";
      try{
        const args={action};
        if(action==="ocr-test"||action==="ocr-save")Object.assign(args,{provider:el("provider").value,key:el("key").value});
        const state=await VisibleLinks.request(args);
        if(action==="ocr-test"){el("message").textContent=state.message;return;}
        el("provider").value=state.provider;showProvider();details.querySelector("summary").textContent="OCR provider · "+(state.provider==="cloud"?"OCR.space (uploads screenshots)":"Local Tesseract");
        el("location").textContent=state.message+(state.path?" · "+state.path:"");el("auto").hidden=!state.manual;
        el("key").value="";el("key").placeholder=state.configured?"Key saved · leave blank to keep":"Enter API key";
        if(action==="ocr-save")el("message").textContent="Saved for future scans.";
      }catch(e){el("message").textContent=e.message;}finally{fields.forEach(e=>e.disabled=false);}
    }
    update("ocr-status");
    el("provider").onchange=showProvider;
    details.addEventListener("toggle",()=>{if(details.open)update("ocr-status");});
    el("folder").onclick=()=>update("ocr-folder");el("auto").onclick=()=>update("ocr-auto");
    el("test").onclick=()=>update("ocr-test");el("save").onclick=()=>update("ocr-save");
  }
  function panel(){
    const root=document.getElementById("link-panel");if(!root||!available()||!CUR)return;
    const el=k=>root.querySelector("[data-"+k+"]"),r=review(),row=selection(),busy=!!scanning;
    ocrControl(root.querySelector("[data-ocr]"));
    el("scan").onclick=start;el("scan").disabled=busy||fixing||!!frameJob;
    el("frame").onclick=scanFrame;el("frame").disabled=busy||fixing||!!frameJob;
    el("share-preview").onclick=PreviewCapture.toggle;PreviewCapture.refresh();
    el("fine").disabled=busy;el("stop").hidden=!busy||scanning.clip!==CUR;el("stop").disabled=!scanning?.id;
    el("stop").onclick=async()=>{try{await VisibleLinks.request({action:"stop",id:scanning.id});}catch(e){say(e.message);}};
    const bar=el("progress");bar.hidden=(!busy || scanning.clip!==CUR) && frameJob?.clip!==CUR;
    if(!bar.hidden){if(scanning?.total){bar.max=scanning.total;bar.value=scanning.done||0;}else bar.removeAttribute("value");}
    el("status").textContent=frameJob?.clip===CUR?"Checking the frame at the playhead…":busy?(scanning.clip===CUR?scanning.message:"Scanning another Short…"):
      notice?.clip===CUR?notice.text:!r?"Scan the finished picture for written web addresses.":
      !fresh()?"This Short changed. Scan again to place the markers on the current edit.":
      r.rows.length && !r.tracking_version?"These markers came from a fixed-box scan. Scan again to track movement.":
      r.rows.length?r.rows.length+" possible link"+(r.rows.length===1?"":"s")+" · Select a red marker or an address.":"No pending links in the sampled frames.";
    const list=el("rows");list.replaceChildren();
    if(fresh())for(const hit of r?.rows||[]){
      const btn=document.createElement("button");btn.type="button";btn.textContent=hit.text+" · "+mt(hit.start)+" – "+mt(hit.end)+(hit.single_frame?" · One frame":hit.uncertain?" · Check tracking":hit.motion?" · Follows screen":"");
      btn.setAttribute("aria-pressed",String(hit.id===row?.id));btn.onclick=()=>select(hit);list.append(btn);
    }
    el("record").onclick=()=>row && WebRecorder.open(row.text);
    el("actions").hidden=!row||!fresh();el("blur").disabled=el("cut").disabled=busy||fixing||!!frameJob;
    el("cut").textContent=row?.single_frame?"Remove this frame":"Remove section";
    el("blur").onclick=()=>apply("blur");el("cut").onclick=()=>apply("cut");
  }
  async function scanFrame(){
    if(frameJob||scanning||fixing||!available()||!CUR)return;
    const job=frameJob={out:OUT,clip:CUR},video=V();PLAY=null;video.pause();
    const source=video.currentTime,segment=occurrence(source);
    notice=null;selected=null;panel();highlight();
    try{
      if(!segment)throw Error("Place the playhead inside a kept section of this Short.");
      if(window.prepareToolSwitch && !(await window.prepareToolSwitch()))return;
      if(video.seeking)await new Promise(resolve=>{
        const done=()=>{clearTimeout(timer);video.removeEventListener("seeked",done);resolve();};
        const timer=setTimeout(done,1200);video.addEventListener("seeked",done,{once:true});
      });
      const picture=video.seeking?"":await PreviewCapture.frame();
      if(OUT!==job.out||CUR!==job.clip||source!==video.currentTime)throw Error("The playhead moved. Check the new frame.");
      const result=await VisibleLinks.request({action:"frame",clip:job.clip,source,segment:segment.i,picture});
      if(OUT!==job.out)return;
      received(result);
      notice={clip:job.clip,text:result.frame_hits?result.frame_hits+" visible link"+(result.frame_hits===1?"":"s")+" in this frame. Use the whole-Short scan to follow a moving link.":"No written URL detected in this frame."};
    }catch(e){if(OUT===job.out)notice={clip:job.clip,text:e.message};}
    finally{frameJob=null;panel();}
  }
  async function start(){
    if(frameJob||scanning||fixing||!available()||!CUR)return;
    const job=scanning={clip:CUR,out:OUT,message:"Preparing the composed Short…"};notice=null;panel();
    try{
      if(window.prepareToolSwitch && !(await window.prepareToolSwitch()))return;
      let s=await VisibleLinks.request({action:"start",clip:job.clip,fine:document.querySelector("#link-panel [data-fine]").checked});
      while(s.state==="running" && OUT===job.out){
        Object.assign(job,{id:s.id,message:s.message,done:s.done,total:s.total});panel();
        await new Promise(resolve=>setTimeout(resolve,650));s=await VisibleLinks.request({action:"status",id:s.id});
      }
      if(s.state!=="ready")notice={clip:job.clip,text:s.message};
    }catch(e){notice={clip:job.clip,text:e.message};}finally{scanning=null;panel();}
  }
  async function apply(mode){
    const row=selection(),r=review(),clip=CUR;if(!row||!fresh()||fixing)return;
    fixing=true;notice=null;panel();
    try{
      await decide("linkreview",{clip,editor:true,id:r.id,choices:[{id:row.id,mode}]});
      if(CUR===clip){
        selected=null;notice=null;
        say(mode==="blur"?"Timed blur added. Adjust it in Blur private details.":"Section removed. Undo restores it.");
      }
    }catch(e){notice={clip,text:e.message};}finally{fixing=false;panel();highlight();}
  }
  return {available,received,panel,track,highlight,occurrence,focusPart,ocrControl};
})();
