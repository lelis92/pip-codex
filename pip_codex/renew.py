"""Keeps the bridge up to date. It fetches the new version from the same public repository it was installed from, tries it, and only then steps aside for it."""
import asyncio, logging, os, re, shutil, subprocess, sys
from importlib import metadata
from pathlib import Path
from . import compat

log = logging.getLogger(__name__)
SOURCE = os.environ.get("PIP_CODEX_SOURCE") or "git+https://github.com/lelis92/pip-codex"  # the variable is for tests on a copy
try:
    VERSION = metadata.version("pip-codex")
except metadata.PackageNotFoundError:
    VERSION = "0"


def newer(there: str, here: str = VERSION) -> bool:
    n = lambda v: [int(x) for x in re.findall(r"\d+", str(v))[:4]]
    return n(there) > n(here)


def way() -> str:
    """How this copy got here: installed for good, run once by uvx, or neither, as when someone works on it."""
    p = Path(sys.prefix).as_posix()
    if compat.WINDOWS:
        p = p.lower()
    return "" if VERSION == "0" or not shutil.which("uv") else "tool" if "/uv/tools/" in p or os.environ.get("UV_TOOL_DIR", "\0") in p else "uvx" if "/archive-v" in p or "/environments-v" in p else ""


async def _run(*cmd: str) -> tuple[int, str]:
    p = await asyncio.create_subprocess_exec(*cmd, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT, creationflags=compat.NO_WINDOW)
    try:
        out, _ = await asyncio.wait_for(p.communicate(), 300)
    except asyncio.TimeoutError:
        p.kill(); await p.wait(); return 1, "took too long"
    return p.returncode or 0, out.decode(errors="replace").strip()


async def fetch() -> list[str]:
    """Bring in the new version and make sure it starts. Returns the command that runs it, or nothing."""
    kind, uv = way(), shutil.which("uv") or "uv"
    if kind == "tool":
        code, out = await _run(uv, "tool", "upgrade", "pip-codex"); cmd = [str(compat.script(Path(sys.prefix), "pip-codex"))]
    elif kind == "uvx":
        cmd = [uv, "tool", "run", "--from", SOURCE, "pip-codex"]; code, out = await _run(uv, "tool", "run", "--refresh", "--from", SOURCE, "pip-codex", "version")
    else:
        return []
    if code:
        log.warning("the update did not come in: %s", out[-300:]); return []
    code, out = await _run(*cmd, "version"); got = out.splitlines()[-1] if out else ""
    if not code and newer(got, "0.5.0"):  # since 0.5.1 a new version also proves that all of it loads
        code, out = await _run(*cmd, "selftest")
    if code or not newer(got):
        log.warning("the new version does not start, or is not new (%s)", got[:80]); return []
    log.info("updated to %s", got)
    return cmd


def tool_python() -> Path | None:
    """The Python of the copy installed for good with uv tool, if there is one."""
    try:
        d = subprocess.run([shutil.which("uv") or "uv", "tool", "dir"], capture_output=True, text=True, timeout=30, creationflags=compat.NO_WINDOW).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return None
    exe = compat.script(Path(d) / "pip-codex", "python") if d else None
    return exe if exe and exe.exists() else None


def install() -> tuple[Path | None, str]:
    """Install this program for good, from where it came from. Returns its Python, or nothing and why not."""
    kind = way()
    if kind == "tool":
        return Path(sys.executable), ""
    if not kind:
        return (Path(sys.executable), "") if VERSION != "0" else (None, "this copy of pip-codex is not installed in a way that can be kept")
    uv = shutil.which("uv")
    if not uv:
        return None, "uv is missing"
    try:
        p = subprocess.run([uv, "tool", "install", "--force", "--reinstall-package", "pip-codex", SOURCE], capture_output=True, text=True, timeout=600, creationflags=compat.NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired) as e:
        return None, f"uv tool install did not finish: {e}"
    if p.returncode:
        return None, "uv tool install failed: " + (p.stderr or p.stdout).strip()[-300:]
    exe = tool_python()
    return (exe, "") if exe else (None, "uv installed it, but its folder was not found")
