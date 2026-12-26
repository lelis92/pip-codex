"""Staying connected: the parts that need nothing, then the bridge against the real relay (PIP_RELAY, a local `wrangler dev`) and a stand-in codex."""
import asyncio, json, os, signal, subprocess, sys, time, types
from pathlib import Path
import pytest
from pip_codex import autostart, compat, doctor, naming, place, plainly, steady
from pip_codex.store import Store

LIVE_RELAY = os.environ.get("PIP_RELAY", "").startswith("http://127.0.0.1") and not compat.WINDOWS
posix = pytest.mark.skipif(compat.WINDOWS, reason="the Linux and macOS half")


# ---- Windows, Linux and macOS differences, tested anywhere
def test_data_folder(tmp_path):
    assert compat.data_dir({}, tmp_path, windows=False) == tmp_path / ".local/share/pip-codex"
    assert compat.data_dir({"XDG_DATA_HOME": str(tmp_path / "x")}, tmp_path, windows=False) == tmp_path / "x/pip-codex"
    assert compat.data_dir({"LOCALAPPDATA": str(tmp_path / "L")}, tmp_path, windows=True) == tmp_path / "L/pip-codex"
    (tmp_path / ".local/share/pip-codex").mkdir(parents=True)  # a folder from before stays where it is
    assert compat.data_dir({"LOCALAPPDATA": str(tmp_path / "L")}, tmp_path, windows=True) == tmp_path / ".local/share/pip-codex"


def test_lock_without_fcntl(tmp_path, monkeypatch):
    held = set()
    def locking(fd, mode, n):
        key = os.fstat(fd).st_ino
        if key in held:
            raise OSError("locked")
        held.add(key)
    monkeypatch.setitem(sys.modules, "msvcrt", types.SimpleNamespace(locking=locking, LK_NBLCK=2))
    a = compat.lock(tmp_path / "lock", windows=True); b = compat.lock(tmp_path / "lock", windows=True)
    assert a and b is None
    if compat.WINDOWS:
        return
    one, two = compat.lock(tmp_path / "l2", windows=False), compat.lock(tmp_path / "l2", windows=False)
    assert one and two is None and compat.held(tmp_path / "l2")
    one.close(); assert not compat.held(tmp_path / "l2")


def test_windows_commands(tmp_path):
    w = {"codex.cmd": r"C:\npm\codex.cmd", "codex": r"C:\npm\codex"}
    assert compat.codex(w.get, windows=True) == [r"C:\npm\codex.cmd"]
    assert compat.codex((w | {"codex.exe": r"C:\bin\codex.exe"}).get, windows=True) == [r"C:\bin\codex.exe"]
    assert compat.codex({}.get, windows=True) == []
    assert compat.script(Path("venv"), "pip-codex", windows=True) == Path("venv/Scripts/pip-codex.exe")
    assert compat.script(Path("venv"), "python", windows=False) == Path("venv/bin/python")
    (tmp_path / "python.exe").touch(); (tmp_path / "pythonw.exe").touch()
    assert compat.quiet_python(str(tmp_path / "python.exe"), windows=True).endswith("pythonw.exe")


def test_proxy_for_websockets():
    """aiohttp alone looks only for wss_proxy; cloud containers set https_proxy."""
    assert compat.proxy("wss://relay.example/v1/x", {"https_proxy": "http://p:3128"}) == "http://p:3128"
    assert compat.proxy("wss://relay.example/v1/x", {"HTTPS_PROXY": "http://P:1"}) == "http://P:1"
    assert compat.proxy("wss://relay.example/v1/x", {"wss_proxy": "http://w:1", "https_proxy": "http://p:1"}) == "http://w:1"
    assert compat.proxy("ws://relay.example/v1/x", {"http_proxy": "http://h:1", "https_proxy": "http://p:1"}) == "http://h:1"
    assert compat.proxy("wss://relay.example/v1/x", {"https_proxy": "http://p:1", "no_proxy": "example,localhost"}) is None
    assert compat.proxy("wss://relay.example/v1/x", {"https_proxy": "http://p:1", "NO_PROXY": ".example"}) is None
    assert compat.proxy("wss://relay.example/v1/x", {}) is None


# ---- where it runs, and what it is called
def test_where(tmp_path):
    assert place.where({}, tmp_path, "thinkpad")["kind"] == ""
    assert place.where({}, tmp_path, "0a1b2c3d4e5f")["kind"] == ""  # a name alone proves nothing
    (tmp_path / ".dockerenv").touch()
    assert place.where({}, tmp_path, "0a1b2c3d4e5f")["kind"] == "container"
    assert place.where({"https_proxy": "http://proxy:8080"}, tmp_path, "a0b1c2d3e4f5")["kind"] == "cloud"
    assert "own computer" in place.words("cloud", tmp_path) and "restart policy" in place.words("container", tmp_path)


def test_never_a_container_id_as_name(monkeypatch):
    monkeypatch.setattr(naming, "_model", lambda: ""); monkeypatch.setattr(naming.socket, "gethostname", lambda: "0a1b2c3d4e5f")
    assert naming.computer("", "Codex") == "your computer" and naming.computer("Anna's laptop", "Codex") == "Anna's laptop, Codex"
    monkeypatch.setattr(naming.socket, "gethostname", lambda: "workbench")
    assert naming.computer("", "Codex") == "workbench, Codex"
    assert naming.JUNK.match("Standard PC (Q35 + ICH9, 2009)") and naming.JUNK.match("Google Compute Engine")


def test_signed_out_is_said_plainly():
    e = "Your access token could not be refreshed because you have since logged out or signed in to another account. Please sign in again."
    assert "signed in" in plainly.trouble(e)
    from pip_codex.bridge import SIGNED_OUT
    assert SIGNED_OUT.search(e) and not SIGNED_OUT.search("stream disconnected before completion")


# ---- the keeper's pieces
def test_pauses_grow_and_settle():
    p = steady.Pause(1, 300, 600); waits = [p.next(1) for _ in range(12)]
    assert waits[0] < 1.3 and 200 < waits[-1] <= 360 and all(b >= a * .6 for a, b in zip(waits, waits[1:]))
    assert p.next(700) < 1.3  # after a good run, short again


def test_diary_stays_short(tmp_path):
    for i in range(400):
        steady.note(tmp_path, "line lost", f"reason {i} " + "x" * 40)
    assert (tmp_path / steady.EVENTS).stat().st_size < 13_000 and steady.diary(tmp_path, 10)[-1]["why"].startswith("reason 399")
    assert len(steady.diary(tmp_path, 10)) == 10 and set(steady.diary(tmp_path)[0]) == {"at", "what", "why"}
    steady.note(tmp_path / "missing" / "deep", "x")  # a folder that cannot be written loses the line, nothing more


def test_logind_sleep_line():
    from pip_codex.bridge import sleeping
    assert sleeping("/org/freedesktop/login1: org.freedesktop.login1.Manager.PrepareForSleep (true,)")
    assert not sleeping("/org/freedesktop/login1: org.freedesktop.login1.Manager.PrepareForSleep (false,)")


# ---- starting with the computer
def test_unit_restarts_always(tmp_path):
    u = autostart.unit(["/x/python", "-m", "pip_codex", "run", "--folder", "/home/a/100% Pip", "--kept", "systemd"], {"PATH": "/usr/bin", "CODEX_HOME": "/h/.codex"})
    assert "Restart=always" in u and "StartLimitIntervalSec=0" in u and '"/home/a/100%% Pip"' in u and 'Environment="CODEX_HOME=/h/.codex"' in u


@posix
def test_no_user_systemd_falls_back(tmp_path, monkeypatch):
    calls, started = [], []
    def run(cmd, **k):
        calls.append(cmd[2:]); return subprocess.CompletedProcess(cmd, 1, "", "Failed to connect to user scope bus via local transport: $DBUS_SESSION_BUS_ADDRESS and $XDG_RUNTIME_DIR not defined")
    monkeypatch.setattr(compat, "detached", lambda cmd, log=None, **k: started.append(cmd))
    monkeypatch.setattr(autostart.platform, "system", lambda: "Linux")
    how, why = autostart.install(Path("/py"), ["--folder", "/f"], tmp_path, "Linux", run, tmp_path)
    assert how == "detached" and "no systemd of its own" in why and started and started[0][-2:] == ["--kept", "detached"]
    assert autostart.desktop_path(tmp_path).exists() and not autostart.unit_path(tmp_path).exists()


@posix
def test_autostart_twice(tmp_path, monkeypatch):
    calls = []; active = {"v": "inactive"}
    def run(cmd, **k):
        calls.append(cmd[2:]); return subprocess.CompletedProcess(cmd, 0, active["v"] if cmd[2] == "is-active" else "", "")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    assert autostart.install(Path("/py"), ["--folder", "/f"], tmp_path, "Linux", run, tmp_path) == ("systemd", "")
    assert ["restart", "pip-codex"] in calls; calls.clear(); active["v"] = "active"
    assert autostart.install(Path("/py"), ["--folder", "/f"], tmp_path, "Linux", run, tmp_path) == ("systemd", "")
    assert ["restart", "pip-codex"] not in calls and ["enable", "pip-codex"] in calls  # nothing changed, nothing restarted


@posix
def test_bus_is_found(tmp_path, monkeypatch):
    run = Path(f"/run/user/{os.getuid()}")
    env = autostart._bus({"PATH": "/usr/bin"})
    if (run / "bus").exists():
        assert env["DBUS_SESSION_BUS_ADDRESS"] == f"unix:path={run}/bus"


# ---- the six states, and carrying Pip to another computer
def facts(**k):
    return {"paired": {"phone": "Pixel", "relay": "r"}, "running": True, "alive": {"line": {"state": "connected", "since": 0}, "codex": ""}, "codex": (True, ""), "relay": "",
            "where": {"kind": "", "why": []}, "starts": "systemd", "others": [], "diary": []} | k


def test_states():
    assert "No phone" in doctor.state(facts(paired=None))
    assert "not running" in doctor.state(facts(running=False, alive={}))
    assert "no sign of life" in doctor.state(facts(alive={}))
    assert "codex login" in doctor.state(facts(alive={"line": {"state": "connected"}, "codex": "signed out"}))
    assert "can't reach the relay" in doctor.state(facts(alive={"line": {"state": "trying", "why": "x"}}, relay="URLError: no"))
    assert "no line" in doctor.state(facts(alive={"line": {"state": "trying", "why": "no answer"}}))
    assert doctor.state(facts()).startswith("Connected to Pixel")
    assert "cloud container" in doctor.cause(facts(where={"kind": "cloud", "why": []}, running=False))
    assert "ended with that session" in doctor.cause(facts(running=False, starts=""))
    assert "older copy" in doctor.cause(facts(alive={})) and "codex login" in doctor.cause(facts(alive={"line": {}, "codex": "signed out"}))


def test_pairing_written_after_the_invitation_is_taken(tmp_path):
    """connect must not say 'Nobody connected' in the moment between taking the invitation and writing the pairing down."""
    import threading
    from pip_codex import cli
    s = Store(tmp_path); s.save_invite({"secret": "x", "relay": "r", "at": time.time()}); assert s.claim_invite()
    threading.Timer(1.0, lambda: s.save_device({"secret": "y", "relay": "r", "phone": "Pixel", "at": 0})).start()
    assert cli._paired(s, None)["phone"] == "Pixel"


def test_carry(tmp_path):
    a, b = Store(tmp_path / "a"), Store(tmp_path / "b")
    a.save_device({"secret": "s", "relay": "r", "phone": "p", "at": 0}); a.follow("Send Nora the photos"); a.save_prefs({"temper": "dry"}); (a.dir / "SOUL.md").write_text("# Pip\nCalls her Anna.")
    text = doctor.carry_out(a); assert "secret" not in text and text.startswith("pip-carry-1:")
    got = doctor.carry_in(b, text)
    assert set(got) == {"SOUL.md", "watch.json", "prefs.json"} and b.device() is None and "Nora" in b.watch()["items"][0]["text"] and b.prefs()["temper"] == "dry"


# ---- the bridge against the real relay
@pytest.fixture
def world(tmp_path, monkeypatch):
    import harness
    monkeypatch.setenv("PIP_CODEX_BEAT", "1"); monkeypatch.setenv("HOME", str(tmp_path))
    ctl = harness.fake_codex(tmp_path)
    yield types.SimpleNamespace(h=harness, ctl=ctl, tmp=tmp_path, store=Store(tmp_path / "data"))


def run_bridge(w, fn, **env):
    from pip_codex import bridge
    async def go():
        br = bridge.Bridge(w.store, w.tmp / "work", renews=False); job = asyncio.create_task(br.run()); ph = None
        try:
            ph = await w.h.Phone.pair(w.store); await ph.put({"k": "app", "v": 999}); await ph.get("host")
            await fn(br, ph)
        finally:
            job.cancel(); await asyncio.gather(job, return_exceptions=True)
            if ph:
                await ph.close()
    asyncio.run(go())


@pytest.mark.skipif(not LIVE_RELAY, reason="needs a local relay: PIP_RELAY=http://127.0.0.1:<port>")
def test_one_part_failing_leaves_the_rest(world, monkeypatch):
    from pip_codex import tools
    def broken(store):
        raise KeyError("a reminder without a time")
    monkeypatch.setattr(tools, "reminders", broken)
    async def fn(br, ph):
        assert "hello" in (await ph.ask("hello"))["text"]
        await asyncio.sleep(16)  # the clock looks every 15 seconds and fails each time
        assert "still" in (await ph.ask("still there?"))["text"]
        assert any("clock: KeyError" in e["why"] for e in steady.diary(br.data))
    run_bridge(world, fn)


@pytest.mark.skipif(not LIVE_RELAY, reason="needs a local relay")
def test_codex_dies_signs_out_and_hangs(world, monkeypatch):
    from pip_codex import bridge
    monkeypatch.setattr(bridge, "STUCK", 3.0)
    async def fn(br, ph):
        assert "one" in (await ph.ask("one"))["text"]
        os.kill(int((world.tmp / "app-server.pid").read_text()), signal.SIGKILL); await asyncio.sleep(.5)
        assert "two" in (await ph.ask("two"))["text"]  # Codex started again by itself
        world.h.steer(world.ctl, turn="signed_out"); await ph.put({"k": "say", "text": "three"})
        b = await ph.get("say", lambda b: "signed in" in b["text"]); assert "access token" not in b["text"]
        assert steady.read(br.data, steady.ALIVE)["codex"] == "signed out" and steady.diary(br.data, 3, ("codex signed out",))
        world.h.steer(world.ctl, turn="ok"); assert "four" in (await ph.ask("four"))["text"]; await asyncio.sleep(1.5)
        assert steady.read(br.data, steady.ALIVE)["codex"] == ""
        world.h.steer(world.ctl, turn="hang"); await ph.put({"k": "say", "text": "five"})
        await ph.get("say", lambda b: "tangled" in b["text"] or "reach" in b["text"] or "again" in b["text"], 90)
        world.h.steer(world.ctl, turn="ok"); assert "six" in (await ph.ask("six"))["text"]
    run_bridge(world, fn)


@pytest.mark.skipif(not LIVE_RELAY, reason="needs a local relay")
def test_a_new_invitation_keeps_the_line(world, monkeypatch):
    """0.4.3 closed a working line every two seconds while an invitation waited."""
    from pip_codex import relay, store as st
    async def fn(br, ph):
        n = len(ph.peers); await asyncio.to_thread(relay.invite, world.store, world.h.URL); assert world.store.invite()
        await asyncio.sleep(8)
        assert not [p for p in ph.peers[n:] if p.get("on") is False], "the line was dropped while an invitation waited"
        assert "yes" in (await ph.ask("yes"))["text"]
        monkeypatch.setattr(st, "INVITE_SECONDS", 1); await asyncio.sleep(3)
        assert not (world.store.dir / "invite.json").exists(), "an old invitation is cleaned up"
    run_bridge(world, fn)


@pytest.mark.skipif(not LIVE_RELAY, reason="needs a local relay")
def test_goodbye_and_better_name(world, monkeypatch):
    monkeypatch.setattr(naming, "_model", lambda: ""); monkeypatch.setattr(naming.socket, "gethostname", lambda: "a0b1c2d3e4f5")
    async def fn(br, ph):
        assert ph.host == "your computer"
        world.store.name = "Anna's laptop"; ph2 = ph
        br.drop = "test"; await br.ws.close()  # the next connection carries the better name
        assert (await ph2.get("host", lambda b: b["name"].startswith("Anna"), 20))["name"] == "Anna's laptop, Codex"
        await asyncio.sleep(1); n = len(ph.peers); br.go("sleep"); await asyncio.sleep(2)
        assert (await ph.get("bye"))["why"] == "sleep" and any(p.get("on") is False for p in ph.peers[n:])
    run_bridge(world, fn)


@pytest.mark.skipif(not LIVE_RELAY, reason="needs a local relay")
def test_through_the_proxy_only(world, monkeypatch):
    """Like a cloud container: the relay's name is known only to the proxy, and the environment says http(s)_proxy, not ws(s)_proxy."""
    import urllib.request
    from urllib.parse import urlsplit
    from pip_codex import bridge, relay
    u = urlsplit(world.h.URL); prox = world.h.Proxy({"relay.pip.test": (u.hostname, u.port)}); hidden = f"http://relay.pip.test:{u.port}"
    async def go():
        port = await prox.start()
        for k in ("no_proxy", "NO_PROXY", "ws_proxy", "wss_proxy"):
            monkeypatch.delenv(k, raising=False)
        monkeypatch.setenv("http_proxy", f"http://127.0.0.1:{port}"); urllib.request._opener = None
        br = bridge.Bridge(world.store, world.tmp / "work", renews=False); job = asyncio.create_task(br.run()); ph = None
        try:
            link = await asyncio.to_thread(relay.invite, world.store, hidden)
            ph = await pair_direct(world, link, u)  # the phone is elsewhere and goes straight to the relay
            for _ in range(30):
                if br.line["state"] == "connected":
                    break
                await asyncio.sleep(.5)
            assert any(s.startswith("GET relay.pip.test") for s in prox.seen) and br.line["state"] == "connected", (prox.seen, br.line)
            await ph.put({"k": "app", "v": 999}); await ph.put({"k": "say", "text": "through the proxy"})
            assert "through the proxy" in (await ph.get("say", lambda b: "proxy" in b["text"]))["text"]
        finally:
            job.cancel(); await asyncio.gather(job, return_exceptions=True); urllib.request._opener = None
            if ph:
                await ph.close()
    asyncio.run(go())


async def pair_direct(world, link, u):
    """The phone's half of pairing, straight to the relay."""
    from pip_codex import seal
    secret = seal.unb64(link.split("#")[1]); url = f"http://{u.hostname}:{u.port}"
    door = world.h.Phone(secret, url); key, pub = seal.keypair(); await door.put({"k": "hello", "key": pub, "phone": "Test phone"})
    for _ in range(60):
        for i in (await door.call("pull")).get("items", []):
            raw = seal.unb64(i["c"]); b = json.loads(door.rx.decrypt(raw[:12], raw[12:], i["id"].encode()))
            if b.get("k") == "welcome":
                ph = world.h.Phone(seal.agree(key, b["key"], secret), url); await ph.open(); return ph
        await asyncio.sleep(.5)
    raise AssertionError("no welcome")
