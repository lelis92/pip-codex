"""What the steady tests share: a stand-in codex on the PATH, a phone that holds a websocket like the app does, and a small proxy."""
import asyncio, json, os, stat, sys
from pathlib import Path
import aiohttp
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from pip_codex import relay, seal

URL = os.environ.get("PIP_RELAY", "http://127.0.0.1:8977")
HERE = Path(__file__).parent


def fake_codex(folder: Path, **ctl) -> Path:
    """Puts a codex that answers by itself first on the PATH. Returns its steering file."""
    b = folder / "bin"; b.mkdir(parents=True, exist_ok=True); c = folder / "codex.json"; c.write_text(json.dumps({"login": 0, "turn": "ok"} | ctl))
    exe = b / "codex"; exe.write_text(f"#!/bin/sh\nFAKE_CODEX={c} exec {sys.executable} {HERE / 'fake_codex.py'} \"$@\"\n"); exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    os.environ["PATH"] = f"{b}{os.pathsep}{os.environ['PATH']}"
    return c


def steer(c: Path, **ctl) -> None:
    c.write_text(json.dumps(json.loads(c.read_text()) | ctl))


class Phone:
    """Pairs like the app and holds a websocket: it sees the relay's peer frames as well as sealed messages."""
    def __init__(self, secret: bytes, url: str = URL) -> None:
        self.url = url; self.ch = seal.Channel(secret); self.tok = seal.derive(secret, "phone token").hex()
        self.tx, self.rx = AESGCM(seal.derive(secret, "phone to agent")), AESGCM(seal.derive(secret, "agent to phone"))
        self.got: list[dict] = []; self.peers: list[dict] = []; self.ws = None; self.task = None; self.s = None

    @staticmethod
    async def pair(store, url: str = URL) -> "Phone":
        link = await asyncio.to_thread(relay.invite, store, url); secret = seal.unb64(link.split("#")[1])
        door = Phone(secret, url); key, pub = seal.keypair(); await door.put({"k": "hello", "key": pub, "phone": "Test phone"})
        for _ in range(60):
            for i in (await door.call("pull")).get("items", []):
                raw = seal.unb64(i["c"]); b = json.loads(door.rx.decrypt(raw[:12], raw[12:], i["id"].encode()))
                if b.get("k") == "welcome":
                    ph = Phone(seal.agree(key, b["key"], secret), url); ph.host = b.get("host"); await ph.open(); return ph
            await asyncio.sleep(.5)
        raise AssertionError("no welcome")

    async def call(self, act: str, body: dict | None = None, ack: int = 0) -> dict:
        async with aiohttp.ClientSession() as s, s.post(f"{self.url}/v1/{self.ch.room}/{act}?role=phone&ack={ack}", json=body or {}, headers={"authorization": "Bearer " + self.tok}) as r:
            return await r.json()

    async def put(self, body: dict) -> None:
        mid = os.urandom(16).hex(); n = os.urandom(12)
        await self.call("put", {"id": mid, "c": seal.b64(n + self.tx.encrypt(n, json.dumps(body).encode(), mid.encode()))})

    async def open(self) -> None:
        self.s = aiohttp.ClientSession()
        self.ws = await self.s.ws_connect(f"{self.url.replace('http', 'ws', 1)}/v1/{self.ch.room}?role=phone", headers={"authorization": "Bearer " + self.tok})
        self.task = asyncio.create_task(self._read())

    async def _read(self) -> None:
        async for m in self.ws:
            f = json.loads(m.data)
            if f.get("t") == "peer":
                self.peers.append(f)
            elif f.get("t") == "msg":
                raw = seal.unb64(f["c"]); self.got.append(json.loads(self.rx.decrypt(raw[:12], raw[12:], f["id"].encode())))
                await self.ws.send_str(json.dumps({"t": "ack", "n": f["n"]}))

    async def get(self, k: str, when=lambda b: True, wait: float = 30) -> dict:
        end = asyncio.get_running_loop().time() + wait
        while asyncio.get_running_loop().time() < end:
            for b in self.got:
                if b.get("k") == k and when(b):
                    self.got.remove(b); return b
            await asyncio.sleep(.1)
        raise AssertionError(f"never got {k}; have {[b.get('k') for b in self.got]}")

    async def ask(self, text: str, wait: float = 30) -> dict:
        await self.put({"k": "say", "text": text})
        return await self.get("say", lambda b: text[-40:] in b.get("text", ""), wait)

    async def close(self) -> None:
        if self.ws:
            await self.ws.close()
        if self.task:
            self.task.cancel()
        if self.s:
            await self.s.close()


class Proxy:
    """A plain HTTP proxy that knows names nobody else does, like the proxy of a cloud container. It can also go dead, as a network does."""
    def __init__(self, names: dict[str, tuple[str, int]]) -> None:
        self.names, self.seen, self.dead, self.conns = names, [], False, set()

    async def start(self) -> int:
        self.server = await asyncio.start_server(self._one, "127.0.0.1", 0)
        return self.server.sockets[0].getsockname()[1]

    async def _one(self, r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
        self.conns.add(w)
        try:
            head = await r.readuntil(b"\r\n\r\n")
            line, rest = head.split(b"\r\n", 1); method, target, ver = line.decode().split(" ")
            if method == "CONNECT":
                host, port = target.rsplit(":", 1)
            else:
                from urllib.parse import urlsplit
                u = urlsplit(target); host, port = u.hostname, u.port or 80; line = f"{method} {u.path or '/'}{'?' + u.query if u.query else ''} {ver}".encode()
            self.seen.append(f"{method} {host}")
            to = self.names.get(host, (host, int(port)))
            ur, uw = await asyncio.open_connection(*to); self.conns.add(uw)
            if method == "CONNECT":
                w.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
            else:
                uw.write(line + b"\r\n" + rest)
            await asyncio.gather(self._pipe(r, uw), self._pipe(ur, w))
        except (OSError, ValueError, asyncio.IncompleteReadError):
            pass
        finally:
            w.close()

    async def _pipe(self, r, w) -> None:
        try:
            while data := await r.read(65536):
                while self.dead:  # a dead network: nothing goes through, and nothing says so
                    await asyncio.sleep(.2)
                w.write(data); await w.drain()
        except OSError:
            pass
        finally:
            w.close()

    def drop(self) -> None:
        self.dead = True

    def back(self) -> None:
        self.dead = False
        for w in list(self.conns):  # connections from before are gone after a network change
            w.close()
        self.conns.clear()
