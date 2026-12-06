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
# Colab 網頁太久沒人點會被 Google 斷線（2026-12-06 實測約 2 小時，也有不到 2 小時就斷的）。
# Colab 開著的時候，每隔這麼久跳一次 Windows 通知提醒你去點一下。設 0 就不提醒。
REMIND_EVERY = float(os.environ.get("RELAY_REMIND_MINUTES", _CFG.get("remind_minutes", 60))) * 60
# 提醒開關：這個檔案存在＝關掉提醒（桌面捷徑「Colab 提醒開關」或 http://127.0.0.1:8097/remind/toggle 切換）
REMIND_OFF_FILE = os.environ.get("RELAY_REMIND_OFF_FILE", os.path.join(HERE, "remind_off"))
REMIND_CHECK = float(os.environ.get("RELAY_REMIND_CHECK_SECONDS", 60))  # 多久檢查一次（測試時調短）
LOG = os.environ.get("RELAY_LOG", os.path.join(HERE, "relay.log"))  # 測試時寫到別處，不弄髒正式紀錄
# 每次聊天請求都自動加上的設定（例如關掉模型的長時間思考）。Continue 那邊不用改。
EXTRA_BODY = json.loads(os.environ["RELAY_EXTRA_BODY"]) if os.environ.get("RELAY_EXTRA_BODY") \
    else _CFG.get("extra_body", {})

URL_RE = re.compile(r"COLAB_QWEN_URL=(https://[a-z0-9\-]+\.trycloudflare\.com/v1)")
KEY_RE = re.compile(r"COLAB_QWEN_KEY=([A-Za-z0-9_\-]{16,})")

_lock = threading.Lock()
_state = {"url": None, "key": None, "mtime": None, "last_open": 0.0,
          "since": time.time()}  # since：上次「有人碰過 Colab」的時間（Colab 剛重開、或剛提醒過）


def log(msg):
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")
    except OSError:
        pass


_cache = {}  # 筆記本路徑 → (修改時間, 網址, 密碼)


def _parse_notebook(path, mtime):
    hit = _cache.get(path)
    if hit and hit[0] == mtime:
        return hit[1], hit[2]
    url = key = None
    try:
        with open(path, encoding="utf-8") as f:
            nb = json.load(f)
        text = ""
        for cell in nb.get("cells", []):
            for out in cell.get("outputs", []):
                t = out.get("text", "")
                text += "".join(t) if isinstance(t, list) else str(t)
        urls, keys = URL_RE.findall(text), KEY_RE.findall(text)
        if urls and keys:
            url, key = urls[-1], keys[-1]
    except (OSError, ValueError) as e:
        log(f"讀筆記本失敗：{e}")
    _cache[path] = (mtime, url, key)
    return url, key


def _candidates():
    """筆記本可能被改名，所以看整個資料夾（設定可以填資料夾或任一份筆記本），最近改過的排前面。"""
    folder = NOTEBOOK if os.path.isdir(NOTEBOOK) else os.path.dirname(NOTEBOOK)
    files = []
    try:
        for name in os.listdir(folder):
            if name.lower().endswith(".ipynb"):
                p = os.path.join(folder, name)
                files.append((os.path.getmtime(p), p))
    except OSError:
        pass
    files.sort(reverse=True)
    return files


def read_endpoint(force=False):
    """從雲端硬碟的筆記本讀出最新的網址和密碼（檔案有變才重讀）。

    找「最近改過、而且裡面有網址」的那一份，所以筆記本改名、複製一份新的也能自動跟上。
    """
    with _lock:
        if force:
            _cache.clear()
        for mtime, path in _candidates():
            url, key = _parse_notebook(path, mtime)
            if url and key:
                if url != _state["url"]:
                    log(f"讀到新網址：{urlsplit(url).hostname}（{os.path.basename(path)}）")
                    if _state["url"]:  # Colab 剛重開＝你剛在網頁上按過，提醒重新計時
                        _state["since"] = time.time()
                _state["url"], _state["key"] = url, key
                break
        return _state["url"], _state["key"]


def add_extra(body):
    """把 EXTRA_BODY 加進請求；請求自己有寫的值優先。不是 JSON 就原封不動。"""
    try:
        data = json.loads(body)
    except ValueError:
        return body
    if not isinstance(data, dict):
        return body
    for k, v in EXTRA_BODY.items():
        data.setdefault(k, v)
    return json.dumps(data, ensure_ascii=False).encode("utf-8")


def open_colab_page():
    now = time.time()
    with _lock:
        if now - _state["last_open"] < OPEN_PAGE_EVERY:
            return
        _state["last_open"] = now
    log("Colab 連不上，幫忙打開 Colab 網頁")
    if not NO_BROWSER:
        webbrowser.open(COLAB_PAGE)


def reminders_on():
    return not os.path.exists(REMIND_OFF_FILE)


def set_reminders(on):
    if on and os.path.exists(REMIND_OFF_FILE):
        os.remove(REMIND_OFF_FILE)
    elif not on:
        open(REMIND_OFF_FILE, "w").close()
    _state["since"] = time.time()  # 剛切換＝人在電腦前，重新計時
    log("提醒已" + ("打開" if on else "關掉"))
    return reminders_on()


def remind_due(now, since, every):
    """距離上次有人碰 Colab 已經超過 every 秒 → 該提醒了（every<=0 表示關掉提醒）。"""
    return every > 0 and now - since >= every


def colab_alive(url, key):
    """輕輕問一下 Colab 還在不在（只是經過通道問模型清單，不算在 Colab 網頁上操作）。"""
    try:
        u = urlsplit(url)
        conn = http.client.HTTPSConnection(u.hostname, 443, timeout=20, context=ssl.create_default_context())
        conn.request("GET", u.path.rstrip("/") + "/models", headers={"Authorization": "Bearer " + key})
        ok = conn.getresponse().status == 200
        conn.close()
        return ok
    except OSError:
        return False


REMIND_TITLE = "Colab 該點一下了"
REMIND_TEXT = "已經約 {m} 分鐘沒碰 Colab 網頁。切到 Colab 分頁隨便點一下，免得閒置被斷線。不用了就在 Colab 刪除執行階段，就不會再提醒。"


_popup_open = threading.Event()


def notify(title, text):
    """跳一個永遠在最上層的小視窗提醒（用 Windows 內建的 MessageBox，不用另外裝東西）。

    不用右下角通知：2026-12-07 發現使用者的 Windows 通知是整個關掉的，通知會被吃掉、完全看不到。
    小視窗 10 分鐘沒按會自己關掉；上一個還開著就不再疊一個新的。
    """
    if NO_BROWSER or sys.platform != "win32":
        log(f"（測試模式，不跳通知）{title}：{text}")
        return
    if _popup_open.is_set():
        return

    def show():
        import ctypes
        _popup_open.set()
        try:
            # MB_OK | MB_ICONINFORMATION | MB_SETFOREGROUND | MB_TOPMOST；最後一個參數是自動關閉的毫秒數
            ctypes.windll.user32.MessageBoxTimeoutW(None, text, title, 0x40 | 0x10000 | 0x40000, 0, 10 * 60 * 1000)
        except (OSError, AttributeError) as e:
            log(f"跳提醒失敗：{e}")
        finally:
            _popup_open.clear()

    threading.Thread(target=show, daemon=True).start()
    log(f"跳出提醒：{title}")


def remind_loop():
    while True:
        time.sleep(REMIND_CHECK)
        url, key = read_endpoint()  # 每次都看一下：Colab 重開會換新網址，那就重新計時
        now = time.time()
        if not reminders_on() or not remind_due(now, _state["since"], REMIND_EVERY):
            continue
        if url and colab_alive(url, key):  # Colab 已經關了就不吵你
            notify(REMIND_TITLE, REMIND_TEXT.format(m=round((now - _state["since"]) / 60)))
        else:
            log("到了提醒時間，但 Colab 沒開，不提醒")
        _state["since"] = now  # 不管有沒有跳，都再等一輪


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
                       "再按「全部執行」，等大約 5～8 分鐘後重送訊息即可，設定不用改。",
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
        if self.path.startswith("/remind"):  # 提醒開關：/remind 看狀態、/remind/on、/remind/off、/remind/toggle
            action = self.path[len("/remind"):].strip("/")
            if action in ("on", "off", "toggle"):
                set_reminders(action == "on" or (action == "toggle" and not reminders_on()))
            elif action:
                return self._send_json(404, {"error": {"message": "只有 /remind/on、/remind/off、/remind/toggle"}})
            return self._send_json(200, {"remind": reminders_on(), "every_minutes": REMIND_EVERY / 60})
        if self.path == "/status":
            url, _ = read_endpoint()
            return self._send_json(200, {"colab_host": urlsplit(url).hostname if url else None})
        if not self.path.startswith("/v1"):
            return self._send_json(404, {"error": {"message": "只轉接 /v1"}})
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n) if n else None
        if body and EXTRA_BODY and self.path.startswith("/v1/chat/completions"):
            body = add_extra(body)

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
        if resp is not None and resp.status in (401, 502, 503, 530):  # 重讀後還是一樣 → Colab 真的關了
            resp.read()
            conn.close()
            resp = None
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
    threading.Thread(target=remind_loop, daemon=True).start()
    log(f"轉接站啟動：http://127.0.0.1:{PORT}/v1（每 {REMIND_EVERY / 60:g} 分鐘提醒點 Colab，0 表示不提醒）")
    server.serve_forever()


if __name__ == "__main__":
    main()
