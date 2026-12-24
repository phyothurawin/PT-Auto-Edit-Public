"""Desktop entry point for PT Auto Edit. Each tool runs in its own Python process."""
import argparse
import ctypes
import hashlib
import json
import os
from pathlib import Path
import signal
from uuid import uuid4
import socket
import subprocess
import sys
import threading
import time
from http.server import ThreadingHTTPServer
from urllib.parse import quote
from urllib.request import ProxyHandler, Request, build_opener

ROOT = Path(__file__).resolve().parent
FOLDERS = {"clip": ROOT, "edit": ROOT.parent / "edit-tool"}
PORTS = {"clip": 8765, "edit": 8771}
HOME = {"clip": "/", "edit": "/editor"}
INFO = "/desktop/instance"
LIVE = "/desktop/window"


def origin(tool):
    return f"http://localhost:{PORTS[tool]}"


def browser():
    for relative in ("Google/Chrome/Application/chrome.exe", "Microsoft/Edge/Application/msedge.exe"):
        for location in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
            base = os.environ.get(location)
            if base and (Path(base) / relative).is_file():
                return str(Path(base) / relative)
    raise RuntimeError("Install Chrome or Edge to open PT Auto Edit.")


def revision(tool):
    digest = hashlib.sha256(Path(__file__).read_bytes())
    for p in sorted([*FOLDERS[tool].glob("*.py"), *(ROOT.parent/"pt_shared").glob("*.py")]):
        digest.update(p.name.encode())
        digest.update(p.read_bytes())
    return digest.hexdigest()


def has_jobs(app):
    recorder = sys.modules.get("web_recorder")
    if recorder and recorder.has_work(): return True
    batch = sys.modules.get("batch_edit")
    if batch and batch.RUNNING: return True
    stitch = sys.modules.get("stitch_videos")
    if stitch:
        with stitch.LOCK:
            if any(job["state"]=="running" for job in stitch.JOBS.values()): return True
    live = getattr(sys.modules.get("livestream_review"), "_instance", None)
    if live is not None and live.pending(): return True
    intake=sys.modules.get("intake")
    if intake and any(job["state"]=="running" for job in intake.JOBS.copy().values()):return True
    edits = sys.modules.get("editor_export")
    if edits and any(p.poll() is None for p in edits.PROCESSES.copy().values()):return True
    cutters = sys.modules.get("cut_workflow")
    if cutters and any(j["state"]=="running" for j in cutters.reviews.copy().values()):return True
    exports = list(app.EXPORTS.values())
    processes = [e.get("proc") for e in exports]
    for name in ("JOBS", "SETUP_JOBS", "WORD_JOBS"):
        processes.extend(getattr(app, name, {}).copy().values())
    if any(e.get("timer") for e in exports) or any(p and p.poll() is None for p in processes):
        return True
    if hasattr(app, "editor"):
        ed = app.editor
        with ed.LOCK:
            return (any(job.get("state") == "running" for jobs in ed.JOBS.values() for job in jobs.values())
                    or any(job.get("state") == "working" for job in ed.RMBG.copy().values()))
    return False


class AppLifetime:
    """One shutdown signal per installation and login. Each server owns its workers."""
    def __init__(self):
        identity=hashlib.sha256(os.fsencode(os.path.normcase(str(ROOT.parent)))).hexdigest()[:24]
        cache=os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA") or os.environ.get("XDG_CACHE_HOME") or Path.home()/".cache"
        self.marker=Path(cache)/"PT-Auto-Edit"/"runtime"/(identity+".stop")
        self.initial=self.token()
        self.stopping=threading.Event()
        self.closed=threading.Event()
        self.job=None
        if os.name=="nt":
            self.join_windows_job(identity)

    def token(self):
        try:
            token=self.marker.read_bytes()
            return token if len(token)==32 else None
        except OSError:
            return None

    def join_windows_job(self,identity):
        # Contents survive a worker's immediate parent. A normal window close leaves
        # the other server running. Only the explicit Stop app action terminates the job.
        from ctypes import wintypes as w
        kernel=ctypes.WinDLL("kernel32",use_last_error=True)
        for name,types,result in (
            ("CreateJobObjectW",[ctypes.c_void_p,w.LPCWSTR],w.HANDLE),
            ("GetCurrentProcess",[],w.HANDLE),
            ("IsProcessInJob",[w.HANDLE,w.HANDLE,ctypes.POINTER(w.BOOL)],w.BOOL),
            ("AssignProcessToJobObject",[w.HANDLE,w.HANDLE],w.BOOL),
            ("TerminateJobObject",[w.HANDLE,w.UINT],w.BOOL),
            ("CloseHandle",[w.HANDLE],w.BOOL)):
            fn=getattr(kernel,name);fn.argtypes=types;fn.restype=result
        job=kernel.CreateJobObjectW(None,"Local\\PTAutoEdit-"+identity)
        if not job:return
        process=kernel.GetCurrentProcess()
        member=w.BOOL()
        if (kernel.IsProcessInJob(process,job,ctypes.byref(member)) and member.value) or kernel.AssignProcessToJobObject(job,process):
            self.job=(kernel,job)
        else:
            kernel.CloseHandle(job)

    def request(self):
        self.marker.parent.mkdir(parents=True,exist_ok=True)
        self.marker.write_bytes(uuid4().hex.encode("ascii"))
        self.stopping.set()

    def watch(self):
        while not self.closed.wait(.25):
            stamp=self.token()
            if not self.stopping.is_set() and (stamp is None or stamp==self.initial):continue
            self.stopping.set()
            # Give the confirmation response and open windows time to receive the event.
            time.sleep(1.25)
            self.terminate()
            return

    def terminate(self):
        try:
            if os.name=="nt":
                if self.job:
                    kernel,job=self.job
                    if kernel.TerminateJobObject(job,0):return
                # A restrictive parent job can prevent assignment to our Windows job.
                subprocess.run(["taskkill","/PID",str(os.getpid()),"/T","/F"],capture_output=True,
                               timeout=8,creationflags=subprocess.CREATE_NO_WINDOW)
            else:
                # Include encoders started in separate sessions as well as direct children.
                table=subprocess.check_output(["ps","-A","-o","pid=","-o","ppid="],text=True)
                children={}
                for line in table.splitlines():
                    pid,parent=map(int,line.split());children.setdefault(parent,[]).append(pid)
                descendants=[os.getpid()]
                for pid in descendants:descendants.extend(children.get(pid,()))
                for pid in reversed(descendants[1:]):
                    try:os.kill(pid,signal.SIGKILL)
                    except ProcessLookupError:pass
        finally:
            os._exit(0)

    def close(self):
        self.closed.set()
        if self.job:self.job[0].CloseHandle(self.job[1])


class DesktopServer(ThreadingHTTPServer):
    allow_reuse_address = os.name != "nt"
    daemon_threads = True

    def server_bind(self):
        if hasattr(socket,"SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def process_request(self, request, address):
        with self.state_lock:
            self.requests += 1
        super().process_request(request, address)

    def process_request_thread(self, request, address):
        try:
            super().process_request_thread(request, address)
        finally:
            with self.state_lock:
                self.requests -= 1


def instance(tool):
    direct = build_opener(ProxyHandler({}))
    try:
        with direct.open(origin(tool) + INFO, timeout=.6) as response:
            return json.load(response)
    except (OSError, ValueError):
        return {}


def ensure_tool(tool):
    expected = {"folder": str(FOLDERS[tool]), "revision": revision(tool)}
    if instance(tool) == expected:
        return
    child = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "--serve", tool],
                             cwd=FOLDERS[tool], creationflags=subprocess.CREATE_NO_WINDOW)
    for _ in range(50):
        if instance(tool) == expected:
            return
        if child.poll() is not None:
            # Another launch may have won the bind and still be starting.
            time.sleep(.25)
            if instance(tool) == expected:
                return
            break
        time.sleep(.15)
    name = "Clip Tool" if tool == "clip" else "Edit Tool"
    raise RuntimeError(f"Could not start {name} on port {PORTS[tool]}. Close any older {name} window or console after its jobs finish, then try again.")


def handler(app, tool, version, standalone=False):
    class DesktopHandler(app.H):
        def do_POST(self):
            life=self.server.lifetime
            if self.path in ("/desktop/open/sync", "/desktop/sync-project"):
                host=self.headers.get("Host","")
                if host not in {f"localhost:{self.server.server_port}",f"127.0.0.1:{self.server.server_port}"} or self.headers.get("Origin")!="http://"+host:
                    return self.send(403,{"error":"Open Sync Repair from the local application."})
                try:
                    if self.path=="/desktop/open/sync":
                        import sync_queue
                        sync_queue.launch()
                        return self.send(200,{"opened":True})
                    if tool!="clip" or not 0<int(self.headers.get("Content-Length",0))<=128:
                        raise ValueError("Choose a completed recording in Sync Repair.")
                    import sync_bridge
                    key=json.loads(self.rfile.read(int(self.headers["Content-Length"])))["id"]
                    with app.LOCK: result=sync_bridge.project(app,key)
                    return self.send(200,result)
                except (KeyError,TypeError,ValueError,OSError,RuntimeError) as exc:
                    return self.send(400,{"error":str(exc)})
            if self.path == "/desktop/export-progress":
                host = self.headers.get("Host", "")
                port = self.server.server_port
                if host not in {f"localhost:{port}", f"127.0.0.1:{port}"} or self.headers.get("Origin") != "http://" + host:
                    return self.send(403, {"attached":False})
                try:
                    n = int(self.headers.get("Content-Length", 0))
                    if self.headers.get_content_type() != "application/json" or not 0 < n <= 32768:
                        raise ValueError()
                    import taskbar_progress
                    data = json.loads(self.rfile.read(n))
                    if not isinstance(data, dict):
                        raise ValueError()
                    return self.send(200, {"attached":taskbar_progress.attach(app, data)})
                except (KeyError, OSError, ValueError):
                    return self.send(400, {"attached":False})
            if self.path=="/api/stop-app":
                port=self.server.server_port
                host=self.headers.get("Host","")
                if host not in {f"localhost:{port}",f"127.0.0.1:{port}"} or self.headers.get("Origin")!="http://"+host:
                    return self.send(403,{"error":"Open Settings in the local app to stop it."})
                try:
                    n=int(self.headers.get("Content-Length",0))
                    if self.headers.get_content_type()!="application/json" or not 0<n<=128:
                        raise ValueError("Confirm Stop app first.")
                    if json.loads(self.rfile.read(n))!={"confirm":"stop-app"}:
                        raise ValueError("Confirm Stop app first.")
                    life.request()
                except (OSError,ValueError) as exc:return self.send(400,{"error":str(exc)})
                return self.send(200,{"stopping":True})
            if life.stopping.is_set():return self.send(503,{"error":"PT Auto Edit is stopping."})
            if standalone:return super().do_POST()
            if self.path.startswith(("/desktop/send/","/desktop/receive/")):
                if self.headers.get("Origin")!=origin(tool):
                    return self.send(403,{"error":"Open the tool from its desktop window."})
                try:
                    n=int(self.headers.get("Content-Length",0))
                    if not 0<n<=131072:raise ValueError("Invalid transfer size.")
                    b=json.loads(self.rfile.read(n))
                    dest=self.path.rsplit("/",1)[-1]
                    target={"batch":"clip","clip":"clip","edit":"edit"}[dest]
                    if self.path.startswith("/desktop/send/"):
                        if tool=="edit":
                            d=app.editor.check(b["project"])
                            file=app.editor.finished_export(d)
                            files=[str(file)]
                        elif dest=="edit":
                            file=app.batch_edit.finished_file(b["batch"],b["index"])
                            if not file:raise ValueError("Export the current batch edits first.")
                            files=[file]
                        else:
                            project=app.clip.load(app.args_for(b["clipProject"]))
                            latest=next((h for h in reversed(project["history"]) if h.get("clips")), {})
                            files=[r["file"] for r in latest.get("clips",[]) if r.get("file") and Path(r["file"]).is_file()]
                            if not files:raise ValueError("Finish a Clip Tool export first.")
                        if target!=tool:ensure_tool(target)
                        req=Request(origin(target)+"/desktop/receive/"+dest,data=json.dumps({"files":files}).encode(),
                                    headers={"Content-Type":"application/json","Origin":origin(target)})
                        with build_opener(ProxyHandler({})).open(req,timeout=90) as response: result=json.load(response)
                    else:
                        if tool!=target:raise ValueError("Wrong destination tool.")
                        files=b["files"]
                        if not isinstance(files,list) or not files or any(not Path(f).is_file() or Path(f).suffix.lower()!=".mp4" for f in files):
                            raise ValueError("Choose a finished MP4 export.")
                        if dest=="edit":
                            location="/editor#proj="+quote(app.editor.open_video(files[0]),safe="")
                        elif dest=="batch":
                            batch=app.batch_edit.create()["id"]
                            imported=app.batch_edit.add(batch,files,False)
                            if imported["errors"]:raise ValueError(" · ".join(imported["errors"]))
                            location="/batch?id="+batch
                        else:
                            with app.LOCK:
                                path=app.clip.APPDATA/"edit-footage.json"
                                previous=json.loads(path.read_text(encoding="utf8")) if path.is_file() else []
                                app.batch_styles.write_json(path,list(dict.fromkeys(files+previous))[:30])
                            location="/desktop/enter"
                        result={"url":origin(tool)+location}
                    return self.send(200,result)
                except (OSError,ValueError,RuntimeError,IndexError,KeyError,TypeError) as exc:
                    return self.send(400,{"error":str(exc)})
            choices = {"/desktop/open/" + key: key for key in FOLDERS}
            choices["/desktop/open/batch"] = "clip"
            choices["/desktop/open/settings"] = "clip"
            choices["/desktop/open/home"] = tool
            choices["/desktop/open/storyboard"] = "edit"
            choices["/desktop/open/auto"] = "edit"
            if self.path in choices:
                if self.headers.get("Origin") != origin(tool):
                    return self.send(403, {"error": "Open the tool from its local window."})
                target = choices[self.path]
                try:
                    if target != tool:
                        ensure_tool(target)
                    destination = "/desktop/enter"
                    if self.path == "/desktop/open/home":
                        destination = "/desktop/choose"
                    elif self.path == "/desktop/open/clip":
                        destination = "/"
                    elif self.path == "/desktop/open/settings":
                        destination = "/?settings=1"
                    elif self.path == "/desktop/open/batch":
                        destination = "/batch"
                    elif self.path == "/desktop/open/auto":
                        destination="/api/ed/auto/ui"
                    elif self.path == "/desktop/open/storyboard":
                        destination = "/api/ed/storyboard/ui"
                    return self.send(200, {"url": origin(target) + destination})
                except (RuntimeError, OSError) as error:
                    return self.send(503, {"error": str(error)})
            return super().do_POST()

        def do_GET(self):
            path = self.path.split("?", 1)[0]
            if path=="/desktop/export-active":
                host=self.headers.get("Host","")
                if host not in {f"localhost:{self.server.server_port}",f"127.0.0.1:{self.server.server_port}"}:
                    return self.send(403,{"error":"Local application only."})
                import sync_bridge
                return self.send(200,{"exporting":sync_bridge.export_active(app)})
            if standalone and path not in (LIVE,"/desktop/switch.js"):
                return super().do_GET()
            if path == INFO:
                with self.server.state_lock:
                    self.server.idle_after = max(self.server.idle_after, time.monotonic() + 5)
                return self.send(200, {"folder": str(FOLDERS[tool]), "revision": version})
            if path == "/desktop/choose":
                return self.send(200, (ROOT / "tool-chooser.html").read_bytes(), "text/html; charset=utf-8")
            if path == "/desktop/switch.js":
                return self.send(200, (ROOT / "tool-switch.js").read_bytes(), "application/javascript")
            if path == "/desktop/enter":
                home = json.dumps(HOME[tool])
                page = f"""<!doctype html><meta charset="utf-8"><script>
let dest = {home};
try {{ const saved = new URL(sessionStorage.getItem('pt-return') || dest, location.origin);
if (saved.origin === location.origin && saved.pathname === dest) dest = saved.href; }} catch {{}}
location.replace(dest);</script>"""
                return self.send(200, page.encode(), "text/html; charset=utf-8")
            if path == "/desktop/icon.ico":
                return self.send(200, (ROOT / "desktop.ico").read_bytes(), "image/x-icon")
            if path == LIVE:
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                try:
                    while not self.server.lifetime.stopping.is_set():
                        self.wfile.write(b": window open\n\n")
                        self.wfile.flush()
                        self.server.lifetime.stopping.wait(1)
                    self.wfile.write(b"event: app-stopping\ndata: stop\n\n")
                    self.wfile.flush()
                except OSError:
                    return
                finally:
                    with self.server.state_lock:
                        self.server.idle_after = time.monotonic() + 5
            return super().do_GET()

        def send(self, code, body, ctype="application/json"):
            if ctype.startswith("text/html") and isinstance(body, bytes):
                extra = (b'<link rel="icon" href="/desktop/icon.ico">'
                         b'<script>window.clipConnection = new EventSource("/desktop/window");</script>'
                         b'<script src="/desktop/switch.js" defer></script>')
                if standalone:extra=b'<script>window.ptStandalone=true;</script>'+extra
                body = body.replace(b"</head>", extra + b"</head>", 1)
            return super().send(code, body, ctype)
    return DesktopHandler


def serve(tool,port=None):
    # Both apps use modules named server and clip. Import from the selected installation only.
    sys.path.insert(0, str(FOLDERS[tool]))
    os.chdir(FOLDERS[tool])
    import server as app
    standalone=port is not None and port!=PORTS[tool]
    with DesktopServer(("127.0.0.1",PORTS[tool] if port is None else port),handler(app,tool,revision(tool),standalone)) as http:
        http.lifetime=AppLifetime()
        http.state_lock=threading.Lock()
        http.requests=0
        http.idle_after=time.monotonic()+60
        http.timeout=.5
        threading.Thread(target=http.lifetime.watch,daemon=True).start()
        try:
            if tool=="clip":app.resume_live()
            while True:
                http.handle_request()
                with http.state_lock:
                    if (not standalone and not http.lifetime.stopping.is_set() and not http.requests
                            and time.monotonic()>=http.idle_after and not has_jobs(app)):
                        break
        finally:http.lifetime.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--serve", choices=FOLDERS)
    group.add_argument("--open", choices=FOLDERS)
    args = parser.parse_args()
    try:
        if args.serve:
            serve(args.serve)
        else:
            exe = browser()
            tool = args.open or "clip"
            ensure_tool(tool)
            page = HOME[tool] if args.open else "/desktop/choose"
            subprocess.Popen([exe, "--app=" + origin(tool) + page])
    except Exception as error:
        if args.serve:
            raise
        ctypes.windll.user32.MessageBoxW(0, str(error), "PT Auto Edit", 16)

