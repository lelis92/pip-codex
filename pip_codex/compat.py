"""What differs between Linux, macOS and Windows, kept in small functions so that each can be tested on any of them."""
import os, shutil, subprocess, sys
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import proxy_bypass_environment

WINDOWS = os.name == "nt"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # on Windows, a helper program would otherwise open a console window


def data_dir(env=os.environ, home: Path | None = None, windows: bool = WINDOWS) -> Path:
    """Where the pairing lives. A folder that already exists stays where it is."""
    home = Path(home or Path.home())
    xdg = Path(env["XDG_DATA_HOME"]) / "pip-codex" if env.get("XDG_DATA_HOME") else None
    usual = home / ".local" / "share" / "pip-codex"
    if not windows:
        return xdg or usual
    for p in (xdg, usual):
        if p and p.is_dir():
            return p
    return Path(env.get("LOCALAPPDATA") or home / "AppData" / "Local") / "pip-codex"


def lock(path: Path, windows: bool = WINDOWS):
    """Hold path for as long as this process lives. Returns the open file, or None when another process holds it."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700); f = open(path, "a+")
    try:
        if windows:
            import msvcrt
            f.seek(0); msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return f
    except OSError:
        f.close(); return None


def held(path: Path) -> bool:
    """Is someone holding the lock? Takes it for a moment when nobody does."""
    if not path.exists():
        return False
    f = lock(path)
    if f:
        f.close(); return False
    return True


def codex(which=shutil.which, windows: bool = WINDOWS) -> list[str]:
    """The command that starts Codex. On Windows npm installs codex.cmd next to the program; a real codex.exe is preferred."""
    exe = (which("codex.exe") or which("codex.cmd") or which("codex")) if windows else which("codex")
    return [exe] if exe else []


def script(prefix: Path, name: str, windows: bool = WINDOWS) -> Path:
    """A command inside a Python environment."""
    return Path(prefix) / ("Scripts" if windows else "bin") / (name + (".exe" if windows else ""))


def quiet_python(exe: str = sys.executable, windows: bool = WINDOWS) -> str:
    """On Windows pythonw.exe runs without a console window."""
    if windows and exe.lower().endswith("python.exe") and (w := Path(exe).with_name("pythonw.exe")).exists():
        return str(w)
    return exe


def proxy(url: str, env=os.environ) -> str | None:
    """The proxy for a websocket address. aiohttp looks only for wss_proxy, where most places set https_proxy."""
    u = urlsplit(url); plain = {"wss": "https", "ws": "http"}.get(u.scheme, u.scheme)
    if u.hostname and proxy_bypass_environment(u.hostname, {"no": env.get("no_proxy") or env.get("NO_PROXY") or ""}):
        return None
    for scheme in dict.fromkeys((u.scheme, plain)):
        for k in (f"{scheme}_proxy", f"{scheme.upper()}_PROXY"):
            if env.get(k):
                return env[k]
    return env.get("all_proxy") or env.get("ALL_PROXY") or None


def detached(cmd: list[str], log: Path | None = None, windows: bool = WINDOWS, env: dict | None = None) -> subprocess.Popen:
    """Start a program that outlives whatever started it: its own session on Linux and macOS, no console and its own group on Windows."""
    out = open(log, "ab") if log else subprocess.DEVNULL
    kw = {"creationflags": NO_WINDOW | 0x00000008 | 0x00000200} if windows else {"start_new_session": True}  # DETACHED_PROCESS, CREATE_NEW_PROCESS_GROUP
    try:
        return subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=out, stderr=out, close_fds=True, env=env, **kw)
    finally:
        if log:
            out.close()


def kill_tree(pid: int, windows: bool = WINDOWS) -> None:
    """Stop a program and what it started. On Windows codex.cmd starts node, which a plain terminate would leave behind."""
    if windows:
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, creationflags=NO_WINDOW)
    else:
        import signal
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
