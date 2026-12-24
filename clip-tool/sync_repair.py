"""Standalone Sync Repair window and background worker entry point."""
import os
import sys
if "--worker" in sys.argv:
    # Keep small per-speaker fits from starting a machine-wide BLAS thread pool.
    for variable in ("OPENBLAS_NUM_THREADS","MKL_NUM_THREADS","OMP_NUM_THREADS","BLIS_NUM_THREADS"):
        os.environ[variable]="1"

import ctypes
import json
from pathlib import Path
import queue as messages
import shutil
import threading
import time
import uuid
import webbrowser

from sync_queue import Queue, FORMATS, ACTIVE, TERMINAL, launch, worker, quantity
import sync_media as media


def clock(seconds):
    m,s=divmod(max(0.,float(seconds)),60)
    return f"{int(m):02d}:{s:06.3f}"


def seconds(text):
    parts=text.strip().split(":")
    if len(parts)>3 or any(not p.strip() for p in parts):
        raise ValueError("Enter a time in seconds or minutes:seconds.")
    result=0.
    for p in parts:
        result=result*60+float(p)
    if not 0<=result<float("inf"):
        raise ValueError("Enter a valid playback time.")
    return result


STATES={"added":"Ready to scan","scanned":"Scan complete","queued":"Waiting to scan","scanning":"Scanning","checking":"Checking speech","ready":"Ready to write",
        "writing":"Writing copy","done":"Repaired","clean":"Original kept",
        "failed":"Failed","cancelled":"Cancelled"}


class Window:
    def __init__(self,root,store):
        import tkinter as tk
        from tkinter import ttk
        self.tk,self.ttk,self.root,self.queue=tk,ttk,root,store
        self.mail=messages.Queue()
        self.closing=threading.Event()
        self.preview_busy=False
        self.preview_thread=None
        self.selected=None
        self.index=0
        self.drawn=None
        self.review_open=False
        self.focus_added=None
        self.batch=0
        root.title("Sync Repair · PT Auto Edit")
        root.geometry("1000x680")
        root.minsize(730,570)
        root.configure(bg="#1b1c1f")
        try:
            root.iconbitmap(str(Path(__file__).with_name("desktop.ico")))
        except tk.TclError:
            pass
        style=ttk.Style(root)
        style.theme_use("clam")
        bg,panel,fg,muted,green="#1b1c1f","#27292c","#f2f3f4","#b6bac1","#b8ed59"
        style.configure(".",background=bg,foreground=fg,font=("Segoe UI",10))
        style.configure("Heading.TLabel",font=("Segoe UI",21,"bold"))
        style.configure("Section.TLabel",font=("Segoe UI",12,"bold"))
        style.configure("Muted.TLabel",foreground=muted)
        style.configure("TButton",background=panel,padding=(9,5),borderwidth=1)
        style.map("TButton",background=[("active","#42464b")],foreground=[("disabled","#80848b")])
        style.configure("Accent.TButton",background=green,foreground="#19220e",font=("Segoe UI",10,"bold"))
        style.map("Accent.TButton",background=[("active","#d1fa83")])
        style.configure("TEntry",fieldbackground=panel,foreground=fg,insertcolor=fg)
        style.configure("Treeview",fieldbackground=panel,background=panel,foreground=fg,rowheight=27)
        style.configure("Treeview.Heading",background=bg,foreground=muted)
        style.map("Treeview",background=[("selected","#414a35")],foreground=[("selected","#f3ffd9")])
        style.configure("Horizontal.TProgressbar",troughcolor=panel,background=green)
        style.map("TCheckbutton",background=[("active",bg)])
        outer=ttk.Frame(root,padding=14)
        outer.pack(fill="both",expand=True)
        top=ttk.Frame(outer)
        top.pack(fill="x")
        ttk.Label(top,text="Sync Repair",style="Heading.TLabel").pack(side="left")
        ttk.Button(top,text="?",width=3,command=self.help).pack(side="right",padx=(6,0))
        self.pause=ttk.Button(top,command=self.toggle)
        self.pause.pack(side="right")
        prefs=store.preferences()
        self.yield_export=tk.BooleanVar(value=bool(prefs["during_export"]))
        ttk.Checkbutton(top,text="Pause during PT exports",variable=self.yield_export,
                        command=lambda:store.setting("during_export",self.yield_export.get())).pack(side="right",padx=9)
        actions=ttk.Frame(outer)
        actions.pack(fill="x",pady=(9,8))
        self.button(actions,"Add videos…",self.pick)
        self.scan_button=self.button(actions,"Start scan",self.start_scan,True)
        self.fix_button=self.button(actions,"Fix & render",self.render_batch,True)
        self.drop_label=ttk.Label(actions,text="Or drop videos anywhere in this window.",style="Muted.TLabel")
        self.drop_label.pack(side="left",padx=6)
        self.summary=ttk.Label(outer,text="",style="Section.TLabel",wraplength=880)
        self.summary.pack(anchor="w",pady=(3,7))
        panes=ttk.Panedwindow(outer,orient="vertical")
        panes.pack(fill="both",expand=True)
        table=ttk.Frame(panes)
        panes.add(table,weight=3)
        self.tree=ttk.Treeview(table,columns=("name","state","freeze","fix","unknown","pct"),show="headings",selectmode="browse",height=5)
        for col,title,width in [("name","Recording",220),("state","Status",135),("freeze","Freezes",65),("fix","Audio fixes",85),("unknown","Uncertain",78),("pct","Progress",70)]:
            self.tree.heading(col,text=title,anchor="w")
            self.tree.column(col,width=width,stretch=col in ("name","state"),minwidth=55)
        bar=ttk.Scrollbar(table,orient="vertical",command=self.tree.yview)
        self.tree.configure(yscrollcommand=bar.set)
        bar.pack(side="right",fill="y")
        self.tree.pack(fill="both",expand=True)
        self.tree.bind("<<TreeviewSelect>>",self.select)
        lower=ttk.Frame(panes,padding=(0,8,0,0))
        panes.add(lower,weight=4)
        self.name=ttk.Label(lower,text="Queue a recording to begin.",style="Section.TLabel")
        self.name.pack(anchor="w")
        self.path=ttk.Label(lower,style="Muted.TLabel",wraplength=800)
        self.path.pack(anchor="w")
        self.progress=ttk.Progressbar(lower,maximum=100)
        self.progress.pack(fill="x",pady=5)
        self.status=ttk.Label(lower,wraplength=850)
        self.status.pack(anchor="w")
        self.detail=ttk.Frame(lower)
        self.detail.pack(fill="both",expand=True,pady=(6,0))
        self.tools=ttk.Frame(outer)
        self.tools.pack(fill="x",pady=(5,0))
        self.note=ttk.Label(outer,style="Muted.TLabel",wraplength=920)
        self.note.pack(anchor="w",pady=(4,0))
        self.reset_drop=lambda:None
        try:
            from sync_drop import enable_drop
            self.reset_drop=enable_drop(root,self.mail)
        except (OSError,tk.TclError):
            self.drop_label.config(text="Choose recordings with Add videos.")
        self.root.protocol("WM_DELETE_WINDOW",self.close)
        if any(r["state"] in (*ACTIVE,"queued","ready") for r in store.all()):
            launch(True)
        self.refresh()

    def help(self):
        box=self.tk.Toplevel(self.root)
        box.title("Using Sync Repair")
        box.transient(self.root)
        box.geometry("540x380")
        box.minsize(370,250)
        frame=self.ttk.Frame(box,padding=14)
        frame.pack(fill="both",expand=True)
        self.ttk.Label(frame,text="Using Sync Repair",style="Section.TLabel").pack(anchor="w",pady=(0,8))
        text=self.tk.Text(frame,wrap="word",height=7,bg="#27292c",fg="#f2f3f4",relief="flat",
                          font=("Segoe UI",10),padx=10,pady=8)
        text.pack(fill="both",expand=True)
        text.insert("1.0","Add or drop videos, then choose Start scan. You can keep editing while the scan runs. "
                    "The queue saves progress if you close this window.\n\n"
                    "Each scan counts picture freezes, audio corrections and uncertain sections. Fix & render writes "
                    "one copy per recording with a confirmed or manually chosen correction. Other sections keep their "
                    "original audio. Select a recording from an earlier scan to see that batch again.\n\n"
                    "Review details is optional. You can compare the original and adjusted speech or change an offset. "
                    "Negative offsets play sound earlier. Positive offsets play it later.\n\n"
                    "Find repaired copies in Sync Fixed beside the source. Open in Clip Tool also finds plans beside "
                    "the original. Pause during PT exports gives the editor priority.")
        text.config(state="disabled")
        self.ttk.Button(frame,text="Close",command=box.destroy).pack(anchor="e",pady=(8,0))
        box.bind("<Escape>",lambda _:box.destroy())

    def error(self,e):
        from tkinter import messagebox
        messagebox.showerror("Sync Repair",str(e),parent=self.root)

    def pick(self):
        from tkinter import filedialog
        paths=filedialog.askopenfilenames(parent=self.root,title="Queue recordings",filetypes=[
            ("Video recordings"," ".join("*"+ext for ext in sorted(FORMATS))),("All files","*.*")])
        self.add(paths)

    def add(self,paths,redraw=True):
        if not paths:
            return
        valid=[]
        skipped=[]
        for raw in paths:
            path=Path(raw)
            try:
                accepted=path.suffix.lower() in FORMATS and path.is_file()
            except OSError:
                accepted=False
            if accepted:
                valid.append(path)
            else:
                skipped.append(path.name)
        try:
            keys=self.queue.add(valid) if valid else []
        except (OSError,ValueError) as e:
            self.note.config(text=str(e))
            return
        if keys:
            self.focus_added=keys[0]
            self.review_open=False
        notice=f"{quantity(len(set(keys)),'recording')} in the queue." if keys else "No videos added."
        if skipped:
            notice+=f" Skipped {quantity(len(skipped),'missing or unsupported item')}, including {skipped[0]}."
        self.note.config(text=notice)
        if redraw:
            self.refresh(False)

    def start_scan(self):
        batch=self.queue.start_scan()
        if batch:
            self.batch=batch
            jobs=self.queue.all()
            if not any(r["id"]==self.selected and r["batch"]==batch for r in jobs):
                self.focus_added=next(r["id"] for r in jobs if r["batch"]==batch)
            self.review_open=False
            self.note.config(text=f"Scan {batch} started. You can keep working in PT Auto Edit.")
            launch(True)
        self.refresh(False)

    def render_batch(self):
        count=self.queue.render_batch(self.batch)
        if count:
            self.note.config(text=f"Rendering {quantity(count,'recording')}. Copies go in Sync Fixed beside each source.")
            launch(True)
        self.refresh(False)

    def toggle(self):
        paused=self.queue.preferences()["paused"]
        self.queue.setting("paused",not paused)
        if paused:
            launch(True)
        self.refresh(False)

    def select(self,_=None):
        current=self.tree.selection()
        key=current[0] if current else None
        if key!=self.selected:
            self.selected,self.drawn,self.index=key,None,0
            self.review_open=False
            self.refresh(False)

    def button(self,frame,label,action,primary=False):
        w=self.ttk.Button(frame,text=label,command=action,style="Accent.TButton" if primary else "TButton")
        w.pack(side="left",padx=(0,6))
        return w

    def refresh(self,repeat=True):
        while True:
            try:
                kind,value=self.mail.get_nowait()
            except messages.Empty:
                break
            if kind=="drop":
                self.add(value,False)
                continue
            if kind.startswith("preview"):
                self.preview_busy=False
            if kind.endswith("error"):
                self.error(value)
            elif kind=="preview":
                webbrowser.open(value)
                self.note.config(text="Preview ready. Switch Original and Adjusted while listening.")
            else:
                self.note.config(text=str(value))
        prefs=self.queue.preferences()
        self.pause.config(text="Resume queue" if prefs["paused"] else "Pause queue")
        self.yield_export.set(bool(prefs["during_export"]))
        rows=self.queue.all()
        for row in rows:
            key=row["id"]
            resolved=row["state"] in ("scanned","done","clean","ready","writing")
            counts=tuple(str(row[n]) if resolved else "—" for n in ("freeze_count","fixes","uncertain"))
            status=row["hold"] or STATES.get(row["state"],row["state"].capitalize())
            if row["state"]=="scanned" and not row["fixes"]:
                status="No confirmed fix"
            cells=(Path(row["source"]).name,status,*counts,str(row["pct"])+"%" if row["state"]!="added" else "—")
            if self.tree.exists(key):
                if tuple(map(str,self.tree.item(key,"values")))!=cells:
                    self.tree.item(key,values=cells)
            else:
                self.tree.insert("","end",iid=key,values=cells)
        keys={r["id"] for r in rows}
        for k in self.tree.get_children():
            if k not in keys:
                self.tree.delete(k)
        if self.focus_added in keys:
            self.selected=self.focus_added
            self.focus_added=None
            self.drawn=None
            self.index=0
            self.tree.selection_set(self.selected)
            self.tree.see(self.selected)
        if self.selected not in keys:
            self.selected=rows[-1]["id"] if rows else None
            if self.selected:
                self.tree.selection_set(self.selected)
        row=(self.queue.get(self.selected) or {}) if self.selected else {}
        self.batch=row.get("batch") or prefs.get("last_batch",0)
        current=[r for r in rows if r["batch"] and r["batch"]==self.batch]
        active=sum(r["state"] in ("queued","scanning","checking") for r in current)
        measured=[r for r in current if r["state"] in ("scanned","done","clean","ready","writing")
                  or (r["state"] in ("failed","cancelled") and r["fixes"])]
        added=sum(r["state"]=="added" for r in rows)
        ready=sum(r["state"]=="scanned" and r["fixes"]>0 for r in current)
        self.scan_button.state(["!disabled" if added else "disabled"])
        self.fix_button.state(["!disabled" if ready and not active else "disabled"])
        if current:
            freezes=sum(r["freeze_count"] for r in measured)
            fixes=sum(r["fixes"] for r in measured)
            unknown=sum(r["uncertain"] for r in measured)
            parts=[f"Scan {self.batch}",quantity(freezes,"freeze"),quantity(fixes,"audio fix","audio fixes"),f"{unknown} uncertain"]
            if active:
                parts.append(f"{len(measured)}/{len(current)} scanned")
            elif ready:
                parts.append(f"{quantity(ready,'video')} to render")
            completed=sum(r["state"]=="done" for r in current)
            failed=sum(r["state"]=="failed" for r in current)
            if completed:
                parts.append(f"{completed} rendered")
            if failed:
                parts.append(f"{failed} failed")
            self.summary.config(text="  ·  ".join(parts))
        elif added:
            self.summary.config(text=f"{quantity(added,'recording')} ready to scan")
        else:
            self.summary.config(text="Add recordings to start a scan.")
        if row:
            self.name.config(text=Path(row["source"]).name)
            self.path.config(text=row.get("target") if row["state"]=="done" else row["source"])
            self.progress["value"]=row["pct"]
            self.status.config(text=row["hold"] or row["message"] or STATES.get(row["state"],row["state"].capitalize()))
        else:
            self.name.config(text="Queue a recording to begin.")
            self.path.config(text="")
            self.status.config(text="")
            self.progress["value"]=0
        signature=(self.selected,row.get("state"),row.get("events"),self.index,self.review_open)
        if signature!=self.drawn:
            self.drawn=signature
            self.details(row)
        if repeat:
            self.root.after(650,self.refresh)

    def details(self,row):
        tk,ttk=self.tk,self.ttk
        for frame in (self.detail,self.tools):
            for child in frame.winfo_children():
                child.destroy()
        if not row:
            return
        key,state=row["id"],row["state"]
        rows=json.loads(row["events"] or "[]")
        if rows and state in ("scanned","done","clean"):
            def toggle_review():
                self.review_open=not self.review_open
                self.refresh(False)
            self.button(self.tools,"Hide details" if self.review_open else "Review details",toggle_review)
        if rows and self.review_open and state in ("scanned","done","clean"):
            self.index=min(self.index,len(rows)-1)
            top=ttk.Frame(self.detail)
            top.pack(fill="x",pady=(1,4))
            options=[f"{i+1}   {clock(r['freeze'])} – {clock(r['resume'])}   ·   "+
                     {"fix":"Apply offset","keep":"Keep original","review":"Uncertain · original kept"}[r["decision"]] for i,r in enumerate(rows)]
            ttk.Label(top,text="Freeze").pack(side="left")
            sel=ttk.Combobox(top,values=options,state="readonly",width=43)
            sel.current(self.index)
            sel.pack(side="left",padx=6)
            def change(_):
                self.index=sel.current()
                self.refresh(False)
            sel.bind("<<ComboboxSelected>>",change)
            item=rows[self.index]
            ttk.Label(self.detail,text=item["reason"],wraplength=795).pack(anchor="w",pady=(0,4))
            edit=ttk.Frame(self.detail)
            edit.pack(fill="x")
            fields={}
            for field,label,value,width in [("start","From",clock(item["start"]),11),("end","Until",clock(item["end"]),11),
                                            ("delay","Audio offset (ms)",str(round(item["delay"]*1000)),8),
                                            ("at","Preview at",clock(min(item["resume"]+1.5,item["end"])),11)]:
                ttk.Label(edit,text=label).pack(side="left",padx=(0,3))
                box=ttk.Entry(edit,width=width)
                box.insert(0,value)
                box.pack(side="left",padx=(0,8))
                fields[field]=box
            ttk.Label(self.detail,text="Use a positive offset to play audio later, or a negative offset to play it earlier.",
                      style="Muted.TLabel").pack(anchor="w",pady=(3,5))
            def get_fields():
                return seconds(fields["start"].get()),seconds(fields["end"].get()),float(fields["delay"].get())/1000
            actions=ttk.Frame(self.detail)
            actions.pack(fill="x")
            def decision(choice):
                try:
                    values=get_fields() if choice=="fix" else (item["start"],item["end"],0)
                    self.queue.review(key,self.index,choice,*values)
                    updated=json.loads(self.queue.get(key)["events"])
                    self.index=next((i for i,r in enumerate(updated) if r["decision"]=="review"),self.index)
                    self.drawn=None
                    self.refresh(False)
                except (OSError,ValueError) as exc:
                    self.error(exc)
            def compare():
                try:
                    a,b,d=get_fields()
                    self.preview(row,{**item,"start":a,"end":b,"delay":d},seconds(fields["at"].get()))
                except (OSError,ValueError) as exc:
                    self.error(exc)
            self.button(actions,"Preview original / adjusted",compare)
            self.button(actions,"Apply offset",lambda:decision("fix"))
            self.button(actions,"Keep original",lambda:decision("keep"))
        def act(task):
            try:
                task()
                self.refresh(False)
            except (ValueError,OSError) as exc:
                self.error(exc)
        original_ok=state=="scanned" and not row["fixes"]
        if state in ("done","clean") or original_ok:
            if state=="done" or Path(row["source"]).suffix.lower() in {".mp4",".mov",".mkv",".webm",".m4v"}:
                self.button(self.tools,"Open original in Clip Tool" if original_ok else "Open in Clip Tool",lambda:self.open_clip(key),True)
            elif os.name=="nt":
                self.button(self.tools,"Open original",lambda:act(lambda:os.startfile(row["source"])),True)
            def folder():
                folder=Path(row["target"] if state=="done" else row["source"]).parent
                if os.name=="nt":
                    os.startfile(folder)
                else:
                    webbrowser.open(folder.as_uri())
            self.button(self.tools,"Open folder",lambda:act(folder))
        if state in ("clean","done","scanned"):
            def rescan():
                self.focus_added=self.queue.stage_again(key)
                self.review_open=False
                self.note.config(text="Recording added for another scan. Choose Start scan when ready.")
            self.button(self.tools,"Add for rescan",lambda:act(rescan))
        if state in ("cancelled","failed"):
            self.button(self.tools,"Retry",lambda:act(lambda:(self.queue.retry(key),launch(True))))
        if state in (*TERMINAL,"scanned","added"):
            self.button(self.tools,"Remove from list",lambda:act(lambda:self.queue.forget(key)))
        else:
            self.button(self.tools,"Cancel job",lambda:act(lambda:self.queue.cancel(key)))

    def preview(self,row,item,at):
        if self.preview_busy:
            self.note.config(text="The comparison preview is being prepared.")
            return
        info=json.loads(row["info"])
        if not 0<=at<=info["duration"] or not 0<=item["start"]<item["end"]<=info["duration"]+.001:
            raise ValueError("Choose preview and repair times inside the recording.")
        if item["delay"]:
            media.validate_edits([item],info["duration"])
        self.preview_busy=True
        self.note.config(text="Preparing a six-second comparison…")
        def make():
            from sync_queue import exporting
            dest=self.queue.directory/"previews"/uuid.uuid4().hex
            check_at=0.
            def gate(process=None):
                nonlocal check_at
                if self.closing.is_set():
                    raise media.Cancelled("Preview closed.")
                if time.monotonic()<check_at:
                    return
                held=False
                try:
                    while self.queue.preferences()["during_export"] and exporting():
                        if not held:
                            if process:
                                media.suspend(process,True)
                            held=True
                            self.mail.put(("status","Comparison preview paused during the editor export."))
                        if self.closing.wait(.5):
                            raise media.Cancelled("Preview closed.")
                finally:
                    if held and process:
                        media.suspend(process,False)
                if held:
                    self.mail.put(("status","Preparing the comparison preview…"))
                check_at=time.monotonic()+1
            try:
                if media.fingerprint(row["source"])!=row["stamp"]:
                    raise ValueError("The original recording has changed.")
                dest.mkdir(parents=True)
                for path in dest.parent.iterdir():
                    if path.is_dir() and time.time()-path.stat().st_mtime>86400:
                        shutil.rmtree(path,ignore_errors=True)
                media.preview(row["source"],info,{**item,"delay":0},at,dest/"original.mp4",gate,preroll=abs(item["delay"]))
                if item["delay"]:
                    media.preview(row["source"],info,item,at,dest/"adjusted.mp4",gate)
                else:
                    shutil.copyfile(dest/"original.mp4",dest/"adjusted.mp4")
                page=dest/"compare.html"
                shutil.copyfile(Path(__file__).with_name("sync-compare.html"),page)
                self.mail.put(("preview",page.resolve().as_uri()))
            except Exception as exc:
                shutil.rmtree(dest,ignore_errors=True)
                self.mail.put(("preview-error",str(exc)))
        self.preview_thread=threading.Thread(target=make,daemon=True)
        self.preview_thread.start()

    def open_clip(self,key):
        self.note.config(text="Opening the recording in a Clip Tool window…")
        def open_it():
            try:
                from sync_bridge import open_clip
                open_clip(key)
                self.mail.put(("opened","Recording opened in Clip Tool."))
            except Exception as exc:
                self.mail.put(("open-error",str(exc)))
        threading.Thread(target=open_it,daemon=True).start()

    def close(self):
        self.closing.set()
        try:
            self.reset_drop()
        except self.tk.TclError:
            pass
        self.root.withdraw()
        def finish():
            if self.preview_thread and self.preview_thread.is_alive():
                self.root.after(80,finish)
            else:
                self.root.destroy()
        finish()


def main():
    import desktop
    lifetime=desktop.AppLifetime()
    threading.Thread(target=lifetime.watch,daemon=True).start()
    try:
        if "--worker" in sys.argv:
            worker()
            return
        import tkinter as tk
        root=tk.Tk()
        Window(root,Queue())
        root.mainloop()
    finally:
        lifetime.close()


if __name__=="__main__":
    try:
        main()
    except Exception as exc:
        if "--worker" not in sys.argv and os.name=="nt":
            ctypes.windll.user32.MessageBoxW(0,str(exc),"Sync Repair",16)
        else:
            raise
