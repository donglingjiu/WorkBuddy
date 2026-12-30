$out = @()
Get-ScheduledTask WorkBuddy_vad* | ForEach-Object {
  $tn = $_.TaskName
  $acts = @($_.Actions); $hit = $false
  foreach ($a in $acts) {
    if ($a.Arguments -match '(^|\s)2\s*$') {
      $a.Arguments = $a.Arguments -replace '(^|\s)2\s*$', ' 0'; $hit = $true
    }
  }
  if ($hit) {
    try {
      Set-ScheduledTask -TaskPath $_.TaskPath -TaskName $tn -Action $acts -ErrorAction Stop | Out-Null
      $out += "FIXED $tn"
    } catch { $out += "ERROR $tn : $($_.Exception.Message)" }
  } else { $out += "SKIP $tn" }
}
$out | Set-Content tools\_fixvad_result.txt -Encoding UTF8
