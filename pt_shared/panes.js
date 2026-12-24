// One set of keyboard and pointer controls for the editor, Creation and batch queue.
(() => {
  const root=document.documentElement;
  let saved={};
  try{saved=JSON.parse(localStorage.getItem("ptPanelSizes")||"{}")||{};}catch{}
  function apply(id,value){
    if(Number.isFinite(value))root.style.setProperty("--size-"+id,value+"px");
    else root.style.removeProperty("--size-"+id);
  }
  for(const [id,value] of Object.entries(saved))apply(id,value);
  function set(bar,from,delta){
    const vertical=bar.getAttribute("aria-orientation")==="vertical",sign=Number(bar.dataset.sign);
    const size=Math.round(Math.max(vertical?140:64,Math.min((vertical?innerWidth:innerHeight)*.48,from+delta*sign)));
    const id=bar.getAttribute("aria-controls");saved[id]=size;apply(id,size);
    bar.setAttribute("aria-valuenow",size);
  }
  function save(){try{localStorage.setItem("ptPanelSizes",JSON.stringify(saved));}catch{}}
  document.addEventListener("pointerdown",e=>{
    const bar=e.target.closest("[data-pane]");if(!bar||e.button!==0)return;
    const vertical=bar.getAttribute("aria-orientation")==="vertical";
    const panel=document.getElementById(bar.getAttribute("aria-controls"));
    const size=vertical?panel.offsetWidth:panel.offsetHeight,start=vertical?e.clientX:e.clientY;
    e.preventDefault();bar.setPointerCapture(e.pointerId);root.classList.add("resizing");
    bar.onpointermove=event=>set(bar,size,(vertical?event.clientX:event.clientY)-start);
    bar.onlostpointercapture=()=>{bar.onpointermove=null;root.classList.remove("resizing");save();};
  });
  document.addEventListener("keydown",e=>{
    const bar=e.target.closest("[data-pane]");if(!bar||!["ArrowUp","ArrowDown","ArrowRight","ArrowLeft"].includes(e.key))return;
    const panel=document.getElementById(bar.getAttribute("aria-controls")),v=bar.getAttribute("aria-orientation")==="vertical";
    e.preventDefault();e.stopPropagation();set(bar,v?panel.offsetWidth:panel.offsetHeight,["ArrowRight","ArrowDown"].includes(e.key)?12:-12);save();
  },true);
  document.addEventListener("dblclick",e=>{
    const bar=e.target.closest("[data-pane]");if(!bar)return;
    const id=bar.getAttribute("aria-controls");delete saved[id];apply(id,null);save();
  });
})();
