"""pip-codex status, doctor and repair: what state Pip is in on this computer, why, and what can safely be put right."""
import base64, json, os, platform, shutil, signal, subprocess, sys, time, urllib.request, zlib
from pathlib import Path
from . import autostart, compat, place, renew, steady
from .store import Store

STOPS = ("stopped", "crashed", "line lost", "part failed", "codex signed out", "codex stuck", "woke")
CARRY = ("SOUL.md", "watch.json", "reminders.json", "prefs.json", "name.json")  # what makes Pip this person's Pip; never the pairing


def _when(t: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(t)) if t else "?"


def codex_signin(run=subprocess.run) -> tuple[bool | None, str]:
    cmd = compat.codex()
    if not cmd:
        return None, "Codex is not installed, or not on the PATH"
    try:
        p = run([*cmd, "login", "status"], capture_output=True, text=True, timeout=30, creationflags=compat.NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired) as e:
        return None, f"codex login status did not answer: {e}"
    said = ((p.stdout or "") + (p.stderr or "")).strip().splitlines()
    return p.returncode == 0, (said[-1] if said else "")[:120]


def reach(relay: str) -> str:
    """Empty when the relay answers, else why not."""
    try:
        with urllib.request.urlopen(relay + "/health", timeout=8) as r:
            return "" if r.status == 200 else f"it answered {r.status}"
    except Exception as e:
        return f"{type(e).__name__}: {getattr(e, 'reason', '') or e}"[:150]


def others(data: Path, mine: set[int]) -> list[tuple[int, str]]:
    """Other copies of pip-codex for this data folder, run by this user. Includes copies of older versions that no keeper knows."""
    found = []
    if sys.platform.startswith("linux"):
        rows = []
        for d in Path("/proc").iterdir():
            if d.name.isdigit():
                try:
                    if d.stat().st_uid == os.getuid():
                        rows.append((int(d.name), (d / "cmdline").read_bytes().decode(errors="replace").split("\0")))
                except OSError:
                    pass
    elif sys.platform == "darwin":
        out = subprocess.run(["ps", "-xo", "pid=,command="], capture_output=True, text=True).stdout
        rows = [(int(l.split(None, 1)[0]), l.split(None, 1)[1].split()) for l in out.splitlines() if l.strip() and len(l.split(None, 1)) == 2]
    else:
        return []
    for pid, a in rows:
        if pid in mine or not a or Path(a[0]).name.startswith("uv"):
            continue
        hit = next((i for i, x in enumerate(a) if Path(x).name in ("pip-codex", "pip_codex")), None)
        if hit is None or hit + 1 >= len(a) or a[hit + 1] not in ("run", "connect", "serve"):
            continue
        theirs = Path(a[a.index("--data") + 1]).expanduser() if "--data" in a[:-1] else compat.data_dir()
        if theirs.resolve() == Path(data).resolve():
            found.append((pid, " ".join(a)[:200]))
    return found


def facts(store: Store) -> dict:
    d = store.dir; dev = store.device(); alive = steady.read(d, steady.ALIVE); keeper = steady.read(d, steady.KEEPER)
    running = compat.held(d / "lock") or compat.held(d / "serve.lock")
    fresh = running and time.time() - float(alive.get("at") or 0) < 90
    signed, said = codex_signin()
    f = {"version": renew.VERSION, "way": renew.way(), "paired": dev, "running": running, "alive": alive if fresh else {}, "keeper": keeper if running else {},
         "starts": autostart.installed(), "where": place.where(), "codex": (signed, said), "invite": bool(store.invite()),
         "diary": steady.diary(d, 10, STOPS), "relay": reach(dev["relay"]) if dev else "", "data": d}
    try:
        f["free"] = shutil.disk_usage(d if d.exists() else d.parent).free
    except OSError:
        f["free"] = None
    mine = {os.getpid(), os.getppid(), int(keeper.get("pid") or 0), int(alive.get("pid") or 0)}
    f["others"] = others(d, mine)
    if f["starts"] == "systemd" and platform.system() == "Linux":
        f["systemd"] = autostart.systemctl("is-active", "pip-codex")[1]
    f["newest"], f["unsigned"], f["update"] = "", "", renew.told(d)
    if dev:
        blob = renew.signed.get(dev["relay"].rstrip("/") + renew.signed.PATH[renew.HALF], 8)
        try:
            if blob is not None:
                st = renew.signed.read(blob, renew.HALF); renew.signed.check_sequence(st, d / renew.LEDGER); f["newest"] = st["version"]
        except renew.signed.Refused as e:
            f["unsigned"] = str(e)
    return f


def updates(f: dict) -> str:
    """One sentence on updates: they come only signed, and why the last one was not taken, if it was not."""
    u = f.get("update") or {}
    if not f["way"]:
        return "Updates: by hand, since this copy was not installed with uv."
    if f.get("unsigned"):
        return f"Updates: the relay's release statement does not check out ({f['unsigned']}), so nothing is installed from it and this version keeps running."
    if u.get("refused"):
        return (f"Updates: version {u.get('offered') or 'a new version'} was offered but not taken, because {u['refused']}. This version keeps running and"
                " tries again in a few hours; nothing needs doing unless it lasts after the next release.")
    return "Updates: only versions signed by the maintainer" + (f"; {u['version']} came in on {_when(float(u.get('at') or 0))}." if u.get("version") else ".")


def state(f: dict) -> str:
    """One line: the six states a person can be in."""
    if not f["paired"]:
        return "No phone is connected. Run: pip-codex connect"
    phone = f["paired"]["phone"]
    if not f["running"]:
        return f"Paired with {phone}, but Pip is not running on this computer, so the phone can't reach it."
    a = f["alive"]; line = a.get("line") or {}
    if not a:
        return "A copy of Pip is running here, but it gives no sign of life (an older version, or stuck). Run: pip-codex repair"
    if a.get("codex") == "signed out" or f["codex"][0] is False:
        return "Pip is running, but Codex's sign-in no longer works. Run: codex login"
    if line.get("state") == "connected":
        return f"Connected to {phone} since {_when(line.get('since', 0))}."
    if line.get("state") == "asleep":
        return "Pip is waiting for the computer to wake up."
    if f["relay"]:
        return f"Pip is running, but can't reach the relay: {f['relay']}"
    if line.get("state") == "trying":
        return f"Pip is running, but has no line to the phone right now: {line.get('why') or 'trying again'}"
    return "Pip is starting."


def cause(f: dict) -> str:
    """The most likely reason the phone can't reach this computer, in one sentence."""
    w = f["where"]["kind"]
    if w == "cloud":
        return "Pip is running in a cloud container, which is replaced from time to time; it has to run on the person's own computer instead."
    if not f["paired"]:
        return "This computer is not connected to a phone."
    if not f["running"]:
        how = {"systemd": "systemd starts it, but it is not running now", "launchd": "launchd starts it, but it is not running now", "desktop": "it starts at the next sign-in, but is not running now"}.get(f["starts"])
        if w == "container":
            return "Pip ran inside a container that stopped or was replaced, so nothing was running."
        return f"Pip is not running: {how}." if how else "Pip was started by hand, by an agent, and ended with that session; nothing starts it again."
    if not f["alive"]:
        return "An older copy of Pip, started by hand, is running here; it ends with whatever started it and nothing starts it again ('repair' replaces it)."
    if f["alive"].get("codex") == "signed out" or f["codex"][0] is False:
        return "Codex on this computer is signed out (or signed in to another account), so Pip cannot answer; the person has to run 'codex login'."
    if f["relay"]:
        return f"This computer cannot reach the relay ({f['relay']}); check the internet connection or proxy."
    if any("another copy" in e.get("why", "") for e in f["diary"][-5:]) or f["others"]:
        return "Another copy of Pip with the same pairing keeps taking the line; stop the other copy."
    line = f["alive"].get("line") or {}
    if line.get("state") != "connected":
        return f"Pip is running but has no line to the phone: {line.get('why') or 'it is still connecting'}."
    return "Nothing is wrong here now; the phone should see this computer."


def report(f: dict) -> str:
    a, k = f["alive"], f["keeper"]; out = ["Pip for Codex: " + state(f), ""]
    out.append(f"Version: {f['version']}" + (f" (newest is {f['newest']})" if f.get("newest") and renew.newer(f["newest"]) else "") + (f", run by uv {f['way']}" if f["way"] else ""))
    out.append(updates(f))
    if f["running"]:
        out.append(f"Running: yes, since {_when(float(a.get('since') or k.get('since') or 0))}" + (f", process {a.get('pid')}" if a else " (no sign of life yet)"))
    else:
        out.append("Running: no")
    how = {"systemd": "systemd starts it at sign-in and again after a crash", "launchd": "launchd starts it at sign-in and again after a crash",
           "desktop": "it starts at the next desktop sign-in; between, it restarts itself"}.get(f["starts"], "nothing starts it by itself; it lasts only as long as what started it")
    out.append(f"How it starts: {how}" + (f" (systemd says: {f['systemd']})" if f.get("systemd") else "") + (f"; this copy is kept by {k.get('kept')}" if k.get("kept") else ""))
    if f["where"]["kind"]:
        out.append(f"Where: a {f['where']['kind']} ({', '.join(f['where']['why'])})")
    if f["paired"]:
        out.append(f"Phone: {f['paired']['phone']}, through {f['paired']['relay']}" + (" (a new link is waiting to be opened)" if f["invite"] else ""))
        out.append("Relay: " + ("reachable" if not f["relay"] else "NOT reachable: " + f["relay"]))
    signed, said = f["codex"]
    out.append("Codex sign-in: " + ("no longer works when used (refresh failed): run codex login" if a.get("codex") == "signed out" else {True: "signed in", False: "signed out: run codex login", None: said}[signed]) + (f" ({said})" if said and signed is not None else ""))
    if f["free"] is not None and f["free"] < 100_000_000:
        out.append(f"Disk: only {f['free'] // 1_000_000} MB free where Pip keeps its data")
    if f["others"]:
        out.append("Other copies running: " + "; ".join(f"{p}: {c}" for p, c in f["others"]))
    out += ["", "Last reasons it stopped or lost its line:"] + ([f"  {e['at']}  {e['what']}{': ' + e['why'] if e.get('why') else ''}" for e in f["diary"]] or ["  none written down"])
    out += ["", "Most likely cause: " + cause(f)]
    return "\n".join(out)


def stop_others(f: dict, out=print) -> int:
    n = 0
    for pid, cmd in f["others"]:
        out(f"Stopping an older copy ({pid}): {cmd[:120]}")
        try:
            os.kill(pid, signal.SIGTERM); n += 1
        except OSError:
            continue
        for _ in range(20):
            time.sleep(.5)
            try:
                os.kill(pid, 0)
            except OSError:
                break
        else:
            compat.kill_tree(pid)
    return n


def carry_out(store: Store) -> str:
    """What to carry to another computer, as one line of text. Never the pairing."""
    files = {}
    for name in CARRY:
        try:
            files[name] = (store.dir / name).read_text(encoding="utf-8")
        except OSError:
            pass
    return "pip-carry-1:" + base64.b64encode(zlib.compress(json.dumps(files).encode(), 9)).decode()


def carry_in(store: Store, text: str) -> list[str]:
    raw = text.strip()
    if Path(raw).is_file():
        raw = Path(raw).read_text().strip()
    if not raw.startswith("pip-carry-1:"):
        raise ValueError("that is not something 'pip-codex carry' wrote")
    files = json.loads(zlib.decompress(base64.b64decode(raw.split(":", 1)[1])))
    store.dir.mkdir(parents=True, exist_ok=True, mode=0o700); done = []
    for name, body in files.items():
        if name not in CARRY:
            continue
        p = store.dir / name
        if p.exists():
            p.replace(p.with_name(p.name + ".before"))
        p.write_text(body, encoding="utf-8"); os.chmod(p, 0o600); done.append(name)
    return done
