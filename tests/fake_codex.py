#!/usr/bin/env python3
"""A stand-in for the codex program: 'codex login status' and 'codex app-server', steered by a small JSON file (FAKE_CODEX).
  {"login": 0, "turn": "ok" | "signed_out" | "hang" | "crash"}
It writes its process id to app-server.pid next to that file, so tests can kill it."""
import json, os, sys, threading, uuid
from pathlib import Path

CTL = Path(os.environ["FAKE_CODEX"])
OUT = "Your access token could not be refreshed because you have since logged out or signed in to another account. Please sign in again."


def ctl() -> dict:
    try:
        return json.loads(CTL.read_text())
    except (OSError, ValueError):
        return {}


def send(m: dict) -> None:
    sys.stdout.write(json.dumps(m) + "\n"); sys.stdout.flush()


def turn(thread: str, tid: str, text: str, how: str) -> None:
    if how == "hang":
        return
    if how == "signed_out":
        send({"method": "turn/completed", "params": {"threadId": thread, "turn": {"id": tid, "status": "failed", "error": {"message": OUT}}}}); return
    iid = "msg_" + uuid.uuid4().hex[:8]; say = "[[happy]] You said: " + text[-200:]
    send({"method": "item/started", "params": {"threadId": thread, "item": {"type": "agentMessage", "id": iid}}})
    send({"method": "item/completed", "params": {"threadId": thread, "item": {"type": "agentMessage", "id": iid, "text": say}}})
    send({"method": "turn/completed", "params": {"threadId": thread, "turn": {"id": tid, "status": "completed"}}})


def app_server() -> None:
    (CTL.parent / "app-server.pid").write_text(str(os.getpid()))
    for line in sys.stdin:
        try:
            m = json.loads(line)
        except ValueError:
            continue
        method, i, p = m.get("method"), m.get("id"), m.get("params") or {}
        if i is None:
            continue
        if method in ("thread/start", "thread/resume"):
            send({"id": i, "result": {"thread": {"id": p.get("threadId") or "th_" + uuid.uuid4().hex[:8]}}})
        elif method == "turn/start":
            how = ctl().get("turn", "ok")
            if how == "crash":
                os._exit(3)
            tid = "tu_" + uuid.uuid4().hex[:8]; send({"id": i, "result": {"turn": {"id": tid}}})
            text = " ".join(x.get("text", "") for x in p.get("input", []) if x.get("type") == "text")
            threading.Timer(.1, turn, (p["threadId"], tid, text, how)).start()
        else:
            send({"id": i, "result": {}})


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:2] == ["login", "status"]:
        c = ctl().get("login", 0); print("Logged in using ChatGPT" if not c else "Not logged in"); sys.exit(c)
    if a[:1] == ["app-server"]:
        app_server(); sys.exit(0)
    print("fake codex: " + " ".join(a)); sys.exit(0)
