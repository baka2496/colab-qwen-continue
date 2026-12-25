# Colab 免費 GPU × Kilo Code（任意 OpenAI 相容編輯器）：自動重連＋免費上網＋看圖

![Python](https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white)
![Ollama](https://img.shields.io/badge/Ollama-Qwen4--35B--A3B-0F172A)
![Kilo Code](https://img.shields.io/badge/Client-Kilo_Code_%2F_OpenAI_Compatible-007ACC?logo=visualstudiocode&logoColor=white)
![License](https://img.shields.io/badge/License-MIT-10B981)

> **把 Google Colab GPU 變成你本機的免費大模型後端（預設 `eriktonon/qwen4-uncensored:35b-a3b`），提供標準 OpenAI 相容端點 `http://127.0.0.1:8097/v1` 給 VS Code Kilo Code 或任何相容編輯器使用：Colab 重開完全不用改網址、開機自動暖機、斷線自動重建通道，還內建免費上網搜尋、看圖與 Playwright 操作瀏覽器。**

> *原名 `colab-qwen-continue`（早期從 VS Code Continue 起家，舊網址與舊 Colab 拉取連結會由 GitHub 自動轉址到這裡）；目前主力客戶端已改為 **VS Code Kilo Code**，並支援任何可接自訂 OpenAI 相容 API 的工具（舊版 Continue 範例設定仍保留於 `continue/`）。*

![Colab GPU × Kilo Code 自動重連架構](docs/overview.png)

## 一眼看懂核心亮點

| 痛點 | 這個專案的解法 |
| --- | --- |
| **Colab 每次重開網址密碼都換** | 電腦上的「轉接站（`relay.py`）」開機自啟，自動從 Google 雲端硬碟同步的筆記本裡讀出最新網址與密碼，編輯器永遠只連固定位址 `http://127.0.0.1:8097/v1`。 |
| **Cloudflare 100 秒斷線與開機暖機久** | Colab 端設有獨立密碼門並每 15 秒送保活訊號、開機時自動在背景暖機；主格子每分鐘巡檢通道，連 3 次不通自動重建，下載卡住也會自動重開 Ollama。 |
| **開源模型不能上網、看不懂網頁** | 附**免費上網搜尋＋分段讀網頁 MCP**（免 API Key，單次限約 3000 字不塞爆上下文）、微軟官方 **`@playwright/mcp` 瀏覽器操作**（獨立 Edge 設定檔，自己登入一次，模型碰不到密碼）與**直接看圖**能力。 |
| **Colab 閒置約 2 小時會自動斷線** | 主格子跑完持續執行防閒置，並附 **Telegram 提醒**（開著時每 60 分鐘提醒點一下網頁，斷線立即通知），遵守 Google 規定、不做自動點擊外掛。 |

## 系統連線架構

```mermaid
flowchart LR
    IDE["VS Code Kilo Code / 任意 OpenAI 相容工具
支援對話、貼圖看圖、工具呼叫與自動壓縮"] -->|"固定位址 127.0.0.1:8097/v1"| RELAY["本機轉接站 relay.py
自動從雲端硬碟筆記本讀新網址＋密碼"]
    RELAY -->|"HTTPS + 密碼門驗證"| CF["Cloudflare 免費通道
(每次重開動態變換)"]
    CF -->|"每 15 秒保活 + 自動暖機 + 斷線重建"| COLAB["Google Colab GPU
密碼門(8096) → Ollama(8095) → 模型"]
    IDE -.->|"MCP 工具"| TOOLS["免費上網搜尋 / @playwright/mcp (Edge)"]
    RELAY -.->|"每 60 分提醒 / 斷線通知"| TG["Telegram Bot"]
```

- **瀏覽器實測紀錄**：2026-12-06 在 L4 實測讀網頁、點連結、填表單（對照網頁實際欄位值）三項皆成功，每項 10～55 秒；需登入的網站可在獨立瀏覽器設定檔登入，模型不會碰到帳號密碼。重要細節仍請自行核對網頁。
- **看圖實測紀錄**：Qwen4 支援原生 vision（Kilo Code 開啟 `attachment: true`）；實測經轉接站傳圖可正確辨識標題、表格數字與表單欄位。

## 需要

- Google Colab（Pro 比較穩，免費版也能試）
- 電腦裝 [Google 雲端硬碟電腦版](https://www.google.com/drive/download/)（讓筆記本同步到電腦）
- Windows、Python 3.13、VS Code ＋ **Kilo Code**（或任何支援 OpenAI 相容 API 與 MCP 的編輯器／工具）

## 安裝

1. **Colab 端**：把下面三行貼進 Colab 的一格（每次執行都會抓 GitHub 上最新版，程式更新後不用重貼），
   執行階段類型選 GPU（T4 以上），按執行。大約 7 分鐘（2026-12-07 在 L4 實測 412 秒，其中把模型載進記憶體 112 秒；
   跑完會印出「各步驟」各花幾秒）。
   想換模型：在 `import` 那行前面加 `COLAB_MODEL = '模型名稱'`，本機編輯器設定不用改（Colab 端會自動對應）。
   ```python
   import urllib.request
   exec(urllib.request.urlopen('https://raw.githubusercontent.com/baka2496/colab-qwen-relay/main/colab/colab_tunnel_setup.py').read().decode('utf-8'))
   ```
   （不想連 GitHub 的話：`python colab/build_cell.py` 會產生一整段可直接貼的 `colab/colab_cell.txt`。）
2. **電腦端**：在專案資料夾執行
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\install.ps1
   ```
   然後打開 `relay/relay_config.json`，填雲端硬碟裡「Colab Notebooks」資料夾的路徑和 Colab 網址。
   （填資料夾就好：筆記本改名、另存一份都會自動找最近有網址的那份。）
3. **連接編輯器（以 Kilo Code 為例）**：編輯 `~/.config/kilo/kilo.jsonc`，把 `baseURL` 指到轉接站 `http://127.0.0.1:8097/v1`，並可視需要掛上免費搜尋與 Playwright MCP（將 `<專案資料夾>` 換成實際路徑）：
   ```jsonc
   {
     "$schema": "https://app.kilo.ai/config.json",
     "provider": {
       "colab": {
         "npm": "@ai-sdk/openai-compatible",
         "name": "Colab Qwen",
         "options": {
           "baseURL": "http://127.0.0.1:8097/v1",
           "apiKey": "not-needed",
           "headerTimeout": 600000,
           "chunkTimeout": 600000
         },
         "models": {
           "qwen4": {
             "name": "Qwen4 無審查（Colab）",
             "attachment": true,
             "tool_call": true,
             "reasoning": false,
             "limit": { "context": 131072, "output": 16384 }
           }
         }
       }
     },
     "model": "colab/qwen4",
     "small_model": "colab/qwen4",
     "compaction": { "auto": true },
     "mcp": {
       "servers": {
         "web-search": {
           "type": "local",
           "command": ["<專案資料夾>/.venv/Scripts/python.exe", "<專案資料夾>/web-search/web_search_server.py"]
         },
         "browser": {
           "type": "local",
           "command": ["npx", "@playwright/mcp@latest", "--browser", "msedge", "--user-data-dir", "<獨立瀏覽器設定檔資料夾>"]
         }
       }
     }
   }
   ```
   > 若使用其他工具（如舊版 VS Code Continue），同樣把 OpenAI 相容端點指向 `http://127.0.0.1:8097/v1` 即可；舊版 Continue 範例設定仍保留在 `continue/config.example.yaml`。

## Colab 斷線時

編輯器會收到轉接站回傳的中文斷線提示，轉接站也會自動幫你打開 Colab 網頁。按「重新連線」→「全部執行」，
等大約 8 分鐘再重送訊息就好。（Google 規定 Colab 要有人在網頁上按才能重開，這一步無法自動。）

- **模型預設直接從網路下載，不用按雲端硬碟「允許」**：2026-12-21 在新 L4 實測，Ollama 網路下載每秒 358 MB（37 GB 約 2 分鐘），
  從雲端硬碟複製每秒只有 59 MB（600 秒），所以改成直接下載；第一分鐘每秒不到 40 MB 才自動改從雲端硬碟的
  `colab-qwen-cache` 複製（這時才會跳出「允許」視窗）。下載途中卡住照樣自動重開 Ollama。
  想用舊做法（先從雲端硬碟複製）：在 `import` 那行前面加 `COLAB_DRIVE_CACHE = 1`；完全不用雲端硬碟：`COLAB_DRIVE_CACHE = 0`。
  模型已經完整就跳過 `ollama pull` 的重新檢查。Colab 輸出的「各步驟」會列出每步花幾秒。
- **通道要真的連上才算好**：Cloudflare 免費通道偶爾會給網址卻沒連上（2026-12-18 遇過），程式會自動重試。
  如果只有通道壞掉、模型正常，可以新增一格跑 `colab/retunnel.py`（只重建通道，不用重載模型）。
  （備份是先寫成暫存檔、全部寫完才放模型清單；中途斷掉下次只會當作沒有備份，不會拿到壞掉的檔案。）
- **分到新機器時第一次會比較久**：37 GB 的模型要從頭下載。2026-12-14 實測下載到約 30 GB 後速度掉到每秒不到 1 MB，
  卡了 30 多分鐘；重開 Ollama 後幾秒就下載完。現在程式會自己處理：連續 3 分鐘下載不到 150 MB，就自動重開 Ollama
  接著下載（已下載的部分不會重抓），最多重開 5 次。Colab 輸出會印出「下載模型卡住了…自動重開」，最後的「各步驟」
  也會寫重開了幾次。

- 最常見的斷線原因是「閒置」：Colab 網頁一段時間沒人動就會斷（2026-12-06 實測約 2 小時，12-07 不到 2 小時就斷），
  VS Code 那邊一直在用也不算。Google 規定要真人在網頁上操作，所以這個專案**不做自動點擊**（等於繞過規定，帳號可能被限制）。
- **主格子跑完不會結束（2026-12-22 起，防閒置斷線）**：據說 Colab 只在「沒有程式在跑」時才算閒置（Google 沒公開寫，實測中）。
  所以主格子印出網址後會一直顯示「執行中」，每分鐘檢查通道，連 3 次不通就自己重建並印出新網址（轉接站會自己讀到）。
  要跑別的格子：先按主格子的停止鍵，Qwen 不會停。不想要這功能：主格子最前面加 `COLAB_KEEP_RUNNING = '0'`。
- **Telegram 提醒（人不在電腦前也收得到）**：Colab 開著時每 60 分鐘傳「Colab 該點一下了」到你的 Telegram；
  Colab 斷線會馬上通知（最多晚 5 分鐘），重新連上只記紀錄、不通知。Colab 已經關掉就不傳。設定一次就好：
  1. Telegram 搜尋 `@BotFather` → 傳 `/newbot` → 照指示取名字，最後會拿到一串 token。
  2. 在 PowerShell 執行（token 只存在你的 Windows 使用者環境變數，不會寫進任何檔案）：
     `[Environment]::SetEnvironmentVariable('COLAB_TG_TOKEN', '貼上token', 'User')`
  3. 重新啟動轉接站（登出再登入，或重新執行 `install.ps1`）。
  4. 在 Telegram 打開你的機器人按「開始」：第一個傳訊息的人會被綁定，之後只聽你的、只傳給你。
  - 開關：在 Telegram 傳 `/off` 關掉、`/on` 打開、`/status` 看狀態；電腦上也可以點桌面的「Colab 提醒開關」。
  - 改間隔：`relay/relay_config.json` 加 `"remind_minutes": 45`（設 0 就不定時提醒）。
  - 沒設 Telegram 的話，改在電腦跳最上層小視窗（Windows 通知整個關掉時右下角通知會看不到，所以不用它）。
  - 在手機上打開 Colab 點一下算不算「有人在用」：**未確認**。
- **Google 雲端硬碟電腦版關掉時會自動偵測並嘗試重開（2026-12-25 起）**：如果 Colab 明明開著，但 Google 雲端硬碟電腦版被關掉導致 `G:` 槽消失，
  轉接站會偵測到筆記本資料夾不見，自動嘗試啟動 Google 雲端硬碟並最多等 25 秒讓筆記本同步出新網址再重送；若仍讀不到，會明確提示「找不到雲端硬碟資料夾、不是 Colab 斷線」，不會誤報斷線或亂開 Colab 網頁。
- 卡在「正在連線」超過 3 分鐘：重新整理 Colab 網頁，再按一次「全部執行」（實測 L4 常這樣，重整後馬上連上）。
- 出現「儲存失敗：筆記本已在這個工作階段外變更」：按取消，重新整理網頁後再執行，不要強制儲存蓋掉別處的版本。
- T4 一直只給 13 GB 記憶體（會自動刪掉並提示）：可以改用 L4（「執行階段」→「變更執行階段類型」→ L4），L4 實測兩次都給約 52 GB 記憶體，速度也比 T4 快（Ollama 自己量的產生速度：L4 每秒約 35～42 token，T4 約 22）。

## 測試

| 指令 | 內容 | 需要 |
|---|---|---|
| `python relay/test_relay.py` | 轉接站：沒網址、網址失效、只讀最新網址、路徑限制、提醒開關、Colab 關了不提醒 | 不用網路 |
| `python relay/test_telegram.py` | Telegram：綁定、/on /off /status、陌生人和群組不理、斷線通知（恢復不通知）、紀錄不含 token | 不用網路 |
| `python tools/check_no_secrets.py` | 檔案裡沒有密碼、真的網址、筆記本 ID、個人路徑 | 不用網路 |
| `python web-search/test_tools.py` | 搜尋引擎清單有效、讀網頁每段不超過上限 | 網路 |
| `python web-search/test_search_10.py` | 10 題中英文搜尋都有結果 | 網路 |
| `python relay/test_e2e.py` | 經轉接站實際連 Colab、串流回答 | Colab 開著 |
| `python relay/test_browser_e2e.py` | Qwen 自己用瀏覽器讀網頁、點連結、填表單（對照網頁實際欄位） | Colab 開著、有 Chrome 和 Node.js |

GitHub 上的 CI 會自動跑前三個加語法檢查。

## 跟相似專案的差別

在 Colab 跑 Ollama 再接到編輯器，已經有人做過，例如
[colab-agent](https://github.com/ManShingYip/colab-agent)（有權杖保護、支援 Continue，設計很完整）和
[jhopan/colab-ollama](https://github.com/jhopan/colab-ollama)。這個專案的不同點是：

- Colab 重開後**完全不用手動貼新網址**：電腦上的轉接站自己從雲端硬碟同步的筆記本讀出來；
  編輯器永遠連同一個本機位址。
- 處理常見的失敗：回答超過 100 秒的保活、Cloudflare 429 自動重試、沒分到 GPU 時直接停下來。
- 附免費搜尋＋分段讀網頁工具（這部分網路上也有很多現成的，例如 free-search-mcp、websearch-mcp）。

如果你需要多台機器、多個端點的管理，colab-agent 會比較適合。

## 已知限制

- Colab 的使用條款對「把 Colab 當遠端伺服器用」有限制（有其他專案提到只有付費版允許，**未確認**），
  使用前請自己看一下 Colab 最新條款。

- 免費搜尋引擎常被限流，偶爾會搜不到（會自動重試最多 3 輪）。
- 這版 `ddgs` 把 bing、google、yandex 停用了，目前主要靠 yahoo＋自動選擇。
- 2026-12-06 在 T4 實測 Qwen4：每秒約 22 token；Continue 送約 4700 token 的長提示時，約 13 秒出第一個字；每次開機後的第一題要多等約 1 分鐘暖機（2026-12-22 起開機時自動在背景暖機，**新機器上的效果還沒實測**）。
  舊的 Qwen3.8（17 GB，T4 放不下）每秒只有 1～2 token。
- 2026-12-06 長上下文實測（T4 大量 RAM，藏一個密碼在長文中間看找不找得到，三種長度都找到）：

  | 長度 | Ollama＋無審查版 讀提示／產生 | Strata＋官方版 讀提示／產生 |
  |---|---|---|
  | 64K | 235／21.1 token/秒 | 704／42.4 token/秒 |
  | 128K | 192／18.8 token/秒 | 665／31.8 token/秒 |
  | 256K | 142／16.6 token/秒 | 603／30.6 token/秒 |

  Strata（0.2.28）讀提示快 3～4 倍、產生快約 2 倍，但它只認得官方版的檔案，**載入不了無審查版**（回「not a model size Strata knows」）；
  官方版請它罵人會直接拒答，而且用簡體回答。所以這個專案繼續用 Ollama。
- **長對話重開後第一句會很慢**：2026-12-22 在 L4 實測，重開後要把整段對話重讀一次，59,769 token 花 200 秒（模型還沒全進記憶體）、65,030 token 花 116 秒（已在記憶體）；
  讀過一次之後，同一段對話接著問只要幾秒。換話題時開新對話，就不用等。
- 上下文（一次能記多少）預設 128K。2026-12-07 試過 256K：L4 上產生掉到每秒 2.7 token、讀提示每秒 72 token（約 7000 token 的提示要等 102 秒），顯示卡上只放得下 16 GB 的模型，其餘被擠到一般記憶體，所以改回 128K。2026-12-06 在 L4 實測：短對話產生每秒 34～39 token；
  64K 塞滿約 6 萬 token：56 秒讀完、產生每秒約 38 token；128K 塞滿約 12.4 萬 token：185 秒讀完、產生每秒約 33 token；
  兩種都找得到藏在中間的密碼。瀏覽器測試跑 3 輪 9 項過 8 項（沒過的那次是它一直反覆檢查，超過測試給的 12 步還沒回答，跟上下文大小無關）。調大只是記得多、少壓縮對話，不會讓模型變聰明。
  更正：2026-12-06 之前 Colab 印的「上下文 16384」是設定值，不是實際值——Qwen4 自己內建 32K，會蓋過設定，所以其實一直是 32K。
  現在改成另建一份指定上下文的模型，Colab 印的是 Ollama 實際在用的值，CI 也會檢查這件事。
- Continue 出現「invalid tool call arguments … unexpected end of JSON input」：代表 Qwen 寫工具指令寫到一半被切掉。
  Continue 預設每次回答最多 4096 token，Qwen 先想一大段再寫長指令就會超過，所以設定檔加了 `defaultCompletionOptions` 底下 `maxTokens: 16384`（CI 會檢查）。注意欄位名稱：寫成 `completionOptions` 會被新版 Continue 忽略（2026-12-07 我第一次就寫錯）。
  如果是 Colab 剛好斷線也會出現一樣的錯，看 `relay/relay.log` 那個時間有沒有「Colab 連不上」就知道。
- Qwen4 中文偶爾會混到簡體字。
- Colab 筆記本的輸出裡會有網址和密碼（轉接站靠它讀取），筆記本不要分享給別人。

## 授權

MIT，見 [LICENSE](LICENSE)。
