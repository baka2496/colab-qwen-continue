"""Telegram 提醒自動測試：python relay/test_telegram.py（不用網路，用假的 Telegram 伺服器）"""
import json, os, subprocess, sys, tempfile, threading, time, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
PORT, TG_PORT = 18098, 18099
results, sent = [], []
inbox = []  # 假裝使用者傳給機器人的訊息


def check(name, ok, detail=""):
    results.append(ok)
    print(("通過 " if ok else "失敗 ") + name + (f"（{detail}）" if detail else ""))


def msg(chat_id, text, chat_type="private"):
    return {"message": {"chat": {"id": chat_id, "type": chat_type}, "text": text}}


class FakeTelegram(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        method = self.path.rsplit("/", 1)[-1]
        ok_token = self.path.startswith("/botTEST-TOKEN/")
        if method == "sendMessage":
            sent.append(body)
            result = {"message_id": len(sent)}
        else:  # getUpdates：有訊息就給一則，沒有就等一下回空的（模擬長輪詢）
            time.sleep(0.3)
            result = []
            if inbox:
                u = inbox.pop(0)
                u["update_id"] = body.get("offset", 1)
                result = [u]
        data = json.dumps({"ok": ok_token, "result": result if ok_token else None}).encode()
        self.send_response(200 if ok_token else 401)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def wait_until(cond, sec=8):
    end = time.time() + sec
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.2)
    return False


class QuietServer(ThreadingHTTPServer):
    def handle_error(self, *a):  # 關掉轉接站時長輪詢被切斷是正常的，不要印一堆錯誤
        pass


tg = QuietServer(("127.0.0.1", TG_PORT), FakeTelegram)
threading.Thread(target=tg.serve_forever, daemon=True).start()
tmp = tempfile.mkdtemp()
chat_file = os.path.join(tmp, "telegram_chat.txt")
env = dict(os.environ, RELAY_PORT=str(PORT), RELAY_NOTEBOOK=tmp, RELAY_NO_BROWSER="1",
           RELAY_LOG=os.path.join(tmp, "relay.log"), RELAY_REMIND_OFF_FILE=os.path.join(tmp, "remind_off"),
           RELAY_TG_API=f"http://127.0.0.1:{TG_PORT}", RELAY_TG_CHAT_FILE=chat_file, COLAB_TG_TOKEN="TEST-TOKEN")
proc = subprocess.Popen([sys.executable, os.path.join(HERE, "relay.py")], env=env)
remind = lambda p="": json.loads(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/remind{p}").read())["remind"]
try:
    time.sleep(1.5)
    # 1. 第一個私訊的人被記下來，收到綁定成功
    inbox.append(msg(111, "/start"))
    check("第一個私訊的人綁定", wait_until(lambda: os.path.exists(chat_file)) and open(chat_file).read() == "111")
    check("綁定後回覆說明", wait_until(lambda: any("綁定完成" in s["text"] and s["chat_id"] == 111 for s in sent)))
    # 2. 傳 /off → 提醒關掉；/on → 打開
    inbox.append(msg(111, "/off"))
    check("傳 /off 關掉提醒", wait_until(lambda: remind() is False))
    inbox.append(msg(111, "/on"))
    check("傳 /on 打開提醒", wait_until(lambda: remind() is True))
    # 3. 別人傳 /off 不理他（提醒還是開的、也不回他）
    inbox.append(msg(999, "/off"))
    time.sleep(2)
    check("陌生人不能關提醒", remind() is True and not any(s["chat_id"] == 999 for s in sent))
    # 4. 群組訊息不理
    inbox.append(msg(-5, "/off", "group"))
    time.sleep(2)
    check("群組訊息不理", remind() is True)
    # 5. /status 回狀態
    inbox.append(msg(111, "/status"))
    check("/status 回狀態", wait_until(lambda: any("提醒：開" in s["text"] for s in sent)))
    # 6. 紀錄裡不能有 token
    check("紀錄沒有 token", "TEST-TOKEN" not in open(env["RELAY_LOG"], encoding="utf-8").read())
finally:
    proc.terminate()  # 假的 Telegram 伺服器繼續用（Linux 上關掉馬上重開同一個 port 會失敗）

# 7. 直接呼叫 notify：有 token 就傳 Telegram、不跳電腦視窗
os.environ.update(COLAB_TG_TOKEN="TEST-TOKEN", RELAY_TG_API=f"http://127.0.0.1:{TG_PORT}",
                  RELAY_TG_CHAT_FILE=chat_file, RELAY_LOG=os.path.join(tmp, "relay2.log"),
                  RELAY_NOTEBOOK=tmp, RELAY_NO_BROWSER="1")
sys.path.insert(0, HERE)
import relay  # noqa: E402
n = len(sent)
relay.notify(relay.REMIND_TITLE, relay.REMIND_TEXT.format(m=60, page="https://colab.example/x"))
check("提醒傳到 Telegram", len(sent) == n + 1 and "Colab 該點一下了" in sent[-1]["text"] and "/off" in sent[-1]["text"])
check("沒有開電腦小視窗", not relay._popup_open.is_set())

# 8. Colab 斷線要通知、恢復不通知；到提醒時間但 Colab 已關不提醒；關掉提醒後斷線也不通知
alive = {"v": True}
relay.colab_alive = lambda url, key: alive["v"]
relay.read_endpoint = lambda force=False: ("https://this-tunnel-does-not-exist-xyz.trycloudflare.com/v1", "k")
relay.REMIND_EVERY, relay.PROBE_EVERY = 3600, 300
relay.set_reminders(True)
t = time.time()
relay._state.update(alive=None, since=t)
relay.remind_tick(t + 301)            # 第一次確認：活著，不用通知
n = len(sent)
alive["v"] = False
relay.remind_tick(t + 602)            # 斷線了 → 通知
check("Colab 斷線會通知", len(sent) == n + 1 and "Colab 斷線了" in sent[-1]["text"], sent[-1]["text"][:20])
relay.remind_tick(t + 3700)           # 到提醒時間但 Colab 關著 → 不提醒
check("Colab 關著不提醒點一下", len(sent) == n + 1)
alive["v"] = True
relay.remind_tick(t + 4100)           # 恢復 → 不通知（2026-12-21 使用者說不要這個通知）
check("Colab 恢復不跳通知", len(sent) == n + 1 and not any("Colab 好了" in m["text"] for m in sent))
relay._state["since"] = t + 4100
relay.remind_tick(t + 4100 + 3600)    # 活著且滿 60 分鐘 → 提醒
check("滿 60 分鐘提醒點一下", len(sent) == n + 2 and "該點一下" in sent[-1]["text"])
relay.set_reminders(False)
alive["v"] = False
relay.remind_tick(t + 9000)
check("關掉提醒後斷線也不通知", len(sent) == n + 2)
relay.set_reminders(True)

# 9. 筆記本資料夾消失（Google 雲端硬碟沒開）：/status 要提醒，remind_tick 不誤報「Colab 斷線了」
relay.NOTEBOOK = os.path.join(tmp, "missing_drive_folder")
relay.AUTO_DRIVE = False
check("/status 遇到資料夾消失會提醒雲端硬碟", "雲端硬碟" in relay.status_text(), relay.status_text())
relay._state.update(alive=True, since=t + 10000)
relay._probe["last"] = 0.0
alive["v"] = False
n2 = len(sent)
relay.remind_tick(t + 10500)
check("資料夾消失時通知雲端硬碟沒開、不誤報 Colab 斷線",
      len(sent) == n2 + 1 and "找不到雲端硬碟資料夾" in sent[-1]["text"] and "Colab 斷線了" not in sent[-1]["text"],
      sent[-1]["text"][:40] if len(sent) > n2 else "沒傳通知")
tg.shutdown()

print(f"{sum(results)}/{len(results)}", "全部通過" if all(results) else "有失敗")
sys.exit(0 if all(results) else 1)
