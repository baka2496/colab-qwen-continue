"""實際經過轉接站連 Colab 的測試（Colab 要開著）：python test_e2e.py"""
import json, sys, time, urllib.request

BASE = "http://127.0.0.1:8097/v1"
MODEL = "eriktonon/qwen4-uncensored:35b-a3b"
ok_all = True


def check(name, ok, detail=""):
    global ok_all
    ok_all &= ok
    print(("通過 " if ok else "失敗 ") + name + (f"（{detail}）" if detail else ""))


def req(path, body=None):
    return urllib.request.Request(BASE + path, data=json.dumps(body).encode() if body else None,
                                  headers={"Content-Type": "application/json", "Authorization": "Bearer local-relay"})


r = urllib.request.urlopen(req("/models"), timeout=60)
ids = [m["id"] for m in json.loads(r.read())["data"]]
check("列出模型", MODEL in "".join(ids), ", ".join(ids))

t = time.time()
body = {"model": MODEL, "stream": True, "max_tokens": 400,
        "messages": [{"role": "user", "content": "只回答一個阿拉伯數字：3 加 4 等於多少？ /no_think"}]}
text, events = "", 0
with urllib.request.urlopen(req("/chat/completions", body), timeout=900) as r:
    for line in r:
        line = line.decode("utf-8").strip()
        if line.startswith("data: ") and line != "data: [DONE]":
            events += 1
            d = json.loads(line[6:])
            if "error" in d:
                text += "[錯誤]" + str(d["error"])
            for c in d.get("choices", []):
                text += (c.get("delta") or {}).get("content") or ""
check("串流回答（一個字一個字送回來）", events > 1 and "7" in text,
      f"{events} 段，答案「{text.strip()[-20:]}」，{round(time.time() - t)} 秒")
sys.exit(0 if ok_all else 1)
