// Plan preparation is independent of the optional transcript and audio review.
const CutControls=(()=>{
  let active=null;
  async function post(path,body){
    const r=await fetch(path,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
    const data=await r.json();if(!r.ok)throw Error(data.error||"Request failed.");return data;
  }
  function dialog(title){
    const d=document.createElement("dialog");d.className="stock-picker cut-controls";d.setAttribute("aria-label",title);
    const header=document.createElement("header"),h=document.createElement("h2"),close=document.createElement("button");
    h.textContent=title;close.textContent="Close";close.onclick=()=>d.close();header.append(h,close);d.append(header);
    d.addEventListener("keydown",e=>e.stopPropagation());d.addEventListener("close",()=>d.remove(),{once:true});document.body.append(d);return d;
  }
  async function rules(project=OUT){
    const d=dialog("AI cut instructions");
    d.insertAdjacentHTML("beforeend",`
      <p>The reviewer reads each assembled clip in playback order, with nearby transcript words and notes from the local audio check. It can keep the cut, suggest new word boundaries, or flag it for you.</p>
      <label>Editing instructions<textarea name="rules" rows="8" maxlength="8000" disabled></textarea></label>
      <button data-original disabled>Restore original instructions</button>
      <details data-extra><summary>Additional guidance</summary><textarea name="instructions" aria-label="Additional guidance" rows="3" maxlength="2000" disabled></textarea></details>
      <details><summary>Preview the full prompt</summary><p>The marked line is replaced with the words and boundary information for each clip.</p><pre data-preview></pre></details>
      ${project?'<details data-example><summary>Last request for this project</summary><pre data-sent></pre></details>':""}
      <p role="status"></p><div class="row"><button class="go" data-save-rules disabled>Save instructions</button><small>Applies to future AI cut reviews on this computer.</small></div>`);
    const field=d.querySelector("[name=rules]"),extra=d.querySelector("[name=instructions]"),original=d.querySelector("[data-original]"),
      save=d.querySelector("[data-save-rules]"),status=d.querySelector("[role=status]");
    const example=d.querySelector("[data-example]");
    if(example)example.ontoggle=async()=>{
      if(!example.open)return;
      const sent=example.querySelector("pre");sent.textContent="Loading…";
      try{
        const result=await api("/api/last-cut-request?out="+encodeURIComponent(project));
        sent.textContent=result.prompt || "Run Adjust with AI to see the last request here.";
      }catch(e){sent.textContent=e.message;}
    };
    status.textContent="Loading saved instructions…";d.showModal();
    try{
      const r=await post("/api/cut-settings",{action:"rules"});status.textContent="";
      field.value=r.rules;extra.value=r.instructions;d.querySelector("[data-extra]").open=!!extra.value;
      function preview(){
        d.querySelector("[data-preview]").textContent=field.value.trim()+(extra.value.trim()?r.guidance_prefix+extra.value.trim():"")+
          r.response_rules+"{{clip_context_json}}"+r.reply_format;
        save.disabled=!field.value.trim();
      }
      field.disabled=extra.disabled=original.disabled=false;
      field.oninput=extra.oninput=preview;
      original.onclick=()=>{field.value=r.default_rules;preview();field.focus();};
      preview();
      save.onclick=async()=>{
        save.disabled=true;
        try{await post("/api/cut-settings",{action:"save_rules",rules:field.value,instructions:extra.value});d.close();say("Cut instructions saved for future reviews.");}
        catch(e){status.textContent=e.message;save.disabled=false;}
      };
    }catch(e){status.textContent=e.message;}
  }

  function confirmStop(){
    const d=dialog("Stop PT Auto Edit?");
    d.insertAdjacentHTML("beforeend",`
      <p>This stops all PT Auto Edit tools and their background jobs. An active export, recording, or transcription may be incomplete. Unsaved edits may be lost.</p>
      <p role="status"></p><div class="stop-confirm-actions"><button type="button" data-cancel autofocus>Cancel</button>
      <button type="button" class="app-danger" data-confirm>Stop app</button></div>`);
    const cancel=d.querySelector("[data-cancel]"),stop=d.querySelector("[data-confirm]");
    cancel.onclick=()=>d.close();
    stop.onclick=async()=>{
      stop.disabled=true;
      try{
        await post("/api/stop-app",{confirm:"stop-app"});
        d.querySelector("[role=status]").textContent="Stopping PT Auto Edit…";
        cancel.disabled=true;
        window.ptAppStopping?.();
      }catch(error){
        d.querySelector("[role=status]").textContent=error.message;stop.disabled=false;
      }
    };
    d.showModal();cancel.focus();
  }

  function mainSettings(){
    const open=document.querySelector("dialog[data-main-settings]");
    if(open)return open;
    const d=dialog("Settings");d.dataset.mainSettings="";
    const projectActions=CUR&&D?.p?.resolved?.[CUR];
    d.insertAdjacentHTML("beforeend",`
      <section><h3>AI connections</h3><div class="pref-grid">
        <button data-main-api>API keys &amp; models<small>Other tools and Auto Edit</small></button>
        <button data-editor-ai-settings>MCP connection<small>One agent for editing and graphics</small></button>
        <button data-workspace>AI Project Workspace<small>Connect a local folder and browse project files</small></button>
        <button data-edit-guide>AI Editing Instructions<small>Livestream styles, audio checks and audit history</small></button>
        <button data-task="livestream_editor">Editor AI director rules<small>Cut, title and cover instructions</small></button>
        <button data-provider>Cut reviewer<small>Choose and test the provider for Adjust with AI</small></button>
        <button data-rules>AI cut instructions<small>Read and edit the prompt for every review</small></button>
        <button data-task="title">Title AI instructions<small>Wording and style for generated Shorts titles</small></button>
      </div></section>
      <section data-cover-pref></section>
      <details><summary>More AI instructions</summary><div class="pref-grid">
        <button data-task="broll">B-Roll</button><button data-task="graphic">Motion Graphic</button>
        <button data-task="brief">Motion Graphic prompt writer</button><button data-task="director">Auto Edit director</button><button data-task="planning">Livestream clip selection</button>
        <button data-task="visual">Screen focus and demo review</button><button data-task="storyboard">Storyboard scenes</button>
        <button data-task="polish">Voiceover script</button><button data-task="image">Storyboard image generation</button>
        <button data-task="vocabulary">Filler transcription vocabulary</button>
      </div></details>
      <section><h3>Export</h3><label>Tool <select data-export-tool><option>Clip Tool</option><option>Edit Tool</option><option>Auto Edit</option><option>Batch Edit</option></select></label> <button data-export-settings>Export Settings</button></section>
      <section><h3>New clip projects</h3>${LiveSync.controls()}<label data-hint="Build a lighter video copy for smoother playback and scrubbing."><input type="checkbox" name="proxy"> Prepare a playback proxy</label>
      <small>Transcription starts unchecked for each project. Choose it during setup or use Transcribe in the Transcript tab later.</small></section>
      <details data-global-ocr><summary>Visible links · OCR provider</summary></details>
      <details data-editor-layout><summary>Editor layout</summary><div data-layout-settings></div></details>
      <details><summary>Clip editor preferences</summary>
        <label>Waveform height (pixels)<input class="pt-scrub" name="wave" type="number" min="20" max="100" step="1"></label>
        <label>Maximum video height (% of window)<input class="pt-scrub" name="vid" type="number" min="15" max="60" step="1"></label>
        <label>Flag pauses longer than (seconds)<input class="pt-scrub" name="pause" type="number" min=".6" max="10" step=".1"></label>
        <button data-sizes>Reset workspace sizes</button> <button data-theme>Switch light / dark theme</button>
      </details><footer class="app-actions">${projectActions?'<button data-learn>Learn from edits</button><button data-keys>Keyboard shortcuts</button>':""}
        <button type="button" class="app-danger" data-stop-app title="Stop all PT Auto Edit tools and background jobs">Stop app…</button></footer>`);
    BrowserAI.coverSetting(d.querySelector("[data-cover-pref]"));
    EditorLayout.settings(d.querySelector("[data-layout-settings]"));
    const exportTool=d.querySelector("[data-export-tool]");
    const params=new URLSearchParams(location.search);exportTool.value=params.get("exportTool")||"Clip Tool";
    d.querySelector("[data-export-settings]").onclick=()=>ExportSettings.open(exportTool.value==="Clip Tool" && OUT?{out:OUT}:{tool:exportTool.value}).catch(e=>say(e.message));
    d.querySelector("[data-stop-app]").onclick=confirmStop;
    EditorLinks.ocrControl(d.querySelector("[data-global-ocr]"));
    d.querySelector("[data-main-api]").onclick=()=>AIStudio.settings("main");
    d.querySelector("[data-workspace]").onclick=()=>BrowserAI.workspace();
    d.querySelector("[data-edit-guide]").onclick=()=>BrowserAI.settings();
    d.querySelector("[data-editor-ai-settings]").onclick=()=>TakeoverChat.open();
    d.querySelector("[data-provider]").onclick=()=>settings("cuts");
    d.querySelector("[data-rules]").onclick=()=>rules();
    for(const button of d.querySelectorAll("[data-task]"))button.onclick=()=>AIStudio.instructions(button.dataset.task);
    const proxy=d.querySelector('[name="proxy"]');
    LiveSync.bind(d);
    proxy.checked=SET.proxy??true;
    proxy.onchange=()=>{SET.proxy=proxy.checked;applySettings();};
    for(const key of ["wave","vid","pause"]){
      const input=d.querySelector('[name="'+key+'"]');
      input.value=SET[key]??.9;
      input.onchange=()=>{
        if(!input.value || !input.validity.valid){input.value=SET[key]??.9;return;}
        SET[key]=input.valueAsNumber;applySettings();
      };
    }
    d.querySelector("[data-sizes]").onclick=()=>{
      SET.wave=26;SET.vid=34;applySettings();d.querySelector("[name=wave]").value=SET.wave;d.querySelector("[name=vid]").value=SET.vid;
    };
    d.querySelector("[data-theme]").onclick=toggleTheme;
    if(projectActions)for(const name of ["learn","keys"]){
      d.querySelector("[data-"+name+"]").onclick=()=>{d.close();openView(name);};
    }
    d.showModal();return d;
  }

  async function settings(task="cuts"){
    const title=task==="title",editor=task==="editor_export",d=dialog(editor?"Editor AI settings":title?"Title AI settings":"AI cut settings");
    d.insertAdjacentHTML("beforeend",`<label>${editor?"Edit and export with":title?"Generate titles with":"Adjust cuts with"} <select name="provider"><option value="api">AI API</option><option value="codex">Codex CLI</option>${title?'<option value="opencode">OpenCode</option>':""}${editor?"":'<option value="local">Local AI · llama.cpp</option>'}</select></label>
      <p data-codex>Uses the Codex CLI login on this computer. ${editor?"Test connection sends a short request.":"Test connection checks the installation and sign-in."}</p>
      <p data-opencode>Uses the model and account configured in your OpenCode CLI.</p>
      <fieldset data-api><label>Base URL<input name="base" type="url" placeholder="https://api.openai.com/v1"></label>
      <label>API format <select name="protocol"><option value="openai">OpenAI-compatible chat completions</option><option value="responses">OpenAI Responses</option><option value="anthropic">Anthropic Messages</option></select></label>
      <label>Model name<input name="model" type="text"></label><label>API key<input name="key" type="password" autocomplete="off" placeholder="Leave blank to reuse the key for this URL"></label>
      <small>Uses the main AI connection shared with Auto Edit.</small></fieldset>
      <fieldset data-local hidden><label>Local GGUF model<input name="gguf" type="text"></label><button data-browse>Choose model file…</button>
      <label><input name="reserve_gpu" type="checkbox"> Reserve the GPU for video editing (CPU inference)</label><small>Runs llama.cpp for one answer and releases the model when finished.</small></fieldset>
      ${editor?'<label><input type="checkbox" name="editor_vision"> Let Editor AI inspect a small cover image</label><small>Uses a vision-capable model. Local cover checks also work with a text-only API.</small>':""}
      <button data-edit-rules>${editor?"Edit director rules":title?"Title AI instructions":"Read or edit cut instructions…"}</button>
      <p role="status"></p><div class="row"><button data-test>Test connection</button><button class="go" data-save>Save settings</button></div>`);
    const el=n=>d.querySelector('[name="'+n+'"]'),status=d.querySelector("[role=status]");
    const update=()=>{for(const v of ["codex","api","local","opencode"])d.querySelector("[data-"+v+"]").hidden=v!==el("provider").value;};
    let busy=false;
    function disable(value){busy=value;for(const b of d.querySelectorAll("input,select,textarea,[data-test],[data-browse],[data-save]"))b.disabled=value;}
    el("provider").onchange=()=>{update();status.textContent="";};
    d.querySelector("[data-browse]").onclick=async()=>{
      try{const result=await api("/api/pick",{kind:"gguf"});if(result.folder)el("gguf").value=result.folder;}catch(e){status.textContent=e.message;}
    };
    async function action(name){
      if(busy)return;
      disable(true);status.textContent=name==="test"?"Testing connection…":"Saving…";
      try{
        const body={action:name,task,provider:el("provider").value};

        if(editor)body.editor_vision=el("editor_vision").checked;
        if(body.provider==="api")for(const k of ["protocol","model","base","key"])body[k]=el(k).value;
        if(body.provider==="local")Object.assign(body,{gguf:el("gguf").value,reserve_gpu:el("reserve_gpu").checked});
        const r=await post("/api/cut-settings",body);status.textContent=r.message;
        if(name==="save"){
          if(title){titleEngine=r.provider;if($("#title-engine"))$("#title-engine").value=r.provider;}
          d.close();say(r.message);
        }
      }catch(e){status.textContent=e.message;}finally{disable(false);}
    }
    d.querySelector("[data-test]").onclick=()=>action("test");d.querySelector("[data-save]").onclick=()=>action("save");
    d.querySelector("[data-edit-rules]").onclick=()=>editor?AIStudio.instructions("livestream_editor"):title?AIStudio.instructions("title"):rules();
    disable(true);d.showModal();
    try{
      const r=await post("/api/cut-settings",{action:"status",task});
      for(const k of ["provider","base","protocol","model","gguf"])el(k).value=r[k];
      el("reserve_gpu").checked=r.reserve_gpu;
      if(editor)el("editor_vision").checked=r.editor_vision;

      update();if(r.configured && r.provider==="api")status.textContent="A key is available for this Base URL.";
    }catch(e){status.textContent=e.message;}finally{disable(false);}
  }
  async function edit(){
    try{const r=await api("/api/plan-source?out="+encodeURIComponent(OUT));pastePlan();$("#ppt").value=r.text;}
    catch(e){say(e.message);}
  }
  async function run(method,replace=false){
    if(active && method!=="direct")return;
    if(replace && Object.keys(D.p.resolved||{}).length && !confirm("Rebuild cut timings from plan.json? Your current project will be backed up."))return;
    const id={},out=OUT;
    active=id;let d;
    try{
      await window.prepareToolSwitch();
      let r=await post("/api/cuts",{out,method});
      if(method==="improve" && r.state==="running"){
        d=dialog("Improving cuts");d.insertAdjacentHTML("beforeend",'<progress class="render-line" aria-label="Reviewing cuts"></progress><p role="status"></p><button data-direct>Cut the clip</button>');
        d.querySelector("[data-direct]").onclick=()=>{d.close();run("direct",replace);};d.showModal();
        while(r.state==="running" && active===id && OUT===out){
          d.querySelector("p").textContent=r.message;
          await new Promise(ok=>setTimeout(ok,1100));
          if(active!==id)return;
          const s=await api("/api/status?out="+encodeURIComponent(out));
          r={...s.cut_job,message:s.cut_job?.state==="running"?(s.log.trim().split("\n").at(-1)||s.cut_job.message):s.cut_job?.message};
        }
      }
      if(active!==id || OUT!==out)return;
      if(r.state!=="done")throw Error(r.message||"AI review stopped. You can use the plan timestamps.");
      if(d?.open)d.close();
      if(r.warnings?.length)sessionStorage.setItem("cut-report|"+out,JSON.stringify([r.message,...r.warnings]));
      location.reload();
    }catch(e){
      if(d?.open)d.close();
      const error=dialog("Cut preparation");const p=document.createElement("p");p.textContent=e.message;error.append(p);
      if(method==="improve"){
        const b=document.createElement("button");b.className="go";b.textContent="Cut the clip";b.onclick=()=>{error.close();run("direct",replace);};error.append(b);
        const config=document.createElement("button");config.textContent="AI settings";config.onclick=()=>{error.close();settings();};error.append(config);
      }
      const fix=document.createElement("button");fix.textContent="Edit plan.json";fix.onclick=()=>{error.close();edit();};error.append(fix);error.showModal();
    }finally{if(active===id)active=null;}
  }
  function report(){
    const key="cut-report|"+OUT, saved=sessionStorage.getItem(key);if(!saved)return;
    sessionStorage.removeItem(key);const d=dialog("Cut notes");const list=document.createElement("ul");
    const [message,...notes]=JSON.parse(saved);const p=document.createElement("p");p.textContent=message;d.append(p,list);
    for(const note of notes){const li=document.createElement("li");li.textContent=note;list.append(li);}d.showModal();
  }
  return {run,settings,mainSettings,rules,edit,report,busy:()=>!!active};
})();


// PT_LIVE_SYNC_V1
