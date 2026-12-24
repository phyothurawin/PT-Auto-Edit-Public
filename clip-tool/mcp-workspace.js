// Keep the project the editor last focused addressable from a separate local chat.
globalThis.PTChat=(()=>{
  const windowId=crypto.randomUUID();
  let batchUpdate=null,out="",plan=null,mode=null,sequence=0,shown="",timer=0;
  function body(extra={}){
    return JSON.stringify({window:windowId,sequence:++sequence,out,plan,mode,watched:shown,...extra});
  }
  async function announce(focus=false){
    if(!out)return;
    const project=out;
    try{
      const response=await fetch("/api/mcp-window",{method:"POST",headers:{"Content-Type":"application/json"},body:body({focus})});
      if(!response.ok)throw Error("Editor unavailable");
      const {watch,connection,batch_update}=await response.json();
      if(project!==out)return;
      globalThis.TakeoverChat?.status?.(connection);
      if(batch_update && batch_update!==batchUpdate && D?.p.batch && !document.querySelector("dialog[open]")){
        await window.flushBatchEdits();
        if(project!==out)return;
        await window.refreshBatchWords();
        batchUpdate=batch_update;
      }
      try{shown=sessionStorage.getItem("pt-watch|"+out)||shown;}catch{}
      if(!watch && !shown)return;
      let button=document.getElementById("mcp-watch-edit");
      if(!button){
        button=document.createElement("button");button.id="mcp-watch-edit";button.textContent="Watch latest edit";
        (document.getElementById("ai-connection")||document.getElementById("ai-takeover")).after(button);button.onclick=()=>EditorExport.watch();
      }
      if(!watch || watch===shown || document.querySelector("dialog[open]"))return;
      shown=watch;
      try{sessionStorage.setItem("pt-watch|"+out,watch);}catch{}
      EditorExport.watch();
    }catch{if(project===out)globalThis.TakeoverChat?.status?.(null);}
  }
  function project(options){
    if(!OUT || !D?.p)return;
    const choice=options?.choice||null,format=options?.mode||null;
    if(out===OUT && plan===choice && mode===format)return;
    out=OUT;plan=choice;mode=format;
    if(!timer)timer=setInterval(()=>announce(),4500);
    announce(document.hasFocus());
  }
  window.addEventListener("focus",()=>announce(true));
  window.addEventListener("pageshow",()=>announce(document.hasFocus()));
  window.addEventListener("pagehide",()=>{
    if(out)navigator.sendBeacon("/api/mcp-window",new Blob([body({closed:true})],{type:"application/json"}));
  });
  return {project,announce};
})();
