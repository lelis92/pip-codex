"""Keeps the bridge up to date. It fetches the new version from the same public repository it was installed from, tries it, and only then steps aside for it."""
import asyncio, logging, os, re, shutil, sys
from importlib import metadata
from pathlib import Path

log = logging.getLogger(__name__)
SOURCE = "git+https://github.com/lelis92/pip-codex"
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
    return "" if VERSION == "0" or not shutil.which("uv") else "tool" if "/uv/tools/" in p or os.environ.get("UV_TOOL_DIR", "\0") in p else "uvx" if "/archive-v" in p or "/environments-v" in p else ""


async def _run(*cmd: str) -> tuple[int, str]:
    p = await asyncio.create_subprocess_exec(*cmd, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    try:
        out, _ = await asyncio.wait_for(p.communicate(), 300)
    except asyncio.TimeoutError:
        p.kill(); await p.wait(); return 1, "took too long"
    return p.returncode or 0, out.decode(errors="replace").strip()


async def fetch() -> list[str]:
    """Bring in the new version and make sure it starts. Returns the command that runs it, or nothing."""
    kind, uv = way(), shutil.which("uv") or "uv"
    if kind == "tool":
        code, out = await _run(uv, "tool", "upgrade", "pip-codex"); cmd = [str(Path(sys.prefix) / "bin" / "pip-codex")]
    elif kind == "uvx":
        cmd = [uv, "tool", "run", "--from", SOURCE, "pip-codex"]; code, out = await _run(uv, "tool", "run", "--refresh", "--from", SOURCE, "pip-codex", "version")
    else:
        return []
    if code:
        log.warning("the update did not come in: %s", out[-300:]); return []
    code, out = await _run(*cmd, "version"); got = out.splitlines()[-1] if out else ""
    if code or not newer(got):
        log.warning("the new version does not start, or is not new (%s)", got[:80]); return []
    log.info("updated to %s", got)
    return cmd
