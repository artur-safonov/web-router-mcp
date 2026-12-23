from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

import httpx

from .config import Settings

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0
DETACHED_PROCESS = 0x00000008 if os.name == "nt" else 0
DOCKER_DESKTOP_EXE = Path(
    os.environ.get("DOCKER_DESKTOP_EXE") or r"C:\Program Files\Docker\Docker\Docker Desktop.exe"
)
HEALTH_PATHS = {"searxng": "/healthz", "crawl4ai": "/health"}
CONTAINERS = {"searxng": "web-router-searxng", "crawl4ai": "web-router-crawl4ai"}


def docker_exe() -> str:
    found = shutil.which("docker")
    if found:
        return found
    if os.name == "nt":
        return r"C:\Program Files\Docker\Docker\resources\bin\docker.exe"
    return "docker"


def _run(args: list[str], timeout: float = 60) -> tuple[int, str]:
    try:
        p = subprocess.run(
            args,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            creationflags=CREATE_NO_WINDOW,
        )
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except (OSError, subprocess.TimeoutExpired) as e:
        return -1, f"{type(e).__name__}: {e}"


def engine_up() -> bool:
    rc, _ = _run([docker_exe(), "info", "--format", "{{.ServerVersion}}"], timeout=25)
    return rc == 0


def start_docker_desktop() -> str:
    """Best effort start of the Docker engine on Windows, macOS and Linux (Docker Desktop or systemd)."""
    if os.name == "nt" and DOCKER_DESKTOP_EXE.exists():
        try:
            subprocess.Popen(
                [str(DOCKER_DESKTOP_EXE)],
                creationflags=CREATE_NO_WINDOW | DETACHED_PROCESS,
                close_fds=True,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return "launched Docker Desktop"
        except OSError as e:
            return f"failed to launch Docker Desktop: {e}"
    if sys.platform == "darwin":
        rc, out = _run(["open", "-a", "Docker"], timeout=30)
        return f"open -a Docker rc={rc} {out.strip()[:200]}"
    rc, out = _run([docker_exe(), "desktop", "start"], timeout=180)
    if rc != 0 and sys.platform.startswith("linux") and shutil.which("systemctl"):
        rc2, out2 = _run(["systemctl", "--user", "start", "docker-desktop"], timeout=60)
        return f"docker desktop start rc={rc}; systemctl --user start docker-desktop rc={rc2} {out2.strip()[:200]}"
    return f"docker desktop start rc={rc} {out.strip()[:200]}"


def compose_args(s: Settings) -> list[str]:
    return [
        docker_exe(),
        "compose",
        "--project-directory",
        str(s.compose_file.parent),
        "-f",
        str(s.compose_file),
        "--env-file",
        str(s.env_file),
    ]


def service_url(s: Settings, name: str) -> str:
    return s.searxng_url if name == "searxng" else s.crawl4ai_url


def health(s: Settings, timeout: float = 5) -> dict[str, bool]:
    out = {}
    for name, path in HEALTH_PATHS.items():
        try:
            r = httpx.get(service_url(s, name) + path, timeout=timeout)
            out[name] = r.status_code == 200
        except httpx.HTTPError:
            out[name] = False
    return out


@contextmanager
def file_lock(path: Path, timeout: float) -> Iterator[bool]:
    """Cross-process lock so parallel Codex sessions do not heal the stack at the same time."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fh = open(path, "a+b")
    acquired = False
    deadline = time.time() + timeout
    try:
        while True:
            try:
                if os.name == "nt":
                    import msvcrt

                    fh.seek(0)
                    msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                acquired = True
                break
            except OSError:
                if time.time() > deadline:
                    break
                time.sleep(1)
        yield acquired
    finally:
        if acquired:
            try:
                if os.name == "nt":
                    import msvcrt

                    fh.seek(0)
                    msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
        fh.close()


def ensure_stack(s: Settings, wait_seconds: int = 150, reason: str = "") -> dict[str, Any]:
    """Make SearXNG and Crawl4AI reachable: start Docker, compose up, restart dead containers."""
    report: dict[str, Any] = {"reason": reason, "actions": []}
    if not s.heal_enabled:
        report.update(ok=False, error="self-heal disabled (WEB_ROUTER_HEAL_ENABLED=0)")
        return report
    with file_lock(s.data_dir / "ensure.lock", timeout=wait_seconds + 60) as acquired:
        if not acquired:
            report["actions"].append("lock timeout")
        h = health(s)
        if all(h.values()):
            report.update(ok=True, health=h)
            return report

        if not engine_up():
            report["actions"].append(start_docker_desktop())
            deadline = time.time() + wait_seconds
            while time.time() < deadline and not engine_up():
                time.sleep(3)
            if not engine_up():
                report.update(ok=False, health=h, error="docker engine did not start")
                return report
            report["actions"].append("docker engine up")

        rc, out = _run(compose_args(s) + ["up", "-d", "--remove-orphans"], timeout=600)
        report["actions"].append(f"compose up rc={rc}")
        if rc != 0:
            report["compose_output"] = out[-800:]

        start = time.time()
        restarted = False
        while True:
            h = health(s)
            if all(h.values()):
                break
            elapsed = time.time() - start
            if not restarted and elapsed > 60:
                for name, ok in h.items():
                    if not ok:
                        rc2, _ = _run([docker_exe(), "restart", CONTAINERS[name]], timeout=120)
                        report["actions"].append(f"restart {name} rc={rc2}")
                restarted = True
            if elapsed > max(90, min(wait_seconds, 180)):
                break
            time.sleep(3)
        report.update(ok=all(h.values()), health=h)
        return report

