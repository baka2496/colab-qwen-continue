"""上傳前防呆：要進 GitHub 的檔案裡不能有密碼、真的通道網址、筆記本 ID、email、個人路徑。
python tools/check_no_secrets.py（CI 也會跑）
"""
import os, re, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATTERNS = {
    "密碼（sk-開頭的長字串）": r"sk-[A-Za-z0-9_\-]{20,}",
    "Colab 筆記本 ID": r"drive/1[A-Za-z0-9_\-]{20,}",
    "email": r"[A-Za-z0-9._%+\-]+@(gmail|yahoo|outlook|hotmail)\.com",
    "個人路徑": r"C:\\\\?Users\\\\?[A-Za-z]",
    "GitHub 權杖": r"gh[pousr]_[A-Za-z0-9]{20,}",
}
# 測試裡故意寫的假網址
FAKE_TUNNELS = {"old-dead-one", "this-tunnel-does-not-exist-xyz", "renamed-notebook-xyz"}

files = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard"], cwd=ROOT,
                       capture_output=True, text=True, check=True).stdout.split()
bad = []
for f in files:
    if f.endswith("check_no_secrets.py"):
        continue
    try:
        text = open(os.path.join(ROOT, f), encoding="utf-8").read()
    except (UnicodeDecodeError, OSError):
        continue
    for name, pat in PATTERNS.items():
        for m in re.finditer(pat, text):
            bad.append(f"{f}：{name}（{m.group(0)[:12]}…）")
    for m in re.finditer(r"https://([a-z0-9\-]+)\.trycloudflare\.com", text):
        if m.group(1) not in FAKE_TUNNELS:
            bad.append(f"{f}：真的通道網址（{m.group(1)[:12]}…）")
    if f.endswith(".ipynb") or os.path.basename(f) in ("relay_config.json", ".env"):
        bad.append(f"{f}：這個檔案不該上傳")

print(f"檢查了 {len(files)} 個檔案")
for b in bad:
    print("失敗", b)
print("沒有發現敏感資料" if not bad else f"發現 {len(bad)} 個問題")
sys.exit(1 if bad else 0)
