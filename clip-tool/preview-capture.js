// Keep a cropped browser track only while the user has enabled fast preview capture.
const PreviewCapture=(()=>{
  let stream=null,monitor=null,enabling=false;
  function stop(){
    stream?.getTracks().forEach(track=>track.stop());
    if(monitor){monitor.pause();monitor.srcObject=null;}
    monitor=null;stream=null;refresh();
  }
  function refresh(){
    const button=document.querySelector("#link-panel [data-share-preview]");
    if(!button)return;
    button.hidden=!window.CropTarget||!navigator.mediaDevices?.getDisplayMedia;
    button.disabled=enabling;
    button.textContent=stream?"Stop sharing preview":"Enable fast preview capture";
    button.setAttribute("aria-pressed",String(!!stream));
  }
  async function toggle(){
    if(stream)return stop();
    if(enabling)return;
    enabling=true;refresh();
    try{
      const media=await navigator.mediaDevices.getDisplayMedia({video:{displaySurface:"browser",frameRate:12},audio:false,
        preferCurrentTab:true,selfBrowserSurface:"include",surfaceSwitching:"exclude"});
      stream=media;
      const track=media.getVideoTracks()[0];
      if(!track?.cropTo||track.getSettings().displaySurface!=="browser")throw Error("Choose the Clip Tool tab to share its preview.");
      await track.cropTo(await CropTarget.fromElement(document.querySelector(".stage")));
      monitor=document.createElement("video");monitor.muted=true;monitor.playsInline=true;monitor.srcObject=media;
      await monitor.play();track.addEventListener("ended",stop,{once:true});
    }catch(e){stop();say(e.name==="NotAllowedError"?"Preview sharing cancelled. Check current frame is still available.":e.message);}
    finally{enabling=false;refresh();}
  }
  async function frame(){
    if(!monitor||!monitor.videoWidth)return "";
    const video=monitor;
    // Wait for an updated shared frame after a seek or after the marker disappears.
    await new Promise(resolve=>{
      let id;const done=()=>{clearTimeout(timer);if(id!=null)video.cancelVideoFrameCallback(id);resolve();};
      const timer=setTimeout(done,220);id=video.requestVideoFrameCallback(done);
    });
    if(video!==monitor||!video.videoWidth)return "";
    const w=video.videoWidth,h=video.videoHeight,[ow,oh]=ScreenEdit.output(),k=Math.min(w/ow,h/oh);
    const sw=ow*k,sh=oh*k,limit=Math.min(1,1440/sw,1920/sh);
    const out=document.createElement("canvas");out.width=Math.max(1,Math.round(sw*limit));out.height=Math.max(1,Math.round(sh*limit));
    out.getContext("2d").drawImage(video,(w-sw)/2,(h-sh)/2,sw,sh,0,0,out.width,out.height);
    return out.toDataURL("image/jpeg",.95).split(",")[1];
  }
  window.addEventListener("pagehide",stop);
  return {refresh,toggle,frame};
})();
