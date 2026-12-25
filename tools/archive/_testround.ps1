Set-Location $env:USERPROFILE\WorkBuddy
$rec = "$env:USERPROFILE\Recordings"; $evf = "$rec\events.jsonl"
$pre = @(Get-Content $evf | Where-Object { $_ }).Count
$snap = Get-ChildItem "$rec\event_*.wav" | Sort-Object Name | Select-Object -Last 1
$snapName = if ($snap) { $snap.Name } else { "" }; $snapSize = if ($snap) { $snap.Length } else { 0 }
Write-Host "=== 回测v2 (现有 $pre 件) — 现在开始说话约20秒(含数字/日期) ===" -ForegroundColor Yellow
Start-Sleep 20
Write-Host "等待落账(轮询120秒, 兼容吸收场景)..."
$target = $null
for ($i=0; $i -lt 24 -and -not $target; $i++) {
  Start-Sleep 5
  $all = @(Get-Content $evf | Where-Object { $_ } | ConvertFrom-Json)
  if ($all.Count -gt $pre) { $target = ($all | Select-Object -Last 1).start; break }
  $nw = Get-ChildItem "$rec\event_*.wav" | Sort-Object Name | Select-Object -Last 1
  if ($nw) {
    $nm = $nw.Name -replace "^event_","" -replace "\.wav$",""
    if (($nw.Name -ne $snapName) -or ($nw.Length -gt $snapSize)) {
      if ($all | Where-Object { $_.start -eq $nm }) { $target = $nm }
    }
  }
}
if (-not $target) { Write-Host "❌ 120秒未见收段落账 — 事件可能仍在录, 等收段后手动看md" -ForegroundColor Red; return }
Write-Host "目标事件: $target"
& .\.venv\Scripts\python.exe tools\transcribe.py --model tiny 2>$null | Out-Null
$md = "$rec\transcripts\event_$target.md"
if (Test-Path $md) { Write-Host "=== md ($target) ===" -ForegroundColor Green; Get-Content $md -Encoding UTF8 } else { Write-Host "❌ 无md" -ForegroundColor Red }
