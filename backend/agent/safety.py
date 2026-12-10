import re
from pathlib import Path
BLACKLIST = [r"format\s+[a-z]:", r"diskpart", r"shutdown", r"reg\s+delete", r"bcdedit",
    r"vssadmin\s+delete", r"net\s+user\s+\S+\s+/delete", r"rd\s+/s\s+/q\s+\S*windows",
    r"taskkill\s+/f\s+/im\s+(explorer|winlogon|csrss|services)", r"mkfs", r"dd\s+if="]
HIGH = [r"^del\b", r"^erase\b", r"^rd\b", r"^rmdir\b", r"^rm\b", r"^remove-item\b", r"^move\b",
    r"^ren(ame)?\b", r"^reg\b", r"^stop-process\b", r"^taskkill\b",
    r"^schtasks\s+/(create|delete|change|run|end)\b", r"^attrib\b",
    r"^icacls\b", r"^takeown\b", r"^net\s+user\b", r"^winget\s+(install|uninstall)",
    r"^choco\s+(install|uninstall)", r"^pip\s+(install|uninstall)", r"^npm\s+(install|i)\b.*-g",
    r"invoke-expression", r"iex\s", r"-enc\b", r"start-process\b.*runas", r"\bgit\s+push\b"]
SENS = [r"\\windows(\\|$)", r"\\program files(\\|$)", r"\\program files \(x86\)(\\|$)",
        r"\\appdata\\(local|roaming)\\(微信|wechat|tencent)"]
def classify(cmd, shell):
    low = cmd.strip().lower()
    for p in BLACKLIST:
        if re.search(p, cmd, re.I): return {"risk": "blocked", "reason": "命中黑名单规则: " + p}
    for p in HIGH:
        if re.search(p, low): return {"risk": "high", "reason": "删除/移动/安装/系统配置类命令，需人工审批"}
    for p in SENS:
        if re.search(p, cmd, re.I): return {"risk": "high", "reason": "涉及系统敏感路径，需人工审批"}
    return {"risk": "low", "reason": ""}
def check_workspace(cmd, shell, ws: Path):
    wsroot = str(ws.resolve()).lower().rstrip("\\")
    for t in re.findall(r'[a-z]:[\\/][^\s"\']+', cmd, re.I):
        try: rp = Path(t).resolve()
        except Exception: continue
        s = str(rp).lower().rstrip("\\")
        if s.startswith(wsroot): continue
        if len(s) <= 3 or s in ("c:\\", "d:\\", "e:\\", "f:\\"):
            return {"ok": False, "path": s, "reason": "不允许操作盘符根目录"}
        if any(re.search(p, s, re.I) for p in SENS):
            return {"ok": False, "path": s, "reason": "路径命中系统敏感目录"}
    return {"ok": True, "path": "", "reason": ""}