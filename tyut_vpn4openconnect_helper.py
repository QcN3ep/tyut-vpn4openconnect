#!/usr/bin/env python3

from __future__ import annotations

import hmac
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HOST = os.environ.get("TYUT_VPN4OPENCONNECT_BIND", "127.0.0.1")
PORT = int(os.environ.get("TYUT_VPN4OPENCONNECT_PORT", "8765"))
TOKEN_FILE = Path(
    os.environ.get(
        "TYUT_VPN4OPENCONNECT_TOKEN_FILE",
        "/etc/tyut-vpn4openconnect/token",
    )
)
CAFILE = Path(
    os.environ.get(
        "TYUT_VPN4OPENCONNECT_CAFILE",
        "/etc/tyut-vpn4openconnect/gsrsaovsslca2018.pem",
    )
)
INTERFACE = os.environ.get("TYUT_VPN4OPENCONNECT_INTERFACE", "tyutvpn")
OPENCONNECT = (
    os.environ.get("TYUT_VPN4OPENCONNECT_BIN")
    or shutil.which("openconnect")
    or next(
        (
            path
            for path in (
                "/usr/bin/openconnect",
                "/usr/sbin/openconnect",
            )
            if os.path.isfile(path)
        ),
        "/usr/bin/openconnect",
    )
)

GATEWAYS = frozenset(
    {"vpn1.tyut.edu.cn", "vpn2.tyut.edu.cn", "vpn3.tyut.edu.cn"}
)
DEFAULT_GATEWAY = "vpn3.tyut.edu.cn"
DEFAULT_METHOD = "ldap_teacher"

SERVER_PIN = (
    "pin-sha256:F/dJaQo0fRiZ/Dl0rhp5n8xJZbMZ4MEbvPV5abZpGbE="
)

MAX_BODY = 16 * 1024
METHOD_RE = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")


def read_token() -> str:
    try:
        token = TOKEN_FILE.read_text(encoding="ascii").strip()
    except (OSError, UnicodeDecodeError) as exc:
        print(
            f"tyut-vpn4openconnect-helper: 无法读取令牌文件 {TOKEN_FILE}: {exc}",
            file=sys.stderr,
            flush=True,
        )
        raise SystemExit(1) from exc
    if len(token) < 24:
        print(
            f"tyut-vpn4openconnect-helper: 令牌文件 {TOKEN_FILE} 无效",
            file=sys.stderr,
            flush=True,
        )
        raise SystemExit(1)
    return token


def validate_username(value: object) -> str:
    if not isinstance(value, str) or not value or len(value) > 256:
        raise ValueError("用户名无效")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
        raise ValueError("用户名包含控制字符")
    return value


def validate_password(value: object) -> str:
    if not isinstance(value, str) or not value or len(value) > 1024:
        raise ValueError("密码无效")
    if any(ch in value for ch in "\r\n\x00"):
        raise ValueError("密码包含不支持的字符")
    return value


def validate_method(value: object) -> str:
    if value is None or value == "":
        return DEFAULT_METHOD
    if not isinstance(value, str) or not METHOD_RE.match(value):
        raise ValueError("认证方式无效")
    return value


class VPNManager:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._proc: subprocess.Popen[str] | None = None
        self._gateway: str | None = None
        self._started_at: float | None = None
        self._stop_requested = False
        self._exit_code: int | None = None
        self._logs: deque[str] = deque(maxlen=30)

    @staticmethod
    def _alive(proc: subprocess.Popen[str] | None) -> bool:
        return proc is not None and proc.poll() is None

    def _read_output(self, proc: subprocess.Popen[str]) -> None:
        try:
            if proc.stdout is not None:
                for raw_line in proc.stdout:
                    line = raw_line.rstrip()
                    if not line:
                        continue
                    with self._lock:
                        if self._proc is proc:
                            self._logs.append(line)
                            print(f"[openconnect] {line}", flush=True)
        except Exception as exc:  # noqa: BLE001 - keep the helper alive
            print(f"[openconnect reader] {exc}", flush=True)
        finally:
            try:
                code = proc.wait()
            except Exception:  # noqa: BLE001
                code = -1
            with self._lock:
                if self._proc is proc:
                    self._exit_code = code

    def start(
        self,
        *,
        gateway: str,
        username: str,
        password: str,
        method: str,
    ) -> dict[str, object]:
        with self._lock:
            if self._alive(self._proc):
                return {"result": "already_running", "gateway": self._gateway}

            self._proc = None
            self._gateway = None
            self._started_at = None
            self._exit_code = None
            self._stop_requested = False
            self._logs.clear()

            if not (os.path.isfile(OPENCONNECT) or shutil.which(OPENCONNECT)):
                return {
                    "error": "未找到 openconnect"
                }
            args = [
                OPENCONNECT,
                "--protocol=array",
                "--non-inter",
                "--interface",
                INTERFACE,
                f"--user={username}",
                f"--form-entry=form:method={method}",
                "--passwd-on-stdin",
            ]
            if CAFILE.is_file():
                args.append(f"--cafile={CAFILE}")
            else:
                args.append(f"--servercert={SERVER_PIN}")
            args.append(f"https://{gateway}")

            try:
                proc = subprocess.Popen(
                    args,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    bufsize=1,
                    start_new_session=True,
                )
            except OSError as exc:
                return {"error": f"无法启动 openconnect：{exc}"}

            try:
                if proc.stdin is not None:
                    proc.stdin.write(password + "\n")
                    proc.stdin.flush()
                    proc.stdin.close()
            except (BrokenPipeError, OSError):
                pass

            self._proc = proc
            self._gateway = gateway
            self._started_at = time.time()
            threading.Thread(
                target=self._read_output,
                args=(proc,),
                daemon=True,
            ).start()
            print(
                f"started openconnect for {gateway} (pid {proc.pid})",
                flush=True,
            )
            return {"result": "starting", "gateway": gateway}

    def _status_locked(self) -> dict[str, object]:
        proc = self._proc
        if proc is None:
            return {"state": "disconnected", "gateway": None}
        if proc.poll() is None:
            connected = Path(f"/sys/class/net/{INTERFACE}").exists()
            return {
                "state": "connected" if connected else "connecting",
                "gateway": self._gateway,
                "since": self._started_at,
                "pid": proc.pid,
            }

        code = self._exit_code
        if code is None:
            code = proc.returncode
        if self._stop_requested:
            return {
                "state": "disconnected",
                "gateway": self._gateway,
                "message": "已断开",
            }
        last = self._logs[-1] if self._logs else ""
        if len(last) > 500:
            last = last[:500]
        message = last or f"openconnect 已退出（代码 {code}）"
        return {
            "state": "error",
            "gateway": self._gateway,
            "exit_code": code,
            "message": message,
        }

    def status(self) -> dict[str, object]:
        with self._lock:
            return self._status_locked()

    def stop(self) -> dict[str, object]:
        with self._lock:
            proc = self._proc
            if proc is None or proc.poll() is not None:
                self._proc = None
                self._gateway = None
                self._started_at = None
                self._exit_code = None
                self._stop_requested = False
                return self._status_locked()

            self._stop_requested = True
            self._signal(proc, signal.SIGINT)
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self._signal(proc, signal.SIGTERM)
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    self._signal(proc, signal.SIGKILL)
                    try:
                        proc.wait(timeout=1)
                    except subprocess.TimeoutExpired:
                        pass

            self._exit_code = proc.returncode
            self._proc = None
            self._gateway = None
            self._started_at = None
            self._stop_requested = False
            return self._status_locked()

    @staticmethod
    def _signal(proc: subprocess.Popen[str], sig: int) -> None:
        try:
            os.killpg(proc.pid, sig)
        except (ProcessLookupError, PermissionError):
            try:
                proc.send_signal(sig)
            except ProcessLookupError:
                pass


class Handler(BaseHTTPRequestHandler):
    server_version = "tyut-vpn4openconnect/1.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args: object) -> None:
        return

    def _cors_headers(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header(
            "Access-Control-Allow-Headers",
            "Content-Type, X-TYUT-Token",
        )
        self.send_header(
            "Access-Control-Allow-Methods", "GET, POST, OPTIONS"
        )
        self.send_header("Access-Control-Max-Age", "600")
        self.send_header("Vary", "Origin")

    def _send_json(self, code: int, payload: dict[str, object]) -> None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header(
            "Content-Type", "application/json; charset=utf-8"
        )
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self._cors_headers()
        self.end_headers()
        self.wfile.write(data)

    def _authorized(self) -> bool:
        supplied = self.headers.get("X-TYUT-Token", "")
        expected = getattr(self.server, "token", "")
        if not supplied or not expected:
            return False
        try:
            return hmac.compare_digest(
                supplied.encode("latin-1"), expected.encode("ascii")
            )
        except (UnicodeEncodeError, TypeError):
            return False

    def do_OPTIONS(self) -> None:  # noqa: N802
        self.send_response(204)
        self._cors_headers()
        if (
            self.headers.get(
                "Access-Control-Request-Private-Network", ""
            ).lower()
            == "true"
        ):
            self.send_header(
                "Access-Control-Allow-Private-Network", "true"
            )
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self) -> None:  # noqa: N802
        if not self._authorized():
            self._send_json(403, {"ok": False, "error": "forbidden"})
            return
        if self.path == "/status":
            manager: VPNManager = getattr(self.server, "manager")
            self._send_json(200, {"ok": True, **manager.status()})
            return
        self._send_json(404, {"ok": False, "error": "not found"})

    def _read_json_body(self) -> dict[str, object]:
        content_type = (
            self.headers.get("Content-Type", "")
            .split(";", 1)[0]
            .strip()
            .lower()
        )
        if content_type != "application/json":
            raise ValueError("Content-Type must be application/json")
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError as exc:
            raise ValueError("invalid Content-Length") from exc
        if length <= 0 or length > MAX_BODY:
            raise ValueError("invalid request size")
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("invalid JSON") from exc
        if not isinstance(data, dict):
            raise ValueError("JSON body must be an object")
        return data

    def do_POST(self) -> None:  # noqa: N802
        if not self._authorized():
            self._send_json(403, {"ok": False, "error": "forbidden"})
            return

        manager: VPNManager = getattr(self.server, "manager")
        if self.path == "/stop":
            try:
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                except ValueError:
                    length = 0
                if 0 < length <= MAX_BODY:
                    self.rfile.read(length)
            except OSError:
                pass
            self._send_json(200, {"ok": True, **manager.stop()})
            return

        if self.path != "/start":
            self._send_json(404, {"ok": False, "error": "not found"})
            return

        try:
            data = self._read_json_body()
            gateway = str(
                data.get("gateway") or DEFAULT_GATEWAY
            ).strip().lower()
            if gateway not in GATEWAYS:
                raise ValueError("不支持的网关")
            username = validate_username(data.get("username"))
            password = validate_password(data.get("password"))
            method = validate_method(data.get("method"))
        except ValueError as exc:
            self._send_json(400, {"ok": False, "error": str(exc)})
            return

        result = manager.start(
            gateway=gateway,
            username=username,
            password=password,
            method=method,
        )
        if "error" in result:
            self._send_json(503, {"ok": False, **result})
            return
        self._send_json(
            200,
            {
                "ok": True,
                **result,
                "state": manager.status().get("state"),
            },
        )


def main() -> None:
    token = read_token()
    manager = VPNManager()
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    setattr(server, "manager", manager)
    setattr(server, "token", token)

    def _stop(_signum: int, _frame: object) -> None:
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)

    print(
        f"tyut-vpn4openconnect-helper listening on http://{HOST}:{PORT}",
        flush=True,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        manager.stop()
        server.server_close()


if __name__ == "__main__":
    main()
