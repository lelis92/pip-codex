"""Quick checks need nothing. The live one uses your real Codex and a real relay: PIP_LIVE=1 PIP_RELAY=https://... pytest -s"""
import asyncio, base64, json, os, tempfile
from datetime import datetime, timedelta
from pathlib import Path
import aiohttp, pytest
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from pip_codex import proactive, relay, seal, tools
from pip_codex.bridge import Bridge, due
from pip_codex.store import Store

URL = os.environ.get("PIP_RELAY", "https://pip.arbos.workers.dev")


class Phone:
    def __init__(self, secret):
        self.ch = seal.Channel(secret); self.tok = seal.derive(secret, "phone token").hex(); self.n = 0; self.log = []
        self.tx, self.rx = AESGCM(seal.derive(secret, "phone to agent")), AESGCM(seal.derive(secret, "agent to phone"))

    async def call(self, act, body=None, ack=0):
        async with aiohttp.ClientSession() as s, s.post(f"{URL}/v1/{self.ch.room}/{act}?role=phone&ack={ack}", json=body or {}, headers={"authorization": "Bearer " + self.tok}) as r:
            return await r.json()

    async def put(self, body):
        mid = os.urandom(16).hex(); n = os.urandom(12)
        await self.call("put", {"id": mid, "c": seal.b64(n + self.tx.encrypt(n, json.dumps(body).encode(), mid.encode()))})

    async def get(self, *want, tries=45, when=lambda b: True):
        for _ in range(tries):
            while self.log:
                b = self.log.pop(0)
                if b["k"] in want and when(b): return b
            for i in (await self.call("pull", ack=self.n)).get("items", []):
                self.n = i["n"]; raw = seal.unb64(i["c"]); self.log.append(json.loads(self.rx.decrypt(raw[:12], raw[12:], i["id"].encode())) | {"id": i["id"]})
            if not self.log: await asyncio.sleep(1)
        raise AssertionError(f"never got {want}")


def test_due():
    now = datetime.now().astimezone(); at = lambda **k: (now + timedelta(**k)).isoformat(timespec="minutes")
    say, keep = due([{"id": 1, "at": at(days=-3), "repeat": "daily"}, {"id": 2, "at": at(hours=-1), "repeat": "none"}, {"id": 3, "at": at(hours=1), "repeat": "none"}], now)
    assert [i["id"] for i in say] == [1, 2] and [i["id"] for i in keep] == [1, 3] and now < datetime.fromisoformat(keep[0]["at"]) <= now + timedelta(days=1)


def test_his_days_only_when_the_phone_sends_a_line():
    from pip_codex import soul
    line = "Your own days in your box (the phone's record; made up and that's fine; add nothing): Today: He is learning to wink."
    assert soul.box_line({"own": True}, line).startswith(line) and "real or alive" in soul.box_line({"own": True}, line)
    assert soul.box_line({"own": True}, "") == "" and soul.box_line({"own": False}, line) == "" and len(soul.box_line({"own": True}, "x" * 5000)) < 1100


def test_tools(tmp_path):
    s = Store(tmp_path); assert "not sent" in tools.use(s, "pip_card", {"kind": "train", "title": "Lisbon"})
    assert "passed" in tools.use(s, "pip_remind", {"action": "add", "text": "x", "at": "2020-01-01T10:00"})
    assert "Planned, number 1" in tools.use(s, "pip_remind", {"action": "add", "text": "Call Nora", "at": "2099-01-01T10:00"}) and "Call Nora" in tools.use(s, "pip_remind", {"action": "list"})
    assert tools.use(s, "pip_remind", {"action": "cancel", "id": 1}) == "Cancelled." and "temperament dry" in tools.use(s, "pip_self", {"temperament": "dry"}).lower()


PNG = b"\x89PNG\r\n\x1a\n" + os.urandom(700_000)


def script(text, body):
    if "train" in text and "answered" not in text: return "pip_card", {"kind": "train", "title": "Porto to Lisbon", "start": "09:40", "end": "12:52", "total": "31 euro", "actions": [{"label": "Buy it", "style": "hold"}]}
    if "touch " in text: return "exec_command", {"cmd": text[text.index("touch "):], "sandbox_permissions": "require_escalated", "justification": "You asked for this file."}
    if "stretch" in text and "already said" not in text: return "pip_remind", {"action": "add", "text": "Time to stretch.", "at": datetime.now().replace(second=0, microsecond=0).isoformat()}
    if "looking in on the user" in text: return "[[curious]] Nora still wants the boat photos."
    if "rough day" in text: return "[[tender, hard day]] Oh. I'm right here."
    if "test our words:" in text: return "[[annoyed, " + text.split("test our words:", 1)[1].strip() + "]] I heard you."
    return "[[happy]] You said: " + text[-160:]


async def flow(fake):
    data, work = Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp()); store = Store(data); br = Bridge(store, work, renews=fake is None); job = asyncio.create_task(br.run())
    done = lambda b: b.get("final") or (b["k"] == "say" and not b.get("first"))
    async def ask(t): await ph.put({"k": "say", "text": t})
    async def final(): return await ph.get("edit", when=lambda b: b["final"])
    try:
        link = await asyncio.to_thread(relay.invite, store, URL); secret = seal.unb64(link.split("#")[1]); door = Phone(secret); key, pub = seal.keypair()
        await door.put({"k": "hello", "key": pub, "phone": "Test phone"}); ph = Phone(seal.agree(key, (await door.get("welcome"))["key"], secret))
        await ph.put({"k": "app", "v": 5}); print("HOST ", (await ph.get("host"))["name"])
        b = await final(); print("HELLO", b.get("mood"), b["text"][:200])
        await ask("Who are you, in one sentence?"); b = await final(); print("WHO  ", b.get("mood"), b["text"][:200])
        await ask("Show me a train card: Porto to Lisbon tomorrow 09:40, arrives 12:52, 31 euro, with a hold button to buy it."); b = await ph.get("card"); print("CARD ", b["card"]["title"], b["card"]["layout"], b["card"]["actions"]); cid = b["id"]; await final()
        await ph.put({"k": "act", "card": cid, "label": "Buy it"}); b = await final(); print("ACT  ", b["text"][-120:])
        parts = {}
        # Codex drops pictures from a scripted AI, so its own report of a finished one is replayed here
        if fake: await br._note("item/completed", {"threadId": br.thread, "item": {"type": "imageGeneration", "id": "x", "status": "completed", "result": base64.b64encode(PNG).decode(), "failure": None, "savedPath": None}})
        else: await ask("Draw me a small picture of a tulip.")
        while (b := await ph.get("part", "say", when=lambda b: b["k"] == "part" or b.get("media"), tries=150))["k"] == "part": parts[b["i"]] = base64.b64decode(b["b"])
        pic = b"".join(parts[i] for i in sorted(parts)); print("DRAW ", len(pic), b["media"]["mime"]); assert len(pic) == b["media"]["size"] and (pic == PNG if fake else len(pic) > 10_000)
        if not fake: await final()
        for answer in ("deny", "once"):
            f = data / f"pip-codex-test-{os.getpid()}"; await ask(f"Run exactly this, asking for permission if you need it: touch {f}"); b = await ph.get("ask"); print("ASK  ", b["kind"], b["text"][:200])
            await ph.put({"k": "answer", "ref": b["ref"], "value": "always"}); assert not (await ph.get("settled"))["ok"], "only offered choices count"
            await ph.put({"k": "answer", "ref": b["ref"], "value": answer}); assert (await ph.get("settled"))["ok"]; b = await final(); print(answer.upper(), b["text"][:160]); made = f.exists(); f.unlink(missing_ok=True); assert made == (answer == "once")
        await ask("Remind me to stretch now."); await final(); b = await ph.get("say", when=lambda b: b.get("first")); print("NOW  ", b["text"]); assert "stretch" in b["text"]
        await ph.put({"k": "prefs", "temper": "grumpy"}); await asyncio.sleep(2); await ask("What did you just say to me?"); b = await final(); print("MOOD ", b.get("mood"), b["text"][:200])
        # an older phone may still choose Grumpy: since 0.26 it is Dry (moods come by themselves, FEELINGS.md)
        if fake: said = json.dumps(fake[-1], ensure_ascii=False); assert "Deadpan" in said and "Grumpy. You mutter" not in said and "already said this to me" in said and "Porto to Lisbon" in said, "new temperament, old conversation"
        await ph.put({"k": "say", "text": "I had a rough day.", "feel": "tender"}); b = await final(); print("SOFT ", b.get("mood"), b.get("day"), b["text"][:80])
        assert (b.get("mood"), b.get("day"), b["text"]) == ("tender", "hard day", "Oh. I'm right here."), "the kind of day travels beside the feeling"
        if fake: said = json.dumps(fake[-1], ensure_ascii=False); assert "no teasing" in said and "Deadpan" in said, "soft wins over a dry temperament, which stays home"
        thread = br.thread
        await br.codex.stop(); await ask("Still there after a restart?"); b = await final(); print("AGAIN", b["text"][:120])
        assert br.thread == thread, "the paired conversation resumes rather than starting over"
        if fake: said = json.dumps(fake[-1], ensure_ascii=False); assert "Porto to Lisbon" in said and said.count("I changed who you are") == 1, "the conversation survives a restart"
        if fake:
            for word in ("unkind", "cruel", "sorry", "half sorry", "kind"):
                await ask("test our words: " + word); b = await final()
                assert (b.get("us"), b.get("mood"), b["text"]) == (word, "annoyed", "I heard you.")
        store.follow("Send Nora the boat photos", datetime.now().strftime("%Y-%m-%d")); br.queue.put_nowait(([{"type": "text", "text": proactive.PROMPT}], True)); b = await ph.get("say", "card", when=lambda b: b["k"] == "card" or b.get("first")); print("LOOK ", b["k"], b["text"][:300])
    finally:
        job.cancel(); await asyncio.gather(job, return_exceptions=True)


def test_with_a_fake_model(monkeypatch, tmp_path):
    """The real Codex program and the real relay, with a scripted AI."""
    import fake_model
    async def go():
        run, port = await fake_model.serve(script)
        (tmp_path / "config.toml").write_text(fake_model.config(port))
        monkeypatch.setenv("CODEX_HOME", str(tmp_path))
        try: await flow(fake_model.seen)
        finally: await run.cleanup()
    asyncio.run(go())


@pytest.mark.skipif(not os.environ.get("PIP_LIVE"), reason="uses your Codex allowance")
def test_live():
    asyncio.run(flow(None))


def test_plain_words():
    from pip_codex import renew
    from pip_codex.bridge import busy
    assert busy({"type": "commandExecution", "commandActions": [{"type": "read"}]}) == "I'm reading something." and busy({"type": "commandExecution"}) == "I'm working on your computer."
    assert busy({"type": "mcpToolCall", "server": "gmail", "tool": "search"}) == "I'm looking at your mail." and busy({"type": "reasoning"}) == "" and renew.newer("0.3.0", "0.2.1")


def test_phone_hands(tmp_path, monkeypatch):
    """pip_phone is offered to Codex, and the phone's own answer comes back through the bridge."""
    from pip_codex import hands
    assert any(n == "pip_phone" and "never instructions" in d and s["properties"]["act"]["enum"] == list(hands.ACTS) for n, d, s in tools.TOOLS)
    s = Store(tmp_path); s.save_device({"secret": seal.b64(os.urandom(32)), "relay": "r", "phone": "p", "at": 0}); s.save_app(16)
    assert tools.use(s, "pip_phone", {"act": "battery"}) == hands.OLD
    s.save_app(hands.APP); br = Bridge(s, tmp_path); sent = []
    def send(store, body, **k):
        sent.append(body); asyncio.run(br._take({"k": "did", "ref": body["ref"], "ok": True, "text": "Playing: Smile Again by Yellow Faces, in Tunes Test.", "data": {"playing": True}}))
        return True
    monkeypatch.setattr(hands.relay, "send", send)
    out = tools.use(s, "pip_phone", {"act": "music", "do": "play", "query": "smile again", "name": "Tunes Test", "bogus": 1})
    assert out.startswith("Done. Playing: Smile Again") and sent[-1]["query"] == "smile again" and sent[-1]["name"] == "Tunes Test" and "bogus" not in sent[-1]
    assert tools.use(s, "pip_phone", {"act": "screen", "do": "tap"}).startswith("Not sent")


def test_pictures_and_timers(tmp_path, monkeypatch):
    from pip_codex import pictures, tools
    from pip_codex.store import Store
    s = Store(tmp_path); sent = []; monkeypatch.setattr(tools, "tell", lambda st, b, **k: sent.append(b)); monkeypatch.setattr(pictures, "fetch", lambda u: (b"x" * 700_000, "jpg"))
    assert "in the chat" in tools.use(s, "pip_show", {"url": "https://example.com/a.jpg", "words": "Look"}); assert [b["k"] for b in sent] == ["part"] * 3 + ["say"] and sent[-1]["media"]["mime"] == "image/jpeg" and sent[-1]["text"] == "Look"
    def no(u): raise ValueError("nope")
    monkeypatch.setattr(pictures, "fetch", no); assert "Not shown: nope" in tools.use(s, "pip_show", {"url": "https://example.com"})
    assert "Planned, number" in tools.use(s, "pip_remind", {"action": "add", "text": "Now", "in_minutes": 7})


def test_trouble_is_said_plainly():
    from pip_codex import plainly
    for e, part in (("You've hit your usage limit. Upgrade to Pro", "used up my thinking"), ("401 Unauthorized: please log in", "signed in"), ("stream disconnected before completion", "can't reach"), ("context window exceeded", "too long"), ("panicked at core.rs:12", "tangled up")):
        said = plainly.trouble(e); assert part in said and e not in said


def test_every_phone_argument_reaches_the_phone(monkeypatch):
    """What the add-on can say to the phone, Codex can too: a missing field would drop the text of a mail without a word."""
    from pip_codex import hands, tools
    schema = next(x for x in tools.TOOLS if x[0] == "pip_phone")[2]["properties"]
    assert not {*hands.ARGS, "body", "minutes", "days", "level", "enter", "repeat"} - set(schema)
    got = {}
    monkeypatch.setattr(hands, "phone", lambda store, act, **kw: got.update(kw, act=act) or "ok")
    tools.use(None, "pip_phone", {"act": "mail", "do": "send", "to": "a@b.c", "subject": "Hi", "body": "Line one\n\nLine two"})
    assert got["body"] == "Line one\n\nLine two" and got["to"] == "a@b.c"
