"use strict";
const $ = id => document.getElementById(id);
const base = "/api/ed/storyboard/";
let proj = new URLSearchParams(location.search).get("proj") || "";
let state, scenes = [], mode = localStorage.getItem("story-mode") || "codex";
if (mode === "mixroute") mode = "agent";
let stockScene = null, step = 1;
const notes = new Map();
let busy = false, dirty = false, briefDirty = false;
const html = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const time = s => Math.floor(s/60)+":"+String((s%60).toFixed(1)).padStart(4,"0");
const url = (action, more={}) => base+action+"?"+new URLSearchParams({proj,...more});
function message(text, kind="") {
  $("status").className = kind;
  $("status").textContent = text;
}
async function request(path, body) {
  const r = await fetch(path, body ? {method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)} : {});
  if (!r.ok) {
    const msg = (await r.json().catch(()=>({}))).error;
    throw Error(msg || "The editor could not complete this request.");
  }
  return r;
}
async function call(action, args={}) {
  return (await request(base+action,{proj,revision:state?.board.revision,...args})).json();
}
function task(text, fn) {
  return async (...args) => {
    if (busy) return;
    busy = true;
    const main = document.querySelector("main");
    main.inert = true;
    message(text,"busy");
    const start = Date.now();
    const tick = setInterval(()=>message(text+" · "+Math.floor((Date.now()-start)/1000)+"s","busy"),1000);
    try { const result = await fn(...args); message(result || "Saved."); }
    catch (e) { message(e.message, "error"); }
    finally { clearInterval(tick); main.inert = false; busy = false; }
  };
}
function on(id,text,fn){ $(id).onclick = task(text,fn); }
function setMode(next) {
  mode=next; $("sceneMode").value=mode; localStorage.setItem("story-mode",mode);
  document.querySelectorAll("[data-mode]").forEach(b=>b.setAttribute("aria-pressed",b.dataset.mode===mode));
  $("terminal").hidden=mode!=="codex";
  $("packet").hidden=$("import").hidden=mode!=="manual";
  $("voice").hidden=mode==="manual"; $("polish").hidden=mode==="manual"; $("scriptPrompt").hidden=mode!=="manual";
  $("manualStock").hidden=mode!=="manual"; $("onlineSources").hidden=mode==="manual"; $("draft").hidden=mode==="manual"; $("manualHelp").hidden=mode!=="manual";
  if(state)renderScenes();
  $("modeInfo").textContent=({codex:"Plans with the Codex CLI signed in on this computer.",agent:"Uses the model in API settings. Enable footage previews for a model that accepts images.",manual:"Polish the script in chat, record or generate the voiceover, then choose the narration here."})[mode];
}
function download(blob,name) {
  const a=document.createElement("a"); a.href=URL.createObjectURL(blob);a.download=name;a.click();
  setTimeout(()=>URL.revokeObjectURL(a.href),5000);
}
const plan = ()=>({format:"pt-storyboard/1",timing:state.timing,scenes});
const creds = ()=>({mode});
const pick = async kind => (await (await request("/api/ed/pick",{kind})).json()).path;
const noteDirty = ()=>{ dirty=true; message("Unsaved scene choices"); };
async function persist() {
  if (briefDirty && proj) {
    Object.assign(state.board,await call("brief",{brief:$("brief").value,scope:$("scope").value,presenterAllowed:$("presenterAllowed").checked}));
    briefDirty=false;
  }
  if (dirty && !state.stale) {
    Object.assign(state.board,await call("save",{plan:plan()})); dirty=false;
  }
}
async function refresh() {
  state=await (await request(url("state"))).json();
  scenes=structuredClone(state.board.scenes); dirty=briefDirty=false;
  $("source").textContent=state.source; $("scope").value=state.board.scope;
  $("presenterAllowed").checked=state.board.presenterAllowed===true;
  renderPresentation();
  $("scope").disabled=!!(state.board.active.length || scenes.length);
  $("brief").value=state.board.brief; $("timed").textContent=state.beats.length+" timed lines";
  $("counts").textContent=state.assets.length+" assets · "+state.graphics.length+" graphics";
  $("final").hidden=!state.board.built; $("final").href=url("plan");
  renderAssets(); renderScenes(); showStep(step);showExport(state.exportJob);
  clearTimeout(refresh.poll);
  if (!state.beats.length && state.transcription?.state==="running") {
    $("timed").textContent="Transcribing locally · "+(state.transcription.pct||0)+"%";
    refresh.poll=setTimeout(pollTiming,1400);
  } else if(!state.beats.length && state.transcription?.state==="error") {
    $("timed").textContent=state.transcription.error+" · You can also import an SRT.";
  }
}
async function pollTiming() {
  if (busy || briefDirty || dirty) {refresh.poll=setTimeout(pollTiming,1400);return;}
  try {await refresh();} catch(e) {message(e.message,"error");}
}
function choiceOptions(items,key) {
  return items.map(o=>'<option value="'+html(o.id)+'" '+(o.id===key?"selected":"")+'>'+html(o.name)+'</option>').join("");
}
function linkTo(raw, label) {
  try {
    const u = new URL(raw);
    if (u.protocol === "https:") return `<a href="${html(u.href)}" target="_blank" rel="noreferrer">${html(label)}</a>`;
  } catch {}
  return html(label);
}
function coverrCredit(v) {
  const author = v.author ? linkTo(v.profile, v.author) + " on " : "";
  return author + linkTo("https://coverr.co", "Coverr");
}
function renderAssets() {
  const closed=new Set(Array.from(document.querySelectorAll("[data-library-item]:not([open])"), el=>el.dataset.libraryItem));
  const disclosure=id=>'data-library-item="'+html(id)+'"'+(closed.has(id)?'':' open');
  $("assets").innerHTML=state.assets.map(a=>`<details class="asset" ${disclosure(a.id)}><summary>${html(a.name)} <small>${a.kind} · ${a.width}×${a.height}${a.duration?" · "+time(a.duration):""}</small></summary>
    <img loading="lazy" alt="Footage samples labeled with source times" src="${html(url("sheet",{asset:a.id}))}">
    <label>Shot notes and time ranges<input data-note="${html(a.id)}" value="${html(a.note)}" placeholder="e.g. 00:12 Jackie opens the five inboxes"></label>
    <button data-ocr="${html(a.id)}">Read screen text</button> <small>${a.screen_text?.length? a.screen_text.length+" frames indexed":""}</small> <button data-save-note="${html(a.id)}">Save shot notes</button> ${a.kind==="image"?'<button data-cut="'+html(a.id)+'">Remove background locally</button>':""}
    <small>${a.stockSource?.provider==="coverr" ? coverrCredit(a.stockSource) : html(a.credit)}</small></details>`).join("");
  if(!state.assets.length)$("assets").textContent="Your imported footage and images will appear here with preview frames and shot notes.";
  $("assets").querySelectorAll("[data-save-note]").forEach(b=>b.onclick=task("Saving shot notes",async()=>{
    await persist(); await call("note",{asset:b.dataset.saveNote,note:b.parentElement.querySelector("input").value}); await refresh();
  }));
  $("assets").querySelectorAll("[data-ocr]").forEach(b=>b.onclick=task("Reading text in sampled frames",async()=>{
    await persist();const r=await call("ocr",{asset:b.dataset.ocr});await refresh();return r.frames+" frames with readable text.";
  }));
  $("assets").querySelectorAll("[data-cut]").forEach(b=>b.onclick=task("Removing background",async()=>{
    await persist();await call("cutout",{asset:b.dataset.cut});await refresh();
  }));
  $("templates").innerHTML=state.graphics.map(g=>`<details ${disclosure(g.id)}><summary>${html(g.name)} <small>${g.slots.length} text slots</small></summary><img loading="lazy" style="max-width:100%" src="${html(url("layout",{id:g.id}))}" alt="Template layout sketch"></details>`).join("");
  if(!state.graphics.length)$("templates").textContent="Create a motion graphic or save one in My Templates to make it available to the planner.";

}
// Fetch only visible cards. Separate image requests from the controls so a slow
// frame never blocks review notes or an unrelated scene.
const frameRequests = new Map();
let frameObserver;
function loadSceneFrames() {
  frameObserver?.disconnect();
  frameObserver = new IntersectionObserver(entries=>{
    for (const {target:card,isIntersecting} of entries) {
      if(!isIntersecting) continue;
      frameObserver.unobserve(card);
      const scene = scenes[Number(card.dataset.index)], img = card.querySelector("[data-frame]");
      const status = card.querySelector("[data-frame-status]");
      const key = JSON.stringify([state.timing,state.board.revision,scene]);
      const body = {proj,timing:state.timing,scene:structuredClone(scene)};
      async function show() {
        try {
          if(!frameRequests.has(key)) frameRequests.set(key,request(base+"scene-frame",body).then(r=>r.blob()).finally(()=>{
            frameRequests.delete(key);
          }));
          const blob=await frameRequests.get(key);
          if(!card.isConnected)return;
          const src=URL.createObjectURL(blob);
          try { img.src=src; await img.decode(); } finally { URL.revokeObjectURL(src); }
          if(!card.isConnected)return;
          img.hidden=false;
          status.hidden=true;
          card.querySelector("[data-approve]").disabled=false;
          card.querySelector('[data-k="locked"]').disabled=false;
        } catch(e) {
          if(!card.isConnected)return;
          status.textContent=e.message+" ";
          const retry=document.createElement("button"); retry.textContent="Retry frame";
          retry.onclick=()=>{status.textContent="Rendering frame…";show();};
          status.append(retry);
        }
      }
      show();
    }
  },{root:$("scenes"),rootMargin:"0px 120px"});
  for (const img of $("scenes").querySelectorAll("[data-frame]")) frameObserver.observe(img.closest("article"));
}
function renderScenes() {
  $("approval").textContent=scenes.filter(s=>s.approved).length+" / "+scenes.length+" approved";
  $("build").disabled=!scenes.length || state.stale || scenes.some(s=>!s.approved || s.visual==="missing");
  $("preview").disabled=!scenes.length || state.stale;
  if(state.stale){$("scenes").textContent="The narration or timeline cuts changed. Draft again or import a plan from a fresh packet.";return;}
  const beats=new Map(state.beats.map(b=>[b.id,b]));
  $("scenes").innerHTML=scenes.map((s,i)=>{
    if ($("attention").checked && s.approved && s.visual!=="missing") return "";
    const b=beats.get(s.id), g=state.graphics.find(g=>g.id===s.graphic);
    const shot=state.assets.find(a=>a.id===s.asset);
    const hasFrame = s.visual!=="missing" && (s.visual!=="asset" || shot) && (s.visual!=="graphic" || g);
    const direction=s.direction || s.request || s.why || (shot ? "Show "+shot.name : s.visual==="source" ? "Hold the original picture through this line." : "Choose a visual for this line.");
    return `<article class="scene ${s.approved?"approved":""}" data-index="${i}"><div class="heading"><h3>Scene ${i+1}</h3><small>${time(b.start)} – ${time(b.end)}</small></div>
      <div class="reviewPicture">${hasFrame?'<img class="sceneFrame" data-frame hidden alt="Rendered frame from this scene"><small data-frame-status role="status">Rendering scene frame…</small>':'<small>Choose footage or a template to see this scene.</small>'}</div>
      <blockquote>${html(b.line)}</blockquote><strong>What viewers see</strong><p>${html(direction)}</p>
      <label>${mode==="manual"?"Edit visual direction":"Your changes"}<textarea data-feedback maxlength="1200" placeholder="e.g. Show the inbox opening here">${html(notes.get(s.id) || "")}</textarea></label>
      <div class="row"><button data-approve class="primary" ${s.approved?"":"disabled"}>${s.approved?"Reopen scene":"Approve"}</button><button data-revise ${s.locked?"disabled":""}>Revise</button><button data-new ${s.locked?"disabled":""}>New idea</button></div>
      ${s.visual==="missing" && !s.locked && mode!=="manual"?'<button type="button" data-stock-scene>Find B-roll for this scene</button>':""}
      <details><summary>Scene settings</summary><label>Visual<select data-k="visual">${choiceOptions([{id:"missing",name:"Missing shot"},{id:"source",name:"Hold source / background"},{id:"asset",name:"Footage or image"},{id:"graphic",name:"Motion graphic"}],s.visual)}</select></label>
      ${s.visual==="asset"?'<label>Asset<select data-k="asset"><option value="">Choose footage</option>'+choiceOptions(state.assets,s.asset)+'</select></label><label>Source start (seconds)<input type="number" data-k="offset" min="0" step=".01" value="'+html(s.offset)+'"></label>':""}
      <label>Motion or text template<select data-k="graphic"><option value="">None</option>${choiceOptions(state.graphics,s.graphic)}</select></label>
      ${(g?.slots||[]).map((_,n)=>'<label>Text '+(n+1)+'<input maxlength="400" data-slot="'+n+'" value="'+html(s.texts[n])+'"></label>').join("")}
      ${s.graphic?'<label>Spoken phrase<input data-k="anchor" value="'+html(s.anchor)+'"></label>':""}
      <label>Editorial reason<input data-k="why" value="${html(s.why)}"></label>
      ${s.visual==="missing"?'<label>Shot to find or record<input data-k="request" value="'+html(s.request)+'"></label>':""}
      <label class="inline"><input type="checkbox" data-k="locked" ${s.locked?"checked":"disabled"}>Lock scene</label>
      <label class="inline"><input type="checkbox" data-k="remember" ${s.remember?"checked":""}>Remember for future videos</label></details></article>`;
  }).join("");
  $("scenes").querySelectorAll("article").forEach(el=>{
    const s=scenes[+el.dataset.index];
    const feedback=el.querySelector("[data-feedback]");
    feedback.disabled=s.locked;
    feedback.oninput=()=>notes.set(s.id,feedback.value);
    el.querySelector("[data-approve]").onclick=task("Saving approval",async()=>{
      if(!s.approved && (s.visual==="missing" || (s.visual==="asset" && !s.asset) || (s.visual==="graphic" && !s.graphic)))
        throw Error("Choose footage, a graphic or the original picture in Scene settings first.");
      s.approved=!s.approved; if(!s.approved)s.locked=false;
      noteDirty();renderScenes();await persist();await refresh();
      return s.approved?"Scene approved.":"Scene reopened.";
    });
    const findStock = el.querySelector("[data-stock-scene]");
    if (findStock) findStock.onclick = () => {
      stockScene = s.id;
      $("stockTarget").hidden = false;
      $("stockTarget").querySelector("span").textContent = "Finding B-roll for “" + beats.get(s.id).line + "”";
      $("assetsPanel").open = $("sources").open = true;
      $("results").replaceChildren();
      $("query").value = s.request || beats.get(s.id).line;
      $("query").focus();
    };
    for(const [button,intent] of [["[data-revise]","revise"],["[data-new]","new"]]) {
      el.querySelector(button).onclick=task(intent==="new"?"Finding a different visual":"Revising this scene",async()=>{
        const feedback=(notes.get(s.id)||"").trim();
        if(intent==="revise" && !feedback) throw Error("Describe what to change, then click Revise.");
        await persist();
        const args={...creds(),scene:s.id,intent,feedback};
        if(mode==="manual") {
          const packet=await request(base+"scene-packet",{proj,revision:state.board.revision,...args});
          download(await packet.blob(),"storyboard-"+s.id+"-"+intent+".zip");
          return "Upload this scene packet to your chat, then use Import storyboard JSON to load its answer.";
        }
        await call("draft",args);
        notes.delete(s.id);await refresh();
        return "Review the new frame before approving.";
      });
    }
    for (const input of el.querySelectorAll("input,select")) {
      if(s.locked && input.dataset.k!=="locked") input.disabled=true;
      input.onchange=()=>{
        const k=input.dataset.k;
        if ((k==="approved" || k==="locked") && input.checked && (s.visual==="missing" || (s.visual==="asset" && !s.asset) || (s.visual==="graphic"&&!s.graphic))) {
          input.checked=false;message("Choose the missing visual before approval.","error");return;
        }
        if(input.dataset.slot!==undefined) s.texts[+input.dataset.slot]=input.value;
        else s[k]=input.type==="checkbox"?input.checked:k==="offset"?Number(input.value):input.value;
        if(k==="graphic") { s.texts=[...(state.graphics.find(g=>g.id===s.graphic)?.slots || [])]; s.anchor=""; }
        if(k==="visual" && s.visual!=="asset"){s.asset="";s.offset=0;}
        if(k==="locked" && s.locked) s.approved=true;
        if(!["approved","locked","remember"].includes(k)) s.approved=false;
        noteDirty(); renderScenes();
        const updated=$("scenes").querySelector(`[data-index="${el.dataset.index}"] details`);
        if(updated) updated.open=true;
      };
    }
  });
  loadSceneFrames();
}
function fileAction(id,input,op,text){
  $(id).onclick=()=>$(input).click();
  $(input).onchange=task(text,async()=>{
    const file=$(input).files[0]; $(input).value=""; if(!file)return "Canceled.";
    await persist(); await op(await file.text());await refresh();
  });
}
let keyConfig;
function clearModelList() {
  $("availableModels").replaceChildren();
  $("modelListLabel").hidden=true;
}
$("availableModels").onchange=()=>{$("model").value=$("availableModels").value;};
$("model").oninput=()=>{$("availableModels").value=$("model").value;};
$("protocol").onchange=$("keyValue").oninput=clearModelList;
function showKeyStatus(keepModels=false) {
  const p=$("keyProvider").value, cli=p==="codex", source=keyConfig.sources[p] || "";
  $("keySource").textContent=cli ? "Uses the Codex CLI on this computer." : source;
  $("forgetKey").disabled=!["Saved on this PC","Available for this session"].includes(source);
  $("forgetKey").hidden=$("keyLabel").hidden=$("keySave").hidden=cli;
  $("checkLocal").hidden=!cli; $("testKey").textContent=cli ? "Send live test (20s)" : "Test connection";
  $("agentFields").hidden=p!=="agent"; $("coverrSignup").hidden=p!=="coverr";
  $("providerHelp").textContent=({
    agent:"Open your provider’s API dashboard and create a developer key. Copy its API Base URL, including the version path (often /v1). Click Load models or copy a name from the provider’s model catalog. This identifies the model you want to run. Choose the provider’s API format, save, then test. The test sends a short message and may use credits.",
    codex:"Check local setup shows the CLI path, working folder and sign-in. Send live test checks whether the same Codex can answer a prompt. If PowerShell works, compare Get-Command codex and Get-Location, then launch PT Auto Edit from that terminal.",
    elevenlabs:"Create a key in the ElevenLabs dashboard. The connection test reads your account and needs user-read access. To generate audio, enable text-to-speech, open your voice in the voice library, copy its voice ID and paste it in the Narration step.",
    coverr:"Register an application in the Coverr developer dashboard, copy its API key, then save and test it here.",
    pexels:"Open the Pexels API dashboard, copy your API key, then save and test it here."
  })[p];
  $("keyHint").textContent=cli ? "" : "Keys are saved in "+(keyConfig.keyFile||"the external .env file");
  $("agentBase").value=keyConfig.agent.base; $("protocol").value=keyConfig.agent.protocol;
  $("sendImages").checked=keyConfig.agent.previews!==false; if(keepModels!==true)clearModelList();
  $("model").value=keyConfig.agent.model || localStorage.getItem("story-model") || "";
  $("keyValue").value=$("keyError").textContent="";
}
async function openSettings(provider, help=false) {
  keyConfig=await call("keys");
  if(provider)$("keyProvider").value=provider;
  showKeyStatus(); $("setupHelp").open=help; $("keysDialog").showModal();return "API settings open.";
}
on("openKeys","Loading API settings",()=>openSettings(mode==="codex"?"codex":"agent"));
document.querySelectorAll("[data-settings]").forEach(b=>b.onclick=task("Loading API settings",()=>openSettings(b.dataset.settings,true)));
$("keyProvider").onchange=showKeyStatus;
$("agentBase").oninput=()=>{
  clearModelList();
  const saved=$("agentBase").value.trim().replace(/\/+$/,"")===keyConfig.agent.base;
  $("keySource").textContent=saved ? keyConfig.sources.agent : "Enter a key for this Base URL, or use a local model.";
  $("keyError").textContent="";
};
$("closeKeys").onclick=()=>$("keysDialog").close();
$("keysDialog").onclose=()=>{$("keyValue").value="";};
async function changeKey(action) {
  const form=$("keyForm"),provider=$("keyProvider").value;
  const args={provider};
  if(provider==="agent")Object.assign(args,{base:$("agentBase").value,model:$("model").value,protocol:$("protocol").value,previews:$("sendImages").checked});
  form.inert=true;
  const labels={test:"Testing connection",local:"Checking local Codex",models:"Loading models",save:"Saving settings",remove:"Removing key"};
  const started=Date.now();
  $("keyError").textContent=labels[action]+"…";
  const timer=setInterval(()=>{$("keyError").textContent=labels[action]+" · "+Math.floor((Date.now()-started)/1000)+"s";},1000);
  try {
    if(action==="models"){
      const {models}=await call("models",{...args,key:$("keyValue").value});
      const options=$("availableModels");
      options.replaceChildren(...models.map(name=>new Option(name,name)));
      options.size=Math.max(2,Math.min(7,models.length));
      options.value=$("model").value;
      $("modelListLabel").hidden=false;
      $("keyError").textContent=models.length+" available. Select a model, then save settings.";
    } else if(action==="local"){
      $("keyError").textContent=(await call("codex-setup")).message;
    } else if(action==="test"){
      const r=await call("test-key",{...args,key:$("keyValue").value});
      $("keyError").textContent=r.message;
    } else {
      keyConfig=await call("keys",action==="remove"?{provider,remove:true}:{...args,value:$("keyValue").value});
      showKeyStatus(action==="save" && provider==="agent"); $("keyError").textContent=action==="remove"?"Saved key removed.":"Settings saved.";
    }
  } catch(e){$("keyError").textContent=e.message;}
  finally{clearInterval(timer);form.inert=false;if(action==="models"&&!$("modelListLabel").hidden)$("availableModels").focus();}
}
$("keyForm").onsubmit=e=>{e.preventDefault();changeKey("save");};
$("forgetKey").onclick=()=>changeKey("remove");
$("checkLocal").onclick=()=>changeKey("local");
$("testKey").onclick=()=>changeKey("test");
$("loadModels").onclick=()=>changeKey("models");
document.querySelectorAll("[data-mode]").forEach(b=>b.onclick=()=>setMode(b.dataset.mode));
setMode(mode);
$("sceneMode").onchange=()=>setMode($("sceneMode").value);
const draftKey="story-start-brief";
if(!proj) $("brief").value=localStorage.getItem(draftKey)||"";
$("brief").oninput=()=>{briefDirty=true;if(!proj)localStorage.setItem(draftKey,$("brief").value);};
function renderPresentation(){
  $("presentationInfo").textContent=$("presenterAllowed").checked ? "This project allows an on-camera presenter when the footage supports it." : "The narrator stays off camera. The planner pairs each line with a screen recording, B-roll or graphic.";
}
$("presenterAllowed").onchange=()=>{briefDirty=true;renderPresentation();};
$("scope").oninput=()=>briefDirty=true;
on("back","Saving",async()=>{await persist(); location.href="/editor"+(proj?"#proj="+encodeURIComponent(proj):"");});
on("polish","Polishing the script",async()=>{
  const out=await call("polish",{...creds(),brief:$("brief").value});
  $("brief").value=out.text;$("brief").oninput();return "Review the revised script before generating audio.";
});
on("scriptPrompt","Preparing the script prompt",async()=>{
  const rules=await AIStudio.request({action:"instructions",task:"polish"});
  download(new Blob([rules.text+"\n"+rules.contract+"\n\n"+$("brief").value]),"script-prompt.txt");
  return "Script prompt downloaded.";
});
async function start(kind) {
  const args={brief:$("brief").value,scope:$("scope").value,presenterAllowed:$("presenterAllowed").checked,aspect:$("aspect").value};
  if(kind==="speech")Object.assign(args,{speech:true,voice:$("voiceId").value});
  else {args.path=await pick(kind);if(!args.path)return "Canceled.";}
  const r=await call("open",args);
  briefDirty=false; location.href=url("ui",{proj:r.proj,step:2});
}
on("audio","Preparing narrated canvas",()=>start("sound"));
on("video","Opening project",()=>start("video"));
on("speak","Generating narration",()=>start("speech"));
on("saveBrief","Saving brief",async()=>{await persist();await refresh();});
on("transcribe","Transcribing locally",async()=>{
  await persist();await call("transcribe");
  for (;;) {
    const out=await (await request("/api/ed/status?"+new URLSearchParams({proj}))).json();
    const job=out.jobs.transcribe;
    if(job?.state==="error")throw Error(job.error);
    if(out.words && job?.state!=="running")break;
    await new Promise(r=>setTimeout(r,1400));
  }
  await refresh();return "Narration timings ready.";
});
fileAction("srt","srtFile",srt=>call("srt",{srt}),"Importing timings");
fileAction("import","jsonFile",text=>call("import",{plan:JSON.parse(text)}),"Checking imported scenes");
for(const [id,kind] of [["footage","clip"],["still","image"],["folder","folder"]])on(id,"Importing reusable media",async()=>{
  const path=await pick(kind);if(!path)return "Canceled.";
  await persist();const r=await call("asset",{path});await refresh();return r.added+" asset(s) available.";
});
$("newGraphic").onclick=()=>$("graphicDialog").showModal();
$("cancelGraphic").onclick=()=>$("graphicDialog").close();
$("graphicDialog").querySelector("form").onsubmit=e=>{
  e.preventDefault();$("graphicDialog").close();
  task("Saving motion graphic",async()=>{await persist();await call("graphic",{name:$("gname").value,labels:$("glabels").value.split("\n"),anim:$("ganim").value});await refresh();return "Saved to My Templates.";})();
};
function clearStockTarget() {
  stockScene = null;
  $("stockTarget").hidden = true;
  $("results").replaceChildren();
}
$("libraryOnly").onclick = clearStockTarget;
function selectStockProvider() {
  const name = $("stockProvider").selectedOptions[0].textContent;
  $("stock").textContent = "Search " + name;
  $("stockSite").textContent = "Footage by " + name;
  $("stockSite").href = name === "Coverr" ? "https://coverr.co" : "https://www.pexels.com";
  $("results").replaceChildren();
}
$("stockProvider").onchange = selectStockProvider;
on("stockSetup","Opening provider settings",()=>openSettings($("stockProvider").value,true));
on("stock","Searching stock footage",async()=>{
  const query = $("query").value.trim(), provider = $("stockProvider").value;
  if (!query) throw Error("Describe the shot first.");
  const sceneId = stockScene;
  $("results").replaceChildren();
  const {results} = await call("stock",{provider,query,orientation:state.orientation});
  $("results").innerHTML = results.map((v,i) => {
    const preview = v.preview
      ? `<video class="stockpic" controls muted playsinline preload="none" poster="${html(v.image)}" src="${html(v.preview)}"></video>`
      : v.image ? `<img class="stockpic" src="${html(v.image)}" alt="">` : "";
    const credit = provider === "coverr" ? coverrCredit(v) : linkTo(v.page, v.author + " on Pexels");
    return `<div class="row">${preview}<div>${v.title ? linkTo(v.page,v.title)+"<br>" : ""}<small>${credit}</small></div><button data-result="${i}">${sceneId ? "Use in scene" : "Add shot"}</button></div>`;
  }).join("");
  for (const btn of $("results").querySelectorAll("[data-result]")) {
    btn.onclick = task("Importing selected shot",async()=>{
      await persist();
      const item = results[Number(btn.dataset.result)];
      const {asset} = await call("stock",{provider,videoId:item.id,query});
      await refresh();
      const scene = scenes.find(s=>s.id===sceneId);
      if (scene && !scene.locked && scene.visual==="missing" && !state.stale) {
        const beat = state.beats.find(b=>b.id===sceneId);
        const shot = state.assets.find(a=>a.id===asset);
        if (shot.duration+.04 < beat.visual_end-beat.visual_start)
          return "Shot saved to Footage. Choose a longer shot to cover this scene.";
        Object.assign(scene,{visual:"asset",asset,offset:0,approved:false});
        noteDirty(); renderScenes();
        await persist(); await refresh();
        clearStockTarget();
        return "B-roll added to the scene. Review it before approving.";
      }
      return "Shot available in Footage & My Templates.";
    });
  }
  return results.length ? results.length+" stock results." : "No matching footage. Try a different shot description.";
});
on("generate","Generating an image",async()=>{await persist();await call("image",{imageModel:$("imageModel").value,prompt:$("query").value});await refresh();});
on("downloadLink","Downloading source video",async()=>{await persist();await call("link",{url:$("link").value,note:$("query").value});await refresh();});
async function draft(action) {
  await persist();
  if(scenes.some(s=>!s.locked) && !confirm("Replace unlocked scenes with a new draft?"))return "Kept current draft.";
  await call(action,creds());await refresh();return "Draft ready to review.";
}
on("draft","Planning storyboard scenes",()=>draft("draft"));
on("terminal","Preparing local planning files",async()=>{
  await persist();
  const result=await call("terminal-packet");
  $("terminalPrompt").value=result.prompt; $("terminalStatus").textContent=""; $("terminalDialog").showModal();
  return "Codex terminal request ready.";
});
$("closeTerminal").onclick=()=>$("terminalDialog").close();
$("copyTerminal").onclick=async()=>{
  try{await navigator.clipboard.writeText($("terminalPrompt").value);$("terminalStatus").textContent="Copied. Paste into your running Codex chat.";}
  catch{$("terminalPrompt").select();$("terminalStatus").textContent="Press Ctrl+C to copy the selected request.";}
};
$("loadTerminal").onclick=async()=>{
  if(scenes.some(s=>!s.locked) && !confirm("Replace unlocked scenes with the terminal draft?"))return;
  const button=$("loadTerminal"); button.disabled=true;
  try {
    await call("terminal-result"); await refresh(); $("terminalDialog").close(); message("Terminal draft ready to review.");
  } catch(e){$("terminalStatus").textContent=e.message;}
  finally{button.disabled=false;}
};
on("reuse","Matching saved choices",()=>draft("seed"));
on("packet","Preparing transcript and shot sheets",async()=>{
  await persist();download(await (await request(url("packet"))).blob(),"storyboard-review.zip");return "Review packet ready.";
});
$("attention").onchange=renderScenes;
on("save","Saving scenes",async()=>{await persist();await refresh();});
on("preview","Rendering rough cut",async()=>{
  await persist();await call("preview");$("rough").src=url("preview",{v:Date.now()});$("player").showModal();$("rough").play().catch(()=>{});return "Rough cut ready.";
});
$("closePlayer").onclick=()=>$("player").close();$("player").onclose=()=>$("rough").pause();
on("build","Creating video",async()=>{
  if(state?.exportJob?.state==="running")return "Video export is already running.";
  await persist();
  try {await call("create",{plan:plan()});}
  catch(e) {
    if(!e.message.includes("edited on the timeline"))throw e;
    if(!confirm("Replace storyboard layers you edited on the timeline? Your other timeline layers will be kept."))return "Kept timeline edits.";
    await call("create",{plan:plan(),replaceEdited:true});
  }
  await refresh();return "Video export started.";
});
addEventListener("beforeunload",e=>{if(proj && (dirty || briefDirty)){e.preventDefault();e.returnValue="";}});
function readyToCreate() {
  return !!scenes.length && !state?.stale && scenes.every(s=>s.approved && s.visual!=="missing");
}
function showStep(n) {
  step=n;
  document.querySelectorAll("[data-panel]").forEach(p=>p.hidden=Number(p.dataset.panel)!==step);
  for(const b of document.querySelectorAll("[data-step]")){
    const dest=Number(b.dataset.step);
    b.disabled=dest>=3 && !proj || dest===4 && !readyToCreate() && !state?.board.built;
    if(dest===step)b.setAttribute("aria-current","step");else b.removeAttribute("aria-current");
  }
  $("start").hidden=!!proj; $("listen").hidden=!proj; $("saveBrief").hidden=!proj;
  $("draft").disabled = $("terminal").disabled = !state?.beats?.length;
  $("reviewBar").hidden=!scenes.length; $("toCreate").hidden=!scenes.length; $("toCreate").disabled=!readyToCreate();
  $("preview").hidden=!scenes.length;
  if(step===3 && proj && state && !state.beats.length) {
    $("timingNotice").hidden=false;
    $("timingNotice").textContent=(state.transcription?.state==="running"?"Transcribing narration…":"Narration timings are needed.")+" Open Narration → Narration and transcript settings to import an SRT or transcribe.";
  } else $("timingNotice").hidden=true;
  $("exportSummary").textContent=scenes.length ? scenes.filter(s=>s.approved).length+" of "+scenes.length+" scenes approved." : "";
  $("build").disabled=!readyToCreate() || state?.exportJob?.state==="running";
  if(proj && !$("narrationPlayer").hasAttribute("src") && step===2)$("narrationPlayer").src=url("narration");
  if(step!==2)$("narrationPlayer").pause();
  const u=new URL(location.href);u.searchParams.set("step",step);history.replaceState(null,"",u);
}
function workflowStep(n){
  if(n>2 && !proj)return;
  if(n===4 && !readyToCreate() && !state?.board.built)return;
  showStep(n);window.scrollTo(0,0);
}
document.querySelectorAll("[data-step]").forEach(b=>b.onclick=()=>workflowStep(+b.dataset.step));
$("toAudio").onclick=()=>workflowStep(2); $("toScenes").onclick=()=>workflowStep(3); $("toCreate").onclick=()=>workflowStep(4);
$("replaceAudio").onclick=()=>{localStorage.setItem(draftKey,$("brief").value);location.href=url("ui",{proj:"",step:2});};
$("openTimeline").onclick=$("back").onclick;
on("openExport","Opening export folder",async()=>{await request("/api/ed/openfolder",{proj});return "Opened export folder.";});
let exportTimer;
function showExport(job) {
  clearTimeout(exportTimer); if(!state)return;
  state.exportJob=job;
  $("openExport").hidden=job?.state!=="done";
  $("exportStatus").textContent=job?.state==="running" ? "Rendering video · "+(job.pct||0)+"%" : job?.state==="done" ? "Video ready · "+job.file : job?.state==="error" ? "Export failed · "+job.error : "";
  $("build").disabled=!readyToCreate() || job?.state==="running";
  if(job?.state==="running")exportTimer=setTimeout(async()=>{
    try{const r=await (await request("/api/ed/status?"+new URLSearchParams({proj}))).json();showExport(r.jobs.export);}
    catch(e){message(e.message,"error");}
  },1000);
}
const desired=Number(new URLSearchParams(location.search).get("step"));
step=desired>=1 && desired<=4 ? desired : proj?3:1;
if(!proj)showStep(Math.min(step,2));
else task("Loading storyboard",async()=>{await refresh();if(step===4&&!readyToCreate()&&!state.board.built)showStep(3);return "Ready.";})();
