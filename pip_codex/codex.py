"""Talks to the Codex installed on this computer over its app-server. Codex keeps its own sign-in; nothing here ever sees it."""
import asyncio, json, logging, time
from . import compat

log = logging.getLogger(__name__)


class CodexError(Exception):
    pass


class Codex:
    def __init__(self, note, ask) -> None:
        self.note, self.ask = note, ask  # what to do with news, and with questions that need an answer
        self.proc: asyncio.subprocess.Process | None = None
        self.waiting: dict[int, asyncio.Future] = {}; self.n = 0; self.jobs: set[asyncio.Task] = set(); self.heard = time.monotonic()

    @property
    def alive(self) -> bool:
        return self.proc is not None and self.proc.returncode is None

    async def start(self) -> None:
        cmd = compat.codex()
        if not cmd:
            raise CodexError("Codex is not installed on this computer, or not on the PATH")
        self.proc = await asyncio.create_subprocess_exec(*cmd, "app-server", stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL, limit=64 * 1024 * 1024, creationflags=compat.NO_WINDOW)
        self.heard = time.monotonic()
        self._keep(self._read(self.proc))
        await self.call("initialize", {"clientInfo": {"name": "pip_codex", "title": "Pip", "version": "0.1.0"}}, 60)
        await self._write({"method": "initialized"})

    async def stop(self) -> None:
        if self.alive and compat.WINDOWS:
            compat.kill_tree(self.proc.pid); await self.proc.wait()
        elif self.alive:
            self.proc.terminate()
            try:
                await asyncio.wait_for(self.proc.wait(), 5)
            except asyncio.TimeoutError:
                self.proc.kill()

    def _keep(self, coro) -> None:
        t = asyncio.create_task(coro); self.jobs.add(t); t.add_done_callback(self.jobs.discard)

    async def _write(self, m: dict) -> None:
        if not self.alive:
            raise CodexError("Codex has stopped")
        self.proc.stdin.write((json.dumps(m) + "\n").encode()); await self.proc.stdin.drain()

    async def call(self, method: str, params: dict, timeout: float = 120) -> dict:
        self.n += 1; n = self.n; f = self.waiting[n] = asyncio.get_running_loop().create_future()
        try:
            await self._write({"id": n, "method": method, "params": params})
            return await asyncio.wait_for(f, timeout)
        except asyncio.TimeoutError:
            raise CodexError(f"Codex did not answer {method}") from None
        finally:
            self.waiting.pop(n, None)

    async def _answer(self, m: dict) -> None:
        try:
            out = {"id": m["id"], "result": await self.ask(m["method"], m.get("params") or {})}
        except NotImplementedError:
            out = {"id": m["id"], "error": {"code": -32601, "message": "Pip cannot answer this"}}
        except Exception:
            log.exception("could not answer %s", m["method"]); out = {"id": m["id"], "error": {"code": -32000, "message": "Pip could not get an answer"}}
        try:
            await self._write(out)
        except (CodexError, OSError):
            pass

    async def _read(self, proc) -> None:
        try:
            while line := await proc.stdout.readline():
                self.heard = time.monotonic()
                try:
                    m = json.loads(line)
                except ValueError:
                    continue
                if "method" in m and "id" in m:
                    self._keep(self._answer(m))
                elif "method" in m:
                    try:
                        await self.note(m["method"], m.get("params") or {})
                    except Exception:
                        log.exception("could not handle %s", m["method"])
                elif (f := self.waiting.get(m.get("id"))) and not f.done():
                    f.set_exception(CodexError(str(m["error"].get("message", "error"))[:300])) if "error" in m else f.set_result(m.get("result") or {})
        finally:
            await proc.wait()
            for f in self.waiting.values():
                if not f.done():
                    f.set_exception(CodexError("Codex has stopped"))
            await self.note("stopped", {})
