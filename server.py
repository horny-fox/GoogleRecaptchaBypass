"""Minimal HTTP runner for GhostVPS login check and order scripts inside Docker."""

import json
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
PORT = int(os.getenv("PORT", "8790"))
HOST = os.getenv("HOST", "0.0.0.0")
RUN_LOCK = threading.Lock()


def run_script(
    script_name: str,
    args: list[str],
    login: str,
    password: str,
    timeout_s: float,
) -> tuple[int, str, str]:
    env = {
        **os.environ,
        "GHOSTVPS_LOGIN": login,
        "GHOSTVPS_PASSWORD": password,
    }
    with RUN_LOCK:
        proc = subprocess.run(
            [sys.executable, str(BASE_DIR / script_name), *args],
            cwd=str(BASE_DIR),
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout_s,
            check=False,
        )
    return proc.returncode, proc.stdout.strip(), proc.stderr.strip()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        sys.stderr.write(f"[runner] {self.address_string()} - {format % args}\n")

    def _send_json(self, status: int, payload: dict[str, object]) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> dict[str, object]:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0 or length > 65_536:
            return {}
        raw = self.rfile.read(length)
        data = json.loads(raw.decode("utf-8"))
        return data if isinstance(data, dict) else {}

    def do_GET(self) -> None:
        if self.path == "/health":
            self._send_json(200, {"ok": True})
            return
        self._send_json(404, {"error": "not found"})

    def do_POST(self) -> None:
        try:
            body = self._read_json()
        except Exception as exc:
            self._send_json(400, {"error": f"invalid JSON: {exc}"})
            return

        login = str(body.get("login") or "")
        password = str(body.get("password") or "")
        if not login or not password:
            self._send_json(400, {"error": "login and password are required"})
            return

        if self.path == "/login-check":
            timeout_s = max(10.0, float(body.get("timeoutMs") or 60_000) / 1000.0)
            try:
                code, stdout, stderr = run_script(
                    "ghostvps_test.py", [], login, password, timeout_s
                )
            except subprocess.TimeoutExpired:
                self._send_json(504, {"error": f"login check timed out after {int(timeout_s)}s"})
                return
            if code != 0:
                details = "\n".join(p for p in (stdout, stderr) if p)[-2000:]
                sys.stderr.write(f"[runner] login-check failed (code {code}): {details}\n")
                self._send_json(502, {"error": f"login check failed (code {code}): {details}"})
                return
            self._send_json(200, {"output": stdout})
            return

        if self.path == "/order":
            timeout_s = max(15.0, float(body.get("timeoutMs") or 120_000) / 1000.0)
            args = ["--json"]
            if body.get("productUrl"):
                args.extend(["--product-url", str(body["productUrl"])])
            if "traffic" in body and body["traffic"] is not None:
                args.extend(["--traffic", str(body["traffic"])])
            if body.get("payment"):
                args.extend(["--payment", str(body["payment"])])
            if body.get("submit"):
                args.append("--submit")
            if body.get("payDetails"):
                args.append("--pay-details")
            try:
                code, stdout, stderr = run_script(
                    "ghostvps_order.py", args, login, password, timeout_s
                )
            except subprocess.TimeoutExpired:
                self._send_json(504, {"error": f"order timed out after {int(timeout_s)}s"})
                return
            if code != 0:
                details = "\n".join(p for p in (stdout, stderr) if p)[-2000:]
                sys.stderr.write(f"[runner] order failed (code {code}): {details}\n")
                self._send_json(502, {"error": f"order failed (code {code}): {details}"})
                return
            last_line = next((line for line in reversed(stdout.splitlines()) if line.strip()), "")
            try:
                result = json.loads(last_line)
            except Exception as exc:
                self._send_json(502, {"error": f"invalid order output: {exc}", "stdout": stdout[-1000:]})
                return
            self._send_json(200, result)
            return

        self._send_json(404, {"error": "not found"})


def main() -> None:
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"[runner] listening on http://{HOST}:{PORT}", file=sys.stderr, flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
