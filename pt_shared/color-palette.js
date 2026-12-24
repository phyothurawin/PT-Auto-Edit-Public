// Attach to native pickers in static inspectors and dynamically drawn template controls.
(() => {
  const known=new WeakSet();
  const style=document.createElement("style");
  style.textContent=[
    ".pt-color-field{display:inline-flex;gap:4px;align-items:center;min-width:0}.pt-color-field input[type=color]{width:40px;max-width:100%}",
    ".pt-color-tools{display:inline-flex!important;flex:0 0 auto!important;gap:2px;align-items:center;vertical-align:middle}",
    ".pt-color-tools>button{padding:0!important;min-width:22px;width:22px;height:24px;line-height:1;font:600 14px system-ui;cursor:pointer}",
    ".pt-colors-dialog{max-width:min(330px,80vw);background:#202126;color:#f6f6f7;border:1px solid #585962;border-radius:10px;padding:14px}",
    ".pt-colors-dialog::backdrop{background:#0005}.pt-colors-dialog header{display:flex;align-items:center;justify-content:space-between;gap:16px}",
    ".pt-color-grid{display:flex;gap:5px;flex-wrap:wrap;margin-top:12px}.pt-color-grid button{width:29px;height:29px;border:1px solid #aaa;border-radius:5px;cursor:pointer}",
    ".pt-color-tools [role=status]{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)}"
  ].join("");
  document.head.append(style);
  async function colors(value){
    const response=await fetch("/api/color-palette",value?{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({color:value})}:{cache:"no-store"});
    const data=await response.json();
    if(!response.ok || data.error)throw Error(data.error || "Saved colors unavailable.");
    return data.colors;
  }
  function button(text,label){
    const b=document.createElement("button");b.type="button";b.textContent=text;b.title=label;b.setAttribute("aria-label",label);return b;
  }
  function library(input){
    const dialog=document.createElement("dialog");dialog.className="pt-colors-dialog";dialog.setAttribute("aria-label","Saved colors");
    const header=document.createElement("header"),title=document.createElement("strong"),grid=document.createElement("div");
    const close=button("×","Close saved colors");title.textContent="Saved colors";header.append(title,close);grid.className="pt-color-grid";grid.textContent="Loading…";
    dialog.append(header,grid);document.body.append(dialog);close.onclick=()=>dialog.close();
    dialog.onclose=()=>dialog.remove();dialog.addEventListener("keydown",e=>e.stopPropagation());dialog.showModal();
    colors().then(items=>{
      grid.textContent=items.length?"":"Choose a color and click + to save it.";
      for(const value of items){
        const swatch=button("",value);swatch.style.background=value;
        swatch.onclick=()=>{
          dialog.close();input.value=value;
          input.dispatchEvent(new Event("input",{bubbles:true}));input.dispatchEvent(new Event("change",{bubbles:true}));
        };
        grid.append(swatch);
      }
    }).catch(e=>grid.textContent=e.message);
  }
  function attach(input){
    if(known.has(input))return;
    known.add(input);
    const tools=document.createElement("span");tools.className="pt-color-tools";
    const save=button("+","Save this color"),pick=button("▦","Choose a saved color"),status=document.createElement("span");
    const field=document.createElement("span");field.className="pt-color-field";input.before(field);field.append(input,tools);
    status.setAttribute("role","status");tools.append(save,pick,status);
    tools.onclick=e=>{e.preventDefault();e.stopPropagation();};
    save.onclick=async()=>{
      const value=input.value;save.disabled=true;
      try{await colors(value);save.textContent="✓";status.textContent="Saved "+value;}
      catch(e){save.textContent="!";save.title=e.message;status.textContent=e.message;}
      finally{save.disabled=false;setTimeout(()=>{save.textContent="+";save.title="Save this color";},1400);}
    };
    pick.onclick=()=>library(input);
  }
  function scan(node){
    if(node.nodeType!==1)return;
    if(node.matches('input[type="color"]'))attach(node);
    else if(!node.matches(".pt-color-tools, .pt-color-tools *"))node.querySelectorAll('input[type="color"]').forEach(attach);
  }
  scan(document.body);
  new MutationObserver(records=>{
    for(const r of records)for(const node of r.addedNodes)scan(node);
  }).observe(document.body,{subtree:true,childList:true});
})();
