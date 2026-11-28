"""`newsroom desk`: the whole desk from one command.

It starts the web app (installing and building it when needed), waits until it answers, opens it
in the browser, and runs the desk API in the foreground. Ctrl-C stops both. The CLI stays for
scripts and power users; this is the front door for everyone else.
"""

import contextlib
import os
import shutil
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Protocol

WEB_DIR = Path(__file__).resolve().parents[3] / "web"
# An origin the desk API trusts (ADR 0031); the app itself listens on 127.0.0.1 only.
WEB_URL = "http://localhost:3210"
STARTUP_SECONDS = 90.0


class Process(Protocol):
    def poll(self) -> int | None: ...
    def terminate(self) -> None: ...
    def wait(self, timeout: float | None = None) -> int: ...
    def kill(self) -> None: ...


def run_step(command: Sequence[str], cwd: Path) -> int:
    """A setup step (install, build), its output shown as it runs."""
    return subprocess.run(list(command), cwd=cwd, check=False).returncode


def start_process(command: Sequence[str], cwd: Path, env: dict[str, str]) -> Process:
    # Its own process group, so stopping it also stops the server it spawns.
    return subprocess.Popen(list(command), cwd=cwd, env=env, start_new_session=os.name != "nt")


def stop_process(proc: Process) -> None:
    if proc.poll() is not None:
        return
    if os.name != "nt" and isinstance(proc, subprocess.Popen):
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except ProcessLookupError:
            return
    else:
        proc.terminate()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()


def wait_until_up(url: str, timeout: float, proc: Process) -> bool:
    """True once `url` answers; False if the process exits or time runs out first."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            return False
        try:
            with urllib.request.urlopen(url, timeout=2):
                return True
        except urllib.error.HTTPError:
            return True  # it answered
        except OSError:
            time.sleep(0.5)
    return False


def _newest(path: Path) -> float:
    if path.is_file():
        return path.stat().st_mtime
    return max((p.stat().st_mtime for p in path.rglob("*") if p.is_file()), default=0.0)


def build_is_stale(web: Path) -> bool:
    """No production build yet, or the source changed since (after a `git pull`, say)."""
    build = web / ".next" / "BUILD_ID"
    if not build.is_file():
        return True
    built = build.stat().st_mtime
    sources = [web / name for name in ("src", "public", "package.json", "next.config.ts")]
    return any(_newest(p) > built for p in sources if p.exists())


def run_desk(web: Path, *, dev: bool, open_browser: bool, serve: Callable[[], None]) -> int:
    """0 when stopped normally, 1 if the web app couldn't be set up or started."""
    if shutil.which("pnpm") is None:
        print(
            "newsroom desk needs Node 22+ and pnpm for the web app: https://pnpm.io/installation\n"
            "Without them, `uv run newsroom serve` runs the desk API alone.",
            file=sys.stderr,
        )
        return 1
    root = web.parents[1]
    if not (root / "node_modules").is_dir():
        print("installing the web app (first run only)…")
        if run_step(["pnpm", "install", "--frozen-lockfile"], root) != 0:
            print("pnpm install failed; see above.", file=sys.stderr)
            return 1
    if not dev and build_is_stale(web):
        print("building the web app (after a first run or an update; about a minute)…")
        if run_step(["pnpm", "run", "build"], web) != 0:
            print("the web app didn't build; see above.", file=sys.stderr)
            return 1

    proc = start_process(["pnpm", "run", "dev" if dev else "start"], web, dict(os.environ))
    try:
        if not wait_until_up(WEB_URL, STARTUP_SECONDS, proc):
            print(
                f"the web app didn't start on {WEB_URL}. If the port is in use, another program "
                "has it; stop that program and try again.",
                file=sys.stderr,
            )
            return 1
        print(f"the desk is open at {WEB_URL} (Ctrl-C stops it)")
        if open_browser:
            webbrowser.open(WEB_URL)
        with contextlib.suppress(KeyboardInterrupt):
            serve()
        return 0
    finally:
        stop_process(proc)
