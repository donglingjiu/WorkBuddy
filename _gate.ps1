.\.venv\Scripts\python.exe _p193b.py
if($LASTEXITCODE -ne 0){ Write-Host "❌ 补丁失败 - 停, 不进pytest不提交" -ForegroundColor Red; exit 1 }
.\.venv\Scripts\python.exe -m pytest tests\test_smoke.py -q
if($LASTEXITCODE -ne 0){ Write-Host "❌ pytest 未全绿 - 停" -ForegroundColor Red; exit 1 }
$enc = New-Object System.Text.UTF8Encoding($false)
$p1 = Join-Path (Get-Location).Path "backend\api\routes.py"
$t1 = [System.IO.File]::ReadAllText($p1, [System.Text.Encoding]::UTF8).Replace("`r`n", "`n")
$t1 = [regex]::Replace($t1, '"version": "[^"]+"', '"version": "1.9.3"')
[System.IO.File]::WriteAllText($p1, $t1, $enc)
$p2 = Join-Path (Get-Location).Path "frontend\index.html"
$t2 = [System.IO.File]::ReadAllText($p2, [System.Text.Encoding]::UTF8).Replace("`r`n", "`n")
$t2 = $t2.Replace('v1.9.2', 'v1.9.3')
[System.IO.File]::WriteAllText($p2, $t2, $enc)
git add -A
git status --short
git commit -m "v1.9.3 agent.final/error前缀剥离(_strip_sig助手+表达式级替换, 保留复合语句样式) + .panel滚动条(overflow:hidden→auto)"
git push origin master
git tag v1.9.3
git push origin v1.9.3
Write-Host "✅ v1.9.3 入库完成"
