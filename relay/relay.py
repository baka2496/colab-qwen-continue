"""Colab 自動轉接站（開機自動在背景執行）

Continue 固定連 http://127.0.0.1:8097/v1，這支程式再幫忙轉到 Colab 目前的網址。
Colab 每次重開，網址和密碼都會變；這支程式會到 Google 雲端硬碟同步下來的
筆記本檔（.ipynb，路徑寫在 relay_config.json）裡，自動讀出最新的網址和密碼，所以不用再手動更新設定。

Colab 本身斷線時（Google 規定要有人在網頁上按），會自動幫你打開 Colab 網頁，
你只要按「重新連線」→「全部執行」就好，其他都自動。
"""
import http.client
import json
import os
import re
import ssl
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

HERE = os.path.dirname(os.path.abspath(__file__))
# 個人設定放在 relay_config.json（不上傳 GitHub），範例見 relay_config.example.json
try:
    with open(os.path.join(HERE, "relay_config.json"), encoding="utf-8") as _f:
        _CFG = json.load(_f)
except (OSError, ValueError):
    _CFG = {}

PORT = int(os.environ.get("RELAY_PORT", _CFG.get("port", 8097)))
NOTEBOOK = os.environ.get("RELAY_NOTEBOOK", _CFG.get("notebook", ""))
COLAB_PAGE = _CFG.get("colab_page", "https://colab.research.google.com/")
NO_BROWSER = os.environ.get("RELAY_NO_BROWSER") == "1"
OPEN_PAGE_EVERY = 15 * 60  # 斷線時最多每 15 分鐘幫你開一次 Colab 網頁
LOG = os.environ.get("RELAY_LOG", os.path.join(HERE, "relay.log"))  # 測試時寫到別處，不弄髒正式紀錄

URL_RE = re.compile(r"COLAB_QWEN_URL=(https://[a-z0-9\-]+\.trycloudflare\.com/v1)")
KEY_RE = re.compile(r"COLAB_QWEN_KEY=([A-Za-z0-9_\-]{16,})")

_lock = threading.Lock()
_state = {"url": None, "key": None, "mtime": None, "last_open": 0.0}


def log(msg):
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")
    except OSError:
        pass


def read_endpoint(force=False):
    """從筆記本檔讀出最新的網址和密碼（檔案有變才重讀）。"""
    with _lock:
        try:
            mtime = os.path.getmtime(NOTEBOOK)
        except OSError:
            return _state["url"], _state["key"]
        if force or mtime != _state["mtime"]:
            try:
                with open(NOTEBOOK, encoding="utf-8") as f:
                    nb = json.load(f)
                text = ""
                for cell in nb.get("cells", []):
                    for out in cell.get("outputs", []):
                        t = out.get("text", "")
                        text += "".join(t) if isinstance(t, list) else str(t)
                urls, keys = URL_RE.findall(text), KEY_RE.findall(text)
                if urls and keys:
                    if urls[-1] != _state["url"]:
                        log(f"讀到新網址：{urlsplit(urls[-1]).hostname}")
                    _state["url"], _state["key"] = urls[-1], keys[-1]
                _state["mtime"] = mtime
            except (OSError, ValueError) as e:
                log(f"讀筆記本失敗：{e}")
        return _state["url"], _state["key"]


def open_colab_page():
    now = time.time()
    with _lock:
        if now - _state["last_open"] < OPEN_PAGE_EVERY:
            return
        _state["last_open"] = now
    log("Colab 連不上，幫忙打開 Colab 網頁")
    if not NO_BROWSER:
        webbrowser.open(COLAB_PAGE)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def _send_json(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _offline(self, why):
        open_colab_page()
        self._send_json(503, {"error": {
            "message": "Colab 斷線了（" + why + "）。已幫你打開 Colab 網頁：按「重新連線」，"
                       "再按「全部執行」，等大約 4 分鐘後重送訊息即可，設定不用改。",
            "type": "colab_offline"}})

    def _forward(self, url, key, body):
        u = urlsplit(url)
        conn = http.client.HTTPSConnection(u.hostname, 443, timeout=600,
                                           context=ssl.create_default_context())
        path = u.path.rstrip("/") + self.path[len("/v1"):]
        headers = {k: v for k, v in self.headers.items()
                   if k.lower() not in ("host", "authorization", "content-length", "connection",
                                        "accept-encoding")}
        headers["Authorization"] = "Bearer " + key
        if body is not None:
            headers["Content-Length"] = str(len(body))
        conn.request(self.command, path, body=body, headers=headers)
        return conn, conn.getresponse()

    def _handle(self):
        if self.path == "/status":
            url, _ = read_endpoint()
            return self._send_json(200, {"colab_host": urlsplit(url).hostname if url else None})
        if not self.path.startswith("/v1"):
            return self._send_json(404, {"error": {"message": "只轉接 /v1"}})
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n) if n else None

        resp = conn = None
        why = "還沒讀到 Colab 網址"
        for attempt in range(2):
            url, key = read_endpoint(force=attempt > 0)
            if not url:
                break
            try:
                conn, resp = self._forward(url, key, body)
            except OSError as e:  # 網址失效、DNS 查不到、連不上
                why, resp = f"連不上 {urlsplit(url).hostname}", None
                log(f"{why}：{e}")
                continue
            if resp.status in (401, 502, 503, 530):  # 密碼換了或通道關了 → 重讀一次
                why = f"Colab 回應 {resp.status}"
                if attempt == 0:
                    resp.read()
                    conn.close()
                    resp = None
                    continue
            break
        if resp is None:
            return self._offline(why)

        self.send_response(resp.status)
        for k, v in resp.getheaders():
            if k.lower() not in ("transfer-encoding", "content-length", "connection",
                                 "content-encoding"):
                self.send_header(k, v)
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        try:
            while True:
                chunk = resp.read1(65536)
                if not chunk:
                    break
                self.wfile.write(b"%x\r\n%s\r\n" % (len(chunk), chunk))
                self.wfile.flush()
            self.wfile.write(b"0\r\n\r\n")
        finally:
            conn.close()

    do_GET = do_POST = _handle


class SingleServer(ThreadingHTTPServer):
    # Windows 上「可重複使用位址」會讓兩份轉接站搶同一個 port 都成功，所以關掉並改成獨占
    allow_reuse_address = False
    daemon_threads = True

    def server_bind(self):
        import socket
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def main():
    try:
        server = SingleServer(("127.0.0.1", PORT), Handler)
    except OSError:
        log("已經有一份在執行，這份不啟動")
        return
    read_endpoint(force=True)
    log(f"轉接站啟動：http://127.0.0.1:{PORT}/v1")
    server.serve_forever()


if __name__ == "__main__":
    main()
