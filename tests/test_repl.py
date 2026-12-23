import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import time

import pytest

from pscad_light import repl

HAS_IPYKERNEL = (
    importlib.util.find_spec("ipykernel") is not None
    and importlib.util.find_spec("jupyter_client") is not None
)


def _make_project(tmp_path):
    project = tmp_path / "demo.pscx"
    project.write_text("<project/>", encoding="utf-8")
    return project


def _repl_dir(project):
    return project.parent / ".pscad-light" / "runs" / "_repl"


class _FakeProc:
    def __init__(self, pid=4242):
        self.pid = pid

    def poll(self):
        return None


def test_repl_start_missing_ipykernel_returns_clear_error(tmp_path, monkeypatch):
    project = _make_project(tmp_path)
    monkeypatch.setattr(repl, "_probe_deps", lambda py: ["ipykernel", "jupyter_client"])
    res = repl.start_repl(project, python="fake-python")
    assert res == {"ok": False, "error": "missing_dependency", "missing": ["ipykernel", "jupyter_client"], "python": "fake-python"}
    assert not (_repl_dir(project) / "state.json").exists()
    assert not (_repl_dir(project) / "kernel.json").exists()


def test_repl_lifecycle_start_exec_status_stop_with_fake_kernel(tmp_path, monkeypatch):
    project = _make_project(tmp_path)
    alive = {"flag": True}

    def fake_popen(cmd, **kwargs):
        Path(cmd[cmd.index("-f") + 1]).write_text('{"ip":"127.0.0.1"}', encoding="utf-8")
        return _FakeProc(pid=4242)

    def fake_client(py, mode, kfile, timeout, code=""):
        if mode == "wait":
            return {"ok": True}
        if mode == "shutdown":
            alive["flag"] = False
            return {"ok": True}
        return {"ok": True, "status": "ok", "stdout": "hi\n", "stderr": "", "result": "2", "error": None}

    monkeypatch.setattr(repl, "_probe_deps", lambda py: [])
    monkeypatch.setattr(subprocess, "Popen", fake_popen)
    monkeypatch.setattr(repl, "_client_call", fake_client)
    monkeypatch.setattr(repl, "_is_pid_alive", lambda pid: alive["flag"] and pid == 4242)

    started = repl.start_repl(project, idle_minutes=30, timeout=5)
    assert started["ok"] and started["state"] == "running" and not started["reused"]
    assert repl.start_repl(project)["reused"] is True
    assert repl.status_repl(project)["state"] == "running"

    ran = repl.exec_repl(project, code="1 + 1", timeout=5)
    assert ran["ok"] and ran["status"] == "ok" and ran["stdout"] == "hi\n" and ran["result"] == "2"
    assert json.loads((_repl_dir(project) / "state.json").read_text(encoding="utf-8"))["busy"] is False

    stopped = repl.stop_repl(project, timeout=2)
    assert stopped["ok"] and stopped["method"] == "shutdown_request"
    assert not (_repl_dir(project) / "state.json").exists() and not (_repl_dir(project) / "kernel.json").exists()


def test_repl_stop_falls_back_to_pid_terminate_on_timeout(tmp_path, monkeypatch):
    project = _make_project(tmp_path)
    rdir = _repl_dir(project)
    rdir.mkdir(parents=True)
    sp, kp = rdir / "state.json", rdir / "kernel.json"
    sp.write_text(json.dumps({"pid": 9999, "python": sys.executable, "kernel_file": str(kp)}), encoding="utf-8")
    kp.write_text('{"ip":"127.0.0.1"}', encoding="utf-8")

    killed = []
    monkeypatch.setattr(repl, "_is_pid_alive", lambda pid: pid == 9999)
    monkeypatch.setattr(repl, "_client_call", lambda *a, **kw: {"ok": True})
    monkeypatch.setattr(repl, "_terminate_pid", lambda pid: killed.append(pid))

    res = repl.stop_repl(project, timeout=0.05)
    assert res["ok"] and res["method"] == "pid_terminate" and killed == [9999]
    assert not sp.exists() and not kp.exists()


def test_repl_status_and_start_auto_heal_stale_pid(tmp_path, monkeypatch):
    project = _make_project(tmp_path)
    rdir = _repl_dir(project)
    rdir.mkdir(parents=True)
    sp, kp = rdir / "state.json", rdir / "kernel.json"
    sp.write_text(json.dumps({"pid": 8888, "python": sys.executable, "kernel_file": str(kp)}), encoding="utf-8")
    kp.write_text('{"ip":"127.0.0.1"}', encoding="utf-8")

    monkeypatch.setattr(repl, "_is_pid_alive", lambda pid: False)
    assert repl.status_repl(project) == {"ok": True, "state": "stale_cleaned", "cleaned": True, "pid": 8888}
    assert not sp.exists() and not kp.exists()

    sp.write_text(json.dumps({"pid": 7777, "python": sys.executable, "kernel_file": str(kp)}), encoding="utf-8")
    kp.write_text("not-json", encoding="utf-8")

    def fake_popen(cmd, **kwargs):
        Path(cmd[cmd.index("-f") + 1]).write_text('{"ip":"127.0.0.1"}', encoding="utf-8")
        return _FakeProc(pid=5151)

    monkeypatch.setattr(repl, "_probe_deps", lambda py: [])
    monkeypatch.setattr(subprocess, "Popen", fake_popen)
    monkeypatch.setattr(repl, "_client_call", lambda *a, **kw: {"ok": True})
    started = repl.start_repl(project, idle_minutes=0, timeout=5)
    assert started["ok"] and started["pid"] == 5151 and not started["reused"]


def test_repl_idle_watchdog_exits_when_idle_and_skips_when_busy(tmp_path):
    sp, kp = tmp_path / "state.json", tmp_path / "kernel.json"
    kp.write_text("{}", encoding="utf-8")
    now = time.time()

    sp.write_text(json.dumps({"busy": True, "last_active_at": now - 600}), encoding="utf-8")
    assert repl.watchdog_tick(sp, kp, idle_seconds=60, now=now) is False
    assert sp.exists() and kp.exists()

    sp.write_text(json.dumps({"busy": False, "last_active_at": now - 10}), encoding="utf-8")
    assert repl.watchdog_tick(sp, kp, idle_seconds=60, now=now) is False
    assert sp.exists() and kp.exists()

    sp.write_text(json.dumps({"busy": False, "last_active_at": now - 120}), encoding="utf-8")
    assert repl.watchdog_tick(sp, kp, idle_seconds=60, now=now) is True
    assert not sp.exists() and not kp.exists()


@pytest.mark.skipif(not HAS_IPYKERNEL, reason="ipykernel/jupyter_client not installed")
def test_repl_real_ipykernel_roundtrip_smoke(tmp_path):
    project = _make_project(tmp_path)
    try:
        started = repl.start_repl(project, idle_minutes=0, timeout=15)
        assert started["ok"] and started["state"] == "running"
        assert repl.exec_repl(project, code="x = 40")["ok"]
        res = repl.exec_repl(project, code="x + 2")
        assert res["ok"] and res["result"] == "42"
    finally:
        assert repl.stop_repl(project, timeout=5)["ok"]


def test_repl_status_with_python_reports_env_packages(tmp_path, monkeypatch):
    project = _make_project(tmp_path)
    called = []
    real_run = subprocess.run
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: called.append(a) or real_run(*a, **kw))
    plain = repl.status_repl(project)
    assert plain == {"ok": True, "state": "stopped"} and called == []

    probed = repl.status_repl(project, python=sys.executable)
    assert probed["ok"] and probed["state"] == "stopped" and probed["sidecar_exists"] is False
    assert len(called) == 1
    env = probed["env"]
    assert env["python"] == sys.executable and isinstance(env["python_version"], str)
    assert set(env["packages"]) == {"ipykernel", "jupyter_client", "mhi.pscad", "mhrc.automation"}
    assert env["repl_ready"] is (env["packages"]["ipykernel"] and env["packages"]["jupyter_client"])

    bad = repl.status_repl(project, python=str(tmp_path / "missing-python.exe"))
    assert bad["env"]["repl_ready"] is False and "error" in bad["env"]


def _seed_running(project, monkeypatch, *, busy=False, pid=4242):
    rdir = _repl_dir(project)
    rdir.mkdir(parents=True, exist_ok=True)
    sp, kp = rdir / "state.json", rdir / "kernel.json"
    sp.write_text(json.dumps({"pid": pid, "python": sys.executable, "kernel_file": str(kp), "busy": busy}), encoding="utf-8")
    kp.write_text('{"ip":"127.0.0.1"}', encoding="utf-8")
    monkeypatch.setattr(repl, "_is_pid_alive", lambda p: p == pid)
    return sp, kp


def test_repl_exec_rejects_when_busy(tmp_path, monkeypatch):
    project = _make_project(tmp_path)
    sp, _ = _seed_running(project, monkeypatch, busy=True)
    res = repl.exec_repl(project, code="1+1", timeout=5)
    assert res == {"ok": False, "status": "busy", "error": "kernel_busy"}
    assert json.loads(sp.read_text(encoding="utf-8"))["busy"] is True


def test_repl_exec_timeout_interrupts_or_marks_unhealthy(tmp_path, monkeypatch):
    project = _make_project(tmp_path)
    sp, _ = _seed_running(project, monkeypatch, busy=False)

    def fake_ok(py, mode, kfile, timeout, code=""):
        if mode == "exec":
            raise subprocess.TimeoutExpired(cmd="py", timeout=timeout)
        assert mode == "interrupt"
        return {"ok": True}

    monkeypatch.setattr(repl, "_client_call", fake_ok)
    r1 = repl.exec_repl(project, code="sleep()", timeout=1)
    assert r1["ok"] is False and r1["status"] == "timeout" and r1["interrupted"] is True
    assert json.loads(sp.read_text(encoding="utf-8"))["busy"] is False

    def fake_fail(py, mode, kfile, timeout, code=""):
        if mode == "exec":
            raise subprocess.TimeoutExpired(cmd="py", timeout=timeout)
        raise RuntimeError("no control reply")

    monkeypatch.setattr(repl, "_client_call", fake_fail)
    r2 = repl.exec_repl(project, code="hang()", timeout=1)
    assert r2["ok"] is False and r2["status"] == "timeout" and r2["interrupted"] is False
    assert r2["error"] == "exec_timeout_still_busy"
    state = json.loads(sp.read_text(encoding="utf-8"))
    assert state["busy"] is True and state["unhealthy"] is True


def test_repl_exec_json_timeout_interrupts_or_marks_unhealthy(tmp_path, monkeypatch):
    project = _make_project(tmp_path)
    sp, _ = _seed_running(project, monkeypatch, busy=False)

    def _completed(payload):
        return subprocess.CompletedProcess(args=[], returncode=0, stdout=json.dumps(payload), stderr="")

    def run_ok(cmd, **kw):
        mode = cmd[3]
        if mode == "exec":
            return _completed({"ok": False, "status": "timeout", "stdout": "partial\n", "stderr": "warn\n", "result": None, "error": {"ename": "TimeoutError", "evalue": "exceeded 1.0s", "traceback": []}})
        assert mode == "interrupt"
        return _completed({"ok": True})

    monkeypatch.setattr(subprocess, "run", run_ok)
    r1 = repl.exec_repl(project, code="sleep()", timeout=1)
    assert r1["ok"] is False and r1["status"] == "timeout" and r1["interrupted"] is True
    assert r1["stdout"] == "partial\n" and r1["stderr"] == "warn\n" and isinstance(r1["elapsed_ms"], int)
    assert json.loads(sp.read_text(encoding="utf-8"))["busy"] is False

    def run_fail(cmd, **kw):
        mode = cmd[3]
        if mode == "exec":
            return _completed({"ok": False, "status": "timeout", "stdout": "", "stderr": "", "result": None, "error": {"ename": "TimeoutError", "evalue": "exceeded 1.0s", "traceback": []}})
        assert mode == "interrupt"
        raise subprocess.TimeoutExpired(cmd=cmd, timeout=3.0)

    monkeypatch.setattr(subprocess, "run", run_fail)
    r2 = repl.exec_repl(project, code="hang()", timeout=1)
    assert r2["ok"] is False and r2["status"] == "timeout" and r2["interrupted"] is False
    assert r2["error"] == "exec_timeout_still_busy" and isinstance(r2["elapsed_ms"], int)
    state = json.loads(sp.read_text(encoding="utf-8"))
    assert state["busy"] is True and state["unhealthy"] is True


def test_repl_stop_windows_taskkill_does_not_use_tree_flag(monkeypatch):
    cmds = []
    monkeypatch.setattr(repl.os, "name", "nt")
    monkeypatch.setattr(repl.subprocess, "run", lambda cmd, **kw: cmds.append(cmd))
    repl._terminate_pid(1234)
    assert cmds == [["taskkill", "/PID", "1234", "/F"]]
