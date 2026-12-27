"""pip-codex connect, run, status, doctor, repair, forget, autostart, carry."""
import argparse, asyncio, logging, os, platform, signal, sys, threading, time
from pathlib import Path
from . import autostart, compat, doctor, place, relay, renew, steady, tools
from .store import Store

HOME = "https://pip.arbos.workers.dev"
DATA = compat.data_dir()
SAY = {"systemd": "Pip now starts by itself with this computer and again after a crash (a systemd user service).",
       "launchd": "Pip now starts by itself with this computer and again after a crash (launchd).",
       "detached": "Pip now runs on its own and restarts itself after a crash"}


def _pass(o) -> list[str]:
    """The options a lasting copy needs to find the same pairing and folder."""
    return ["--folder", str(o.work)] + (["--data", str(o.data)] if Path(o.data) != DATA else []) + (["--no-update"] if o.no_update else [])


def _kept(o) -> str:
    if o.kept:
        return o.kept
    if os.environ.get("INVOCATION_ID") and os.environ.get("SYSTEMD_EXEC_PID", str(os.getpid())) == str(os.getpid()):
        return "systemd"  # an older unit that does not say so
    if os.environ.get("XPC_SERVICE_NAME") == autostart.LABEL:
        return "launchd"
    return ""


def serve(store: Store, work: Path, renews: bool) -> None:
    """The bridge itself. The keeper starts it, and starts it again whenever it ends."""
    if not (lock := compat.lock(store.dir / "serve.lock")):  # noqa: F841  held for as long as this process lives
        sys.exit("Pip is already running for Codex.")
    from .bridge import Bridge
    work.mkdir(parents=True, exist_ok=True)

    async def go() -> list[str]:
        br = Bridge(store, work, renews); loop = asyncio.get_running_loop()
        def down() -> None:
            bye = steady.read(store.dir, steady.BYE); br.go(str(bye.get("why") or "off") if bye.get("pid") == os.getpid() else "off")
        for s in ("SIGTERM", "SIGINT"):
            try:
                loop.add_signal_handler(getattr(signal, s), down)
            except (NotImplementedError, AttributeError, ValueError, RuntimeError):
                pass
        if hasattr(signal, "SIGHUP"):
            signal.signal(signal.SIGHUP, signal.SIG_IGN)
        await br.run(); return br.next
    loop = asyncio.new_event_loop(); nxt = loop.run_until_complete(go())
    logging.shutdown(); sys.stdout and sys.stdout.flush(); sys.stderr and sys.stderr.flush()
    os._exit(steady.UPDATE if nxt else 0)  # a request still waiting in a thread must not hold up the goodbye


def keep(store: Store, o, wait: bool = True) -> None:
    """The keeper: one per data folder, waits for an older one to end, and makes room for a newer version."""
    k = steady.Keeper(store.dir, _pass(o), _kept(o), out=lambda s: print(s, flush=True)); k.signals()
    if not k.take_lock(wait):
        print("Pip is already running for Codex."); return
    nxt = k.run()
    if nxt:
        k.lock.close(); steady.replace(nxt, _pass(o) + (["--kept", k.kept] if k.kept else []))


def settle(store: Store, o, out=print) -> str:
    """Install the steady version and start it with the computer. Safe to run again. Returns how it is now kept, or nothing."""
    py, why = renew.install((store.device() or {}).get("relay") or o.relay, store.dir)
    if not py:
        out(f"Could not install it for good: {why}"); return ""
    how, why = autostart.install(py, _pass(o), store.dir)
    end = time.monotonic() + 60
    while time.monotonic() < end and steady.read(store.dir, steady.KEEPER).get("kept") != how:
        time.sleep(1)
    started = steady.read(store.dir, steady.KEEPER).get("kept") == how
    w = place.where()["kind"]
    words = SAY[how] + ("" if how != "detached" else (", until the container stops." if w else ", and starts again at the next desktop sign-in." if platform.system() == "Linux" else ", until this computer restarts."))
    if why:
        words += f" It can't use the computer's own way of starting programs: {why}."
    out(words + ("" if started else " It has not started yet; run 'pip-codex doctor' in a minute."))
    return how


def _paired(store: Store, before) -> dict | None:
    """The new pairing, if the invitation was used. It is taken a moment before the pairing is written down."""
    for _ in range(20):
        if (d := store.device()) and d != before:
            return d
        if store.invite():
            return None
        time.sleep(.5)
    return None


def connect(store: Store, o) -> None:
    if not compat.codex():
        sys.exit("Codex is not installed on this computer, or not on the PATH.")
    if doctor.codex_signin()[0] is False:
        sys.exit("Codex is not signed in. Run: codex login")
    w = place.where()
    if w["kind"]:
        print(place.words(w["kind"], store.dir) + "\n", flush=True)
    before = store.device()
    if before and not o.again:
        print(f"This computer is already connected to {before['phone']}. A new link would end that connection. Ask the person first; then run: pip-codex connect --again", flush=True)
        if not o.once:
            settle(store, o)
        return
    link = relay.invite(store, o.relay)
    try:
        import qrcode
        q = qrcode.QRCode(border=2); q.add_data(link); q.print_ascii(invert=True)
    except (ImportError, UnicodeError):
        pass
    print(f"Open this link on the phone with Pip installed, or scan the code. It works once, for 15 minutes:\n\n  {link}\n", flush=True)
    if compat.held(store.dir / "lock"):  # a bridge already runs here, and finishes the pairing
        while store.invite() and store.device() == before:
            time.sleep(1)
        if d := _paired(store, before):
            print(f"Connected to {d['phone']}.", flush=True)
            if not o.once:
                settle(store, o)
        else:
            print("Nobody connected. Run it again for a new link.")
        return
    k = steady.Keeper(store.dir, _pass(o), "session", out=lambda s: print(s, flush=True)); k.signals(); k.take_lock(False)
    print("Keep this running: it is what connects Codex to the phone." if o.once else "Keep this running until the phone has connected.", flush=True)

    def watch() -> None:
        while not k.stop.is_set():
            if (d := store.device()) and d != before:
                print(f"Connected to {d['phone']}.", flush=True)
                if not o.once and not settle(store, o, out=lambda s: print(s, flush=True)):
                    print("It keeps running only as long as this command runs.", flush=True)
                return
            if not store.invite() and not _paired(store, before):
                print("Nobody connected. Run it again for a new link.", flush=True); k.why = "stop"; k.stop.set(); return
            time.sleep(1)
    w = threading.Thread(target=watch, daemon=True); w.start()
    nxt = k.run(); k.lock.close()  # a lasting copy may be waiting for this lock
    if nxt:
        steady.replace(nxt, _pass(o))
    w.join(90)


def repair(store: Store, o) -> None:
    f = doctor.facts(store); print("Before: " + doctor.state(f), flush=True)
    if f["where"]["kind"] == "cloud":
        print(place.words("cloud", store.dir)); return
    if not f["paired"]:
        print("No phone is connected here, so there is nothing to repair. To connect one: pip-codex connect"); return
    if f["others"]:
        doctor.stop_others(f)
    if f["codex"][0] is False or f["alive"].get("codex") == "signed out":
        print("Codex's sign-in does not work. Only the person can fix that, by running: codex login")
    settle(store, o)
    end = time.monotonic() + 45
    while time.monotonic() < end and (steady.read(store.dir, steady.ALIVE).get("line") or {}).get("state") != "connected":
        time.sleep(1)
    f = doctor.facts(store); print("After: " + doctor.state(f))
    if (f["alive"].get("line") or {}).get("state") != "connected":
        print("Cause: " + doctor.cause(f))
    if f["where"]["kind"]:
        print(place.words(f["where"]["kind"], store.dir))


def main() -> None:
    a = argparse.ArgumentParser(prog="pip-codex", description="Connects your own Codex to Pip on your phone")
    a.add_argument("what", choices=["connect", "run", "status", "doctor", "repair", "forget", "autostart", "carry", "tools", "version", "serve", "selftest"])
    a.add_argument("text", nargs="?", help="for carry: what 'pip-codex carry' printed on the other computer, or a file holding it")
    a.add_argument("--folder", type=Path, default=Path.home() / "Pip", help="where Codex may write without asking (default: ~/Pip)")
    a.add_argument("--relay", default=HOME); a.add_argument("--data", type=Path, default=DATA, help=argparse.SUPPRESS)
    a.add_argument("--no-update", action="store_true", help="never fetch newer versions of pip-codex by itself")
    a.add_argument("--once", action="store_true", help="connect: run only as long as this command runs; install nothing")
    a.add_argument("--again", action="store_true", help="connect: make a new link although a phone is connected; it replaces that connection")
    a.add_argument("--name", help="what the phone calls this computer")
    a.add_argument("--kept", default="", help=argparse.SUPPRESS)
    o = a.parse_args(); store = Store(o.data); o.relay = o.relay.rstrip("/")
    if o.what == "tools":
        return tools.serve(o.data)
    if o.what == "version":
        print(renew.VERSION); return
    if o.what == "selftest":
        from . import bridge  # noqa: F401  everything a bridge needs loads
        print("ok"); return
    if o.name is not None:
        store._write("computer.json", {"name": " ".join(o.name.split())[:40]})
    store.name = str((store._read("computer.json") or {}).get("name") or os.environ.get("PIP_COMPUTER_NAME") or "")
    if sys.stderr is None:  # pythonw on Windows has nowhere to write
        store.dir.mkdir(parents=True, exist_ok=True); logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", filename=str(store.dir / "pip-codex.log"))
    else:
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", stream=sys.stderr)
    o.work = o.folder.expanduser().resolve()
    if o.what == "connect":
        connect(store, o)
    elif o.what == "run":
        keep(store, o)
    elif o.what == "serve":
        serve(store, o.work, not o.no_update)
    elif o.what == "status":
        print(doctor.state(doctor.facts(store)))
    elif o.what == "doctor":
        print(doctor.report(doctor.facts(store)))
    elif o.what == "repair":
        repair(store, o)
    elif o.what == "forget":
        from .bridge import forget
        forget(store); print("Disconnected.")
    elif o.what == "autostart":
        if not store.device():
            print("No phone is connected yet; it starts anyway and waits for one.")
        settle(store, o)
    elif o.what == "carry":
        if o.text:
            print("Carried over: " + (", ".join(doctor.carry_in(store, o.text)) or "nothing"))
        else:
            print(doctor.carry_out(store))
