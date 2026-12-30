# -*- coding: utf-8 -*-
# privacy_sweep.py v0.3-lite — 监控边界巡检·准线版
# 准线(用户钦定): 探测为主/只知边界/进程权限原样/不提权/不触发告警
# 手段: 仅存在性点名(进程/服务/外联); 不读驱动/WMI订阅/审计策略; 不终止不规避
import subprocess, pathlib, datetime, re

OUT = pathlib.Path(r"C:\Users\ghfan\WorkBuddy\data\privacy")
OUT.mkdir(parents=True, exist_ok=True)
NOW = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")

BASELINE = {"tianqing","tqclient","tqdefender","qax","corplink","volcengine","trantor","mdm"}
SELF = r'workbuddy|recorder_vad|privacy_sweep|day_push|backend|sentinel|watchdog|uvicorn'
MON  = "|".join(sorted(BASELINE))

def ps(cmd):
    r = subprocess.run(["powershell","-NoProfile","-Command",
        "[Console]::OutputEncoding=[Text.Encoding]::UTF8;" + cmd],
        capture_output=True, timeout=120)
    return (r.stdout.decode("utf-8","replace").strip() or "(空/未命中)")

rows = []
for tag, cmd in (
  ("进程面", "Get-CimInstance Win32_Process | Where-Object {$_.Name -match '" + MON + "' -or $_.ExecutablePath -match '" + MON + "'} | Select-Object Name,ProcessId | Format-Table -AutoSize | Out-String -Width 160"),
  ("服务面", "Get-CimInstance Win32_Service | Where-Object {$_.State -eq 'Running' -and ($_.Name -match '" + MON + "' -or $_.DisplayName -match '" + MON + "' -or $_.PathName -match '" + MON + "' -or $_.PathName -match '" + MON + "')} | Select-Object Name,State,StartMode,PathName | Format-Table -AutoSize | Out-String -Width 220"),
  ("外联面", "Get-NetTCPConnection -State Established -ErrorAction SilentlyContinue | ForEach-Object { (Get-Process -Id $_.OwningProcess -ErrorAction SilentlyContinue).ProcessName } | Group-Object | Sort-Object Count -Descending | Select-Object -First 12 Count,Name | Format-Table -AutoSize | Out-String"),
  ("自家点名", "Get-CimInstance Win32_Process | Where-Object {$_.CommandLine -match '" + SELF + "'} | Select-Object Name,ProcessId | Format-Table -AutoSize | Out-String -Width 160")):
    rows.append("## " + tag + "\n\n```\n" + ps(cmd) + "\n```")

found = set(w.lower() for w in re.findall(MON, "\n".join(rows), re.I))
neww, gone = found - BASELINE, BASELINE - found
verdict = ("# 监控边界巡检(准线版) " + NOW + "\n\n**基线在编: " + ", ".join(sorted(BASELINE)) + "**\n"
  "**本次在场: " + (", ".join(sorted(found)) or "无") + "**\n"
  "**新增: " + (", ".join(sorted(neww)) or "无") + " | 缺席: " + (", ".join(sorted(gone)) or "无") + "**\n\n"
  "> 准线: 只测存在性; 不读驱动/WMI/审计; 不提权; 不触碰进程; 深水区一次性画像见 report_v02_20261225_1553.md\n\n"
  + "\n".join(rows))
fp = OUT / ("boundary_" + datetime.datetime.now().strftime("%Y%m%d_%H%M") + ".md")
fp.write_text(verdict, encoding="utf-8")
print("saved:", fp)
print("verdict: 在场=%s 新增=%s 缺席=%s" % (sorted(found), sorted(neww), sorted(gone)))
