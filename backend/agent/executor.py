import subprocess, sys, os, time, threading
class ExecResult:
    def __init__(self):
        self.code = None; self.output = ""; self.duration = 0; self.timed_out = False
def _dec(b):
    for e in ("utf-8", "gbk", "cp936"):
        try: return b.decode(e)
        except Exception: pass
    return b.decode("utf-8", "replace")
def _argv(shell, cmd):
    if shell == "powershell":
        return ["powershell","-NoProfile","-NonInteractive","-ExecutionPolicy","Bypass","-Command",cmd]
    if shell == "python":
        return [sys.executable, "-X", "utf8", "-c", cmd]
    return ["cmd", "/d", "/c", cmd]
def run_command(shell, cmd, cwd, timeout=180):
    r = ExecResult(); t0 = time.time()
    env = os.environ.copy(); env["PYTHONIOENCODING"] = "utf-8"
    try:
        p = subprocess.Popen(_argv(shell, cmd), cwd=str(cwd), stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=env)
    except FileNotFoundError as e:
        r.code = -1; r.output = "启动失败: %s（检查 %s 是否在 PATH）" % (e, shell); return r
    def rd():
        for raw in iter(p.stdout.readline, b""):
            r.output += _dec(raw)
    threading.Thread(target=rd, daemon=True).start()
    try:
        r.code = p.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        r.timed_out = True; p.kill(); r.code = -9
    time.sleep(0.2)
    r.duration = round(time.time() - t0, 2)
    return r