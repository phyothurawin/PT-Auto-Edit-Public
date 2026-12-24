"""Run a read-only Codex request with the local CLI sign-in."""
import os
import re
import shutil
import signal
import subprocess
import tempfile
import time
from pathlib import Path

LIVE_TEST_SECONDS = 20


def executable():
    configured = os.environ.get("PT_CODEX_EXECUTABLE")
    path = shutil.which(configured or "codex")
    if not path:
        raise ValueError("Could not find Codex. Run Get-Command codex in PowerShell and reopen the editor from that terminal.")
    return path


def storyboard_directory():
    directory = Path(os.environ.get("PT_CODEX_WORKDIR") or Path(__file__).resolve().parents[1])
    if not directory.is_dir():
        raise ValueError("PT_CODEX_WORKDIR must be the folder where you run Codex in PowerShell.")
    return directory.resolve()


def failure(stderr):
    if re.search(r"\b502\b[^\n]{0,60}bad gateway|\bbad gateway\b", stderr, re.I):
        return ("Codex reached a gateway that returned HTTP 502. Retry or use your working Codex terminal. "
                "Compare the CLI and working folder with the ones you use in PowerShell.")
    lines = [line.strip() for line in stderr.splitlines() if
             re.search(r"^(?:error:|error\b|fatal:)|\bERROR\s", line.strip(), re.I)]
    detail = lines[-1] if lines else "The CLI exited without a reply."
    detail = re.sub(r"https?://\S+|[\w.-]{40,}", "[redacted]", detail)
    detail = re.sub(r"(?i)(bearer|api[_ -]?key|token)(?:[=: ]+)[^ ,;]+", r"\1 [redacted]", detail)
    hint = ""
    low = detail.lower()
    if any(x in low for x in ("401","unauthorized","sign in","logged in","authentication","refresh token")):
        hint = " Run codex login in PowerShell, then test again."
    elif any(x in low for x in ("read-only file system", "access is denied", "permission denied")):
        hint = " Check that Codex can write its local state folder under your account."
    elif "unexpected argument" in low or "unrecognized" in low:
        hint = " Check your Codex CLI version with codex --version."
    return "Codex CLI: " + detail[:420] + hint


def _run(args, prompt, cwd, timeout):
    # File-backed streams keep an npm launcher or a descendant holding a pipe from
    # extending the deadline. The script and credentials never enter the command line.
    with tempfile.TemporaryFile() as source, tempfile.TemporaryFile() as output:
        source.write(prompt.encode("utf-8"))
        source.seek(0)
        own_group = os.name != "nt" and os.environ.get("PT_REVIEW_PROCESS_GROUP") != "1"
        proc = subprocess.Popen(args, cwd=cwd, stdin=source,
                                stdout=subprocess.DEVNULL if args[1] == "exec" else output, stderr=output,
                                start_new_session=own_group,
                                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            if os.name == "nt":
                try:
                    subprocess.run(["taskkill.exe", "/PID", str(proc.pid), "/T", "/F"],
                                   capture_output=True, timeout=2, creationflags=subprocess.CREATE_NO_WINDOW)
                except (OSError, subprocess.TimeoutExpired):
                    pass
            elif own_group:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            proc.kill()
            proc.wait(timeout=2)
            output.seek(max(0, output.seek(0, os.SEEK_END) - 12000))
            tail = output.read().decode("utf-8", "replace")
            if "bad gateway" in tail.lower():
                raise ValueError(failure(tail)) from None
            raise
        output.seek(max(0, output.seek(0, os.SEEK_END) - 12000))
        return proc.returncode, output.read().decode("utf-8", "replace")


def local_setup():
    cli, cwd = executable(), storyboard_directory()
    try:
        code, version = _run([cli, "--version"], "", cwd, 3)
        if code:
            raise ValueError(failure(version))
        code, status = _run([cli, "login", "status"], "", cwd, 3)
    except subprocess.TimeoutExpired:
        raise ValueError("The local Codex command timed out. Try codex --version and codex login status in PowerShell.") from None
    version_number = re.search(r"\d+\.\d+\.\d+[\w.-]*", version)
    if code:
        sign_in = "Codex could not confirm a local login. Run codex login status in PowerShell."
    else:
        sign_in = "Codex reports a local login" + (" with ChatGPT." if "chatgpt" in status.lower() else ".")
    return f"{sign_in}\nCLI: {cli}\nVersion: {version_number[0] if version_number else 'unknown'}\nWorking folder: {cwd}"


def complete(prompt, *, images=(), cwd=None, timeout=240, panel=False, model=None):
    with tempfile.TemporaryDirectory(prefix="clip-review-") as work:
        answer = Path(work) / "answer.txt"
        args = [executable(), "exec", "--skip-git-repo-check", "--ephemeral",
                "--sandbox", "read-only", "--output-last-message", str(answer)]
        if model:
            args.extend(["--model", model])
        if panel:
            args.extend(["-c", "mcp_servers.pt-auto-edit.enabled=false"])
        for image in images:
            args.extend(["--image", str(image)])
        args.extend(["--", "-"])
        deadline = time.monotonic() + timeout
        try:
            code, diagnostic = _run(args, prompt, cwd or work, timeout)
            if code and re.search(r"(?:unexpected|unknown|unrecognized) (?:argument|option).*--ephemeral", diagnostic, re.I):
                args.remove("--ephemeral")
                code, diagnostic = _run(args, prompt, cwd or work, max(0, deadline-time.monotonic()))
        except subprocess.TimeoutExpired:
            raise ValueError(f"Codex did not answer within {timeout} seconds. Try the live request again or choose another planner.") from None
        if code or not answer.exists():
            raise ValueError(failure(diagnostic))
        return answer.read_text(encoding="utf-8").strip()
