// The browser owns the chooser and grants access only to what the user shares.
const TabRecorder = (() => {
  let session=null, pending=null;
  const maxBytes=192*1024*1024;

  async function start(onStop,onTime){
    if(!navigator.mediaDevices?.getDisplayMedia||!window.MediaRecorder)
      throw Error("Open Clip Tool in desktop Chrome or Edge to share a browser tab.");
    let stream;
    try{
      stream=await navigator.mediaDevices.getDisplayMedia({
        video:{displaySurface:"browser",frameRate:{ideal:24,max:30}},audio:false,
        selfBrowserSurface:"exclude",surfaceSwitching:"exclude"
      });
    }catch(e){
      if(e.name==="NotAllowedError")throw Error("No tab was shared. Click Record tab and choose the website tab.");
      if(e.name==="NotSupportedError")throw Error("Tab sharing is unavailable in this window. Open the Clip Tool address in a regular desktop Chrome or Edge tab and try again.");
      throw e;
    }
    try{
      const type=["video/webm;codecs=vp8","video/webm;codecs=vp9","video/mp4"].find(t=>MediaRecorder.isTypeSupported(t));
      const recorder=new MediaRecorder(stream,{...(type?{mimeType:type}:{}),videoBitsPerSecond:3200000});
      const s={recorder,stream,chunks:[],bytes:0,started:performance.now()};
      session=s;pending=null;
      recorder.ondataavailable=e=>{
        if(!e.data.size)return;
        s.bytes+=e.data.size;
        if(s.bytes<=maxBytes)s.chunks.push(e.data);
        else s.error="The recording exceeded the size limit. Record a shorter take.";
        if(s.bytes>maxBytes-4*1024*1024)stop();
      };
      recorder.onerror=()=>{s.error="Chrome or Edge could not finish the recording. Try a new take.";stop();};
      recorder.onstop=()=>{
        clearInterval(s.timer);stream.getTracks().forEach(t=>t.stop());
        if(session!==s)return;
        session=null;
        if(!s.error&&s.bytes)pending=new Blob(s.chunks,{type:recorder.mimeType});
        onStop(s.error||(!pending?"The shared tab produced no video. Try a longer take.":""));
      };
      stream.getVideoTracks()[0].onended=stop;
      recorder.start(1000);
      s.timer=setInterval(()=>{const seconds=(performance.now()-s.started)/1000;onTime(seconds);if(seconds>=300)stop();},250);
    }catch(e){stream.getTracks().forEach(t=>t.stop());session=null;throw e;}
  }
  function stop(){if(session?.recorder.state==="recording")session.recorder.stop();}
  function clear(){
    pending=null;
    if(session){const s=session;session=null;clearInterval(s.timer);
      if(s.recorder.state==="recording")s.recorder.stop();s.stream.getTracks().forEach(t=>t.stop());}
  }
  async function save(){
    const blob=pending;
    if(!blob)throw Error("Choose a tab to record first.");
    const response=await fetch("/api/web-recorder-upload",{method:"POST",body:blob});
    const result=await response.json();
    if(!response.ok||result.error)throw Error(result.error||"Could not save the recording.");
    if(blob===pending)pending=null;
    return result;
  }
  return {start,stop,clear,save,hasTake:()=>!!pending};
})();
