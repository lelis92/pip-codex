"""Keeps the bridge up. A small keeper process starts the bridge, starts it again after a crash or a hang with growing pauses,
and steps aside for a newer version. It also keeps a short diary of why the bridge stopped or lost its line, never what was said."""
import json, logging, os, random, shutil, signal, subprocess, sys, threading, time
from pathlib import Path
from . import compat

log = logging.getLogger(__name__)
EVENTS, ALIVE, NEXT, BYE, HANDOVER, KEEPER = "events.jsonl", "alive.json", "next.json", "bye.json", "handover", "keeper.json"
UPDATE = 75  # the bridge's exit code when a newer version is ready
HUNG = float(os.environ.get("PIP_CODEX_HUNG") or 240)  # seconds without a sign of life before a bridge counts as stuck
SERVICES = ("systemd", "launchd", "windows")  # started by the computer itself


def rank(kept: str) -> int:
    """A copy that lasts longer takes over from one that lasts less: started by hand, then on its own, then by the computer."""
    return 2 if kept in SERVICES else 1 if kept == "detached" else 0


def note(folder: Path, what: str, why: str = "") -> None:
    """One line in the diary. Kept short; a full disk only loses the line."""
    p = Path(folder) / EVENTS
    try:
        with open(p, "a", encoding="utf-8") as f:
            f.write(json.dumps({"at": time.strftime("%Y-%m-%d %H:%M:%S"), "what": what, "why": str(why)[:160]}) + "\n")
        if p.stat().st_size > 12_000:
            lines = p.read_text(encoding="utf-8").splitlines()[-40:]; p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    except OSError:
        pass


def diary(folder: Path, n: int = 10, kinds: tuple = ()) -> list[dict]:
    try:
        lines = (Path(folder) / EVENTS).read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out = []
    for line in lines:
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if not kinds or e.get("what") in kinds:
            out.append(e)
    return out[-n:]


def read(folder: Path, name: str) -> dict:
    try:
        return json.loads((Path(folder) / name).read_text())
    except (OSError, ValueError):
        return {}


def write(folder: Path, name: str, d: dict) -> None:
    try:
        tmp = Path(folder) / f".{name}.{os.getpid()}"; tmp.write_text(json.dumps(d)); os.replace(tmp, Path(folder) / name)
    except OSError:
        pass


class Pause:
    """Growing pauses between tries, back to short ones once something has worked for a while."""
    def __init__(self, first: float = 1.0, most: float = 300.0, calm: float = 600.0) -> None:
        self.first, self.most, self.calm, self.n = first, most, calm, 0

    def next(self, ran: float) -> float:
        self.n = 0 if ran > self.calm else self.n + 1
        return min(self.most, self.first * 2 ** max(0, self.n - 1)) * random.uniform(.8, 1.2)


class Keeper:
    """The process that whatever starts Pip actually starts. It holds the lock, so there is one per data folder."""
    def __init__(self, data: Path, args: list[str], kept: str = "", out=None) -> None:
        self.data, self.args, self.kept, self.out = Path(data), args, kept, out or (lambda s: None)
        self.stop = threading.Event(); self.why = "off"; self.child: subprocess.Popen | None = None; self.lock = None

    def take_lock(self, wait: bool = True) -> bool:
        """A copy started by the computer waits for one started by hand, and asks it to step aside."""
        asked = False
        while not self.stop.is_set():
            if (f := compat.lock(self.data / "lock")):
                self.lock = f; write(self.data, KEEPER, {"pid": os.getpid(), "kept": self.kept, "since": time.time(), "exe": sys.executable})
                (self.data / HANDOVER).unlink(missing_ok=True); return True
            if not wait:
                return False
            if not asked and rank(self.kept) > rank(read(self.data, KEEPER).get("kept", "")):
                asked = True; self.out("Another copy of Pip is running; asking it to make room.")
                try:
                    (self.data / HANDOVER).write_text(str(rank(self.kept)))
                except OSError:
                    pass
            self.stop.wait(2)
        return False

    def signals(self) -> None:
        def down(*_):
            self.why = "off"; self.stop.set()
        for s in ("SIGTERM", "SIGINT", "SIGBREAK"):
            if hasattr(signal, s):
                try:
                    signal.signal(getattr(signal, s), down)
                except ValueError:  # not the main thread
                    pass
        if hasattr(signal, "SIGHUP"):
            signal.signal(signal.SIGHUP, signal.SIG_IGN)  # the terminal that started it may close; Pip stays

    def command(self) -> list[str]:
        return [sys.executable, "-m", "pip_codex", "serve", *self.args]

    def run(self) -> list[str]:
        """Runs until told to stop. Returns the command of a newer version when one is ready, else nothing."""
        note(self.data, "started", f"kept by {self.kept or 'the command that started it'}")
        pause = Pause(2.0)
        while not self.stop.is_set():
            began = time.monotonic()
            env = dict(os.environ, PIP_CODEX_KEPT=self.kept or "session", PIP_CODEX_KEEPER=str(os.getpid()))
            try:
                self.child = subprocess.Popen(self.command(), stdin=subprocess.DEVNULL, env=env, creationflags=compat.NO_WINDOW, start_new_session=not compat.WINDOWS)
            except OSError as e:
                note(self.data, "crashed", f"could not start: {e}"); self.stop.wait(pause.next(0)); continue
            code = self.watch()
            self.sweep()
            ran = time.monotonic() - began
            if self.stop.is_set():
                break
            if code == UPDATE and (nxt := read(self.data, NEXT).get("cmd")):
                (self.data / NEXT).unlink(missing_ok=True); note(self.data, "stopped", "update"); return nxt
            if code == 0:
                ran = 0  # it ended by itself without being asked; try again, patiently
            note(self.data, "crashed", f"exit code {code}" if code is not None else "stuck, stopped by the keeper")
            wait = pause.next(ran); log.warning("Pip stopped (exit %s); starting it again in %.0f s", code, wait); self.stop.wait(wait)
        note(self.data, "stopped", self.why)
        return []

    def watch(self) -> int | None:
        """Wait for the bridge to end. Stops it when asked to, or when it shows no sign of life for HUNG seconds."""
        seen, at, tick = None, time.monotonic(), time.monotonic()
        while True:
            code = self.child.poll()
            if code is not None:
                return code
            if self.stop.is_set() or self.asked():
                if not self.stop.is_set():
                    self.why = "handover"; self.stop.set()
                self.end(self.why); return None
            now = time.monotonic()
            if now - tick > 30:  # the computer slept; give the bridge time to wake up too
                at = now
            tick = now
            try:
                m = (self.data / ALIVE).stat().st_mtime
            except OSError:
                m = None
            if m != seen:
                seen, at = m, now
            elif now - at > HUNG:
                log.warning("Pip shows no sign of life; starting it again"); self.end("stuck", 5); return None
            time.sleep(1)

    def sweep(self) -> None:
        """Whatever the bridge started and left behind (Codex, helpers) goes with it."""
        if self.child and not compat.WINDOWS:
            try:
                os.killpg(self.child.pid, signal.SIGKILL)
            except OSError:
                pass

    def asked(self) -> bool:
        try:
            return int((self.data / HANDOVER).read_text() or 0) > rank(self.kept)
        except (OSError, ValueError):
            return False

    def end(self, why: str, patience: float = 15) -> None:
        """Ask the bridge to stop and say why to the phone; force it after a while."""
        c = self.child
        if not c or c.poll() is not None:
            return
        write(self.data, BYE, {"pid": c.pid, "why": why})
        if not compat.WINDOWS:
            c.terminate()
        try:
            c.wait(patience)
        except subprocess.TimeoutExpired:
            compat.kill_tree(c.pid); c.wait()


def replace(cmd: list[str], args: list[str]) -> None:
    """Make room for a newer version. On Linux and macOS it takes this process's place, so whatever started Pip need not know."""
    full = [*cmd, "run", *args]
    sys.stdout and sys.stdout.flush(); sys.stderr and sys.stderr.flush()
    if compat.WINDOWS:
        compat.detached(full); return
    os.execvp(shutil.which(full[0]) or full[0], full)
