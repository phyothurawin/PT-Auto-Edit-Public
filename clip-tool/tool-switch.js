(() => {
  if(window.ptSwitchReady)return;window.ptSwitchReady=true;
  window.ptAppStopping=()=>{
    window.clipConnection?.close();
    if(self!==top || document.documentElement.dataset.stopping)return;
    document.documentElement.dataset.stopping="true";
    // Navigate away from editor scripts, media and polling even in a normal browser tab.
    const page=new Blob(['<!doctype html><html lang="en"><meta charset="utf-8"><title>PT Auto Edit stopped</title>',
      '<body style="margin:0;min-height:100vh;display:grid;place-content:center;background:#202123;color:#eee;font:16px system-ui">',
      '<main><h1>PT Auto Edit stopped</h1><p>You can close this window. Use your usual launcher to reopen the app.</p></main></body></html>'],
      {type:"text/html"});
    window.close();
    if(!window.closed)location.replace(URL.createObjectURL(page));
  };
  window.clipConnection?.addEventListener("app-stopping",window.ptAppStopping);
  let taskbarQueue=Promise.resolve();
  window.ptExportProgress=(kind,key)=>{
    if(!/Win/i.test(navigator.platform)||!key)return;
    let owner=window;
    try{if(top.location.origin===location.origin)owner=top;}catch{}
    if(owner!==window && owner.ptExportProgress)return owner.ptExportProgress(kind,key);
    taskbarQueue=taskbarQueue.then(async()=>{
      const token=crypto.randomUUID().replaceAll("-","");
      const doc=owner.document, oldTitle=doc.title, marker="PT Auto Edit · Export "+token;
      doc.title=marker;
      try{
        await fetch("/desktop/export-progress",{method:"POST",headers:{"Content-Type":"application/json"},
          body:JSON.stringify({kind,key,token}),signal:AbortSignal.timeout(3500)});
      }finally{if(doc.title===marker)doc.title=oldTitle;}
    }).catch(()=>{});
  };
  if(window.ptStandalone)return;
  document.querySelectorAll("[data-desktop-only]").forEach(b=>b.hidden=false);
  window.ptTransfer=async(target,body)=>{
    const r=await fetch("/desktop/send/"+target,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
    const data=await r.json();if(!r.ok)throw Error(data.error||"Could not send the video.");
    location.assign(data.url);
  };
  for(const button of document.querySelectorAll("[data-pt-settings]")){
    button.hidden=false;
    button.addEventListener("click",async()=>{
      button.disabled=true;
      try{
        const response=await fetch("/desktop/open/settings",{method:"POST"});
        const result=await response.json();
        if(!response.ok)throw Error(result.error||"Could not open settings.");
        const url=new URL(result.url,location.href);
        const tool=location.pathname==="/batch"?"Batch Edit":location.pathname.includes("/auto/")?"Auto Edit":location.pathname==="/editor"?"Edit Tool":"Clip Tool";
        url.searchParams.set("exportTool",tool);
        const d=document.createElement("dialog"),frame=document.createElement("iframe");
        d.setAttribute("aria-label","Application settings");
        d.style.cssText="position:fixed;width:min(800px,94vw);height:min(800px,92vh);max-width:96vw;max-height:96vh;padding:0;background:#202123;border:1px solid #535554;border-radius:12px";
        frame.title="Application settings";frame.src=url.href;frame.style.cssText="width:100%;height:100%;border:0;display:block";
        const closed=e=>{
          if(e.source===frame.contentWindow && e.origin===url.origin && e.data?.pt==="settings-closed")d.close();
        };
        d.addEventListener("close",()=>{window.removeEventListener("message",closed);d.remove();button.focus();},{once:true});
        window.addEventListener("message",closed);d.append(frame);document.body.append(d);d.showModal();
      }catch(e){alert(e.message);}finally{button.disabled=false;}
    });
  }
  const buttons = Array.from(document.querySelectorAll("[data-pt-open]"));
  const status = document.getElementById("pt-status");
  for (const button of buttons) {
    button.hidden = false;
    button.addEventListener("click", async () => {
      buttons.forEach(b => b.disabled = true);
      let leaving = false;
      try {
        if (status) status.textContent = "Opening " + ({sync:"Sync Repair", auto:"Auto Edit", batch: "Batch Edit", home: "Home", edit: "Edit Tool", storyboard: "Storyboard", clip: "Clip Tool"}[button.dataset.ptOpen]) + "…";
        const response = await fetch("/desktop/open/" + button.dataset.ptOpen, {method:"POST"});
        const result = await response.json();
        if (!response.ok) throw Error(result.error || "Could not open the tool.");
        if (result.opened) { if (status) status.textContent = "Sync Repair opened in its own window."; return; }
        if (window.prepareToolSwitch && !(await window.prepareToolSwitch())) return;
        if (location.pathname === "/" || location.pathname === "/editor") {
          try { sessionStorage.setItem("pt-return", location.pathname + location.search + location.hash); } catch {}
        }
        const target = new URL(result.url, location.href);
        const theme = document.documentElement.dataset.theme;
        if (["auto","storyboard"].includes(button.dataset.ptOpen) && ["light","dark"].includes(theme)) target.searchParams.set("theme", theme);
        location.assign(target.href);
        leaving = true;
      } catch (error) {
        if (status) status.textContent = error.message;
        else alert(error.message);
      } finally {
        if (!leaving) buttons.forEach(b => b.disabled = false);
      }
    });
  }
  window.addEventListener("pageshow", () => {
    buttons.forEach(b => b.disabled = false);
    if (status) status.textContent = "";
  });
})();
