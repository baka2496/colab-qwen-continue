# 切換「每小時提醒去點 Colab」開／關（桌面捷徑「Colab 提醒開關」會執行這支）
$shell = New-Object -ComObject WScript.Shell
try {
    $r = Invoke-RestMethod -Uri 'http://127.0.0.1:8097/remind/toggle' -TimeoutSec 10
    if ($r.remind) { $msg = "提醒已打開：Colab 開著的時候，每 $($r.every_minutes) 分鐘提醒你去點一下。" }
    else { $msg = '提醒已關掉。要再打開，再點一次這個捷徑。' }
    $null = $shell.Popup($msg, 5, 'Colab 提醒開關', 64)
} catch {
    $null = $shell.Popup('轉接站沒有在執行，切換失敗。重開機或重新執行 install.ps1 後再試。', 10, 'Colab 提醒開關', 48)
}
