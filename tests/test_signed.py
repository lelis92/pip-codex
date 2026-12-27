"""The bridge's updater takes only signed versions, checks what it fetched before anything of it runs, and says so calmly."""
import asyncio, logging, os, subprocess
from pathlib import Path
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from pip_codex import doctor, renew, signed

GIT = ["git", "-c", "user.email=t@example.org", "-c", "user.name=t", "-c", "init.defaultBranch=main", "-c", "commit.gpgsign=false"]
KEY, OTHER = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
PUB = signed.b64(KEY.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw))


def repo(path: Path, files: dict) -> str:
    path.mkdir(parents=True, exist_ok=True)
    if not (path / ".git").exists():
        subprocess.run([*GIT, "init", "-q", str(path)], check=True)
    for k, v in files.items():
        (path / k).parent.mkdir(parents=True, exist_ok=True); (path / k).write_text(v)
    subprocess.run([*GIT, "add", "-A"], cwd=path, check=True); subprocess.run([*GIT, "commit", "-qm", "c"], cwd=path, check=True)
    return subprocess.run(["git", "rev-parse", "HEAD"], cwd=path, check=True, capture_output=True, text=True).stdout.strip()


def statement(src: Path, sha: str, key=KEY, **k) -> dict:
    f = {"v": 1, "half": "codex", "name": "pip-codex", "version": "9.0.0", "commit": sha, "files": signed.digest_git(src, sha),
         "installed": signed.digest_git(src, sha, "pip_codex/"), "made": "2026-12-27T00:00:00Z", "sequence": 3} | k
    return signed.make(f, key)


def test_statements_from_the_relay(tmp_path, monkeypatch):
    monkeypatch.setattr(signed, "KEYS", (PUB,))
    sha = repo(tmp_path / "src", {"pyproject.toml": "x", "pip_codex/a.py": "1"})
    served = {"blob": statement(tmp_path / "src", sha)}
    monkeypatch.setattr(signed, "get", lambda url, timeout=20: served["blob"] if url.endswith("/signed/codex.json") else None)
    st = renew.statement("http://relay/", tmp_path)
    assert st["commit"] == sha and signed.seen(tmp_path / renew.LEDGER, "codex") == 3
    served["blob"] = statement(tmp_path / "src", sha, sequence=2)
    with pytest.raises(signed.Refused, match="older"):
        renew.statement("http://relay", tmp_path)
    served["blob"] = statement(tmp_path / "src", sha, key=OTHER, sequence=4)
    with pytest.raises(signed.Refused, match="not signed"):
        renew.statement("http://relay", tmp_path)
    served["blob"] = None
    assert renew.statement("http://relay", tmp_path) is None


def test_what_is_fetched_is_checked_before_uv_builds_it(tmp_path, monkeypatch):
    sha = repo(tmp_path / "src", {"pyproject.toml": "x", "pip_codex/a.py": "1"})
    monkeypatch.setattr(renew, "SOURCE", "git+" + (tmp_path / "src").as_uri())
    st = signed.read(statement(tmp_path / "src", sha), "codex", (PUB,))
    renew.check_source(st, tmp_path)  # the right files
    with pytest.raises(signed.Refused, match="not the signed ones"):
        renew.check_source(st | {"files": "0" * 64}, tmp_path)
    assert not list(tmp_path.glob("pip-signed-*")), "the fetched copy is cleaned up"
    env = tmp_path / "env"; pkg = env / "lib" / "python3.12" / "site-packages" / "pip_codex"; pkg.mkdir(parents=True); (pkg / "a.py").write_text("1")
    renew.check_installed(env, st)
    (pkg / "__pycache__").mkdir(); (pkg / "__pycache__" / "a.pyc").write_bytes(b"x"); renew.check_installed(env, st)
    (pkg / "b.py").write_text("planted")
    with pytest.raises(signed.Refused, match="installed files"):
        renew.check_installed(env, st)
    win = tmp_path / "win" / "Lib" / "site-packages" / "pip_codex"; win.mkdir(parents=True); (win / "a.py").write_text("1")
    renew.check_installed(tmp_path / "win", st)


def test_trouble_is_one_calm_line_and_doctor_explains(tmp_path, caplog):
    caplog.set_level(logging.WARNING)
    with caplog.at_level(logging.WARNING):
        for _ in range(5):
            renew.refused(tmp_path, "the fetched files are not the signed ones", "9.0.0")
    assert len(caplog.records) == 1 and caplog.records[0].getMessage() == "an update to 9.0.0 was not taken: the fetched files are not the signed ones. This version stays."
    f = {"way": "tool", "update": renew.told(tmp_path), "unsigned": ""}
    assert doctor.updates(f) == ("Updates: version 9.0.0 was offered but not taken, because the fetched files are not the signed ones. This version keeps running"
                                 " and tries again in a few hours; nothing needs doing unless it lasts after the next release.")
    assert "does not check out (the release statement is not signed" in doctor.updates(f | {"unsigned": "the release statement is not signed by the maintainer's key"})
    renew.note(tmp_path, refused="", offered="9.0.0", version="9.0.0", commit="c" * 40)
    assert doctor.updates({"way": "tool", "update": renew.told(tmp_path)}).startswith("Updates: only versions signed by the maintainer; 9.0.0 came in on ")
    assert doctor.updates({"way": "", "update": {}}) == "Updates: by hand, since this copy was not installed with uv."
    ro = tmp_path / "ro"; ro.mkdir(); ro.chmod(0o500)
    try:
        renew.refused(ro, "x")  # a read-only disk: no note, no crash (on Windows the folder simply stays writable)
    finally:
        ro.chmod(0o700)


def test_room_is_checked_before_uv_empties_the_old_copy(tmp_path):
    assert renew._room([tmp_path], 1) == ""
    assert renew._room([tmp_path], 1 << 62) == "the disk is nearly full"
    if os.name == "nt":
        return  # read-only folders are not a thing there
    ro = tmp_path / "ro"; ro.mkdir(); ro.chmod(0o500)
    try:
        assert renew._room([ro / "pip-codex"], 1) == "its folder is read-only"
    finally:
        ro.chmod(0o700)


def test_nothing_is_fetched_without_uv(tmp_path, monkeypatch):
    monkeypatch.setattr(renew, "way", lambda: "")
    st = {"version": "9.0.0", "commit": "a" * 40}
    assert asyncio.run(renew.fetch(st, tmp_path)) == [] and not (tmp_path / "update").exists()
