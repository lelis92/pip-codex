"""Keeps the bridge up to date, with versions the maintainer signed and nothing else. It reads the signed statement
on the relay, fetches exactly the commit it names and checks every file of it before uv builds anything, installs it
to the side first, checks the installed files, tries them, and only then puts it in place and steps aside for it.
When anything fails it keeps the version it has."""
import asyncio, json, logging, os, re, shutil, subprocess, sys, time
from importlib import metadata
from pathlib import Path
from . import compat, signed

log = logging.getLogger(__name__)
SOURCE = os.environ.get("PIP_CODEX_SOURCE") or "git+https://github.com/lelis92/pip-codex"  # the variable is for tests on a copy
HALF, LEDGER, NOTE = "codex", "signed.json", "update.json"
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


# ---- the statement, and what doctor is told

def statement(relay: str, data: Path) -> dict | None:
    """The newest signed statement for this half, checked. None when the relay has none or cannot be reached. Raises signed.Refused."""
    blob = signed.get(relay.rstrip("/") + signed.PATH[HALF])
    if blob is None:
        return None
    st = signed.read(blob, HALF); signed.check_sequence(st, data / LEDGER); signed.remember(st, data / LEDGER)
    return st


def told(data: Path) -> dict:
    try:
        d = json.loads((Path(data) / NOTE).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def note(data: Path, **facts) -> bool:
    """Write down how the last update went, for doctor. True when it is news, worth one line in the log."""
    old = told(data); new = old | facts | {"at": time.time()}
    try:
        Path(data).mkdir(parents=True, exist_ok=True); tmp = Path(data) / (NOTE + ".tmp")
        tmp.write_text(json.dumps(new), encoding="utf-8"); os.replace(tmp, Path(data) / NOTE)
    except OSError:
        pass
    return any(old.get(k) != v for k, v in facts.items())


def refused(data: Path, why: str, version: str = "") -> list[str]:
    """One calm line in the log the first time; doctor explains it after that. Nothing loops: the next look is hours away."""
    if note(data, refused=why, offered=version):
        log.warning("an update%s was not taken: %s. This version stays.", f" to {version}" if version else "", why)
    return []


# ---- fetching and checking

def _url() -> str:
    return SOURCE[4:] if SOURCE.startswith("git+") else SOURCE


def spec(commit: str) -> str:
    return f"pip-codex @ {SOURCE}@{commit}"


def _env(python: str) -> Path:
    """The environment a Python belongs to: the folder above its bin/ or Scripts/."""
    return Path(python).parent.parent


def _package(env: Path) -> Path | None:
    for p in [*env.glob("lib/python3*/site-packages/pip_codex"), *env.glob("Lib/site-packages/pip_codex"), *env.glob("lib/site-packages/pip_codex")]:
        if p.is_dir():
            return p
    return None


def check_installed(env: Path, st: dict) -> None:
    """The files that were really installed are the signed ones. Reads them; runs nothing."""
    pkg = _package(env)
    if not pkg or signed.digest(pkg, "pip_codex/") != st["installed"]:
        raise signed.Refused("the installed files are not the signed ones")


def check_source(st: dict, into: Path) -> None:
    """Fetch the signed commit and check every file of it, before uv builds anything from it."""
    repo = signed.fetch(_url(), st["commit"], into)
    try:
        if signed.digest_git(repo, st["commit"]) != st["files"]:
            raise signed.Refused("the fetched files are not the signed ones")
    finally:
        signed.discard(repo)


async def _run(*cmd: str, env: dict | None = None, timeout: float = 300) -> tuple[int, str]:
    try:
        p = await asyncio.create_subprocess_exec(*cmd, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT, env=env, creationflags=compat.NO_WINDOW)
    except OSError as e:
        return 1, str(e)
    try:
        out, _ = await asyncio.wait_for(p.communicate(), timeout)
    except asyncio.TimeoutError:
        p.kill(); await p.wait(); return 1, "took too long"
    return p.returncode or 0, out.decode(errors="replace").strip()


def _room(folders: list[Path], need: int) -> str:
    """Why putting it in place could not finish, found before it starts: uv empties the old copy first."""
    for f in folders:
        f = next((p for p in [f, *f.parents] if p.exists()), f)
        if not os.access(f, os.W_OK):
            return "its folder is read-only"
        try:
            if shutil.disk_usage(f).free < need:
                return "the disk is nearly full"
        except OSError:
            pass
    return ""


def _size(folder: Path) -> int:
    return sum(p.stat().st_size for p in folder.rglob("*") if p.is_file() and not p.is_symlink())


async def _tries(cmd: list[str], st: dict) -> str:
    """Start the new copy: it must say the signed version and load all of itself. Returns what went wrong, or nothing."""
    code, out = await _run(*cmd, "version"); got = out.splitlines()[-1] if out else ""
    if code or got != st["version"]:
        return f"the new version does not start, or is not {st['version']}"
    code, _ = await _run(*cmd, "selftest")
    return "the new version does not load" if code else ""


async def fetch(st: dict, data: Path) -> list[str]:
    """Bring in the signed version and make sure it starts. Returns the command that runs it, or nothing."""
    kind, uv = way(), shutil.which("uv") or "uv"
    if not kind:
        return []
    work = Path(data) / "update"; signed.discard(work)  # all an interrupted try leaves behind
    try:
        work.mkdir(parents=True, exist_ok=True)
        await asyncio.to_thread(check_source, st, work)                      # 1. the source, before any build
        if kind == "tool":
            side = work / "tools" / "pip-codex"
            code, out = await _run(uv, "tool", "install", "--force", spec(st["commit"]), timeout=600,
                                   env=os.environ | {"UV_TOOL_DIR": str(work / "tools"), "UV_TOOL_BIN_DIR": str(work / "bin")})
            if code:
                return refused(data, "uv could not install it", st["version"])
            check_installed(side, st)                                         # 2. what was installed, before it runs
            if why := await _tries([str(compat.script(side, "pip-codex"))], st):
                return refused(data, why, st["version"])
            here = Path(sys.prefix)
            if why := _room([here, here.parent], 3 * _size(side)):
                return refused(data, f"it cannot be put in place, {why}", st["version"])
            code, out = await _run(uv, "tool", "install", "--force", spec(st["commit"]), timeout=600)
            try:
                if code:
                    raise signed.Refused("uv could not put it in place")
                check_installed(here, st)                                     # 3. the copy in place, before it runs
            except signed.Refused as e:
                await _back(uv, data)
                return refused(data, str(e), st["version"])
            cmd = [str(compat.script(here, "pip-codex"))]
        else:
            code, out = await _run(uv, "tool", "run", "--from", spec(st["commit"]), "python", "-S", "-I", "-c", "import sys; print(sys.executable)", timeout=600)
            if code or not out:
                return refused(data, "uv could not fetch it", st["version"])
            check_installed(_env(out.splitlines()[-1]), st)                   # 2. what uvx installed, before it runs
            cmd = [uv, "tool", "run", "--from", spec(st["commit"]), "pip-codex"]
        if why := await _tries(cmd, st):
            if kind == "tool":
                await _back(uv, data)
            return refused(data, why, st["version"])
    except signed.Refused as e:
        return refused(data, str(e), st["version"])
    except OSError as e:
        return refused(data, f"there was no room to fetch it ({e.strerror or type(e).__name__})", st["version"])
    finally:
        signed.discard(work)
    note(data, refused="", offered=st["version"], version=st["version"], commit=st["commit"])
    log.info("updated to %s (%s)", st["version"], st["commit"][:12])
    return cmd


async def _back(uv: str, data: Path) -> None:
    """After a failed install in place: put back the signed version that was here, if one is known. Never an unsigned one."""
    old = str(told(data).get("commit") or "")
    if re.fullmatch(r"[0-9a-f]{40}", old):
        code, _ = await _run(uv, "tool", "install", "--force", spec(old), timeout=600)
        log.warning("put back the version that was here: %s", "done" if not code else "that failed too; run 'pip-codex repair'")


def tool_python() -> Path | None:
    """The Python of the copy installed for good with uv tool, if there is one."""
    try:
        d = subprocess.run([shutil.which("uv") or "uv", "tool", "dir"], capture_output=True, text=True, timeout=30, creationflags=compat.NO_WINDOW).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return None
    exe = compat.script(Path(d) / "pip-codex", "python") if d else None
    return exe if exe and exe.exists() else None


def install(relay: str, data: Path) -> tuple[Path | None, str]:
    """Install this program for good: the newest signed version, checked as an update is. Returns its Python, or nothing
    and why not. Only when the relay has no statement at all does it install from the branch, as the person just did by hand."""
    kind = way()
    if kind == "tool":
        return Path(sys.executable), ""
    if not kind:
        return (Path(sys.executable), "") if VERSION != "0" else (None, "this copy of pip-codex is not installed in a way that can be kept")
    uv = shutil.which("uv")
    if not uv:
        return None, "uv is missing"
    work = Path(data) / "update"
    try:
        st = statement(relay, Path(data))
        if st:
            work.mkdir(parents=True, exist_ok=True); check_source(st, work)
    except (signed.Refused, OSError) as e:
        return None, f"the signed version did not check out: {e}"
    finally:
        signed.discard(work)
    try:
        p = subprocess.run([uv, "tool", "install", "--force", "--reinstall-package", "pip-codex", spec(st["commit"]) if st else SOURCE], capture_output=True, text=True, timeout=600, creationflags=compat.NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired) as e:
        return None, f"uv tool install did not finish: {e}"
    if p.returncode:
        return None, "uv tool install failed: " + (p.stderr or p.stdout).strip()[-300:]
    exe = tool_python()
    if not exe:
        return None, "uv installed it, but its folder was not found"
    if st:
        try:
            check_installed(_env(str(exe)), st)
        except signed.Refused as e:
            return None, str(e)
        note(Path(data), refused="", offered=st["version"], version=st["version"], commit=st["commit"])
    return exe, ""
