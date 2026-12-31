"""A scripted stand-in for the AI, so the real Codex program can be exercised without using anyone's allowance."""
import json, uuid
from pathlib import Path
import pip_codex
from aiohttp import web

seen: list[dict] = []


def config(port: int) -> str:
    text = f'model = "fake"\nmodel_provider = "fake"\n[model_providers.fake]\nname = "fake"\nbase_url = "http://127.0.0.1:{port}/v1"\nwire_api = "responses"\n'
    source = Path(__file__).resolve().parents[1]
    if Path(pip_codex.__file__).resolve().parent.parent == source:
        # Codex sanitizes MCP's environment: a checkout's PYTHONPATH is not inherited.
        # Installed users don't need this. Give only the test MCP child access to this checkout.
        text += '\n[mcp_servers.pip.env]\nPYTHONPATH = ' + json.dumps(str(source)) + '\n'
    return text


def _tool(body: dict, name: str) -> dict:
    """Find a tool the way Codex offers it, whether plain or inside a namespace."""
    for t in body.get("tools", []):
        if t.get("name") == name or t.get("name", "").endswith("__" + name):
            return {"name": t["name"]}
        for u in t.get("tools", []) or []:
            if u.get("name") == name:
                return {"name": name, "namespace": t["name"]}
    raise KeyError(f"{name} not in {[t.get('name') or t.get('type') for t in body.get('tools', [])]}")


def decide(body: dict, script) -> list[dict]:
    last = body["input"][-1]
    if last.get("type") in ("function_call_output", "custom_tool_call_output"):
        return [_msg("[[calm]] Done. The tool said: " + json.dumps(last["output"])[:300])]
    users = [" ".join(c.get("text", "") for c in i["content"]) for i in body["input"] if i.get("role") == "user"]
    out = script(users[-1], body)
    if isinstance(out, str):
        return [_msg(out)]
    name, args = out
    return [{"type": "function_call", "id": "fc_" + uuid.uuid4().hex, "call_id": "call_" + uuid.uuid4().hex, "arguments": json.dumps(args)} | _tool(body, name)]


def _msg(text: str) -> dict:
    return {"type": "message", "role": "assistant", "id": "msg_" + uuid.uuid4().hex, "content": [{"type": "output_text", "text": text, "annotations": []}]}


async def serve(script) -> tuple[web.AppRunner, int]:
    async def responses(req):
        body = await req.json(); seen.append(body); r = web.StreamResponse(headers={"content-type": "text/event-stream"}); await r.prepare(req)
        async def ev(kind, **d): await r.write(f"event: {kind}\ndata: {json.dumps({'type': kind} | d)}\n\n".encode())
        rid = "resp_" + uuid.uuid4().hex; await ev("response.created", response={"id": rid})
        for n, item in enumerate(decide(body, script)):
            if item["type"] == "message":
                await ev("response.output_item.added", output_index=n, item=item | {"content": []}); text = item["content"][0]["text"]
                for k in range(0, len(text), 9): await ev("response.output_text.delta", item_id=item["id"], output_index=n, content_index=0, delta=text[k:k + 9])
            await ev("response.output_item.done", output_index=n, item=item)
        await ev("response.completed", response={"id": rid, "usage": {"input_tokens": 1, "output_tokens": 1, "total_tokens": 2, "input_tokens_details": {"cached_tokens": 0}, "output_tokens_details": {"reasoning_tokens": 0}}})
        return r
    app = web.Application(client_max_size=50_000_000); app.router.add_post("/v1/responses", responses); app.router.add_get("/v1/models", lambda r: web.json_response({"models": [], "data": []}))
    run = web.AppRunner(app); await run.setup(); site = web.TCPSite(run, "127.0.0.1", 0); await site.start()
    return run, site._server.sockets[0].getsockname()[1]
