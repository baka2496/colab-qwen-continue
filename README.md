# Colab 免費 GPU × VS Code Continue：自動重連＋免費上網

在 Google Colab 的 GPU 上跑大模型（預設 `huihui_ai/Qwen3.8-abliterated`，用 Ollama），
在自己電腦的 VS Code 裡用 [Continue](https://www.continue.dev/) 寫程式，而且：

- **Colab 重開不用改設定**：Colab 每次重開，連線網址和密碼都會變。電腦上的「轉接站」會自己去
  Google 雲端硬碟同步下來的筆記本檔裡，讀出最新的網址和密碼。
- **有密碼門**：外面一定要帶正確密碼才連得到模型。
- **回答慢也不會斷**：Cloudflare 免費通道 100 秒沒資料就會斷，Colab 端每 15 秒送一次保活訊號。
- **自動處理常見狀況**：Cloudflare 回「太多人申請」(429) 會自動等一下重試；沒分到 GPU 會直接停下來告訴你。
- **免費上網搜尋＋讀網頁**：不用帳號、不用 API key。讀網頁一次只給約 3000 字正文，避免塞爆模型的記憶。

## 架構

```
VS Code（Continue）
   │  http://127.0.0.1:8097/v1（固定不變）
   ▼
轉接站 relay/relay.py（你的電腦，開機自動啟動）
   │  從雲端硬碟裡的筆記本讀出最新網址＋密碼
   ▼
Cloudflare 免費通道（每次重開網址都不同）
   ▼
Colab：密碼門（8096）→ Ollama（8095）→ 模型（GPU）
```

## 需要

- Google Colab（Pro 比較穩，免費版也能試）
- 電腦裝 [Google 雲端硬碟電腦版](https://www.google.com/drive/download/)（讓筆記本同步到電腦）
- Windows、Python 3.13、VS Code + Continue 擴充

## 安裝

1. **Colab 端**：`python colab/build_cell.py` 產生 `colab/colab_cell.txt`，把整段貼進 Colab 的一格，
   執行階段類型選 GPU（T4 以上），按執行。第一次大約 8 分鐘（要下載 17 GB 的模型）。
2. **電腦端**：在專案資料夾執行
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\install.ps1
   ```
   然後打開 `relay/relay_config.json`，填你的筆記本路徑和 Colab 網址。
3. **Continue**：把 `continue/config.example.yaml` 複製成 `~/.continue/config.yaml`，把裡面的路徑換掉。

## Colab 斷線時

Continue 會顯示中文提示，轉接站也會自動幫你打開 Colab 網頁。按「重新連線」→「全部執行」，
等大約 8 分鐘再重送訊息就好。（Google 規定 Colab 要有人在網頁上按才能重開，這一步無法自動。）

## 測試

| 指令 | 內容 | 需要 |
|---|---|---|
| `python relay/test_relay.py` | 轉接站：沒網址、網址失效、只讀最新網址、路徑限制 | 不用網路 |
| `python tools/check_no_secrets.py` | 檔案裡沒有密碼、真的網址、筆記本 ID、個人路徑 | 不用網路 |
| `python web-search/test_tools.py` | 搜尋引擎清單有效、讀網頁每段不超過上限 | 網路 |
| `python web-search/test_search_10.py` | 10 題中英文搜尋都有結果 | 網路 |
| `python relay/test_e2e.py` | 經轉接站實際連 Colab、串流回答 | Colab 開著 |

GitHub 上的 CI 會自動跑前兩個加語法檢查。

## 已知限制

- 免費搜尋引擎常被限流，偶爾會搜不到（會自動重試最多 3 輪）。
- 這版 `ddgs` 把 bing、google、yandex 停用了，目前主要靠 yahoo＋自動選擇。
- T4 上 17 GB 的模型放不完全，回答一題常要 1～3 分鐘，搜尋＋讀網頁要更久。
- Colab 筆記本的輸出裡會有網址和密碼（轉接站靠它讀取），筆記本不要分享給別人。
