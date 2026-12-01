"""上網工具自動測試：python test_tools.py
檢查：搜尋有結果、讀網頁每段不超過上限（避免 Continue「Message exceeds context limit」）、內容是正文。
"""
import asyncio, os, re, sys
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

HERE = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable  # 用裝好 ddgs、mcp 的那個 Python 執行這支測試
SRV = os.path.join(HERE, "web_search_server.py")
LIMIT = 3300  # 3000 字正文 + 說明字

PAGES = [  # (網址, 正文裡一定要有的字)
    ("https://support.tronclass.com/tw/question/exam/", "正式考試模式"),
    ("https://docs.python.org/3/library/functions.html", "len("),
    ("https://zh.wikipedia.org/zh-tw/臺北市", "臺北"),
]
ok_all = True


def check(name, ok, detail=""):
    global ok_all
    ok_all &= ok
    print(("通過 " if ok else "失敗 ") + name + (f"（{detail}）" if detail else ""))


async def main():
    # 防呆：程式裡寫的搜尋引擎都必須是這版 ddgs 真的能用的（之前寫了被停用的 bing/yandex 沒發現）
    sys.path.insert(0, HERE)
    import web_search_server as srv
    from ddgs.engines import ENGINES
    bad = [b for b, _ in srv.BACKENDS if b != "auto" and b not in ENGINES["text"]]
    check("搜尋引擎清單都可用", not bad, "無效：" + ", ".join(bad) if bad else ", ".join(b for b, _ in srv.BACKENDS))

    async with stdio_client(StdioServerParameters(command=PY, args=[SRV])) as (r, w):
        async with ClientSession(r, w) as s:
            await s.initialize()
            names = [t.name for t in (await s.list_tools()).tools]
            check("有兩個工具", {"web_search", "read_webpage"} <= set(names), ", ".join(names))

            res = await s.call_tool("web_search", {"query": "TronClass 線上測驗", "max_results": 3})
            text = res.content[0].text if res.content else ""
            check("搜尋有結果", not res.is_error and "http" in text)

            for url, must in PAGES:
                res = await s.call_tool("read_webpage", {"url": url})
                t = res.content[0].text if res.content else ""
                check(f"讀 {url[:45]} 第 1 段", not res.is_error and len(t) <= LIMIT and must in t,
                      f"{len(t)} 字")
                m = re.search(r"start=(\d+)", t)
                if m:
                    res2 = await s.call_tool("read_webpage", {"url": url, "start": int(m.group(1))})
                    t2 = res2.content[0].text if res2.content else ""
                    check("　讀第 2 段（接著讀）", not res2.is_error and len(t2) <= LIMIT and t2[:50] != t[:50],
                          f"{len(t2)} 字")
    print("全部通過" if ok_all else "有失敗")
    sys.exit(0 if ok_all else 1)


asyncio.run(main())
