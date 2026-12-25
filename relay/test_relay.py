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
state_dir = tempfile.mkdtemp()
json.dump(notebook("還沒有網址"), open(nb_path, "w", encoding="utf-8"))
env = dict(os.environ, RELAY_PORT=str(PORT), RELAY_NOTEBOOK=nb_path, RELAY_NO_BROWSER="1",
           RELAY_LOG=os.path.join(state_dir, "relay.log"),
           RELAY_REMIND_MINUTES="0.02", RELAY_REMIND_CHECK_SECONDS="0.5",
           RELAY_REMIND_OFF_FILE=os.path.join(state_dir, "remind_off"))  # 提醒調成約 1 秒，測得到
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
    check("/status 回報資料夾存在", st.get("notebook_folder_ok") is True, str(st))

    # 6b. 模擬 Google 雲端硬碟電腦版關閉（整個筆記本資料夾消失，但記憶體還有舊網址）
    # 必須回報「雲端硬碟沒開」，不能誤報「Colab 斷線了」，也不能亂開 Colab 網頁
    open_count_before = open(env["RELAY_LOG"], encoding="utf-8").read().count("幫忙打開 Colab 網頁")
    hidden_folder = folder + "_hidden"
    os.rename(folder, hidden_folder)
    try:
        st_missing = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/status").read())
        check("資料夾消失時 /status 回報 false", st_missing.get("notebook_folder_ok") is False, str(st_missing))
        code, body = post()
        err = json.loads(body).get("error", {})
        open_count_after = open(env["RELAY_LOG"], encoding="utf-8").read().count("幫忙打開 Colab 網頁")
        check(
            "資料夾消失時回報雲端硬碟沒開（不誤報 Colab 斷線）",
            code == 503 and err.get("type") == "drive_missing"
            and "Google 雲端硬碟" in err.get("message", "")
            and "Colab 斷線了" not in err.get("message", ""),
            f"{code} {err.get('type')}",
        )
        check("資料夾消失時不亂開 Colab 網頁", open_count_after == open_count_before)
    finally:
        os.rename(hidden_folder, folder)
    st_back = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/status").read())
    check("資料夾回來後 /status 恢復 true", st_back.get("notebook_folder_ok") is True, str(st_back))
    check("紀錄有記下資料夾消失與恢復",
          "找不到筆記本資料夾" in open(env["RELAY_LOG"], encoding="utf-8").read()
          and "筆記本資料夾已恢復" in open(env["RELAY_LOG"], encoding="utf-8").read())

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
os.environ["RELAY_LOG"] = env["RELAY_LOG"]  # 不弄髒正式的 relay.log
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

# 10. 雲端硬碟資料夾遺失時的路徑解析與自動重開恢復（含「先出現舊快取、幾秒後才同步到新網址」）
import threading  # noqa: E402
base_tmp = tempfile.mkdtemp()
missing_dir = os.path.join(base_tmp, "Colab Notebooks")
relay.NOTEBOOK = missing_dir
check("資料夾不存在時不會誤退回上層資料夾", relay._notebook_folder() == missing_dir and relay.folder_missing())
relay.NOTEBOOK = os.path.join(missing_dir, "Qwen.ipynb")
check("指定 .ipynb 但資料夾不存在時正確辨識", relay._notebook_folder() == missing_dir and relay.folder_missing())

launches = []
relay.NOTEBOOK = missing_dir
relay.AUTO_DRIVE = True
relay.DRIVE_WAIT = 2.5
relay.DRIVE_POLL = 0.05
relay.DRIVE_COOLDOWN = 60
relay.drive_running = lambda: False
relay.find_google_drive = lambda: "fake-drive.exe"
relay._state.update(url="https://old-dead-one.trycloudflare.com/v1", key="sk-OLDOLDOLDOLDOLDOLD",
                    folder_missing=False, last_drive_launch=0.0)
relay._cache.clear()
relay.colab_alive = lambda u, k: "this-tunnel-does-not-exist-xyz" in u


def fake_launch_sync(exe):
    launches.append(exe)

    def bg():
        time.sleep(0.1)
        os.makedirs(missing_dir, exist_ok=True)
        # 模擬 Google 雲端硬碟剛掛載時先看到本機舊快取
        json.dump(notebook(
            'COLAB_QWEN_URL=https://old-dead-one.trycloudflare.com/v1`n'
            'COLAB_QWEN_KEY=sk-OLDOLDOLDOLDOLDOLD`n'),
            open(os.path.join(missing_dir, "Qwen.ipynb"), "w", encoding="utf-8"))
        time.sleep(0.35)
        # 模擬幾秒後雲端硬碟同步完畢，更新成新網址
        json.dump(notebook(
            'COLAB_QWEN_URL=https://this-tunnel-does-not-exist-xyz.trycloudflare.com/v1`n'
            'COLAB_QWEN_KEY=sk-NEWNEWNEWNEWNEWNEW`n'),
            open(os.path.join(missing_dir, "Qwen.ipynb"), "w", encoding="utf-8"))

    threading.Thread(target=bg, daemon=True).start()


relay.launch_google_drive = fake_launch_sync
st, tried = relay.try_recover_drive(dead_url="https://old-dead-one.trycloudflare.com/v1")
check("自動啟動雲端硬碟並等到同步出新網址",
      st == "recovered" and tried is True and len(launches) == 1
      and "this-tunnel-does-not-exist-xyz" in (relay._state["url"] or ""),
      f"{st}, tried={tried}, url={relay._state['url']}")

# 10b. 啟動後資料夾出現、但一直還是舊網址 → 回 still_stale
stale_dir = os.path.join(base_tmp, "Stale Notebooks")
relay.NOTEBOOK = stale_dir
relay.DRIVE_WAIT = 0.25
relay._state.update(url="https://old-dead-one.trycloudflare.com/v1", key="sk-OLDOLDOLDOLDOLDOLD",
                    folder_missing=False, last_drive_launch=0.0)
relay._cache.clear()
relay.colab_alive = lambda u, k: False


def fake_launch_stale(exe):
    launches.append(exe)
    os.makedirs(stale_dir, exist_ok=True)
    json.dump(notebook(
        'COLAB_QWEN_URL=https://old-dead-one.trycloudflare.com/v1`n'
        'COLAB_QWEN_KEY=sk-OLDOLDOLDOLDOLDOLD`n'),
        open(os.path.join(stale_dir, "Qwen.ipynb"), "w", encoding="utf-8"))


relay.launch_google_drive = fake_launch_stale
st2, tried2 = relay.try_recover_drive(dead_url="https://old-dead-one.trycloudflare.com/v1")
check("啟動後仍是舊網址回傳 still_stale", st2 == "still_stale" and tried2 is True, f"{st2}, tried={tried2}")

# 10c. 啟動後資料夾始終沒出現 → 回 folder_missing，且冷卻時間內不會重複啟動
never_dir = os.path.join(base_tmp, "Never Mounted")
relay.NOTEBOOK = never_dir
relay.DRIVE_WAIT = 0.15
relay._state.update(folder_missing=False, last_drive_launch=0.0)
launches.clear()
relay.launch_google_drive = lambda exe: launches.append(exe)
st3, tried3 = relay.try_recover_drive(dead_url="https://old-dead-one.trycloudflare.com/v1")
st4, tried4 = relay.try_recover_drive(dead_url="https://old-dead-one.trycloudflare.com/v1")
check("資料夾始終沒出現回 folder_missing 且冷卻期不重複啟動",
      st3 == "folder_missing" and tried3 is True and st4 == "folder_missing" and tried4 is True and len(launches) == 1,
      f"launches={len(launches)}")

# 10d. 雲端硬碟已經在跑時不重複啟動
relay._state["last_drive_launch"] = 0.0
relay.drive_running = lambda: True
st5, tried5 = relay.try_recover_drive(dead_url="https://old-dead-one.trycloudflare.com/v1")
check("雲端硬碟已在執行時不重複啟動",
      st5 == "folder_missing" and tried5 is False and len(launches) == 1,
      f"{st5}, tried={tried5}, launches={len(launches)}")

print(f"{sum(results)}/{len(results)}", "全部通過" if all(results) else "有失敗")
sys.exit(0 if all(results) else 1)
