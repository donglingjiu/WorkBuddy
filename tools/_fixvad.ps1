$out = @()
Get-ScheduledTask WorkBuddy_vad* | ForEach-Object {
  $acts = @($_.Actions); $hit = $false
  foreach ($a in $acts) {
    if ($a.Arguments -match '(^|\s)2\s*$') {
      $a.Arguments = $a.Arguments -replace '(^|\s)2\s*$', ' 0'; $hit = $true
    }
  }
  try {
    if ($hit) {
      Set-ScheduledTask -TaskName $_.TaskName -TaskPath $_.TaskPath -Actions $acts -ErrorAction Stop | Out-Null
      $out += "FIXED  $($_.TaskName)"
    } else { $out += "SKIP   $($_.TaskName)" }
  } catch { $out += "ERROR  $($_.TaskName): $($_.Exception.Message)" }
}
$out | Set-Content tools\_fixvad_result.txt -Encoding UTF8
