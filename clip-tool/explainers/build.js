export function scene(stage){
  const g=stage.ctx;
  function text(label,x,y,size,width,color){
    g.fillStyle=color;
    g.font="bold "+size+"px Segoe UI, sans-serif";
    g.fillText(label,x,y,width);
  }
  function box(x,y,w,h,r,color){
    g.fillStyle=color;g.beginPath();g.roundRect(x,y,w,h,r);g.fill();
  }
  function pen(path,length,fraction,color="#ff775f"){
    if(fraction<=0)return;
    g.lineCap="round";g.strokeStyle=color;g.lineWidth=10;
    g.setLineDash([length*fraction,4000]);g.stroke(new Path2D(path));g.setLineDash([]);
  }
  return ({source,title,items,times},t)=>{
    const ease=(a,b)=>1-(1-Math.min(1,Math.max(0,(t-a)/(b-a))))**3;
    const dark="#10151d",paper="#f8f6ea",lime="#adf983";
    g.save();box(0,0,stage.W,stage.H,0,dark);
    for(let y=0;y<stage.H;y+=44)for(let x=0;x<stage.W;x+=44)box(x,y,4,4,2,"#303740");
    const portrait=stage.isPortrait;
    g.translate(stage.W/2,stage.H/2);
    const z=1.08-.08*ease(.08,.55);g.scale(z,z);
    g.translate(portrait?-400:-810,portrait?-350-210*ease(.1,.6):-80);
    const w=portrait?800:650;
    box(0,-70,w,220,35,"#28303d");
    text(source,38,62,73,w-76,paper);
    pen("M36 103 Q270 80 "+(w-45)+" 98",w,ease(0,.28));
    pen(portrait?"M300 190 Q266 295 395 385 M326 371 L396 386 L406 318":
      "M680 53 Q753 7 846 66 M799 12 L849 67 L780 83",460,ease(.13,.42));
    g.translate(portrait?0:885,portrait?440:-288);
    const a=ease(.21,.47);g.globalAlpha=a;g.translate(0,55*(1-a));
    const width=portrait?800:730,h=items.length*160+192;
    box(14,18,width,h,44,lime);box(0,0,width,h,44,paper);
    text(title,50,110,68,width-100,dark);
    items.forEach((s,i)=>{
      const at=Math.min(.69,times?.[i]??(.27+i*.49/items.length)),p=ease(at,at+.16),y=190+160*i;
      g.globalAlpha=a*p;box(50,y,68,68,19,dark);box(55,y+5,58,58,14,lime);
      pen("M65 "+(y+33)+" l15 17 l26 -35",70,ease(at+.07,at+.21),dark);
      text(s,149+26*(1-p),y+51,52,width-188,dark);
    });
    g.restore();
  };
}
