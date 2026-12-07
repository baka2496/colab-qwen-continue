"""Colab 預設模型、Continue 範例設定、端對端測試要用同一個模型名稱（換模型時不會漏改）。"""
import re, sys

src = open("colab/colab_tunnel_setup.py", encoding="utf-8").read()
default = re.search(r"DEFAULT_MODEL = '([^']+)'", src).group(1)
cfg = re.search(r"^\s*model:\s*(\S+)", open("continue/config.example.yaml", encoding="utf-8").read(), re.M).group(1)
e2e = re.search(r'MODEL = "([^"]+)"', open("relay/test_e2e.py", encoding="utf-8").read()).group(1)
readme = open("README.md", encoding="utf-8").read()
bad = []
if cfg != default:
    bad.append(f"continue/config.example.yaml 是 {cfg}，Colab 預設是 {default}")
if e2e != default:
    bad.append(f"relay/test_e2e.py 是 {e2e}，Colab 預設是 {default}")
if f"`{default}`" not in readme:
    bad.append(f"README 沒寫到目前的預設模型 {default}")
# 上下文：Colab 設的要跟 Continue 範例一樣；而且一定要另建指定 num_ctx 的模型、印出 Ollama 實際值
# （2026-12-06 發現 Qwen4 內建 num_ctx=32768 會蓋過 OLLAMA_CONTEXT_LENGTH，設 16K/32K 都沒生效卻印出設定值）
ctx = re.search(r"^CTX = '(\d+)'", src, re.M).group(1)
cfg_ctx = re.search(r"contextLength:\s*(\d+)", open("continue/config.example.yaml", encoding="utf-8").read()).group(1)
if cfg_ctx != ctx:
    bad.append(f"continue/config.example.yaml 的 contextLength 是 {cfg_ctx}，Colab 的 CTX 是 {ctx}")
# 2026-12-07 試過 256K：L4 上產生從每秒 34～39 token 掉到 2.7，幾乎不能用，所以預設模型最多 128K
if default == "eriktonon/qwen4-uncensored:35b-a3b" and int(ctx) > 131072:
    bad.append(f"Colab 的 CTX 是 {ctx}：Qwen4 在 L4 上超過 128K 會慢到每秒 2.7 token（2026-12-07 實測），請用 131072")
# 2026-12-07：Continue 預設每次回答最多 4096 token，Qwen 寫長指令時工具參數被切一半
# （invalid tool call arguments … unexpected end of JSON input），所以範例要設 maxTokens ≥ 16384
mt = re.search(r"^\s*defaultCompletionOptions:.*\n\s+maxTokens:\s*(\d+)", open("continue/config.example.yaml", encoding="utf-8").read(), re.M)
if not mt or int(mt.group(1)) < 16384:
    bad.append("continue/config.example.yaml 要設 defaultCompletionOptions 底下 maxTokens ≥ 16384（預設 4096 會把工具參數切一半；寫成 completionOptions 會被 Continue 忽略）")
# 2026-12-08：Qwen 用 Get-Content 讀 UTF-8 檔，Windows PowerShell 5.1 當 Big5 讀成亂碼，還把 20 萬字元的單行 JSON 整個印出來
if "-Encoding utf8" not in open("continue/config.example.yaml", encoding="utf-8").read():
    bad.append("continue/config.example.yaml 的 rules 要提醒 Qwen 讀檔加 -Encoding utf8、大檔不要整個印出來")
if "PARAMETER num_ctx {CTX}" not in src or "PROXY_MODEL=SERVE" not in src or "實際上下文:', real_ctx" not in src:
    bad.append("colab_tunnel_setup.py 沒有用 num_ctx 另建模型，或沒有印出 Ollama 實際上下文")
print("\n".join(bad) or f"模型名稱一致：{default}；上下文一致：{ctx}")
sys.exit(1 if bad else 0)
