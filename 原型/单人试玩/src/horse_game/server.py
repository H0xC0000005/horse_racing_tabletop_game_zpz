"""Standard-library-only local HTTP adapter for the game session."""

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import threading
from urllib.parse import unquote, urlsplit
import webbrowser

from .engine import GameError
from .data import BALANCE_VERSION
from .session import GameSession
from .telemetry import Recorder


WEB = Path(__file__).with_name("web")


def make_server(port=8765, host="127.0.0.1", session=None, log_dir=None):
    game = session or GameSession()
    lock = threading.RLock()
    recorder = Recorder(log_dir, balance_version=BALANCE_VERSION)
    recording_error = None

    def view():
        state = game.view()
        state["recording"] = recorder.status()
        if recording_error:
            state["recording"]["error"] = recording_error
        return state

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def _json(self, payload, status=200):
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            path = urlsplit(self.path).path
            if path == "/api/state":
                with lock:
                    self._json({"state": view()})
                return
            if path == "/api/log":
                with lock:
                    try:
                        body = recorder.export_text().encode("utf-8")
                    except OSError:
                        self._json({"error": "暂时无法读取操作日志。"}, 500)
                        return
                    if not body:
                        self._json({"error": "还没有操作日志，开始比赛后会自动记录。"}, 404)
                        return
                    filename = recorder.status()["file"]
                self.send_response(200)
                self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
                self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            target = (WEB / (unquote(path).lstrip("/") or "index.html")).resolve()
            if not target.is_relative_to(WEB.resolve()) or not target.is_file():
                self.send_error(404)
                return
            body = target.read_bytes()
            content_type = {".html": "text/html", ".js": "text/javascript", ".css": "text/css"}.get(target.suffix, "application/octet-stream")
            self.send_response(200)
            self.send_header("Content-Type", content_type + "; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            nonlocal recording_error
            if urlsplit(self.path).path != "/api/action":
                self.send_error(404)
                return
            with lock:
                before = game.export()
                payload = {"action": "invalid_request"}
                error = None
                status = 200
                try:
                    size = int(self.headers.get("Content-Length", "0"))
                    if not 0 < size <= 4_000_000:
                        raise GameError("请求或存档大小不合适。")
                    payload = json.loads(self.rfile.read(size))
                    if not isinstance(payload, dict):
                        raise GameError("操作格式无效。")
                    result = game.handle(payload)
                except (GameError, ValueError, TypeError, KeyError, IndexError) as exc:
                    error = exc
                    result = {"error": str(exc) or "操作数据不完整。"}
                except Exception as exc:
                    import traceback
                    traceback.print_exc()
                    error, status = exc, 500
                    result = {"error": f"原型内部错误：{type(exc).__name__}。可撤回或保存现场。"}
                try:
                    recorder.record(payload, before, game.export(), result, error)
                    recording_error = None
                except Exception as exc:
                    # Recording failure is visible, but does not undo a legal play.
                    recording_error = f"操作日志未能保存：{type(exc).__name__}。"
                result["state"] = view()
            self._json(result, status)

    server = ThreadingHTTPServer((host, port), Handler)
    server.game = game
    server.recorder = recorder
    return server


def main():
    parser = argparse.ArgumentParser(description="单人赛马桌游原型")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    try:
        server = make_server(args.port)
    except OSError as exc:
        raise SystemExit(f"无法使用端口 {args.port}，可用 --port 8766 更换。{exc}") from exc
    url = f"http://127.0.0.1:{server.server_port}"
    print(f"Prototype: {url}\nKeep this process open. Ctrl+C to stop.", flush=True)
    if not args.no_browser:
        threading.Timer(0.4, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
