// Never upload a livestream just to identify it. Use the original file for editing.
const ClipStart=(()=>{
  function recentProjects(loading=false){
    const rows=PROJ.slice().reverse().sort((a,b)=>b.last_opened-a.last_opened).slice(0,6);
    const items=rows.map(p=>{
      const kind=p.missing?"Folder moved":p.uncut?"Full video":
        ["setup","planned"].includes(p.state)?"Setup":p.mode==="vertical"?"Shorts":"Clips";
      return `<a href="/?out=${encodeURIComponent(p.out)}" title="${esc(p.out)}"><strong>${esc(p.name || p.folder)}</strong><span>${esc(p.folder)}</span><small>${esc(kind)}${p.recording?" · "+esc(p.recording):""}</small></a>`;
    }).join("");
    return '<section class="clip-recent" aria-label="Recent projects"><h2>Recent projects</h2>'+
      (loading ? '<p role="status">Loading recent projects…</p>' : items || '<p class="mu">Your projects will appear here after you open one.</p>')+'</section>';
  }
  function show(){
    $("#C").classList.add("setup","nr");$("#L").innerHTML=projBar();
    $("#setup").innerHTML=`<section class="clip-start"><h1>Clip Tool</h1>
      <button type="button" class="drop-video"><strong>Drop Video</strong><span>Drop videos to edit as clips, or drop a recording folder.</span></button>
      <div class="clip-start-actions"><button data-folder>Choose folder…</button><button data-multiple>Stitch Videos…</button><input data-files type="file" accept=".mp4,.mov,.mkv,.m4v,.webm,.avi" multiple hidden><button disabled class="go">Start</button></div>
      ${LiveSync.controls()}
      <div class="clip-open-project"><button data-open-project>Open Project</button><div data-project-choices></div></div>
      <p role="status"></p>${recentProjects(true)}</section>`;
    LiveSync.bind($("#setup"));
    refreshRecent();
    const zone=$("#setup .drop-video"),folder=$("#setup [data-folder]"),status=$("#setup [role=status]");
    const open=$("#setup [data-open-project]"),choices=$("#setup [data-project-choices]");
    let busy=false;
    function lock(value){
      busy=zone.disabled=folder.disabled=open.disabled=$("#setup [data-multiple]").disabled=value;
      for(const button of choices.querySelectorAll("button"))button.disabled=value;
    }
    async function openSaved(path){
      if(busy)return;
      lock(true);status.textContent="";
      try{
        if(!path)path=(await api("/api/pick",{kind:"project"})).folder;
        if(!path)return;
        choices.replaceChildren();
        status.textContent="Looking for saved projects…";
        const result=await api("/api/open-existing",{folder:path});
        if(result.out){location.href="/?"+new URLSearchParams({out:result.out});return;}
        const heading=document.createElement("p");heading.textContent="Choose a saved project";choices.append(heading);
        for(const project of result.choices){
          const button=document.createElement("button");button.type="button";button.textContent=project.label;
          button.title=project.out;button.onclick=()=>openSaved(project.out);choices.append(button);
        }
        status.textContent="";
      }catch(e){status.textContent=e.message;}finally{lock(false);}
    }
    // Keep the browser File alive until newProj takes over, including after a failed lookup.
    const start=$("#setup .clip-start-actions .go");
    const label=zone.querySelector("strong");
    label.style.overflowWrap="anywhere";
    let pending=null,request=null;
    function resetDrop(){
      if(videos.length)$("#setup .clip-start-actions").append(start);
      pending=null;choices.replaceChildren();videos=[];
      label.textContent="Drop Video";start.disabled=true;start.textContent="Start";start.onclick=null;
    }
    function option(text,fn){
      const btn=document.createElement("button");
      btn.type="button";btn.textContent=text;btn.onclick=fn;btn.style.overflowWrap="anywhere";
      choices.append(btn);return btn;
    }
    async function signature(file){
      const n=65536,parts=[],middle=Math.max(0,Math.floor((file.size-n)/2));
      for(const offset of [0,middle,Math.max(0,file.size-n)])parts.push(file.slice(offset,offset+n));
      const hash=await crypto.subtle.digest("SHA-256",await new Blob(parts).arrayBuffer());
      return Array.from(new Uint8Array(hash),b=>b.toString(16).padStart(2,"0")).join("");
    }
    function localCopy(item){
      return new Promise((resolve,reject)=>{
        const q=new URLSearchParams({name:item.drop.name,signature:item.drop.signature});
        const xhr=request=new XMLHttpRequest();
        xhr.open("POST","/api/clip-drop-copy?"+q);
        xhr.setRequestHeader("X-Clip-Drop","1");
        xhr.upload.onprogress=e=>{
          if(e.lengthComputable)status.textContent="Copying locally · "+Math.floor(100*e.loaded/e.total)+"%";
        };
        xhr.onabort=()=>reject(Error("Copy canceled. The original is unchanged."));
        xhr.onerror=()=>reject(Error("Copy interrupted. Keep Clip Tool open and try again."));
        xhr.onload=()=>{
          let data;try{data=JSON.parse(xhr.responseText);}catch{}
          if(xhr.status===200&&data?.path)resolve(data.path);
          else reject(Error(data?.error||"Could not save the local copy."));
        };
        xhr.send(item.file);
      });
    }
    async function proceed(item,path,copy=false){
      if(busy||item!==pending)return;
      lock(true);start.disabled=true;
      try{
        if(copy){
          start.textContent="Cancel copy";start.disabled=false;start.onclick=()=>request?.abort();
          status.textContent="Copying locally…";
          path=await localCopy(item);
          item.saved=path;start.disabled=true;
        }
        status.textContent="Opening "+item.drop.name+"…";
        const video=item.drop.kind==="video";
        await newProj(video?undefined:path,video?path:undefined,item.drop);
        status.textContent="";
      }catch(e){status.textContent=e.message;}
      finally{
        request=null;lock(false);
        start.disabled=!item.canCopy;
        start.textContent=item.saved?"Open local copy":item.canCopy?"Use local copy":"Start";
        start.onclick=item.canCopy?()=>proceed(item,item.saved,!item.saved):null;
      }
    }
    async function dropped(drop,file){
      if(busy)return;
      resetDrop();lock(true);label.textContent=drop.name;status.textContent="Finding the recording…";
      const item=pending={drop,file};
      let result;
      try{
        if(file){
          if(!/\.(mp4|mov|mkv|m4v|webm)$/i.test(drop.name)||!file.size)throw Error("Drop a nonempty MP4, MOV, MKV, M4V or WebM video.");
          drop.modified=file.lastModified;
          if(!drop.path)drop.signature=await signature(file);
        }
        result=drop.path?{path:drop.path}:await api("/api/locate-drop",{drop});
      }catch(e){resetDrop();status.textContent=e.message;return;}
      finally{lock(false);}
      if(result.path)return proceed(item,result.path);
      if(result.choices?.length){
        status.textContent="More than one match. Choose the project folder to keep its plans and subtitles.";
        for(const path of result.choices)option(path,()=>proceed(item,path));
        return;
      }
      if(!file){
        status.textContent="Folder location hidden. Drop the video from the open folder or click Choose folder.";
        return;
      }
      item.canCopy=true;
      const size=file.size>=1073741824?(file.size/1073741824).toFixed(2)+" GB":Math.ceil(file.size/1048576)+" MB";
      status.textContent="Original folder hidden. Use a local copy ("+size+", video only), or drop from an open Explorer window to include nearby plans and subtitles.";
      start.textContent="Use local copy";start.disabled=false;start.onclick=()=>proceed(item,null,true);
      option("Cancel",()=>{resetDrop();status.textContent="";});
    }
    async function browse(kind){
      if(busy)return;
      resetDrop();lock(true);status.textContent="";
      try{
        const path=(await api("/api/pick",kind==="video"?{kind:"video"}:{})).folder;
        if(path)await newProj(kind==="video"?undefined:path,kind==="video"?path:undefined);
      }catch(e){status.textContent=e.message;}finally{lock(false);}
    }
    open.onclick=()=>{if(!busy){resetDrop();openSaved();}};
    zone.onclick=()=>browse("video");folder.onclick=()=>browse("folder");
    zone.ondragover=e=>{e.preventDefault();zone.classList.add("over");};
    zone.ondragleave=()=>zone.classList.remove("over");
    const picker=$("#setup [data-files]");
    let videos=[];
    $("#setup [data-multiple]").onclick=()=>picker.click();
    picker.onchange=()=>{
      const files=[...picker.files];picker.value="";
      if(files.length===1&&!videos.length){
        const f=files[0];
        return dropped({name:f.name,kind:"video",size:f.size,path:f.path||""},f);
      }
      if(files.length)timeline(files);
    };
    function timeline(files){
      if(files.some(file=>!file.size||!/[.](mp4|mov|mkv|m4v|webm|avi)$/i.test(file.name))){
        status.textContent="Choose nonempty video files.";return;
      }
      if(!videos.length)resetDrop();
      videos.push(...files);
      label.textContent=videos.length+" videos · Drop more to add";
      status.textContent="";
      choices.replaceChildren();
      const list=document.createElement("ol");
      list.className="import-clips";
      let dragging;
      function move(i,to){
        videos.splice(to,0,videos.splice(i,1)[0]);
        timeline([]);
      }
      videos.forEach((file,i)=>{
        const row=document.createElement("li");
        row.draggable=true;row.textContent=file.name+" ";
        row.ondragstart=e=>{dragging=i;e.dataTransfer.setData("text/plain",String(i))};
        row.ondragover=e=>e.preventDefault();
        row.ondrop=e=>{e.preventDefault();if(!busy&&dragging!=null)move(dragging,i)};
        for(const [delta,icon] of [[-1,"↑"],[1,"↓"]]){
          const button=document.createElement("button");
          button.textContent=icon;button.disabled=!videos[i+delta];
          button.title="Move "+file.name+(delta<0?" up":" down");
          button.onclick=()=>{if(!busy&&videos[i+delta])move(i,i+delta)};
          row.append(button);
        }
        list.append(row);
      });
      const note=document.createElement("p");
      note.textContent="The Clips panel needs one recording. Join these videos in this order into a new working copy? Each video will appear as a separate clip. Your originals stay intact.";
      const mode=document.createElement("select");
      mode.setAttribute("aria-label","Stitch mode");
      mode.add(new Option("Smart Stitch · convert only mismatched streams","smart"));
      mode.add(new Option("Lossless Stitch · matching files only","lossless"));
      mode.add(new Option("Standard · match the first video","standard"));
      choices.append(list,note,mode,start);
      start.textContent="Join & open clips";start.disabled=false;
      start.onclick=()=>joinVideos([...videos],mode.value);
      option("Cancel",()=>{resetDrop();status.textContent=""});
    }
    async function joinVideos(files,mode){
      if(busy)return;
      if(files.length>100){status.textContent="Choose up to 100 videos.";return}
      lock(true);start.disabled=true;
      try{
        const dest=(await api("/api/batch",{action:"destination"})).folder;
        if(dest)await importClips(files,status,{mode,dest});
      }catch(error){status.textContent=error.message}
      finally{lock(false);start.disabled=false}
    }
    zone.ondrop=e=>{
      e.preventDefault();e.stopPropagation();zone.classList.remove("over");
      if(busy)return;
      const dt=e.dataTransfer,item=dt.items?.[0],file=dt.files[0]||item?.getAsFile?.();
      const entry=item?.webkitGetAsEntry?.(),directory=!!entry?.isDirectory;
      if(dt.files.length>1 || (videos.length && file && !directory))return timeline([...dt.files]);
      if(!file&&!directory){
        resetDrop();
        status.textContent="Drop one recording or its folder at a time.";return;
      }
      return dropped({name:entry?.name||file.name,kind:directory?"folder":"video",size:file?.size,path:file?.path||""},directory?null:file);
    };
  }
  async function refreshRecent(){
    const recent=document.querySelector(".clip-start .clip-recent");
    if(!recent)return;
    try{
      const projects=await api("/api/projects");
      if(!recent.isConnected)return;
      PROJ=projects;
      recent.outerHTML=recentProjects();
      $("#L").innerHTML=projBar();
    }catch(e){if(recent.isConnected)recent.querySelector("p")?.replaceChildren("Recent projects could not be loaded.");}
  }
  window.addEventListener("pageshow",event=>{if(event.persisted)refreshRecent();});
    async function stitch(action,data,file){
      const response=await fetch("/api/clip-stitch/"+action,{method:"POST",
        headers:file?{"X-PT-Stitch":"1"}:{"Content-Type":"application/json"},
        body:file||JSON.stringify(data)});
      const result=await response.json();
      if(!response.ok||result.error)throw Error(result.error||"Stitch failed");
      return result;
    }
    async function importClips(files,status,options){
      const ids=[];
      try{
        for(const file of files){
          status.textContent="Checking "+file.name+"…";
          const item=await stitch("upload?"+new URLSearchParams({name:file.name}),null,file);
          ids.push(item.id);
        }
        let job=options.append
          ? await api("/api/append-videos",{ids,confirmed:true})
          : await stitch("start",{ids,...options,name:"Stitched video",confirmed:true});
        while(job.state==="running"){
          status.textContent=job.message+" · "+job.pct+"%";
          await new Promise(resolve=>setTimeout(resolve,550));
          job=await stitch("status",{job:job.id});
        }
        if(job.state!=="done")throw Error(job.message);
        const project=await api("/api/open-stitched",{job:job.id});
        const query=new URLSearchParams({out:project.out});
        if(project.first_clip)query.set("editorClip",project.first_clip);
        location.href="/?"+query;
      }finally{
        if(ids.length)await stitch("release",{ids}).catch(()=>{});
      }
    }
  function addVideos(){
    const picker=document.createElement("input");
    picker.type="file";picker.multiple=true;picker.accept=".mp4,.mov,.mkv,.m4v,.webm,.avi";
    picker.onchange=async()=>{
      const files=[...picker.files];
      if(!files.length)return;
      if(files.length>99){say("Choose up to 99 videos.");return}
      V().pause();
      const dialog=document.createElement("dialog");
      dialog.className="pt-ai-dialog";
      dialog.innerHTML=`<h2>Add videos</h2>
        <p>Smart Stitch will create a longer working copy with your current recording first. Each video below becomes a new clip.</p>
        <ol style="max-height:35vh;overflow:auto;overflow-wrap:anywhere"></ol>
        <p>Your edits will be backed up in the project’s backups folder. Adding videos resets Undo and Redo.</p>
        <p role="status"></p>
        <div class="row"><button data-cancel>Cancel</button><button class="go" data-add>Stitch &amp; add clips</button></div>`;
      const status=dialog.querySelector("[role=status]");
      for(const file of files){
        const row=document.createElement("li");row.textContent=file.name;dialog.querySelector("ol").append(row);
      }
      const add=dialog.querySelector("[data-add]"),cancel=dialog.querySelector("[data-cancel]");
      cancel.onclick=()=>dialog.close();
      dialog.onclose=()=>dialog.remove();
      dialog.onkeydown=e=>e.stopPropagation();
      dialog.oncancel=e=>{if(add.disabled)e.preventDefault()};
      add.onclick=async()=>{
        add.disabled=cancel.disabled=true;
        try{
          await Covers.captureSettled();
          await window.prepareToolSwitch();
          await LocalMusic.settled();
          await Promise.all([...batchWrites]);
          await importClips(files,status,{append:true});
        }catch(error){
          status.textContent=error.message;
          add.disabled=cancel.disabled=false;
        }
      };
      document.body.append(dialog);dialog.showModal();
    };
    picker.click();
  }
  return {show,addVideos};
})();

// Runs only for a new recording. Opening a saved timeline keeps its chosen media.
const LiveSync=(()=>{
  const modes={
    off:"Use the recording as it is.",
    auto:"Check timing first. Make a copy only if a problem is detected.",
    always:"Use a constant frame rate copy, even when the scan looks clean."
  };
  const current=()=>Object.hasOwnProperty.call(modes,SET.liveSync)?SET.liveSync:"auto";
  function controls(){
    return `<div data-sync-box style="margin:12px 0 18px">
      <label style="display:flex;align-items:center;gap:12px;flex-wrap:wrap">Livestream Sync Correction
        <select data-sync-mode aria-label="Livestream Sync Correction">
          <option value="off">Off</option><option value="auto">Auto</option><option value="always">Always</option>
        </select>
      </label>
      <small class="mu" data-sync-note style="display:block;margin-top:5px"></small>
      <div data-sync-progress hidden style="margin-top:10px">
        <div style="display:flex;align-items:center;gap:8px">
          <span data-sync-text aria-live="polite" style="flex:1"></span><button data-sync-background type="button">Work in background</button><button data-sync-cancel type="button">Cancel</button>
        </div>
        <progress max="100" aria-label="Sync correction" style="width:100%;accent-color:var(--ac,#b8ef51)"></progress>
        <small data-sync-detail class="mu"></small>
      </div><div data-sync-jobs></div></div>`;
  }
  function bind(root){
    const box=root.querySelector("[data-sync-box]");
    if(!box)return;
    const input=box.querySelector("[data-sync-mode]");
    function refresh(){
      input.value=current();
      box.querySelector("[data-sync-note]").textContent=modes[input.value];
    }
    input.onchange=()=>{
      SET.liveSync=input.value;
      applySettings();
      for(const target of document.querySelectorAll("[data-sync-box]")){
        target.querySelector("[data-sync-mode]").value=input.value;
        target.querySelector("[data-sync-note]").textContent=modes[input.value];
      }
    };
    refresh();
    if(box.closest(".clip-start"))for(const row of tasks())showTask(box.querySelector("[data-sync-jobs]"),row);
  }
  const savedKey="pt-live-sync-tasks";
  function tasks(){
    try{
      const data=JSON.parse(sessionStorage.getItem(savedKey)||"[]");
      return Array.isArray(data)?data.filter(row=>row&&typeof row.out==="string"&&typeof row.id==="string"&&/^[a-f0-9]{32}$/.test(row.id)):[];
    }catch(e){return [];}
  }
  function remember(row,remove=false){
    const items=tasks().filter(item=>item.id!==row.id);
    if(!remove)items.push(row);
    try{sessionStorage.setItem(savedKey,JSON.stringify(items));}catch(e){}
  }
  async function request(out,action,id,mode){
    const response=await fetch("/api/intake-action",{method:"POST",headers:{"Content-Type":"application/json"},
      body:JSON.stringify({out,action,mode,id})});
    const data=await response.json();
    if(!response.ok||data.error)throw Error(data.error||"Could not check recording.");
    return data;
  }
  function showTask(parent,job){
    if(!parent||parent.querySelector('[data-sync-job="'+job.id+'"]'))return;
    const card=document.createElement("div");
    card.dataset.syncJob=job.id;
    card.style.cssText="padding:12px;background:var(--sf);border-radius:9px;margin:8px 0";
    card.innerHTML='<div style="display:flex;align-items:center;gap:10px"><strong style="flex:1;overflow-wrap:anywhere"></strong><button type="button">Cancel</button></div><small aria-live="polite"></small><progress aria-label="Background progress" max="100" style="width:100%"></progress>';
    parent.append(card);
    const action=card.querySelector("button"),desc=card.querySelector("small"),bar=card.querySelector("progress");
    card.querySelector("strong").textContent=job.name||"Livestream";
    const clear=()=>{remember(job,true);card.remove();};
    const ready=()=>{
      bar.hidden=true;desc.textContent=job.message;
      action.textContent="Open setup";action.disabled=false;action.className="go";
      action.onclick=()=>{
        try{sessionStorage.setItem("live-sync|"+job.result,job.message);}catch(e){}
        clear();location.href="/?"+new URLSearchParams({out:job.result,setup:"1"});
      };
      const dismiss=document.createElement("button");dismiss.type="button";dismiss.textContent="Dismiss";
      dismiss.onclick=clear;action.after(dismiss);
    };
    let stopped=false;
    action.onclick=async()=>{
      action.disabled=stopped=true;
      try{await request(job.out,"sync-cancel",job.id);}
      catch(e){desc.textContent=e.message;action.disabled=stopped=false;}
    };
    async function poll(){
      if(!card.isConnected)return;
      try{
        const data=await request(job.out,"sync-status",job.id);
        if(data.state==="done"){
          job.result=data.out;job.message=data.message;remember(job);ready();return;
        }
        if(data.state!=="running")throw Error(data.message||"Sync check ended.");
        desc.textContent=data.message+" · "+data.percent+"%";bar.value=data.percent;
        action.disabled=stopped||!!data.publishing;
        setTimeout(poll,1000);
      }catch(e){
        desc.textContent=e.message;bar.hidden=true;
        action.onclick=clear;action.textContent="Dismiss";action.disabled=false;
      }
    }
    if(job.result)ready();else poll();
  }
  async function prepare(project){
    const mode=current();
    if(mode==="off")return project;
    let box=document.querySelector(".clip-start [data-sync-box]"),dialog;
    if(!box){
      dialog=document.createElement("dialog");dialog.className="stock-picker";
      dialog.innerHTML=controls();document.body.append(dialog);bind(dialog);
      dialog.oncancel=e=>e.preventDefault();dialog.showModal();
      box=dialog.querySelector("[data-sync-box]");
    }
    const el=s=>box.querySelector(s);
    const cancel=el("[data-sync-cancel]"),input=el("[data-sync-mode]");
    const text=el("[data-sync-text]"),bar=el("progress");
    const detail=el("[data-sync-detail]"),panel=el("[data-sync-progress]");
    const status=document.querySelector(".clip-start > [role=status]");
    if(status)status.textContent="";
    input.disabled=true;panel.hidden=false;cancel.disabled=true;
    text.textContent="Reading recording…";detail.textContent="";bar.removeAttribute("value");
    const send=(action,id)=>request(project.out,action,id,mode);
    const hide=el("[data-sync-background]");
    hide.hidden=!!dialog;hide.disabled=true;
    let detached=false;
    try{
      let state=await send("sync-start"),stopping=false;
      hide.onclick=()=>{
        if(stopping||detached||state.state!=="running")return;
        detached=true;
        const row={id:state.id,name:state.name,out:project.out};
        remember(row);showTask(el("[data-sync-jobs]"),row);
        hide.disabled=cancel.disabled=true;
      };
      cancel.onclick=async()=>{
        if(stopping)return;
        stopping=true;cancel.disabled=true;text.textContent="Stopping…";
        try{await send("sync-cancel",state.id);}
        catch(e){stopping=false;cancel.disabled=false;detail.textContent=e.message;}
      };
      while(state.state==="running"){
        hide.disabled=stopping;cancel.disabled=stopping||!!state.publishing;
        if(!stopping)text.textContent=state.message+" · "+state.percent+"%";
        bar.value=state.percent;
        detail.textContent=state.detail||"Your original recording stays unchanged.";
        await new Promise(resolve=>setTimeout(resolve,450));
        if(detached)return null;
        state=await send("sync-status",state.id);
        if(detached)return null;
      }
      if(state.state==="cancelled"){
        if(status)status.textContent=state.message;
        return null;
      }
      if(state.state!=="done")throw Error(state.message||"The sync check failed.");
      try{sessionStorage.setItem("live-sync|"+state.out,state.message);}catch(e){}
      return {out:state.out};
    }finally{
      input.disabled=false;panel.hidden=true;cancel.onclick=hide.onclick=null;
      if(dialog){dialog.close();dialog.remove();}
    }
  }
  function summary(listing){
    let last="";
    try{last=sessionStorage.getItem("live-sync|"+OUT)||"";}catch(e){}
    if(!listing.sync_original)return last?'<p class="mu">'+esc(last)+'</p>':"";
    const report=listing.sync_report||{}, rate=(report.fps||"").split("/");
    const hz=Number(rate[0])/(Number(rate[1])||1);
    const reasons=(report.issues||[]).join(" · ");
    return `<div style="border-left:2px solid var(--ac,#b8ef51);padding-left:10px;margin-bottom:14px">
      <b>✓ Sync copy${hz?" · "+Number(hz.toFixed(3))+" fps":""} · Constant frame rate</b>
      ${reasons?'<div class="mu">'+esc(reasons)+'</div>':""}
      <div class="mu">${listing.srt?"Transcript available for this copy.":"Use Transcript to create fresh timings. Original subtitles and MP3s are skipped."}</div>
      <details><summary>Original recording</summary><small style="overflow-wrap:anywhere">${esc(listing.sync_original)}</small></details>
    </div>`;
  }
  return {controls,bind,prepare,summary};
})();

// PT_LIVE_SYNC_V1


// PT_CLIP_DROP_V1
