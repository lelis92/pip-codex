"""Where this runs: on the person's own computer, or somewhere that does not last, such as a container or a cloud task."""
import os, re, socket
from pathlib import Path

HEX = re.compile(r"^[0-9a-f]{12}([0-9a-f]{52})?$")  # the name Docker and its kin give a container
CLOUD_ENV = ("KUBERNETES_SERVICE_HOST", "CODESPACES", "GITPOD_WORKSPACE_ID", "CLOUD_SHELL", "CODEX_CLOUD", "CODEX_ENV")


def _read(p: Path) -> str:
    try:
        return p.read_text(errors="replace")
    except OSError:
        return ""


def where(env=os.environ, root: Path = Path("/"), host: str | None = None) -> dict:
    """{"kind": "" | "container" | "cloud", "why": [what gave it away]}."""
    host = socket.gethostname() if host is None else host; why = []
    if (root / ".dockerenv").exists():
        why.append("/.dockerenv")
    if (root / "run/.containerenv").exists():
        why.append("/run/.containerenv")
    if m := re.search(r"docker|kubepods|containerd|libpod|lxc|garden", _read(root / "proc/1/cgroup")):
        why.append("cgroup " + m.group(0))
    if env.get("container"):
        why.append("container=" + env["container"][:20])
    cloud = [k for k in CLOUD_ENV if env.get(k)]
    if HEX.match(host):
        why.append(f"host name {host}")
    if not why and not cloud:
        return {"kind": "", "why": []}
    # a container on the person's own computer usually has no proxy in between; cloud tasks reach the internet through one
    proxied = any(env.get(k) for k in ("https_proxy", "HTTPS_PROXY", "http_proxy", "HTTP_PROXY"))
    kind = "cloud" if cloud or (why and proxied) else "container" if len(why) > 1 or not HEX.match(host) else ""
    return {"kind": kind, "why": why + cloud + (["a proxy for the internet"] if proxied and why else [])}


def words(kind: str, data: Path) -> str:
    """What the agent should hear, in plain words."""
    if kind == "cloud":
        return ("Pip for Codex is running in a cloud container (for example Codex Cloud), not on this person's computer. "
                "Such a container is stopped and replaced from time to time, and then the phone can no longer reach it. It cannot stay connected there. "
                "Set it up on the person's own computer instead: ask the Codex app or the codex command on that computer to connect Pip. "
                "A new link opened on the phone replaces this connection.")
    if kind == "container":
        return ("Pip for Codex is running inside a container, not on the computer itself. When the container stops or is replaced, Pip goes quiet. "
                "Best: run it on the computer itself. To keep it here, three things keep it alive: a restart policy for the container "
                "(docker update --restart unless-stopped <container>), the data folder " + str(data) + " on a volume so the pairing survives a new container, "
                "and 'pip-codex run' as the container's command, or started with setsid so it outlives the shell that started it.")
    return ""
