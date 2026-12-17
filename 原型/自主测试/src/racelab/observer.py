"""本地只读观察器。只提供固定前端、状态和已公开的逐轮记录。"""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[2]
WEB = Path(__file__).parent / "web"
DATA = ROOT / "实验记录"
EMPTY = {"phase":"准备中","message":"正在准备牌手与赛场，完成首场后可以逐轮回看。","done":0,"total":0,"races":[],"summary":[]}
ASSETS = {"/": ("index.html","text/html"),"/board.css": ("board.css","text/css"),"/board.js":("board.js","text/javascript")}


class Spectator(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def do_GET(self):
        path=urlsplit(self.path).path
        mime="application/json"
        try:
            if path in ASSETS:
                asset,mime=ASSETS[path]
                data=(WEB / asset).read_bytes()
            elif path=="/api/state":
                fp=DATA/"state.json"
                data=fp.read_bytes() if fp.exists() else json.dumps(EMPTY,ensure_ascii=False).encode()
            elif path=="/api/live":
                data=(DATA/"live.json").read_bytes()
            elif re.fullmatch(r"/api/race/[a-zA-Z0-9_-]{1,70}",path):
                data=(DATA/"races"/(path.split("/")[-1]+".json")).read_bytes()
            else:
                self.send_error(404)
                return
        except FileNotFoundError:
            self.send_error(404)
            return
        except OSError:
            self.send_error(503)
            return
        self.send_response(200)
        self.send_header("Content-Type",mime+"; charset=utf-8")
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Content-Security-Policy","default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self'; frame-ancestors 'none'; base-uri 'none'")
        self.send_header("Content-Length",str(len(data)))
        self.end_headers()
        try:
            self.wfile.write(data)
        except (ConnectionError,TimeoutError):
            pass


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--port",type=int,default=8766)
    a=p.parse_args()
    server=ThreadingHTTPServer(("127.0.0.1",a.port),Spectator)
    print("http://127.0.0.1:%d/"%server.server_port,flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__=="__main__":
    main()

