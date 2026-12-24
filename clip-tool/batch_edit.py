"""Independent editor projects and an ordered render queue."""
import argparse
import copy
import filecmp
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
import threading
import time
from uuid import uuid4

import captions
import clip
from batch_styles import CLIP, transfer
import batch_styles
import plan_cuts

EXT = {".mov", ".mp4", ".m4v", ".mkv", ".webm"}
RUNNING = set()
EXPORT_PROGRESS = {}
LOCK = threading.RLock()
WHISPER = threading.Semaphore(1)


def directory(batch):
    if not re.fullmatch("[a-f0-9]{32}", str(batch)): raise ValueError("Unknown batch.")
    return clip.APPDATA / "batches" / batch


def manifest(batch):
    return json.loads((directory(batch)/"batch.json").read_text(encoding="utf8"))


def save(data):
    target = directory(data["id"])/"batch.json"
    temp = target.with_suffix(".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf8")
    os.replace(temp,target)


def item_args(out):
    path = Path(out).resolve()
    if path.parent.parent != (clip.APPDATA/"batches").resolve() or not path.name.isdecimal():
        return None
    row = next((r for r in manifest(path.parent.name)["items"] if Path(r["out"]) == path), None)
    if row is None: raise ValueError("Unknown batch video.")
    return argparse.Namespace(out=str(path),folder=str(Path(row["source"]).parent))


def create(*, multi=False):
    batch = uuid4().hex
    directory(batch).mkdir(parents=True)
    data = {"id":batch,"items":[],"dest":"","created":clip.now()}
    if multi:
        data["multi"] = dict(groups=[], undo=[], redo=[])
    with LOCK:
        save(data)
    return data


def upload(batch, name, stream, size, caption_override=None):
    if Path(name).name != name or Path(name).suffix.lower() not in EXT or size<=0:
        raise ValueError("Choose a supported video file.")
    manifest(batch)
    folder = directory(batch)/"media"/uuid4().hex
    folder.mkdir(parents=True)
    path = folder/name
    try:
        with path.open("xb") as f:
            while size:
                buf=stream.read(min(size,1024*1024))
                if not buf: raise ValueError("Video upload was interrupted.")
                f.write(buf); size-=len(buf)
        return add(batch,[str(path)],caption_override)
    except BaseException:
        shutil.rmtree(folder)
        raise


def add(batch, files, caption_override=None):
    errors=[]
    for file in dict.fromkeys(files):
        src = Path(file).resolve()
        try:
            if src.suffix.lower() not in EXT or not src.is_file(): raise ValueError("Unsupported video.")
            info=clip.probe(src)
            if not info["duration"]>0: raise ValueError("Video has no duration.")
            with LOCK:
                data=manifest(batch)
                if (batch,"export") in RUNNING: raise ValueError("Wait for the export to finish.")
                if any(r["source"]==str(src) for r in data["items"]): continue
                out=directory(batch)/str(len(data["items"])+1)
                a=argparse.Namespace(out=str(out),folder=str(src.parent))
                mode="vertical" if info["height"]>info["width"] else "landscape"
                p={**info,**clip.new_cover_defaults(),"batch":batch,"source":str(src),"audio":None,"srt":None,
                   "mode":mode,"source_master":True,"live_frame":"fit","history":[],"srt_offset":0,"broll":False,
                   "created":clip.now(),"decisions":{CLIP:{"card":False,"intro_zoom":False,"music_off":True}}}
                p["cover_default"].update(enabled=False,at_one_second=False)
                plan={"clips":{CLIP:{"title":src.stem,"segments":[[0,p["duration"]]]}}}
                p["resolved"]=plan_cuts.cuts(plan,p,mode=mode)[0]
                p["resolved"][CLIP]["output_name"]=src.stem
                p=clip.Proj(p)
                p.dir=out
                if data.get("linked_from") is not None:
                    reference=current_source(data,data["linked_from"])
                    transfer(reference,p)
                    if mode=="vertical" and reference["mode"]!="vertical":
                        for i in range(len(data["items"])):
                            candidate=current_source(data,i)
                            if candidate["mode"]=="vertical":
                                transfer(candidate,p,("cover",))
                                break
                # Never inherit transcription from an old preset or a linked item.
                caption=p["decisions"][CLIP].setdefault("caption",{})
                caption["enabled"]=caption_override is True and (data.get("linked_from") is None or bool(caption.get("enabled")))
                clip.save(a,p)
                data["items"].append({"name":src.name,"source":str(src),"out":str(out)})
                if "multi" in data:
                    import multi_timeline
                    multi_timeline.append_source(data, info["duration"])
                save(data)
                if captions.style(p,CLIP)["enabled"]:queue_words(batch,[len(data["items"])-1])
        except (ValueError,OSError,subprocess.SubprocessError,StopIteration) as exc:
            errors.append(f"{src.name}: {exc}")
    return {"errors":errors,"id":batch}


def original_folder(batch,row):
    if row.get("original_folder"):return Path(row["original_folder"])
    source=Path(row["source"])
    if source.parent.parent!=directory(batch)/"media":return source.parent
    return None


def locate_originals(batch,index,folder):
    """Browsers conceal file-drop paths. Match original files before showing their location."""
    folder=Path(folder).resolve()
    with LOCK:
        data=manifest(batch)
        if type(index)!=int or not 0<=index<len(data["items"]):raise ValueError("Choose a video first.")
        candidates=[(i,r) for i,r in enumerate(data["items"]) if original_folder(batch,r) is None]
    matched=[]
    for i,row in candidates:
        candidate=folder/row["name"]
        if candidate.is_file() and filecmp.cmp(candidate,row["source"],shallow=False):
            matched.append(i)
    if index not in matched:raise ValueError("The selected folder does not contain the original of this video.")
    with LOCK:
        data=manifest(batch)
        for i in matched:data["items"][i]["original_folder"]=str(folder)
        save(data)
    return {"count":len(matched)}


def output_root():
    try: folder=json.loads((clip.APPDATA/"batch-output.json").read_text(encoding="utf8"))["folder"]
    except (OSError,ValueError,KeyError): return ""
    return folder if Path(folder).is_dir() else ""


def state(batch):
    with LOCK:
        data=manifest(batch)
        for row in data["items"]:
            for task in ("words_job","export"):
                if row.get(task) in ("Queued","Transcribing","Rendering") and (batch,task) not in RUNNING:
                    row[task]="Interrupted · retry"
            origin=original_folder(batch,row)
            row["folder_name"]=(origin.name or str(origin)) if origin else ""
            row["folder_path"]=str(origin) if origin else ""
            project=Path(row["out"])
            row["words"]=(project/".cache/words.json").is_file()
        if "multi" in data:
            import multi_timeline
            data["multi"]=multi_timeline.describe(data,multi_timeline.sources(data))
        data["output_root"]=output_root()
        data["busy"]=[kind for key,kind in RUNNING if key==batch]
        return data


def row_status(batch,index,key,value):
    with LOCK:
        data=manifest(batch)
        data["items"][index][key]=value
        save(data)


def current_source(data,index):
    if type(index)!=int or not 0<=index<len(data["items"]):raise ValueError("Choose a video first.")
    return clip.load(item_args(data["items"][index]["out"]))


def save_batch_projects(changes):
    # The normal project writer is atomic. Roll back earlier items if a later save fails.
    written=[]
    try:
        for a,before,after in changes:
            if before!=after:
                clip.save(a,after)
                written.append((a,before))
    except Exception:
        for a,before in reversed(written):
            clip.save(a,before)
        raise


def apply_appearance(batch,index,include_layout=False,crop_draft=None):
    import appearance_styles as styles
    with LOCK:
        data=editable_batch(batch)
        src=current_source(data,index)
        value=styles.capture(src,CLIP,crop_draft)
        apply=styles.apply if include_layout else styles.apply_style
        staged=[]
        locked=0
        for i,row in enumerate(data["items"]):
            if i==index:continue
            a=item_args(row["out"])
            before=clip.load(a)
            if before["decisions"][CLIP].get("appearance_locked"):
                locked+=1
                continue
            after=copy.deepcopy(before)
            styles.transfer_assets(value,src.dir,after.dir)
            apply(after,CLIP,value)
            staged.append((a,before,after))
        save_batch_projects(staged)
        return {"applied":len(staged),"locked":locked}


def apply_source(data,src,skip=None,sections=batch_styles.SECTIONS,*,incoming=None,shorts_only=False,protect_saved=False):
    staged=[incoming] if incoming else []
    for i,row in enumerate(data["items"]):
        if i==skip:continue
        a=argparse.Namespace(out=row["out"],folder=str(Path(row["source"]).parent))
        before=clip.load(a)
        if shorts_only and before["mode"]!="vertical":continue
        after=copy.deepcopy(before)
        active=sections
        if protect_saved and before["decisions"].get(CLIP,{}).get("cover",{}).get("snapshot"):
            active=tuple(s for s in sections if s!="cover")
        transfer(src,after,active,smart="mode" in src)
        staged.append((a,before,after))
    save_batch_projects(staged)
    if "captions" in sections:
        sync_caption_queue(data["id"],captions.style(src,CLIP)["enabled"])
    return len(staged)


def set_linked(batch,index,enabled):
    if type(enabled) is not bool:raise ValueError("Choose on or off.")
    with LOCK:
        data=editable_batch(batch)
        src=current_source(data,index)
        if enabled:
            apply_source(data,src,skip=index)
            data=manifest(batch)
            data["linked_from"]=index
        else:
            data.pop("linked_from",None)
        save(data)
        return {"enabled":enabled}


def save_editor_change(a,p):
    """Commit a normal editor adjustment and its linked copies under the same lock."""
    if not p.get("batch"):
        return clip.save(a,p)
    with LOCK:
        data=editable_batch(p["batch"])
        if data.get("linked_from") is None:
            return clip.save(a,p)
        index=next(i for i,r in enumerate(data["items"]) if Path(r["out"])==p.dir)
        before=clip.load(a)
        old,new=batch_styles.style_values(before),batch_styles.style_values(p)
        sections=tuple(k for k in new if new[k]!=old[k])
        if not sections:
            return clip.save(a,p)
        apply_source(data,p,index,sections,incoming=(a,before,p),protect_saved=True)


def cover_list(batch,keys):
    with LOCK:
        items = manifest(batch)["items"]
        available = {r["out"] for r in items}
        if not isinstance(keys,list) or not all(isinstance(k,str) and k in available for k in keys):
            raise ValueError("Select videos in this batch.")
        result = []
        for out in dict.fromkeys(keys):
            p = clip.load(item_args(out))
            if p["mode"] == "vertical" and clip.eff_segs(p,CLIP):
                result.append(dict(project=out,clip=CLIP,title=clip.raw_name(p,CLIP),fps=p["fps"],
                    saved=clip.short_covers.exists(p["decisions"][CLIP]),
                    enabled=clip.short_covers.for_clip(p,CLIP)["enabled"]))
        return result


def apply_covers(batch,index):
    with LOCK:
        data=editable_batch(batch)
        src=current_source(data,index)
        if src["mode"]!="vertical":
            raise ValueError("Select a vertical video to use its Shorts cover style.")
        original=copy.deepcopy(src)
        src["decisions"][CLIP].setdefault("cover",{})["enabled"]=True
        a=item_args(data["items"][index]["out"])
        return {"count":apply_source(data,src,index,("cover",),shorts_only=True,incoming=(a,original,src))}


def sync_caption_queue(batch,enabled):
    data=manifest(batch)
    if enabled:
        queue_words(batch,range(len(data["items"])))
    else:
        for row in data["items"]:
            if row.get("words_job")=="Queued":row.pop("words_job")
        save(data)


def batch_captions(batch,index,mode):
    if mode not in ("style","remove"):
        raise ValueError("Choose a caption action.")
    with LOCK:
        data=editable_batch(batch)
        src=current_source(data,index)
        if mode=="style":
            # The caption action also enables the source if its captions were turned off.
            src["decisions"][CLIP]["caption"]={**captions.style(src,CLIP),"enabled":True}
            apply_source(data,src,sections=("captions",))
        else:
            changes=[]
            for item in data["items"]:
                a=item_args(item["out"])
                before=clip.load(a)
                if captions.style(before,CLIP)["enabled"]:
                    after=copy.deepcopy(before)
                    after["decisions"][CLIP].setdefault("caption",{})["enabled"]=False
                    changes.append((a,before,after))
            save_batch_projects(changes)
            sync_caption_queue(batch,False)
        return {"count":len(data["items"])}


def editable_batch(batch):
    if (batch,"export") in RUNNING:raise ValueError("Wait for the export to finish.")
    return manifest(batch)


def apply(batch,index,sections=None):
    with LOCK:
        data=editable_batch(batch)
        return {"count":apply_source(data,current_source(data,index),skip=index,sections=batch_styles.selected_sections(sections))}


def save_style(batch,index,name,revision,make_default,options):
    with LOCK:
        data=editable_batch(batch)
        ref=batch_styles.publish(current_source(data,index),name,revision,make_default,options)
        data.update(style=ref,export_options=ref["export_options"])
        save(data)
        return ref


def choose_style(batch,style_id):
    with LOCK:
        data=editable_batch(batch)
        ref=None
        if style_id is not None:
            ref=batch_styles.entry(batch_styles.catalog(),style_id)
            src=batch_styles.source_for(ref)
            apply_source(data,src)
            # The caption queue updates this manifest too.
            data=manifest(batch)
            data["export_options"]=ref["export_options"]
        data["style"]=ref
        save(data)
        return ref


def run_worker(a,task,*args):
    path=Path(a.out)/(task+".log")
    with path.open("w") as log:
        cmd=[clip.worker_python(),"-u",str(Path(clip.__file__)) ,task,a.folder,"--out",a.out,*args]
        status=subprocess.run(cmd,stdout=log,stderr=subprocess.STDOUT,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    if status.returncode:
        lines=path.read_text(errors="replace").strip().splitlines()
        raise ValueError(lines[-1] if lines else f"{task} failed.")


def prepare_words(a):
    with WHISPER:
        if not (Path(a.out)/".cache/words.json").is_file():run_worker(a,"transcribe")


def export_stems(titles):
    # Reserve every literal title before assigning suffixes, including titles such as "Agents (2)".
    reserved={title.casefold() for title in titles.values()}
    used=set()
    stems={}
    for index,title in titles.items():
        stem=title
        if stem.casefold() in used:
            number=2
            while f"{title} ({number})".casefold() in reserved:
                number+=1
            stem=f"{title} ({number})"
            reserved.add(stem.casefold())
        used.add(stem.casefold())
        stems[index]=stem
    return stems


def launch(batch,task,indices,dest=None,*,srt=False,cover=False,title_card=False):
    with LOCK:
        data=manifest(batch)
        indices=list(dict.fromkeys(indices))
        if not indices or any(type(i)!=int or not 0<=i<len(data["items"]) for i in indices):raise ValueError("Select videos.")
        if (batch,task) in RUNNING:raise ValueError("This job is already running.")
        folder=None
        if task=="export":
            if not dest or not Path(dest).is_dir():raise ValueError("Choose an output folder.")
            folder=Path(dest)/("Batch "+time.strftime("%Y-%m-%d %H-%M-%S")+" "+uuid4().hex[:5])
            folder.mkdir();data.update(dest=str(folder),export_options={"cover":cover,"srt":srt,"title_card":title_card})
        titles={}
        for row in data["items"]:row.pop(task,None)
        for i in indices:
            row=data["items"][i];row[task]="Queued"
            a=item_args(row["out"]);p=clip.load(a)
            if task=="export":titles[i]=clip.eff_name(p,CLIP)
            p["export_title_card"]=title_card
            p["export_cover"]=cover;p["export_srt_by_mode"]={p["mode"]:srt};clip.save(a,p)
        names=export_stems(titles)
        save(data);RUNNING.add((batch,task))
    def work():
        try:
            for i in indices:
                try:
                    a=item_args(data["items"][i]["out"])
                    p=clip.load(a)
                    if srt or captions.style(p,CLIP)["enabled"]:
                        row_status(batch,i,task,"Transcribing")
                        prepare_words(a)
                    if task=="export":
                        row_status(batch,i,task,"Rendering")
                        p=clip.load(a)
                        if clip.cover_enabled(p,CLIP) or clip.one_second_cover(p,CLIP):clip.cover_plan(p,CLIP,prepare=True)
                        rendered_key=clip.clip_key(p,CLIP,False)
                        with TemporaryDirectory(dir=folder) as temp:
                            duration = sum(end-start for start,end in clip.eff_segs(p,CLIP))
                            with LOCK:
                                EXPORT_PROGRESS[batch] = (Path(temp)/"ffprog.txt", duration)
                            try:
                                run_worker(a,"export","--current","--clips",CLIP,"--dest",temp,"--no-xml","--threads","2","--handoff-key",rendered_key,"--with-sidecars")
                            finally:
                                with LOCK:
                                    EXPORT_PROGRESS.pop(batch, None)
                            name=clip.eff_name(p,CLIP)
                            if title_card and p["mode"]=="vertical":
                                card_folder=folder/"Title cards";card_folder.mkdir(exist_ok=True)
                                (Path(temp)/"Title cards"/(name+" title.png")).replace(card_folder/(names[i]+" title.png"))
                            for suffix in (" cover.png",".srt",".mp4"):
                                path=Path(temp)/(name+suffix)
                                if suffix==".mp4" or path.is_file():
                                    target=folder/(names[i]+suffix)
                                    path.replace(target)
                                    if suffix==".mp4":
                                        with LOCK:
                                            saved=manifest(batch)
                                            saved["items"][i].update(export_file=str(target),export_key=rendered_key)
                                            save(saved)
                    row_status(batch,i,task,"Done")
                except Exception as exc:row_status(batch,i,task,"Failed: "+str(exc))
        finally:
            with LOCK:RUNNING.discard((batch,task))
    threading.Thread(target=work,daemon=True).start()
    return {"started":True}


def finished_file(batch,index):
    with LOCK:
        data=manifest(batch)
        p=current_source(data,index)
        row=data["items"][index]
        file=Path(row.get("export_file",""))
        if file.is_file() and row.get("export_key")==clip.clip_key(p,CLIP,False):return str(file)
    return None


def request_captions(batch,indices):
    with LOCK:
        data=manifest(batch)
        if data.get("linked_from") is not None and indices:
            return batch_captions(batch,indices[0],"style")
        for i in indices:
            if type(i)!=int or not 0<=i<len(data["items"]):raise ValueError("Choose a batch video.")
            a=item_args(data["items"][i]["out"])
            p=clip.load(a);p["decisions"][CLIP]["caption"]={**captions.style(p,CLIP),"enabled":True};clip.save(a,p)
    queue_words(batch,indices)


def queue_words(batch,indices):
    # A later import can join the active queue while the model handles an earlier file.
    with LOCK:
        data=manifest(batch)
        todo=[i for i in indices if not (Path(data["items"][i]["out"])/".cache/words.json").is_file()
              and not ((batch,"words_job") in RUNNING and data["items"][i].get("words_job")=="Transcribing")]
        for i in todo:data["items"][i]["words_job"]="Queued"
        save(data)
        if not todo or (batch,"words_job") in RUNNING:return
        RUNNING.add((batch,"words_job"))
    def process():
        while True:
            with LOCK:
                data=manifest(batch)
                i=next((i for i,r in enumerate(data["items"]) if r.get("words_job")=="Queued"),None)
                if i is None:
                    RUNNING.discard((batch,"words_job"));return
                row_status(batch,i,"words_job","Transcribing")
            try:
                prepare_words(item_args(data["items"][i]["out"]));result="Done"
            except Exception as exc: result="Failed: "+str(exc)
            row_status(batch,i,"words_job",result)
    threading.Thread(target=process,daemon=True).start()


def preview_color(p):
    color=p.get("video_color") or {}
    # Legacy SDR metadata can trigger a different transfer curve in Chromium than in the export.
    return color.get("color_transfer") in {"smpte240m","bt470bg","bt470m"} and color.get("color_space") in {"bt470bg","smpte170m","smpte240m","bt709"}


def compat_preview(a):
    """Prepare a browser copy for unsupported codecs or legacy SDR color tags."""
    p=clip.load(a)
    folder=p.dir/".cache";folder.mkdir(exist_ok=True)
    color=p["video_color"] if "video_color" in p else clip.source_color(p["source"],Path(p["source"]).stat().st_mtime_ns)
    normalize=preview_color({"video_color":color})
    final=folder/("preview-sdr.mp4" if normalize else "proxy.mp4")
    if final.is_file():return {"ready":True}
    tag=(p["batch"],"preview-"+p.dir.name)
    marker=folder/"preview-error.txt"
    with LOCK:
        if tag in RUNNING:return {"ready":False}
        RUNNING.add(tag)
        marker.unlink(missing_ok=True)
    def build():
        temp=folder/"preview.partial.mp4"
        try:
            if normalize and p["codec"]=="h264":
                correction="h264_metadata=colour_primaries=1:transfer_characteristics=13"
                cmd=["ffmpeg","-nostdin","-v","error","-y","-i",p["source"],"-map","0:v:0","-map","0:a:0?",
                     "-c","copy","-bsf:v",correction,"-color_primaries","bt709","-color_trc","iec61966-2-1",
                     "-movflags","+faststart",str(temp)]
                result=subprocess.run(cmd,capture_output=True,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
                if result.returncode==0:
                    os.replace(temp,final)
                    return
            vf="scale='min(960,iw)':-2"
            tags=[]
            if normalize:
                matrix={"bt470bg":"bt601","smpte170m":"bt601"}.get(color["color_space"],color["color_space"])
                vf+=f":in_color_matrix={matrix}:out_color_matrix=bt709:in_range={color.get('color_range','tv')}:out_range=tv"
                tags=["-colorspace","bt709","-color_primaries","bt709","-color_trc","iec61966-2-1","-color_range","tv"]
            cmd=["ffmpeg","-v","error","-nostdin","-y","-i",p["source"],"-map","0:v:0","-map","0:a:0?",
                 "-vf",vf,*tags,"-threads","2","-c:v","libx264","-preset","veryfast","-crf","24","-pix_fmt","yuv420p",
                 "-fps_mode","vfr","-c:a","aac","-movflags","+faststart",str(temp)]
            subprocess.run(cmd,check=True,stderr=subprocess.PIPE,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
            os.replace(temp,final)
        except (OSError,subprocess.SubprocessError) as exc:
            marker.write_text("Could not build the playback copy. "+str(exc),encoding="utf8")
        finally:
            temp.unlink(missing_ok=True)
            with LOCK:RUNNING.discard(tag)
    threading.Thread(target=build,daemon=True).start()
    return {"ready":False}
