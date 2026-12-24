"""Mirror the local export workers on their own Windows taskbar button."""
import ctypes
from pathlib import Path
import os
import re
import threading
import time
import uuid

NONE, BUSY, NORMAL, ERROR, WAIT = 0, 1, 2, 4, 8
LOCK = threading.RLock()
WINDOWS = {}


def aggregate(samples):
    if all(state == "done" for state, _ in samples):
        return NORMAL, 100, True
    active = [(state, pct) for state, pct in samples if state in ("running", "scheduled")]
    if not active:
        return (ERROR, 100, True) if any(s == "error" for s, _ in samples) else (NONE, 0, True)
    if all(state == "scheduled" for state, _ in active):
        return WAIT, 1, False
    percent = sum(pct for _, pct in samples) / len(samples)
    return (NORMAL, min(99, max(1, round(percent))), False) if percent > 0 else (BUSY, 0, False)


def status_reader(app, kind, key):
    if kind == "clip" and key in getattr(app, "EXPORTS", {}):
        args = app.args_for(key)
        def clip_status():
            job = app.export_status(args)
            state = job["state"]
            pct = 100 * (job.get("done", 0) + job.get("pct", 0)) / max(1, job.get("total", 1))
            if state in ("failed", "partial", "blocked"):
                state = "error"
            return state, 100 if state == "done" else pct
        return clip_status
    if kind == "batch" and hasattr(app, "batch_edit") and re.fullmatch("[a-f0-9]{32}", key):
        batch = app.batch_edit
        def batch_status():
            with batch.LOCK:
                active = (key, "export") in batch.RUNNING
                rows = [r["export"] for r in batch.manifest(key)["items"] if r.get("export")]
                current = batch.EXPORT_PROGRESS.get(key)
            if not rows:
                return "none", 0
            count = sum(r == "Done" or r.startswith("Failed") for r in rows)
            fraction = 0
            if active and current and current[1] > 0:
                try:
                    with current[0].open("rb") as stream:
                        stream.seek(max(0, stream.seek(0, 2) - 4096))
                        timestamps = re.findall(rb"(?m)^out_time_us=(\d+)", stream.read())
                    if timestamps:
                        fraction = min(1, int(timestamps[-1]) / 1_000_000 / current[1])
                except OSError:
                    pass
            pct = 100 * (count + fraction) / len(rows)
            if active:
                return "running", pct
            return ("done" if all(r == "Done" for r in rows) else "error"), pct
        if batch_status()[0] != "none":
            return batch_status
    if kind == "director" and hasattr(app, "batch_edit"):
        import editor_export
        args = app.args_for(key)
        if not editor_export.status(args).get("id"):
            return None
        def director_status():
            job = editor_export.status(args)
            state = job.get("state", "none")
            if (state == "done" and job.get("issues")) or state in ("failed", "interrupted"):
                state = "error"
            pct = 100 * job.get("processed", 0) / max(1, job.get("total", 1))
            return state, 100 if state == "done" else pct
        return director_status
    if kind == "edit" and hasattr(app, "editor"):
        ed = app.editor
        key = str(Path(key))
        with ed.LOCK:
            if "export" not in ed.JOBS.get(key, {}):
                return None
        def edit_status():
            with ed.LOCK:
                job = ed.JOBS.get(key, {}).get("export", {})
                return job.get("state", "none"), job.get("pct", 0)
        return edit_status
    return None


class Taskbar:
    def __init__(self):
        self.ole = ctypes.windll.ole32
        self.iface = ctypes.c_void_p()
        self.ok = self.ole.CoInitializeEx(None, 2) >= 0
        if not self.ok:
            raise OSError("Taskbar COM initialization failed")
        def guid(value):
            return (ctypes.c_ubyte * 16).from_buffer_copy(uuid.UUID(value).bytes_le)
        cls = guid("56FDF344-FD6D-11D0-958A-006097C9A090")
        iid = guid("EA1AFB91-9E28-4B86-90E9-9E9F8A5EEA84")
        if self.ole.CoCreateInstance(ctypes.byref(cls), None, 1, ctypes.byref(iid), ctypes.byref(self.iface)) < 0:
            self.close()
            raise OSError("Taskbar interface unavailable")
        self.table = ctypes.cast(self.iface, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        if self.method(3)() < 0:
            self.close()
            raise OSError("Taskbar initialization failed")

    def method(self, index, *types):
        fn = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *types)(self.table[index])
        return lambda *args: fn(self.iface, *args)

    def show(self, hwnd, state, pct):
        if state in (NORMAL, ERROR, WAIT):
            self.method(9, ctypes.c_void_p, ctypes.c_uint64, ctypes.c_uint64)(hwnd, pct, 100)
        self.method(10, ctypes.c_void_p, ctypes.c_int)(hwnd, state)

    def close(self):
        if self.iface:
            self.method(2)()
            self.iface = None
        if self.ok:
            self.ole.CoUninitialize()
            self.ok = False


def find_window(token):
    user = ctypes.windll.user32
    callback = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_ssize_t)
    found = []
    @callback
    def visit(handle, _):
        hwnd = ctypes.c_void_p(handle)
        if user.IsWindowVisible(hwnd):
            title, cls = ctypes.create_unicode_buffer(512), ctypes.create_unicode_buffer(128)
            user.GetWindowTextW(hwnd, title, len(title))
            if token in title.value:
                user.GetClassNameW(hwnd, cls, len(cls))
                if cls.value.startswith("Chrome_WidgetWin_"):
                    found.append(handle)
                    return 0
        return 1
    for _ in range(20):
        user.EnumWindows(visit, 0)
        if found:
            return found[0]
        time.sleep(.05)
    return None


def watch(hwnd, jobs):
    bar = None
    try:
        bar = Taskbar()
        deadline = None
        previous = None
        while ctypes.windll.user32.IsWindow(ctypes.c_void_p(hwnd)):
            with LOCK:
                entries = dict(jobs)
            samples = []
            for read in entries.values():
                try:
                    samples.append(read())
                except (KeyError, ValueError, OSError):
                    samples.append(("error", 0))
            state, pct, finished = aggregate(samples)
            with LOCK:
                if entries != jobs:
                    deadline = None
                    continue
                if previous != (state, pct):
                    bar.show(hwnd, state, pct)
                    previous = state, pct
                deadline = (deadline or time.monotonic() + 4) if finished else None
                if finished and (state == NONE or time.monotonic() >= deadline):
                    bar.show(hwnd, NONE, 0)
                    WINDOWS.pop(hwnd, None)
                    return
            time.sleep(.65)
    finally:
        with LOCK:
            if WINDOWS.get(hwnd) is jobs:
                WINDOWS.pop(hwnd)
                if bar:
                    bar.show(hwnd, NONE, 0)
        if bar:
            bar.close()


def attach(app, data):
    if os.name != "nt":
        return False
    kind, key, token = (data.get(k) for k in ("kind", "key", "token"))
    if not isinstance(key, str) or not isinstance(token, str) or not re.fullmatch("[a-f0-9]{32}", token):
        return False
    read = status_reader(app, kind, key)
    hwnd = find_window(token) if read else None
    if not hwnd:
        return False
    with LOCK:
        new = hwnd not in WINDOWS
        jobs = WINDOWS.setdefault(hwnd, {})
        # A new export replaces finished jobs in the same window.
        for job, previous in list(jobs.items()):
            try:
                if previous()[0] not in ("running", "scheduled"):
                    del jobs[job]
            except (KeyError, ValueError, OSError):
                del jobs[job]
        jobs[kind, key] = read
        if new:
            threading.Thread(target=watch, args=(hwnd, jobs), daemon=True).start()
    return True
