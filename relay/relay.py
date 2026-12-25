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
import subprocess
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
# 筆記本資料夾不見時（通常是 Google 雲端硬碟電腦版關掉了，G 槽消失），自動幫忙重開並等同步
AUTO_DRIVE = os.environ.get("RELAY_AUTO_DRIVE", "0" if NO_BROWSER else "1") != "0"
DRIVE_EXE = os.environ.get("RELAY_DRIVE_EXE", "").strip()
DRIVE_WAIT = float(os.environ.get("RELAY_DRIVE_WAIT_SECONDS", 25))
DRIVE_POLL = float(os.environ.get("RELAY_DRIVE_POLL_SECONDS", 1))
DRIVE_COOLDOWN = float(os.environ.get("RELAY_DRIVE_COOLDOWN_SECONDS", 300))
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
_drive_lock = threading.Lock()
_state = {"url": None, "key": None, "mtime": None, "last_open": 0.0,
          "since": time.time(), "folder_missing": False,
          "last_drive_launch": 0.0}  # since：上次「有人碰過 Colab」的時間（Colab 剛重開、或剛提醒過）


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


def _notebook_folder():
    """設定可以填資料夾或任一份 .ipynb；就算磁碟還沒掛載也要還原出正確的資料夾路徑。"""
    if not NOTEBOOK:
        return ""
    return os.path.dirname(NOTEBOOK) if NOTEBOOK.lower().endswith(".ipynb") else NOTEBOOK


def folder_exists():
    folder = _notebook_folder()
    return bool(folder) and os.path.isdir(folder)


def folder_missing():
    """有設定筆記本路徑，但那個資料夾目前不存在（例如 Google 雲端硬碟電腦版關掉、G 槽消失）。"""
    folder = _notebook_folder()
    return bool(folder) and not os.path.isdir(folder)


def _candidates():
    """筆記本可能被改名，所以看整個資料夾（設定可以填資料夾或任一份筆記本），最近改過的排前面。"""
    folder = _notebook_folder()
    if not folder:
        return []
    files = []
    try:
        for name in os.listdir(folder):
            if name.lower().endswith(".ipynb"):
                p = os.path.join(folder, name)
                try:
                    files.append((os.path.getmtime(p), p))
                except OSError:
                    pass
    except OSError:
        return []
    files.sort(reverse=True)
    return files


def read_endpoint(force=False):
    """從雲端硬碟的筆記本讀出最新的網址和密碼（檔案有變才重讀）。

    找「最近改過、而且裡面有網址」的那一份，所以筆記本改名、複製一份新的也能自動跟上。
    """
    with _lock:
        if force:
            _cache.clear()
        if folder_missing():
            if not _state["folder_missing"]:
                _state["folder_missing"] = True
                log(f"找不到筆記本資料夾（{_notebook_folder()}），Google 雲端硬碟電腦版可能沒開")
            return _state["url"], _state["key"]
        if _state["folder_missing"]:
            _state["folder_missing"] = False
            log(f"筆記本資料夾已恢復：{_notebook_folder()}")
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


def find_google_drive():
    """找出 Google 雲端硬碟電腦版（GoogleDriveFS.exe）的執行檔路徑。"""
    if DRIVE_EXE:
        return DRIVE_EXE if os.path.isfile(DRIVE_EXE) else None
    if sys.platform != "win32":
        return None
    try:
        import winreg
        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\{6BBAE539-2232-434A-A4E5-9A33560C6283}",
        ) as k:
            exe, _ = winreg.QueryValueEx(k, "InstallLocation")
            if exe and exe.lower().endswith("googledrivefs.exe") and os.path.isfile(exe):
                return exe
    except OSError:
        pass
    base = os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "Google", "Drive File Stream")
    try:
        subs = sorted(
            (os.path.getmtime(os.path.join(base, d)), os.path.join(base, d, "GoogleDriveFS.exe"))
            for d in os.listdir(base)
        )
        for _, exe in reversed(subs):
            if os.path.isfile(exe):
                return exe
    except OSError:
        pass
    return None


def drive_running():
    """檢查 Google 雲端硬碟電腦版是不是已經在背景執行。"""
    if sys.platform != "win32":
        return False
    try:
        out = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq GoogleDriveFS.exe", "/NH"],
            capture_output=True, text=True, timeout=5,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).stdout
        return "googledrivefs.exe" in out.lower()
    except (OSError, subprocess.SubprocessError):
        return False


def launch_google_drive(exe):
    """啟動 Google 雲端硬碟電腦版（不開黑窗、獨立於轉接站之外）。"""
    if sys.platform == "win32":
        os.startfile(exe)
    else:
        subprocess.Popen([exe], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def try_recover_drive(dead_url=None):
    """筆記本資料夾不見時，嘗試自動啟動 Google 雲端硬碟並等它掛載與同步新網址。

    回傳 (status, tried_launch)：
    - "recovered"：資料夾恢復且讀到可用的 Colab 網址
    - "folder_ok"：資料夾其實已經恢復（但裡面還沒有可用的新網址）
    - "still_stale"：剛啟動雲端硬碟、資料夾出現了，但等完仍沒讀到可用的新網址
    - "folder_missing"：資料夾還是找不到
    """
    with _drive_lock:
        if not folder_missing():
            u, k = read_endpoint(force=True)
            if u and (u != dead_url or colab_alive(u, k)):
                return "recovered", False
            return "folder_ok", False

        folder = _notebook_folder()
        if not AUTO_DRIVE:
            read_endpoint()
            return "folder_missing", False
        if drive_running():
            log(f"找不到筆記本資料夾（{folder}），但 Google 雲端硬碟已在執行，不重複啟動")
            return "folder_missing", False
        now = time.time()
        if _state["last_drive_launch"] and now - _state["last_drive_launch"] < DRIVE_COOLDOWN:
            return "folder_missing", True
        exe = find_google_drive()
        if not exe:
            log(f"找不到筆記本資料夾（{folder}），且找不到 Google 雲端硬碟執行檔")
            return "folder_missing", False

        _state["last_drive_launch"] = now
        try:
            launch_google_drive(exe)
        except OSError as e:
            log(f"自動啟動 Google 雲端硬碟失敗：{e}")
            return "folder_missing", False
        log(f"找不到筆記本資料夾（{folder}），已自動啟動 Google 雲端硬碟，等待同步（最多 {DRIVE_WAIT:g} 秒）…")

        deadline = time.time() + DRIVE_WAIT
        checked_dead = {dead_url} if dead_url else set()
        while True:
            if not folder_missing():
                u, k = read_endpoint(force=True)
                if u and u not in checked_dead:
                    if colab_alive(u, k):
                        log(f"Google 雲端硬碟已恢復並連上新網址：{urlsplit(u).hostname}")
                        return "recovered", True
                    checked_dead.add(u)
            if time.time() >= deadline:
                break
            time.sleep(min(DRIVE_POLL, max(0.0, deadline - time.time())))

        if folder_missing():
            log(f"已啟動 Google 雲端硬碟，但等了 {DRIVE_WAIT:g} 秒仍找不到資料夾（{folder}）")
            return "folder_missing", True
        log(f"Google 雲端硬碟已恢復，但等了 {DRIVE_WAIT:g} 秒仍沒讀到可用的新網址")
        return "still_stale", True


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
REMIND_TEXT = ("已經約 {m} 分鐘沒碰 Colab 網頁，打開 Colab 隨便點一下，免得閒置被斷線。\n{page}\n"
               "不用了就在 Colab 刪除執行階段，或傳 /off 關掉提醒。")
PROBE_EVERY = float(os.environ.get("RELAY_PROBE_SECONDS", 300))  # 多久確認一次 Colab 還活著（斷線要馬上通知你）

# Telegram 機器人：token 放在使用者環境變數 COLAB_TG_TOKEN（不寫進任何設定檔）。
# 第一個傳訊息給機器人的人會被記下來（relay/telegram_chat.txt），之後只聽他的、只傳給他。
TG_TOKEN = os.environ.get("COLAB_TG_TOKEN", "").strip()
TG_API = os.environ.get("RELAY_TG_API", "https://api.telegram.org")  # 測試時換成假的伺服器
TG_CHAT_FILE = os.environ.get("RELAY_TG_CHAT_FILE", os.path.join(HERE, "telegram_chat.txt"))
TG_HELP = "指令：/on 打開提醒、/off 關掉提醒、/status 看 Colab 和提醒的狀態"


def tg_call(method, params, timeout=20):
    import urllib.request
    req = urllib.request.Request(f"{TG_API}/bot{TG_TOKEN}/{method}", data=json.dumps(params).encode("utf-8"),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.load(r).get("result")
    except (OSError, ValueError) as e:
        log(f"Telegram {method} 失敗：{type(e).__name__}")  # 不印細節，避免把 token 寫進紀錄
        return None


def tg_chat():
    try:
        return open(TG_CHAT_FILE, encoding="utf-8").read().strip() or None
    except OSError:
        return None


def tg_send(text):
    chat = tg_chat()
    if not chat:
        log("還沒有人傳訊息給 Telegram 機器人，不知道要傳給誰")
        return False
    return tg_call("sendMessage", {"chat_id": chat, "text": text, "disable_web_page_preview": True}) is not None


def status_text():
    url, _ = read_endpoint()
    alive = _state.get("alive")
    colab = "開著" if alive else ("連不上" if alive is False else "還沒確認") if url else "還沒開過"
    lines = [
        f"Colab：{colab}",
        f"提醒：{'開' if reminders_on() else '關'}（每 {REMIND_EVERY / 60:g} 分鐘）",
    ]
    if folder_missing():
        lines.append(f"注意：找不到雲端硬碟資料夾（{_notebook_folder()}），Google 雲端硬碟電腦版可能沒開")
    return "\n".join(lines)


def tg_handle(msg):
    """處理一則 Telegram 訊息；回傳要回覆的文字。"""
    chat = str(msg.get("chat", {}).get("id", ""))
    if msg.get("chat", {}).get("type") != "private" or not chat:
        return None
    saved = tg_chat()
    if not saved:
        open(TG_CHAT_FILE, "w", encoding="utf-8").write(chat)
        log("Telegram 機器人綁定完成")
        return "綁定完成，之後 Colab 的提醒會傳到這裡。\n" + TG_HELP
    if chat != saved:
        return None  # 別人找到這個機器人也不理他
    cmd = (msg.get("text") or "").strip().split("@")[0].lower()
    if cmd == "/on":
        set_reminders(True)
        return "提醒已打開。\n" + status_text()
    if cmd == "/off":
        set_reminders(False)
        return "提醒已關掉，Colab 斷線也不會通知。要再打開傳 /on。"
    if cmd == "/status":
        return status_text()
    return TG_HELP


def tg_loop():
    offset = None
    while True:
        params = {"timeout": 50}
        if offset is not None:
            params["offset"] = offset
        updates = tg_call("getUpdates", params, timeout=60)
        if updates is None:
            time.sleep(10)
            continue
        for u in updates:
            offset = u["update_id"] + 1
            reply = tg_handle(u.get("message") or {})
            if reply:
                tg_call("sendMessage", {"chat_id": u["message"]["chat"]["id"], "text": reply,
                                        "disable_web_page_preview": True})


_popup_open = threading.Event()


def notify(title, text):
    """有設 Telegram 機器人就傳到手機；沒設才在電腦跳最上層小視窗（Windows 通知被關掉也看得到）。"""
    if TG_TOKEN:
        if tg_send(f"{title}\n{text}"):
            log(f"已傳 Telegram：{title}")
        return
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


_probe = {"last": 0.0}


def remind_tick(now):
    """檢查一次：Colab 斷線就通知（恢復只記紀錄）；到了提醒時間、Colab 還開著就提醒。"""
    url, key = read_endpoint()  # 每次都看一下：Colab 重開會換新網址，那就重新計時
    due = reminders_on() and remind_due(now, _state["since"], REMIND_EVERY)
    if url and (due or now - _probe["last"] >= PROBE_EVERY):
        _probe["last"] = now
        before, alive = _state.get("alive"), colab_alive(url, key)
        if before is True and not alive and folder_missing():
            # 筆記本資料夾不見時先嘗試恢復雲端硬碟，避免 Colab 其實只是換新網址卻誤報斷線
            st, _ = try_recover_drive(dead_url=url)
            if st == "recovered":
                url, key = read_endpoint(force=True)
                alive = True
        _state["alive"] = alive
        if reminders_on() and before is True and not alive:
            if folder_missing():
                notify(
                    "找不到雲端硬碟資料夾",
                    f"連不上舊的 Colab 網址，而且找不到 {_notebook_folder()}，"
                    "可能是 Google 雲端硬碟電腦版關掉了（不一定是 Colab 斷線）。回電腦打開 Google 雲端硬碟即可恢復同步。",
                )
            else:
                notify("Colab 斷線了", "要繼續用的話，回電腦打開 Colab，按「重新連線」→「全部執行」，約 7 分鐘後就能用。\n" + COLAB_PAGE)
        elif before is False and alive:
            # 2026-12-21 使用者說不要「Colab 好了」這個通知：恢復時只記紀錄，不跳視窗、不傳手機
            log("Colab 重新連上了（不通知）")
    if not due:
        return
    if url and _state.get("alive"):  # Colab 已經關了就不吵你
        notify(REMIND_TITLE, REMIND_TEXT.format(m=round((now - _state["since"]) / 60), page=COLAB_PAGE))
    else:
        log("到了提醒時間，但 Colab 沒開，不提醒")
    _state["since"] = now  # 不管有沒有跳，都再等一輪


def remind_loop():
    while True:
        time.sleep(REMIND_CHECK)
        try:
            remind_tick(time.time())
        except Exception as e:  # 提醒出錯不能讓轉接站本身掛掉
            log(f"提醒檢查出錯：{e!r}")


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
            "message": "Colab 斷線了（" + why + "）。如果 Colab 其實開著，請在 Colab 按 Ctrl+S 存檔"
                       "並確認 Google 雲端硬碟有在同步；否則已幫你打開 Colab 網頁：按「重新連線」，"
                       "再按「全部執行」，等大約 5～8 分鐘後重送訊息即可，設定不用改。",
            "type": "colab_offline"}})

    def _drive_missing(self, tried):
        folder = _notebook_folder()
        hint = ("已嘗試自動啟動但還沒出現，請手動打開「Google 雲端硬碟」電腦版並確認登入狀態，"
                if tried else "請打開「Google 雲端硬碟」電腦版，")
        self._send_json(503, {"error": {
            "message": f"找不到雲端硬碟的筆記本資料夾（{folder}），這不是 Colab 斷線，"
                       f"是 Google 雲端硬碟電腦版沒開（或還沒掛載）。{hint}等資料夾出現後再重送訊息。",
            "type": "drive_missing"}})

    def _drive_restarted_stale(self, why):
        self._send_json(503, {"error": {
            "message": f"Google 雲端硬碟剛重新啟動，但筆記本裡還是舊的網址（{why}）。"
                       "可能雲端硬碟還在同步，請等 10～20 秒再重送；若還是不行，請確認 Colab 是否已斷線，"
                       "或在 Colab 網頁按 Ctrl+S 存檔。",
            "type": "drive_syncing"}})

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
            return self._send_json(200, {
                "colab_host": urlsplit(url).hostname if url else None,
                "notebook_folder_ok": folder_exists(),
            })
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
                if attempt == 0 and folder_missing():
                    st, tried = try_recover_drive(dead_url=None)
                    if st == "folder_missing":
                        return self._drive_missing(tried)
                    if st == "still_stale":
                        return self._drive_restarted_stale("筆記本裡還沒有 Colab 網址")
                    continue
                break
            try:
                conn, resp = self._forward(url, key, body)
            except OSError as e:  # 網址失效、DNS 查不到、連不上
                why, resp = f"連不上 {urlsplit(url).hostname}", None
                log(f"{why}：{e}")
                if attempt == 0 and folder_missing():
                    st, tried = try_recover_drive(dead_url=url)
                    if st == "folder_missing":
                        return self._drive_missing(tried)
                    if st == "still_stale":
                        return self._drive_restarted_stale(why)
                continue
            if resp.status in (401, 502, 503, 530):  # 密碼換了或通道關了 → 重讀一次
                why = f"Colab 回應 {resp.status}"
                if attempt == 0:
                    resp.read()
                    conn.close()
                    resp = None
                    if folder_missing():
                        st, tried = try_recover_drive(dead_url=url)
                        if st == "folder_missing":
                            return self._drive_missing(tried)
                        if st == "still_stale":
                            return self._drive_restarted_stale(why)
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
    if TG_TOKEN:
        threading.Thread(target=tg_loop, daemon=True).start()
    log(f"轉接站啟動：http://127.0.0.1:{PORT}/v1（每 {REMIND_EVERY / 60:g} 分鐘提醒點 Colab，0 表示不提醒；"
        f"提醒傳到{'Telegram' if TG_TOKEN else '電腦小視窗'}）")
    server.serve_forever()


if __name__ == "__main__":
    main()
