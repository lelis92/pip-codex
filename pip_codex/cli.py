"""pip-codex connect, run, status, forget, autostart."""
import argparse, asyncio, fcntl, logging, os, platform, shutil, subprocess, sys, time
from pathlib import Path
from . import relay, tools
from .bridge import Bridge, forget
from .store import Store

HOME = "https://pip.arbos.workers.dev"
DATA = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "pip-codex"
UNIT = Path.home() / ".config/systemd/user/pip-codex.service"
PLIST = Path.home() / "Library/LaunchAgents/dev.pip.codex.plist"


def _alone(store: Store):
    """Only one bridge per computer. Returns the lock, or None when another one runs."""
    store.dir.mkdir(parents=True, exist_ok=True, mode=0o700); f = open(store.dir / "lock", "w")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB); return f
    except OSError:
        f.close(); return None


def _run(store: Store, work: Path) -> None:
    work.mkdir(parents=True, exist_ok=True)
    try:
        asyncio.run(Bridge(store, work).run())
    except KeyboardInterrupt:
        pass


def connect(store: Store, work: Path, url: str) -> None:
    if not shutil.which("codex"):
        sys.exit("Codex is not installed on this computer, or not on the PATH.")
    if subprocess.run(["codex", "login", "status"], capture_output=True).returncode:
        sys.exit("Codex is not signed in. Run: codex login")
    before = store.device(); link = relay.invite(store, url)
    try:
        import qrcode
        q = qrcode.QRCode(border=2); q.add_data(link); q.print_ascii(invert=True)
    except (ImportError, UnicodeError):
        pass
    print(f"Open this link on the phone with Pip installed, or scan the code. It works once, for 15 minutes:\n\n  {link}\n", flush=True)
    lock = _alone(store)
    if lock:
        print("Keep this running: it is what connects Codex to the phone.", flush=True); return _run(store, work)
    while store.invite() and store.device() == before:
        time.sleep(1)
    print(f"Connected to {d['phone']}." if (d := store.device()) and d != before else "Nobody connected. Run it again for a new link.")


def autostart(work: Path) -> None:
    exe = shutil.which("pip-codex")
    if not exe or "/uv/tools/" not in str(Path(exe).resolve()):
        sys.exit("First install it for good: uv tool install git+https://github.com/lelis92/pip-codex")
    if platform.system() == "Linux":
        UNIT.parent.mkdir(parents=True, exist_ok=True)
        UNIT.write_text(f"[Unit]\nDescription=Pip for Codex\n\n[Service]\nExecStart=\"{exe}\" run --folder \"{work}\"\nEnvironment=\"PATH={os.environ['PATH']}\"\nRestart=on-failure\nRestartSec=10\n\n[Install]\nWantedBy=default.target\n")
        subprocess.run(["systemctl", "--user", "daemon-reload"], check=True); subprocess.run(["systemctl", "--user", "enable", "--now", "pip-codex"], check=True)
    elif platform.system() == "Darwin":
        import plistlib
        PLIST.parent.mkdir(parents=True, exist_ok=True)
        PLIST.write_bytes(plistlib.dumps({"Label": "dev.pip.codex", "ProgramArguments": [exe, "run", "--folder", str(work)], "RunAtLoad": True, "KeepAlive": {"SuccessfulExit": False}, "EnvironmentVariables": {"PATH": os.environ["PATH"]}}))
        subprocess.run(["launchctl", "bootstrap", f"gui/{os.getuid()}", str(PLIST)], check=True)
    else:
        sys.exit("Starting by itself works on Linux and macOS only.")
    print("Pip now starts with this computer.")


def main() -> None:
    a = argparse.ArgumentParser(prog="pip-codex", description="Connects your own Codex to Pip on your phone")
    a.add_argument("what", choices=["connect", "run", "status", "forget", "autostart", "tools"])
    a.add_argument("--folder", type=Path, default=Path.home() / "Pip", help="where Codex may write without asking (default: ~/Pip)")
    a.add_argument("--relay", default=HOME); a.add_argument("--data", type=Path, default=DATA, help=argparse.SUPPRESS)
    o = a.parse_args(); store = Store(o.data)
    if o.what == "tools":
        return tools.serve(o.data)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", stream=sys.stderr)
    work = o.folder.expanduser().resolve()
    if o.what == "connect":
        connect(store, work, o.relay.rstrip("/"))
    elif o.what == "run":
        if not (lock := _alone(store)):
            sys.exit("Pip is already running for Codex.")
        _run(store, work)
    elif o.what == "status":
        d = store.device(); print(f"Connected to {d['phone']}." if d else "No phone is connected.")
    elif o.what == "forget":
        forget(store); print("Disconnected.")
    elif o.what == "autostart":
        autostart(work)
