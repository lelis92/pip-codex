"""Starting Pip with the computer: systemd on Linux, launchd on macOS. Where neither can be used, a copy that restarts
itself runs on its own, and on a Linux desktop starts again at the next sign-in. Running it twice changes nothing."""
import os, platform, plistlib, subprocess
from pathlib import Path
from . import compat

LABEL = "dev.pip.codex"
CARRY_ENV = ("CODEX_HOME", "https_proxy", "HTTPS_PROXY", "http_proxy", "HTTP_PROXY", "no_proxy", "NO_PROXY", "SSL_CERT_FILE")


def unit_path(home: Path | None = None) -> Path:
    return Path(home or Path.home()) / ".config/systemd/user/pip-codex.service"


def plist_path(home: Path | None = None) -> Path:
    return Path(home or Path.home()) / "Library/LaunchAgents" / f"{LABEL}.plist"


def desktop_path(home: Path | None = None) -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path(home or Path.home()) / ".config") / "autostart/pip-codex.desktop"


def _env(env=os.environ) -> dict:
    return {"PATH": env.get("PATH", "")} | {k: env[k] for k in CARRY_ENV if env.get(k)}


def _q(a: str) -> str:
    """One argument for systemd: quoted, with its own specifiers left alone."""
    return '"' + str(a).replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%").replace("$", "$$") + '"'


def unit(cmd: list[str], env: dict) -> str:
    lines = [f"Environment={_q(f'{k}={v}')}" for k, v in env.items()]
    return ("[Unit]\nDescription=Pip for Codex\nStartLimitIntervalSec=0\n\n"
            "[Service]\nExecStart=" + " ".join(_q(a) for a in cmd) + "\n" + "\n".join(lines) + "\nRestart=always\nRestartSec=5\nTimeoutStopSec=25\n\n[Install]\nWantedBy=default.target\n")


def plist(cmd: list[str], env: dict, log: Path) -> bytes:
    return plistlib.dumps({"Label": LABEL, "ProgramArguments": cmd, "RunAtLoad": True, "KeepAlive": True, "ThrottleInterval": 10, "ProcessType": "Background",
                           "EnvironmentVariables": env, "StandardOutPath": str(log), "StandardErrorPath": str(log)})


def desktop(cmd: list[str]) -> str:
    return "[Desktop Entry]\nType=Application\nName=Pip for Codex\nComment=Connects Codex to Pip on the phone\nExec=" + " ".join(_q(a) for a in cmd) + "\nNoDisplay=true\nX-GNOME-Autostart-enabled=true\n"


def _bus(env: dict) -> dict:
    """Programs started by an agent often lack the variables that lead to the user's systemd; they are found where they usually are."""
    run = Path(env.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")
    out = dict(env)
    if (run / "bus").exists():
        out.setdefault("XDG_RUNTIME_DIR", str(run)); out.setdefault("DBUS_SESSION_BUS_ADDRESS", f"unix:path={run / 'bus'}")
    return out


def systemctl(*args: str, env=os.environ, run=subprocess.run) -> tuple[int, str]:
    try:
        p = run(["systemctl", "--user", *args], capture_output=True, text=True, timeout=60, env=_bus(dict(env)))
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, str(e)
    return p.returncode, (p.stderr or p.stdout or "").strip()


def write(path: Path, text: str | bytes) -> bool:
    """True when the file changed."""
    data = text.encode() if isinstance(text, str) else text
    try:
        if path.read_bytes() == data:
            return False
    except OSError:
        pass
    path.parent.mkdir(parents=True, exist_ok=True); path.write_bytes(data); return True


def install(py: Path, args: list[str], data: Path, system: str | None = None, run=subprocess.run, home: Path | None = None) -> tuple[str, str]:
    """Make Pip start with the computer and start it now. Returns how it is kept ('systemd', 'launchd' or 'detached') and, for the fallback, why."""
    system = system or platform.system(); env = _env()
    base = [str(py), "-m", "pip_codex", "run", *args]
    if system == "Linux":
        changed = write(unit_path(home), unit([*base, "--kept", "systemd"], env))
        same = not changed and systemctl("is-active", "pip-codex", run=run)[1] == "active"
        steps = [("enable", "pip-codex")] if same else [("daemon-reload",), ("enable", "pip-codex"), ("restart", "pip-codex")]
        for s in steps:
            code, out = systemctl(*s, run=run)
            if code:
                unit_path(home).unlink(missing_ok=True)
                why = ("this session has no systemd of its own (" + out.splitlines()[-1][:160] + ")") if "bus" in out.lower() else f"systemctl {' '.join(s)} failed: {out[-160:]}"
                return _alone(py, args, data, home), why
        desktop_path(home).unlink(missing_ok=True)
        return "systemd", ""
    if system == "Darwin":
        write(plist_path(home), plist([*base, "--kept", "launchd"], env, data / "pip-codex.log"))
        me = f"gui/{os.getuid()}"
        run(["launchctl", "bootout", f"{me}/{LABEL}"], capture_output=True)  # a second run replaces the first
        p = run(["launchctl", "bootstrap", me, str(plist_path(home))], capture_output=True, text=True)
        if p.returncode:
            return _alone(py, args, data, home), "launchctl bootstrap failed: " + (p.stderr or "").strip()[-160:]
        run(["launchctl", "kickstart", "-k", f"{me}/{LABEL}"], capture_output=True)
        return "launchd", ""
    return _alone(py, args, data, home), "starting with Windows by itself is not built yet"


def _alone(py: Path, args: list[str], data: Path, home: Path | None) -> str:
    """No service manager: a keeper of its own that restarts the bridge, outliving whatever started it; on a Linux desktop also at the next sign-in."""
    cmd = [compat.quiet_python(str(py)), "-m", "pip_codex", "run", *args, "--kept", "detached"]
    if platform.system() == "Linux":
        write(desktop_path(home), desktop(cmd))
    from . import steady
    if not (compat.held(data / "lock") and steady.read(data, steady.KEEPER).get("kept") == "detached"):  # one is enough
        compat.detached(cmd, data / "pip-codex.log")
    return "detached"


def installed(home: Path | None = None) -> str:
    """How Pip is set to start with this computer, as far as the files show."""
    if unit_path(home).exists():
        return "systemd"
    if plist_path(home).exists():
        return "launchd"
    if desktop_path(home).exists():
        return "desktop"
    return ""
