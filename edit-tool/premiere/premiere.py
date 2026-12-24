"""Send ExtendScript to Premiere through the AutoEdit Bridge panel (local files, no network).

    python premiere.py probe            # what this Premiere can do (read-only)
    python premiere.py run file.jsx     # run a script, print the result

The panel must be open in Premiere: Window > Extensions (Legacy) > AutoEdit Bridge.
"""
import json, os, sys, time, uuid
from pathlib import Path

ROOT = Path(os.environ["APPDATA"]) / "AutoEditBridge"
# The helper library is re-read for every job, so edits apply without reloading the panel.
LIB = (Path(__file__).resolve().parent / "bridge-panel" / "host" / "autoedit.jsx").as_posix()
INBOX, OUTBOX = ROOT / "inbox", ROOT / "outbox"


def bridge_alive(max_age=6.0):
    try:
        hb = json.loads((ROOT / "heartbeat.json").read_text())
        return time.time() * 1000 - hb["at"] < max_age * 1000
    except (OSError, ValueError, KeyError):
        return False


def run(script, timeout=120.0):
    """Run ExtendScript in Premiere; returns the script's return value. Raises RuntimeError on failure."""
    if not bridge_alive():
        raise RuntimeError("AutoEdit Bridge is not running. Open it in Premiere: Window > Extensions (Legacy) > AutoEdit Bridge.")
    INBOX.mkdir(parents=True, exist_ok=True)
    job_id = time.strftime("%H%M%S") + "-" + uuid.uuid4().hex[:8]
    tmp = INBOX / f"{job_id}.tmp"
    script = f'$.evalFile("{LIB}");\n' + script
    tmp.write_text(json.dumps({"id": job_id, "script": script}), encoding="utf-8")
    tmp.replace(INBOX / f"{job_id}.json")  # atomic: the panel never sees half a file
    out = OUTBOX / f"{job_id}.json"
    end = time.time() + timeout
    while time.time() < end:
        if out.exists():
            try:
                reply = json.loads(out.read_text(encoding="utf-8"))
            except ValueError:
                time.sleep(0.05)
                continue
            out.unlink(missing_ok=True)
            if not reply.get("ok"):
                raise RuntimeError(f"Premiere script failed: {reply.get('result')}")
            return reply.get("result")
        time.sleep(0.05)
    raise RuntimeError(f"No reply from Premiere within {timeout:.0f} s (job {job_id}).")


PROBE = r"""
var p = app.project;
var seq = p ? p.activeSequence : null;
var qeOk = false; try { app.enableQE(); qeOk = (typeof qe !== "undefined" && !!qe.project); } catch (e) {}
return {
  version: app.version, build: app.build,
  project: p ? p.name : null, path: p ? p.path : null,
  sequences: p ? p.sequences.numSequences : 0,
  activeSequence: seq ? seq.name : null,
  importMGT: seq ? (typeof seq.importMGT) : "no sequence open",
  qe: qeOk,
  jsonNative: (typeof JSON !== "undefined")
};
"""

if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "probe"
    try:
        if cmd == "probe":
            print(json.dumps(run(PROBE, 30), indent=1))
        elif cmd == "run":
            print(json.dumps(run(Path(sys.argv[2]).read_text(encoding="utf-8")), indent=1, ensure_ascii=False))
        else:
            sys.exit(__doc__)
    except RuntimeError as e:
        sys.exit(str(e))
