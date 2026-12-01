"""10 題搜尋測試（要連網路）：python test_search_10.py"""
import asyncio, os, sys, time
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

SRV = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web_search_server.py")
QUERIES = ['台北 天氣', 'Python 3.13 release date', 'vite config alias', 'Bambu Lab A1 build volume',
           'Ollama tool calling', '中央氣象署 颱風', '台積電 股價', 'Continue VS Code MCP',
           '高鐵 時刻表', 'numpy argsort example']


async def main():
    async with stdio_client(StdioServerParameters(command=sys.executable, args=[SRV])) as (r, w):
        async with ClientSession(r, w) as s:
            await s.initialize()
            ok = 0
            for q in QUERIES:
                t = time.time()
                res = await s.call_tool('web_search', {'query': q, 'max_results': 3})
                text = res.content[0].text if res.content else ''
                good = (not res.is_error) and 'http' in text
                ok += good
                print(f"{'通過' if good else '失敗'} {round(time.time() - t, 1)}s {q}")
            print(f'{ok}/{len(QUERIES)}', '全部通過' if ok == len(QUERIES) else '有失敗')
            sys.exit(0 if ok == len(QUERIES) else 1)


asyncio.run(main())
