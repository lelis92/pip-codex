"""The real app-server, without a model request or anyone's Codex configuration."""
import asyncio
import shutil

import pytest

from pip_codex.bridge import Bridge
from pip_codex.store import Store


@pytest.mark.skipif(not shutil.which("codex"), reason="needs the Codex program")
def test_pip_tools_are_loaded_for_each_thread(monkeypatch, tmp_path):
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex"))
    (tmp_path / "codex").mkdir()
    import fake_model
    (tmp_path / "codex" / "config.toml").write_text(fake_model.config(1))
    async def go():
        work = tmp_path / "work with spaces"; work.mkdir()
        br = Bridge(Store(tmp_path / "data with spaces"), work, renews=False)
        try:
            await br._ready()
            status = await br.codex.call("mcpServerStatus/list", {"threadId": br.thread})
            pip = next((s for s in status["data"] if s["name"] == "pip"), None)
            assert pip is not None, "Pip's MCP server was not loaded"
            assert not pip.get("toolsError"), pip.get("toolsError")
            assert {"pip_card", "pip_remind", "pip_self", "pip_phone"} <= pip["tools"].keys()
            # No turn was sent, so Codex may discard this empty thread; tools must reload either way.
            await br.codex.stop()
            await br._ready()
            status = await br.codex.call("mcpServerStatus/list", {"threadId": br.thread})
            assert any("pip_card" in s["tools"] for s in status["data"])
        finally:
            await br.codex.stop()
    asyncio.run(go())
