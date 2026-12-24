"""Receive Explorer file drops through Tk's file-drop extension on the UI thread."""
from pathlib import Path
import os
import sysconfig
import tkinter as tk


def enable_drop(root, mail):
    if os.name == "nt":
        # sysconfig describes this Python process, including a 32-bit interpreter on 64-bit Windows.
        platform = {"win-amd64":"win-x64", "win32":"win-x86", "win-arm64":"win-arm64"}.get(sysconfig.get_platform())
        if not platform:
            raise tk.TclError("No file-drop binary for this Python architecture")
        vendor = Path(__file__).resolve().parent / "vendor" / "tkdnd"
        if int(str(root.tk.call("info", "tclversion")).split(".")[0]) >= 9:
            platform += "-tcl9"
        native = vendor / platform
        if not native.is_dir():
            raise tk.TclError("No file-drop binary for this Tcl version")
        root.tk.call("lappend", "auto_path", str(native))
    root.tk.call("package", "require", "tkdnd")
    root.update_idletasks()
    root.tk.call("tkdnd::drop_target", "register", root._w, ("DND_Files",))

    def receive(data):
        try:
            paths = root.tk.splitlist(data)
        except tk.TclError:
            mail.put(("status", "The drop could not be read. Use Add videos to choose the recording."))
            return "refuse_drop"
        if not paths:
            return "refuse_drop"
        # Return to the native drag loop before the UI inspects paths, changes selection or opens files.
        mail.put(("drop", paths))
        return "copy"

    command = root.register(receive)
    root.tk.call("bind", root._w, "<<Drop:DND_Files>>", (command, "%D"))

    def remove():
        try:
            root.tk.call("bind", root._w, "<<Drop:DND_Files>>", "")
            root.tk.call("tkdnd::drop_target", "unregister", root._w)
        finally:
            root.deletecommand(command)
    return remove
