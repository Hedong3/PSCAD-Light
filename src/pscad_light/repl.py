"""Zero-dependency controller for an on-demand short-lived ipykernel REPL."""

from __future__ import annotations

import json, os, signal, subprocess, sys, time
from pathlib import Path

from .paths import default_run_parent

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
_PROBE_CODE = (
    "import importlib.util,json,sys\n"
    "def _has(m):\n"
    " try: return importlib.util.find_spec(m) is not None\n"
    " except (ImportError,ValueError): return False\n"
    "print(json.dumps({'python_version':sys.version.split()[0],'packages':"
    "{m:_has(m) for m in ('ipykernel','jupyter_client','mhi.pscad','mhrc.automation')}}))"
)
_CLIENT_CODE = r"""
import json, queue, sys, time
from jupyter_client import BlockingKernelClient
mode, kfile, timeout = sys.argv[1], sys.argv[2], float(sys.argv[3])
c = BlockingKernelClient(connection_file=kfile)
c.load_connection_file(); c.start_channels()
try:
    if mode in ("wait", "shutdown"):
        c.wait_for_ready(timeout=timeout) if mode == "wait" else c.shutdown(restart=False)
        print(json.dumps({"ok": True}))
    elif mode == "interrupt":
        msg, deadline = c.session.msg("interrupt_request", {}), time.monotonic() + timeout
        c.control_channel.send(msg)
        while True:
            rem = deadline - time.monotonic()
            if rem <= 0:
                raise TimeoutError("interrupt reply timeout")
            if c.get_control_msg(timeout=rem).get("parent_header", {}).get("msg_id") == msg["header"]["msg_id"]:
                break
        print(json.dumps({"ok": True}))
    elif mode == "exec":
        msg_id, out, err_s, res, err = c.execute(sys.stdin.read()), [], [], None, None
        deadline, status = time.monotonic() + timeout, None
        while True:
            rem = deadline - time.monotonic()
            try:
                if rem <= 0: raise queue.Empty
                msg = c.get_iopub_msg(timeout=rem)
            except queue.Empty:
                status, err = "timeout", {"ename": "TimeoutError", "evalue": f"exceeded {timeout}s", "traceback": []}
                break
            if msg.get("parent_header", {}).get("msg_id") != msg_id: continue
            mt, ct = msg.get("msg_type"), msg.get("content", {})
            if mt == "stream": (err_s if ct.get("name") == "stderr" else out).append(ct.get("text", ""))
            elif mt in ("execute_result", "display_data"): res = ct.get("data", {}).get("text/plain", res)
            elif mt == "error": err = {"ename": ct.get("ename"), "evalue": ct.get("evalue"), "traceback": ct.get("traceback", [])}
            elif mt == "status" and ct.get("execution_state") == "idle": break
        print(json.dumps({"ok": err is None, "status": status or ("ok" if err is None else "error"),
                          "stdout": "".join(out), "stderr": "".join(err_s), "result": res, "error": err}))
finally:
    c.stop_channels()
"""


def _paths(project: Path | str, *, create: bool = False) -> tuple[Path, Path, Path]:
    rdir = default_run_parent(project, create=create) / "_repl"
    if create:
        rdir.mkdir(parents=True, exist_ok=True)
    return rdir, rdir / "state.json", rdir / "kernel.json"


def _read_json(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def _write_json(path: Path, data: dict) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, sort_keys=True), encoding="utf-8")
    tmp.replace(path)


def _unlink(*paths: Path) -> None:
    for path in paths:
        try:
            path.unlink()
        except OSError:
            pass


def _err(status: str, ename: str, evalue: str, elapsed_ms: int | None = None) -> dict:
    out = {"ok": False, "status": status, "stdout": "", "stderr": "", "result": None,
           "error": {"ename": ename, "evalue": evalue, "traceback": []}}
    return out if elapsed_ms is None else {**out, "elapsed_ms": elapsed_ms}


def _is_pid_alive(pid: int | None) -> bool:
    if not isinstance(pid, int) or pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        k32 = ctypes.windll.kernel32
        h = k32.OpenProcess(0x1000, False, pid)
        if not h:
            return False
        try:
            code = ctypes.c_ulong()
            return bool(k32.GetExitCodeProcess(h, ctypes.byref(code))) and code.value == 259
        finally:
            k32.CloseHandle(h)
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _terminate_pid(pid: int) -> None:
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True, creationflags=_NO_WINDOW)
    else:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass


def watchdog_tick(state_path: Path, kernel_path: Path, idle_seconds: float, now: float | None = None) -> bool:
    """Delete state and kernel files if idle threshold elapsed while not busy."""
    state = _read_json(state_path)
    last = None if state is None else state.get("last_active_at")
    if state is None or state.get("busy") or not isinstance(last, (int, float)):
        return False
    if (time.time() if now is None else now) - last < idle_seconds:
        return False
    _unlink(state_path, kernel_path)
    return True


def _watchdog_code(state_path: Path, kernel_path: Path, idle_seconds: float) -> str:
    poll = max(0.05, min(30.0, idle_seconds / 2.0))
    return (
        f"import json,os,threading,time\n"
        f"def _wd(sp={str(state_path)!r},kp={str(kernel_path)!r},idle={idle_seconds!r},poll={poll!r}):\n"
        " while True:\n  time.sleep(poll)\n"
        "  try:\n   with open(sp,encoding='utf-8') as f: s=json.load(f)\n"
        "  except FileNotFoundError: return\n  except (OSError,ValueError): continue\n"
        "  last=s.get('last_active_at')\n"
        "  if not s.get('busy') and isinstance(last,(int,float)) and time.time()-last>=idle:\n"
        "   for p in (sp,kp):\n    try: os.unlink(p)\n    except OSError: pass\n"
        "   os._exit(0)\nthreading.Thread(target=_wd,daemon=True).start()\n"
    )


def _probe_deps(python: str) -> list[str]:
    env = _probe_env(python)
    if "error" in env:
        raise ValueError(f"python probe failed: {env['error']}")
    return [m for m in ("ipykernel", "jupyter_client") if not env["packages"].get(m)]


def _client_call(python: str, mode: str, kernel_file: Path, timeout: float, code: str = "") -> dict:
    proc = subprocess.run([python, "-c", _CLIENT_CODE, mode, str(kernel_file), str(timeout)],
                          input=code, capture_output=True, text=True, encoding="utf-8",
                          timeout=max(1.0, timeout) + 3.0, creationflags=_NO_WINDOW)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or f"client exited {proc.returncode}")
    return json.loads(proc.stdout.strip().splitlines()[-1])


def _probe_env(python: str) -> dict:
    try:
        proc = subprocess.run([python, "-c", _PROBE_CODE], capture_output=True, text=True,
                              encoding="utf-8", timeout=15, creationflags=_NO_WINDOW)
        if proc.returncode != 0:
            return {"python": python, "error": proc.stderr.strip() or f"exit {proc.returncode}", "repl_ready": False}
        data = json.loads(proc.stdout.strip().splitlines()[-1])
        pkgs = data["packages"]
        return {"python": python, "python_version": data["python_version"], "packages": pkgs,
                "repl_ready": bool(pkgs.get("ipykernel") and pkgs.get("jupyter_client"))}
    except (OSError, subprocess.SubprocessError, ValueError, KeyError) as exc:
        return {"python": python, "error": str(exc), "repl_ready": False}


def status_repl(project: Path | str, *, python: str | None = None) -> dict:
    rdir, sp, kp = _paths(project)
    state = _read_json(sp)
    if state is None:
        res = {"ok": True, "state": "stopped"}
    elif _is_pid_alive(state.get("pid")) and _read_json(kp) is not None:
        res = {"ok": True, "state": "running", **state}
    else:
        _unlink(sp, kp)
        res = {"ok": True, "state": "stale_cleaned", "cleaned": True, "pid": state.get("pid")}
    if python is not None:
        res["sidecar_exists"] = rdir.parent.parent.is_dir()
        res["env"] = _probe_env(python)
    return res


def start_repl(project: Path | str, python: str | None = None, idle_minutes: float = 30, timeout: float = 20) -> dict:
    py = python or sys.executable
    missing = _probe_deps(py)
    if missing:
        return {"ok": False, "error": "missing_dependency", "missing": missing, "python": py}
    current = status_repl(project)
    if current.get("state") == "running":
        return {**current, "reused": True}
    rdir, sp, kp = _paths(project, create=True)
    log_path = rdir / "kernel.log"
    _unlink(sp, kp)
    with log_path.open("ab") as log:
        proc = subprocess.Popen([py, "-m", "ipykernel_launcher", "-f", str(kp)],
                                stdout=log, stderr=log, stdin=subprocess.DEVNULL, creationflags=_NO_WINDOW)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline and _read_json(kp) is None:
        if proc.poll() is not None:
            _unlink(sp, kp)
            return {"ok": False, "error": "kernel_exited", "returncode": proc.returncode, "log": str(log_path)}
        time.sleep(0.1)
    if _read_json(kp) is None:
        _terminate_pid(proc.pid)
        _unlink(sp, kp)
        return {"ok": False, "error": "kernel_start_timeout", "log": str(log_path)}
    try:
        _client_call(py, "wait", kp, max(1.0, deadline - time.monotonic()))
        now = time.time()
        state = {"pid": proc.pid, "python": py, "kernel_file": str(kp), "idle_minutes": idle_minutes,
                 "started_at": now, "last_active_at": now, "busy": False}
        _write_json(sp, state)
        if idle_minutes > 0:
            _client_call(py, "exec", kp, 10.0, _watchdog_code(sp, kp, idle_minutes * 60.0))
    except Exception as exc:
        _terminate_pid(proc.pid)
        _unlink(sp, kp)
        return {"ok": False, "error": "kernel_handshake_failed", "detail": str(exc)}
    return {"ok": True, "state": "running", **state, "reused": False}


def exec_repl(project: Path | str, code: str | None = None, file: Path | str | None = None, timeout: float = 60) -> dict:
    _, sp, kp = _paths(project)
    state = _read_json(sp)
    if not state or not _is_pid_alive(state.get("pid")) or _read_json(kp) is None:
        return _err("error", "NotRunning", "No running REPL kernel", 0)
    if state.get("busy"):
        return {"ok": False, "status": "busy", "error": "kernel_busy"}
    src = Path(file).read_text(encoding="utf-8") if file is not None else (code or "")
    state["busy"] = True
    _write_json(sp, state)
    t0, timed_out = time.monotonic(), False
    try:
        try:
            res = _client_call(state["python"], "exec", kp, timeout, src)
            timed_out = res.get("status") == "timeout"
        except subprocess.TimeoutExpired:
            timed_out = True
            res = _err("timeout", "TimeoutError", f"exceeded {timeout}s")
        except Exception as exc:
            res = _err("error", type(exc).__name__, str(exc))
        if timed_out:
            try:
                interrupted = bool(_client_call(state["python"], "interrupt", kp, 3.0).get("ok"))
            except Exception:
                interrupted = False
            res = ({**res, "ok": False, "status": "timeout", "interrupted": True} if interrupted
                   else {"ok": False, "status": "timeout", "interrupted": False, "error": "exec_timeout_still_busy"})
    finally:
        cur = _read_json(sp)
        if cur is not None:
            if timed_out and not res.get("interrupted"):
                cur["busy"], cur["unhealthy"] = True, True
            else:
                cur["busy"], cur["last_active_at"] = False, time.time()
            _write_json(sp, cur)
    return {**res, "elapsed_ms": int((time.monotonic() - t0) * 1000)}


def stop_repl(project: Path | str, timeout: float = 5) -> dict:
    _, sp, kp = _paths(project)
    state = _read_json(sp)
    if state is None or not _is_pid_alive(state.get("pid")):
        _unlink(sp, kp)
        return {"ok": True, "state": "stopped", "method": "already_stopped",
                **({} if state is None else {"pid": state.get("pid")})}
    pid, method = state.get("pid"), "shutdown_request"
    try:
        _client_call(state["python"], "shutdown", kp, min(timeout, 3.0))
    except Exception:
        pass
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline and _is_pid_alive(pid):
        time.sleep(0.05)
    if _is_pid_alive(pid):
        _terminate_pid(pid)
        method = "pid_terminate"
    _unlink(sp, kp)
    return {"ok": True, "state": "stopped", "method": method, "pid": pid}
