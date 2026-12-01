"""給 Continue 用的免費上網搜尋工具（MCP）。

不需要帳號或 API key。底層用 ddgs 套件，只用在這台電腦實測能用的搜尋引擎，
一個沒結果就自動換下一個。
"""
import asyncio
import logging
import re
import time
from typing import Any

from ddgs import DDGS
from mcp.server.mcpserver import MCPServer

# 2026-12-01 更正：這版 ddgs 把 bing、google、yandex 停用了（之前寫的清單其實都無效，一直是退回 auto）。
# 實測只有 yahoo 單獨能用（約一半），其他單獨都是 0；auto 會同時問多家，當備援。
# 免費搜尋常被限流，所以最多跑三輪，每輪之間稍等。
BACKENDS = [("yahoo", "wt-wt"), ("auto", None)]
ROUNDS = 3

logging.getLogger("ddgs").setLevel(logging.ERROR)  # 不要把一堆英文警告丟給 Continue
mcp = MCPServer("web-search")


def _region(query: str) -> str:
    # 中文問題用台灣區，結果比較準
    return "tw-tzh" if any("一" <= c <= "鿿" for c in query) else "us-en"


def _search(query: str, max_results: int) -> list[dict[str, Any]]:
    errors = []
    region = _region(query)
    for n in range(ROUNDS):
        if n:
            time.sleep(2 * n)
        for backend, reg in BACKENDS:
            try:
                results = DDGS().text(query, region=reg or region, max_results=max_results, backend=backend)
                if results:
                    return [{"title": r.get("title"), "url": r.get("href"), "snippet": r.get("body")}
                            for r in results]
            except Exception as e:  # 換下一個引擎
                errors.append(f"{backend}: {str(e)[:80]}")
    raise RuntimeError("所有搜尋引擎都沒有結果，請換個關鍵字：" + "; ".join(errors[-5:]))


@mcp.tool()
async def web_search(query: str, max_results: int = 5) -> list[dict[str, Any]]:
    """Search the internet and return the top results (title, url, snippet).

    Use this for up-to-date or external information (news, docs, versions, weather).
    To read a full page afterwards, fetch its url.
    """
    return await asyncio.to_thread(_search, query, max(1, min(max_results, 10)))


PAGE_CHUNK = 3000  # 一次給模型的字數；模型只記得住約 16000 個字詞，整頁塞進去會爆


def _clean(md: str) -> str:
    md = re.sub(r"(?m)^\s*\[\d+\]:\s*\S+.*$", "", md)          # 拿掉頁尾的連結清單
    md = re.sub(r"\[([^\]]*)\]\[\d+\]", r"\1", md)              # [文字][3] → 文字
    md = re.sub(r"\[\[?[^\]]*\]?\*+\]", "", md)                  # 圖片標記
    md = re.sub(r"\n{3,}", "\n\n", md)
    return md.strip()


def _read(url: str, start: int) -> str:
    r = DDGS().extract(url, fmt="text_markdown")
    text = r.get("content") or ""
    text = _clean(text.decode("utf-8", "replace") if isinstance(text, bytes) else text)
    if not text:
        raise RuntimeError("這個網頁讀不到文字內容")
    start = max(0, start)
    part = text[start:start + PAGE_CHUNK]
    end = start + len(part)
    note = (f"\n\n[第 {start}～{end} 字，全文共 {len(text)} 字。"
            + (f"還沒讀完，要看後面就再呼叫 read_webpage，start={end}]" if end < len(text) else "已讀完]"))
    return part + note


@mcp.tool()
async def read_webpage(url: str, start: int = 0) -> str:
    """Read a web page and return its main text (about 3000 characters at a time).

    Always use this instead of fetch_url_content (that one returns the whole page and overflows memory).
    If the result says it is not finished, call again with the given start value to read the next part.
    """
    return await asyncio.to_thread(_read, url, start)


if __name__ == "__main__":
    mcp.run()
