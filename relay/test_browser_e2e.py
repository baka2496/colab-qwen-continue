"""端對端實測（要 Colab 開著）：Qwen（經過轉接站，跟 Continue 同一條路）自己用 Playwright 瀏覽器工具完成任務。
跟 Continue 一樣：把 MCP 工具清單交給模型，模型呼叫工具 → 執行 → 結果回給模型，直到它給出答案。"""
import asyncio, json, os, sys, tempfile, time, urllib.request
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

RELAY = "http://127.0.0.1:8097/v1/chat/completions"
PROFILE = sys.argv[1] if len(sys.argv) > 1 else os.path.join(tempfile.gettempdir(), "pw-test-profile")
RULE = ("要操作網頁才用 browser_ 開頭的瀏覽器工具。用瀏覽器時先 browser_navigate 開網址，再用 browser_snapshot 看頁面，"
        "點擊和輸入要用快照裡的 ref。")
TASKS = [
    ("讀網頁", "用瀏覽器打開 https://example.com ，告訴我頁面最大的標題文字是什麼。", lambda a, s: "Example Domain" in a),
    ("點連結", "用瀏覽器打開 https://example.com ，點頁面上唯一的那個連結，然後告訴我點完之後網址變成什麼。",
     lambda a, s: "iana.org" in a.lower()),
    ("填表單", "用瀏覽器打開 https://httpbin.org/forms/post ，在 Customer name 填「測試小明」，Telephone 填 0912345678，"
              "選 Medium 尺寸，勾 Bacon，然後告訴我你填了什麼。先不要按送出。",
     lambda a, s: "測試小明" in s.get("filled", "") and "0912345678" in s.get("filled", "")),
]


def chat(messages, tools):
    body = {"model": "x", "messages": messages, "tools": tools, "max_tokens": 800, "temperature": 0.3}
    req = urllib.request.Request(RELAY, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(req, timeout=900))


async def main():
    params = StdioServerParameters(command="npx.cmd", args=["-y", "@playwright/mcp@0.0.86", "--browser", "chrome", "--headless",
                                                             "--user-data-dir", PROFILE, "--image-responses", "omit"])
    results = []
    async with stdio_client(params) as (r, w):
        async with ClientSession(r, w) as s:
            await s.initialize()
            tl = (await s.list_tools()).tools
            tools = [{"type": "function", "function": {"name": t.name, "description": t.description or "",
                                                       "parameters": t.input_schema}} for t in tl]
            print("瀏覽器工具數:", len(tools), flush=True)
            for name, task, check in TASKS:
                t0 = time.time()
                msgs = [{"role": "system", "content": RULE}, {"role": "user", "content": task}]
                calls, answer, max_prompt, state = [], "", 0, {}
                for _ in range(12):
                    d = chat(msgs, tools)
                    max_prompt = max(max_prompt, d.get("usage", {}).get("prompt_tokens", 0))
                    m = d["choices"][0]["message"]
                    msgs.append({k: v for k, v in m.items() if k in ("role", "content", "tool_calls")})
                    if not m.get("tool_calls"):
                        answer = m.get("content") or ""
                        break
                    for tc in m["tool_calls"]:
                        fn = tc["function"]["name"]; args = json.loads(tc["function"]["arguments"] or "{}")
                        calls.append(fn)
                        res = await s.call_tool(fn, args)
                        text = "\n".join(c.text for c in res.content if getattr(c, "text", None))
                        msgs.append({"role": "tool", "tool_call_id": tc["id"], "content": text[:12000]})
                if name == "填表單":  # 對照真正的網頁：直接讀表單欄位現在的值，不信模型自己說的
                    ev = await s.call_tool("browser_evaluate", {"function": "() => JSON.stringify(Object.fromEntries(new FormData(document.querySelector('form'))))"})
                    state["filled"] = "\n".join(c.text for c in ev.content if getattr(c, "text", None))
                ok = check(answer, state)
                results.append({"task": name, "ok": ok, "seconds": round(time.time() - t0), "tools": calls,
                                "max_prompt_tokens": max_prompt, "answer": answer[:300], "page_state": state.get("filled", "")[-300:]})
                print(name, "通過" if ok else "失敗", round(time.time() - t0), "秒 | 工具:", calls, "| 最大提示 token:", max_prompt, flush=True)
                print("  回答:", answer[:200].replace("\n", " / "), flush=True)
                if state:
                    print("  表單實際內容:", state["filled"][-300:], flush=True)
    json.dump(results, open(os.path.join(tempfile.gettempdir(), "pw_agent_out.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)


asyncio.run(main())
