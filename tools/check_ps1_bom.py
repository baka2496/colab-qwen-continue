"""防呆：.ps1 檔要存成「帶 BOM 的 UTF-8」，不然 Windows PowerShell 5.1 讀中文會亂碼、整支腳本壞掉。
python tools/check_ps1_bom.py（CI 也會跑）
"""
import glob, os, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
bad = [p for p in glob.glob(os.path.join(ROOT, "**", "*.ps1"), recursive=True)
       if ".venv" not in p and not open(p, "rb").read(3) == b"\xef\xbb\xbf"]
for p in bad:
    print("失敗 沒有 BOM：", os.path.relpath(p, ROOT))
print("所有 .ps1 都有 BOM" if not bad else f"{len(bad)} 個檔案要改")
sys.exit(1 if bad else 0)
