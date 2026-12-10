import shutil, socket, sys, json, platform, importlib, datetime
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
REPORT = ROOT / "data" / "env_report.json"
def probe():
    r = {"time": datetime.datetime.now().isoformat(), "items": [], "ok": True}
    def add(n, s, d=""):
        r["items"].append({"name": n, "status": s, "detail": d})
        if s == "fail": r["ok"] = False
    add("操作系统", "ok", "%s %s (%s)" % (platform.system(), platform.release(), platform.version()))
    try:
        import psutil
        add("处理器/内存", "ok", "%s / %d GB" % ((platform.processor() or "未知")[:40], psutil.virtual_memory().total // (1024**3)))
        free = psutil.disk_usage(str(ROOT.drive or "C:\\")).free // (1024**3)
        add("系统盘剩余", "ok" if free > 2 else "fail", "%d GB" % free)
    except Exception as e:
        add("硬件信息", "warn", str(e))
    add("Python", "ok" if sys.version_info >= (3, 10) else "fail", sys.version.split()[0])
    for t in ("git", "node", "winget"):
        add("工具: " + t, "ok" if shutil.which(t) else "optional-miss", "可选依赖")
    try:
        socket.create_connection(("pypi.tuna.tsinghua.edu.cn", 443), timeout=4).close()
        add("网络(pypi镜像)", "ok", "")
    except Exception as e:
        add("网络(pypi镜像)", "fail", str(e))
    for pkg in ("fastapi","uvicorn","httpx","apscheduler","pandas","openpyxl","matplotlib","docx","pptx","yaml","psutil"):
        try:
            importlib.import_module(pkg); add("依赖包: " + pkg, "ok", "")
        except ImportError:
            add("依赖包: " + pkg, "fail", "未安装，先跑 pip install")
    from backend import config as cfg
    for mid, reg in cfg.models_registry().items():
        has = bool(cfg.model_api_key(mid))
        add("模型: %s" % reg.get("name", mid), "ok" if has else "warn", "Key已配置" if has else "未配置Key")
    REPORT.write_text(json.dumps(r, ensure_ascii=False, indent=2), encoding="utf-8")
    return r
def print_report(r):
    ic = {"ok":"[OK]  ","fail":"[FAIL]","warn":"[WARN]","optional-miss":"[可选]"}
    print("=" * 60); print(" WorkBuddy 环境探测报告 ", r["time"]); print("=" * 60)
    for it in r["items"]:
        print(" %s %s %s" % (ic.get(it["status"],"[?]"), it["name"], ("- " + it["detail"]) if it["detail"] else ""))
    print("=" * 60)
    print(" 结论:", "环境就绪" if r["ok"] else "存在FAIL项，先完成依赖安装")