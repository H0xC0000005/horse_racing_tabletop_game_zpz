"""Windows 观察席启动器，重复打开时复用已有窗口服务。"""
from http.client import HTTPConnection
import json
import threading
import webbrowser

from racelab import observer


def existing():
    c = HTTPConnection("127.0.0.1", 8766, timeout=5)
    try:
        c.request("GET", "/api/state")
        r = c.getresponse()
        if r.status == 200:
            state = json.load(r)
            if isinstance(state, dict) and {"phase", "done", "races", "summary"} <= state.keys():
                return True
        raise SystemExit("8766 已被其他程序占用。")
    except ConnectionRefusedError:
        return False
    finally:
        c.close()


if __name__ == "__main__":
    url = "http://127.0.0.1:8766/"
    if existing():
        webbrowser.open(url)
    else:
        print("本地只读观察席，保留窗口可随时回看。按 Ctrl+C 停止。")
        threading.Timer(0.6, webbrowser.open, args=(url,)).start()
        observer.main()
