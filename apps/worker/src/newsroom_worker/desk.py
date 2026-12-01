"""`newsroom desk`: the whole desk from one command.

It starts the web app (installing and building it when needed), waits until it answers, opens it
in the browser, and runs the desk API in the foreground. Ctrl-C stops both. The CLI stays for
scripts and power users; this is the front door for everyone else.
"""

import contextlib
import os
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path
from typing import Protocol

WEB_DIR = Path(__file__).resolve().parents[3] / "web"
API_PORT = 8210
WEB_PORT = 3210
# An origin the desk API trusts (ADR 0032); the app itself listens on 127.0.0.1 only.
WEB_URL = f"http://localhost:{WEB_PORT}"
API_HEALTH = f"http://127.0.0.1:{API_PORT}/api/health"
STARTUP_SECONDS = 90.0
# Files that change what `next build` produces, besides src/ and public/.
BUILD_INPUTS = ("package.json", "next.config.ts", "tsconfig.json", "postcss.config.mjs")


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


def port_in_use(port: int) -> bool:
    """Something already listens on this port, on 127.0.0.1 or as localhost over IPv6."""
    for family, host in ((socket.AF_INET, "127.0.0.1"), (socket.AF_INET6, "::1")):
        with socket.socket(family, socket.SOCK_STREAM) as probe:
            probe.settimeout(0.5)
            try:
                if probe.connect_ex((host, port)) == 0:
                    return True
            except OSError:
                continue  # no IPv6 here
    return False


def stop_process(proc: Process) -> None:
    if proc.poll() is not None:
        return
    if isinstance(proc, subprocess.Popen) and os.name == "nt":
        # pnpm is a wrapper on Windows too: end the whole tree, the Next server with it.
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], check=False,
                       capture_output=True)  # fmt: skip
    elif isinstance(proc, subprocess.Popen):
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


def in_background(task: Callable[[Process], None], proc: Process) -> None:
    threading.Thread(target=task, args=(proc,), daemon=True).start()


def open_when_ready(proc: Process) -> None:
    """Open the desk in the browser once the API answers; say so if it never does."""
    if api_is_up(API_HEALTH, STARTUP_SECONDS, proc):
        webbrowser.open(WEB_URL)
    else:
        print(f"the desk API didn't answer on {API_HEALTH}; see above.", file=sys.stderr)


def api_is_up(url: str, timeout: float, proc: Process) -> bool:
    """True once the API answers; False if the web app stops or time runs out first."""
    return wait_until_up(url, timeout, proc)


def _newest(path: Path) -> float:
    if path.is_file():
        return path.stat().st_mtime
    return max((p.stat().st_mtime for p in path.rglob("*") if p.is_file()), default=0.0)


def build_is_stale(web: Path) -> bool:
    """No production build yet, or something it's built from changed (after a `git pull`, say)."""
    build = web / ".next" / "BUILD_ID"
    if not build.is_file():
        return True
    built = build.stat().st_mtime
    inputs = [web / "src", web / "public", *(web / name for name in BUILD_INPUTS)]
    inputs += [*web.glob(".env*"), web.parents[1] / "pnpm-lock.yaml"]
    return any(_newest(p) > built for p in inputs if p.exists())


def install_is_stale(root: Path) -> bool:
    """Never installed, or the lockfile changed since the last install."""
    installed = root / "node_modules" / ".modules.yaml"
    lock = root / "pnpm-lock.yaml"
    if not installed.is_file():
        return True
    return lock.is_file() and lock.stat().st_mtime > installed.stat().st_mtime


@contextlib.contextmanager
def _stop_on_signals() -> Iterator[None]:
    """A closed terminal or a `kill` stops the desk like Ctrl-C, so the web app stops too."""

    def interrupt(signum: int, frame: object) -> None:
        raise KeyboardInterrupt

    signals = [getattr(signal, name) for name in ("SIGTERM", "SIGHUP") if hasattr(signal, name)]
    before = {sig: signal.signal(sig, interrupt) for sig in signals}
    try:
        yield
    finally:
        for sig, handler in before.items():
            signal.signal(sig, handler)


def run_desk(web: Path, *, dev: bool, open_browser: bool, serve: Callable[[], None]) -> int:
    """0 when stopped, 1 if the web app couldn't be set up or started, 130 on Ctrl-C in setup."""
    try:
        with _stop_on_signals():
            return _run_desk(web, dev=dev, open_browser=open_browser, serve=serve)
    except KeyboardInterrupt:
        return 130


def _run_desk(web: Path, *, dev: bool, open_browser: bool, serve: Callable[[], None]) -> int:
    if not (web / "package.json").is_file():
        print(
            f"no web app at {web}: newsroom desk runs from a clone of the repo "
            "(git clone, then uv sync). `uv run newsroom serve` runs the desk API alone.",
            file=sys.stderr,
        )
        return 1
    pnpm = shutil.which("pnpm")
    if pnpm is None:
        print(
            "newsroom desk needs Node 22+ and pnpm for the web app: https://pnpm.io/installation\n"
            "Without them, `uv run newsroom serve` runs the desk API alone.",
            file=sys.stderr,
        )
        return 1
    busy = [port for port in (WEB_PORT, API_PORT) if port_in_use(port)]
    if busy:
        ports = " and ".join(map(str, busy))
        taken = f"port {ports} is" if len(busy) == 1 else f"ports {ports} are"
        print(
            f"{taken} already in use by another program (or another desk); stop it and try again.",
            file=sys.stderr,
        )
        return 1
    root = web.parents[1]
    if install_is_stale(root):
        print("installing the web app (first run, or after an update)…")
        if run_step([pnpm, "install", "--frozen-lockfile"], root) != 0:
            print("pnpm install failed; see above.", file=sys.stderr)
            return 1
    if not dev and build_is_stale(web):
        print("building the web app (first run, or after an update; about a minute)…")
        if run_step([pnpm, "run", "build"], web) != 0:
            print("the web app didn't build; see above.", file=sys.stderr)
            return 1

    # The web app needs no database secret (ADR 0068): only the API reads one.
    web_env = {k: v for k, v in os.environ.items() if not k.startswith("NEWSROOM_DB_")}
    proc = start_process([pnpm, "run", "dev" if dev else "start"], web, web_env)
    try:
        # It answered, and it's ours: a process that exited lost the port to someone else.
        if not wait_until_up(WEB_URL, STARTUP_SECONDS, proc) or proc.poll() is not None:
            print(f"the web app didn't start on {WEB_URL}; see above.", file=sys.stderr)
            return 1
        print(f"the desk is at {WEB_URL} (Ctrl-C stops it)")
        if open_browser:
            # The API starts below and can take a few seconds (a first run migrates the
            # database and imports beats): open the page only once it answers too.
            in_background(open_when_ready, proc)
        with contextlib.suppress(KeyboardInterrupt):  # Ctrl-C is how the desk stops
            serve()
        return 0
    finally:
        stop_process(proc)
