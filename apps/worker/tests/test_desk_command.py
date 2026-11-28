"""`newsroom desk`: the API and the web app from one command, then the browser."""

import os
import shutil
import subprocess
import webbrowser
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from newsroom_worker import desk


class FakeWeb:
    """Stands in for the web server process."""

    def __init__(self) -> None:
        self.stopped = False

    def poll(self) -> int | None:
        return 0 if self.stopped else None

    def terminate(self) -> None:
        self.stopped = True

    def wait(self, timeout: float | None = None) -> int:
        return 0

    def kill(self) -> None:
        self.stopped = True


class Machine:
    """Records what the launcher runs instead of running it."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, *, up: bool = True) -> None:
        self.ran: list[list[str]] = []
        self.started: list[list[str]] = []
        self.opened: list[str] = []
        self.web = FakeWeb()
        monkeypatch.setattr(shutil, "which", lambda name: f"/usr/bin/{name}")
        monkeypatch.setattr(desk, "run_step", self.run_step)
        monkeypatch.setattr(desk, "start_process", self.start_process)
        monkeypatch.setattr(desk, "stop_process", lambda proc: proc.terminate())
        monkeypatch.setattr(desk, "wait_until_up", lambda url, timeout, proc: up)
        monkeypatch.setattr(webbrowser, "open", self.opened.append)

    def run_step(self, command: Sequence[str], cwd: Path) -> int:
        self.ran.append(list(command))
        return 0

    def start_process(self, command: Sequence[str], cwd: Path, env: dict[str, str]) -> Any:
        self.started.append(list(command))
        return self.web


def web_app(tmp_path: Path, *, built: bool, installed: bool = True) -> Path:
    root = tmp_path / "repo"
    web = root / "apps" / "web"
    (web / "src").mkdir(parents=True)
    (web / "src" / "page.tsx").write_text("x")
    (web / "package.json").write_text("{}")
    if installed:
        (root / "node_modules").mkdir()
    if built:
        (web / ".next").mkdir()
        build = web / ".next" / "BUILD_ID"
        build.write_text("id")
        later = (web / "src" / "page.tsx").stat().st_mtime + 10
        os.utime(build, (later, later))
    return web


def test_builds_once_then_serves_and_opens_the_desk(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    machine = Machine(monkeypatch)
    served: list[bool] = []
    web = web_app(tmp_path, built=False)
    code = desk.run_desk(web, dev=False, open_browser=True, serve=lambda: served.append(True))
    assert code == 0
    assert machine.ran == [["pnpm", "run", "build"]]
    assert machine.started == [["pnpm", "run", "start"]]
    assert machine.opened == ["http://localhost:3210"]
    assert served == [True]
    assert machine.web.stopped, "the web app stops with the API"


def test_a_fresh_build_is_reused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    machine = Machine(monkeypatch)
    web = web_app(tmp_path, built=True)
    assert desk.run_desk(web, dev=False, open_browser=False, serve=lambda: None) == 0
    assert machine.ran == []
    assert machine.opened == []


def test_a_build_older_than_the_source_is_rebuilt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    machine = Machine(monkeypatch)
    web = web_app(tmp_path, built=True)
    newer = (web / ".next" / "BUILD_ID").stat().st_mtime + 10
    os.utime(web / "src" / "page.tsx", (newer, newer))
    desk.run_desk(web, dev=False, open_browser=False, serve=lambda: None)
    assert machine.ran == [["pnpm", "run", "build"]]


def test_installs_the_web_app_the_first_time(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    machine = Machine(monkeypatch)
    web = web_app(tmp_path, built=True, installed=False)
    desk.run_desk(web, dev=False, open_browser=False, serve=lambda: None)
    assert machine.ran[0] == ["pnpm", "install", "--frozen-lockfile"]


def test_dev_mode_runs_the_dev_server_without_building(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    machine = Machine(monkeypatch)
    web = web_app(tmp_path, built=False)
    desk.run_desk(web, dev=True, open_browser=False, serve=lambda: None)
    assert machine.ran == []
    assert machine.started == [["pnpm", "run", "dev"]]


def test_ctrl_c_stops_the_web_app_too(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    machine = Machine(monkeypatch)
    web = web_app(tmp_path, built=True)

    def interrupted() -> None:
        raise KeyboardInterrupt

    assert desk.run_desk(web, dev=False, open_browser=False, serve=interrupted) == 0
    assert machine.web.stopped


def test_without_pnpm_it_says_what_to_install(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    Machine(monkeypatch)
    monkeypatch.setattr(shutil, "which", lambda name: None)
    web = web_app(tmp_path, built=True)
    assert desk.run_desk(web, dev=False, open_browser=False, serve=lambda: None) == 1
    err = capsys.readouterr().err
    assert "pnpm" in err
    assert "newsroom serve" in err


def test_a_web_app_that_never_comes_up_is_stopped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    machine = Machine(monkeypatch, up=False)
    served: list[bool] = []
    web = web_app(tmp_path, built=True)
    code = desk.run_desk(web, dev=False, open_browser=True, serve=lambda: served.append(True))
    assert code == 1
    assert served == []
    assert machine.opened == []
    assert machine.web.stopped
    assert "didn't start" in capsys.readouterr().err


def test_a_failed_build_stops_before_serving(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    machine = Machine(monkeypatch)
    monkeypatch.setattr(desk, "run_step", lambda command, cwd: 1)
    web = web_app(tmp_path, built=False)
    assert desk.run_desk(web, dev=False, open_browser=False, serve=lambda: None) == 1
    assert machine.started == []


def test_the_repo_web_app_is_found() -> None:
    assert (desk.WEB_DIR / "package.json").is_file()


def test_run_step_reports_the_exit_code(tmp_path: Path) -> None:
    assert desk.run_step(["true"], tmp_path) == 0
    assert desk.run_step(["false"], tmp_path) == 1


def test_start_and_stop_a_real_process(tmp_path: Path) -> None:
    proc = desk.start_process(["sleep", "30"], tmp_path, dict(os.environ))
    assert proc.poll() is None
    desk.stop_process(proc)
    assert proc.poll() is not None
    assert isinstance(proc, subprocess.Popen)
