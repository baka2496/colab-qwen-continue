# 一鍵安裝：在專案資料夾裡執行  powershell -ExecutionPolicy Bypass -File .\install.ps1
# 會做：建 Python 環境（.venv）→ 裝套件 → 建個人設定檔 → 設開機自動啟動轉接站 → 現在就啟動
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$venv = Join-Path $root '.venv'

if (-not (Test-Path "$venv\Scripts\python.exe")) {
    Write-Host '建立 Python 環境…'
    py -3 -m venv $venv
}
Write-Host '安裝套件…'
& "$venv\Scripts\python.exe" -m pip install -q -r (Join-Path $root 'requirements.txt')

$cfg = Join-Path $root 'relay\relay_config.json'
if (-not (Test-Path $cfg)) {
    Copy-Item (Join-Path $root 'relay\relay_config.example.json') $cfg
    Write-Host "已建立 $cfg，請打開改成你的筆記本路徑和網址" -ForegroundColor Yellow
}

# 開機自動啟動轉接站（放在「啟動」資料夾，不用系統管理員）
$pyw = "$venv\Scripts\pythonw.exe"
$relay = Join-Path $root 'relay\relay.py'
$lnk = Join-Path ([Environment]::GetFolderPath('Startup')) 'Colab 自動轉接站.lnk'
$s = (New-Object -ComObject WScript.Shell).CreateShortcut($lnk)
$s.TargetPath = $pyw
$s.Arguments = '"' + $relay + '"'
$s.WorkingDirectory = Split-Path $relay
$s.Description = '讓 Continue 自動連到最新的 Colab'
$s.Save()
Write-Host "已設定開機自動啟動：$lnk"

# 桌面捷徑：點一下切換「每小時提醒去點 Colab」開／關
$tl = Join-Path ([Environment]::GetFolderPath('Desktop')) 'Colab 提醒開關.lnk'
$t = (New-Object -ComObject WScript.Shell).CreateShortcut($tl)
$t.TargetPath = 'powershell.exe'
$t.Arguments = '-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File "' + (Join-Path $root 'relay\toggle_remind.ps1') + '"'
$t.IconLocation = 'shell32.dll,238'
$t.Description = '切換每小時提醒去點 Colab（開／關）'
$t.Save()
Write-Host "已建立桌面捷徑：$tl"

# 現在就啟動（已經有一份在跑的話，新的會自己結束）
Start-Process -FilePath $pyw -ArgumentList ('"' + $relay + '"') -WorkingDirectory (Split-Path $relay)
Start-Sleep 2
try { Write-Host ('轉接站狀態：' + (Invoke-RestMethod http://127.0.0.1:8097/status | ConvertTo-Json -Compress)) }
catch { Write-Host '轉接站沒有回應，請看 relay\relay.log' -ForegroundColor Red }

Write-Host ''
Write-Host '最後一步：把 continue\config.example.yaml 複製成 ~\.continue\config.yaml，並把路徑換成：'
Write-Host "  Python：$venv\Scripts\python.exe"
Write-Host "  搜尋工具：$(Join-Path $root 'web-search\web_search_server.py')"
