$log = "C:\Users\ghfan\WorkBuddy\data\logs\watchdog.log"
$ol  = "C:\Users\ghfan\WorkBuddy\data\logs\backend_out.log"
$ps = Get-CimInstance Win32_Process -Filter "Name='python.exe' or Name='pythonw.exe'" |
      Where-Object { $_.CommandLine -match "backend\.main" }
$age = -1
if (Test-Path $ol) { $age = ((Get-Date) - (Get-Item $ol).LastWriteTime).TotalMinutes }
if (-not $ps) {
  Add-Content $log "$(Get-Date -Format s) 进程缺席 -> 拉起"
  Start-Process cmd.exe -ArgumentList "/c C:\Users\ghfan\WorkBuddy\tools\_wb_start.cmd" -WindowStyle Hidden
} elseif ($age -gt 15) {
  Add-Content $log "$(Get-Date -Format s) 日志冻结$([int]$age)分钟 -> 杀$(@($ps).Count)进程重启"
  $ps | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
  Start-Sleep 3
  Start-Process cmd.exe -ArgumentList "/c C:\Users\ghfan\WorkBuddy\tools\_wb_start.cmd" -WindowStyle Hidden
}

# --- recorder 扩编: 录音机缺席则拉起(互斥锁防重入) ---
$rec = Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'recorder_vad' }
if (-not $rec) { Add-Content $log "recorder 缺席 -> 拉起"; Start-ScheduledTask -TaskName "WorkBuddy_vad" }
