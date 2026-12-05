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
print("\n".join(bad) or f"模型名稱一致：{default}")
sys.exit(1 if bad else 0)
