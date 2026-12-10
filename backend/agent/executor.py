import subprocess, sys, os, time, threading
CREATE_NO_WINDOW = 0x08000000
class ExecResult:
    def __init__(self):
        self.code = None; self.output = ""; self.duration = 0
        self.timed_out = False; self.killed = False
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
def run_command(shell, cmd, cwd, timeout=180, proc_holder=None):
    r = ExecResult(); t0 = time.time()
    env = os.environ.copy(); env["PYTHONIOENCODING"] = "utf-8"
    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    try:
        p = subprocess.Popen(_argv(shell, cmd), cwd=str(cwd), stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=env,
                             creationflags=CREATE_NO_WINDOW, startupinfo=si)
    except FileNotFoundError as e:
        r.code = -1; r.output = "启动失败: %s（检查 %s 是否在 PATH）" % (e, shell); return r
    if proc_holder is not None: proc_holder.append(p)
    def rd():
        for raw in iter(p.stdout.readline, b""):
            r.output += _dec(raw)
        try: p.stdout.close()
        except Exception: pass
    th = threading.Thread(target=rd, daemon=True); th.start()
    try:
        r.code = p.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        r.timed_out = True; _kill_tree(p); r.code = -9
    th.join(timeout=10)
    if proc_holder is not None:
        while proc_holder: proc_holder.pop()
    r.duration = round(time.time() - t0, 2)
    return r
def _kill_tree(p):
    try:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)],
                       creationflags=CREATE_NO_WINDOW, capture_output=True, timeout=10)
    except Exception:
        try: p.kill()
        except Exception: pass