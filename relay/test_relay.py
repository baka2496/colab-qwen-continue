"""轉接站自動測試：python test_relay.py（不需要 Colab 開著）"""
import json, os, subprocess, sys, tempfile, time, urllib.error, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
PORT = 18097
results = []


def check(name, ok, detail=""):
    results.append(ok)
    print(("通過 " if ok else "失敗 ") + name + (f"（{detail}）" if detail else ""))


def notebook(*outputs):
    return {"cells": [{"cell_type": "code", "outputs": [{"output_type": "stream", "text": o}]} for o in outputs]}


def post(path="/v1/chat/completions"):
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}{path}", data=b'{"model":"x","messages":[]}',
                                 headers={"Content-Type": "application/json"})
    try:
        r = urllib.request.urlopen(req, timeout=60)
        return r.status, r.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8")


nb_path = os.path.join(tempfile.mkdtemp(), "nb.ipynb")
json.dump(notebook("還沒有網址"), open(nb_path, "w", encoding="utf-8"))
env = dict(os.environ, RELAY_PORT=str(PORT), RELAY_NOTEBOOK=nb_path, RELAY_NO_BROWSER="1",
           RELAY_LOG=os.path.join(os.path.dirname(nb_path), "relay.log"),
           RELAY_REMIND_MINUTES="0.02", RELAY_REMIND_CHECK_SECONDS="0.5",
           RELAY_REMIND_OFF_FILE=os.path.join(os.path.dirname(nb_path), "remind_off"))  # 提醒調成約 1 秒，測得到
proc = subprocess.Popen([sys.executable, os.path.join(HERE, "relay.py")], env=env)
try:
    time.sleep(1.5)
    # 0. 同一個 port 只能有一份轉接站（Windows 上曾經同時跑兩份）
    second = subprocess.Popen([sys.executable, os.path.join(HERE, "relay.py")], env=env)
    try:
        second.wait(timeout=10)
        check("第二份會自己結束", True)
    except subprocess.TimeoutExpired:
        second.terminate()
        check("第二份會自己結束", False, "兩份同時在跑")
    # 1. 筆記本裡還沒有網址 → 回 503 + 中文說明
    code, body = post()
    check("沒有網址時回中文提示", code == 503 and "Colab 斷線了" in body, f"{code}")

    # 2. 讀「最後一次」的網址和密碼（舊的輸出不能被拿來用）
    json.dump(notebook(
        'COLAB_QWEN_URL=https://old-dead-one.trycloudflare.com/v1`nCOLAB_QWEN_KEY=sk-OLDOLDOLDOLDOLDOLD`n',
        'COLAB_QWEN_URL=None/v1`nCOLAB_QWEN_KEY=sk-NONENONENONENONE`n',
        'COLAB_QWEN_URL=https://this-tunnel-does-not-exist-xyz.trycloudflare.com/v1`nCOLAB_QWEN_KEY=sk-NEWNEWNEWNEWNEWNEW`n'),
        open(nb_path, "w", encoding="utf-8"))
    time.sleep(0.2)
    st = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/status").read())
    check("讀到最新網址", st["colab_host"] == "this-tunnel-does-not-exist-xyz.trycloudflare.com", st["colab_host"])

    # 3. 網址已失效 → 不會卡住，回 503 中文提示
    t = time.time()
    code, body = post()
    check("網址失效時回中文提示", code == 503 and "連不上" in body, f"{code}，{round(time.time() - t, 1)} 秒")

    # 4. 不是 /v1 的路徑不轉接
    code, _ = post("/other")
    check("只轉接 /v1", code == 404, str(code))

    # 5. 筆記本被改名（真的發生過：Untitled0 → Qwen）→ 一樣讀得到新網址
    folder = os.path.dirname(nb_path)
    time.sleep(1.1)
    json.dump(notebook('COLAB_QWEN_URL=https://renamed-notebook-xyz.trycloudflare.com/v1`n'
                       'COLAB_QWEN_KEY=sk-RENAMEDRENAMED`n'),
              open(os.path.join(folder, "Qwen.ipynb"), "w", encoding="utf-8"))
    os.remove(nb_path)
    st = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/status").read())
    check("筆記本改名後還是讀得到", st["colab_host"] == "renamed-notebook-xyz.trycloudflare.com", st["colab_host"])

    # 6. 資料夾裡另一份比較新、但沒有網址的筆記本，不能蓋掉
    time.sleep(1.1)
    json.dump(notebook("別的筆記本"), open(os.path.join(folder, "other.ipynb"), "w", encoding="utf-8"))
    st = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/status").read())
    check("別的新筆記本不會蓋掉網址", st["colab_host"] == "renamed-notebook-xyz.trycloudflare.com", st["colab_host"])

    # 7. 每小時提醒：Colab 已經關了（網址連不上）就不跳通知吵人
    time.sleep(4)
    log_text = open(env["RELAY_LOG"], encoding="utf-8").read()
    # 7b. 提醒開關：關掉 → 狀態變 false、檔案出現；再切一次 → 打開
    get = lambda p: json.loads(urllib.request.urlopen(f"http://127.0.0.1:{PORT}{p}").read())
    check("一開始提醒是開的", get("/remind")["remind"] is True)
    check("可以關掉提醒", get("/remind/off")["remind"] is False and os.path.exists(env["RELAY_REMIND_OFF_FILE"]))
    check("切換一次會打開", get("/remind/toggle")["remind"] is True and not os.path.exists(env["RELAY_REMIND_OFF_FILE"]))
    check("Colab 關了不提醒", "Colab 沒開，不提醒" in log_text and "跳出提醒" not in log_text
          and "不跳通知" not in log_text)
finally:
    proc.terminate()

# 8. 自動附加的設定（關掉長時間思考）：沒寫的補上、請求自己寫的不蓋掉、不是 JSON 不動
os.environ["RELAY_EXTRA_BODY"] = '{"think": false}'
sys.path.insert(0, HERE)
import relay  # noqa: E402
a = json.loads(relay.add_extra(b'{"model":"x","messages":[]}'))
b = json.loads(relay.add_extra(b'{"model":"x","think":true}'))
check("自動加上 think=false", a.get("think") is False and a["model"] == "x", str(a))
check("請求自己寫的值不被蓋掉", b.get("think") is True, str(b))
check("不是 JSON 原封不動", relay.add_extra(b"not json") == b"not json")

# 9. 提醒時間：滿 60 分鐘才提醒、設 0 就不提醒
check("59 分鐘還不提醒", not relay.remind_due(1000 + 59 * 60, 1000, 3600))
check("60 分鐘提醒", relay.remind_due(1000 + 60 * 60, 1000, 3600))
check("設 0 不提醒", not relay.remind_due(10 ** 9, 0, 0))

print(f"{sum(results)}/{len(results)}", "全部通過" if all(results) else "有失敗")
sys.exit(0 if all(results) else 1)
