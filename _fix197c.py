# -*- coding: utf-8 -*-
from pathlib import Path
import py_compile

P = Path("backend/scheduler/tasks.py")

def save(txt, tag):
    P.write_text(txt, encoding="utf-8")
    py_compile.compile("backend/scheduler/tasks.py", doraise=True)
    print("[%s] 写盘+编译 OK" % tag)

def span(ls, head, tail):
    a = next(k for k, l in enumerate(ls) if l.startswith(head))
    b = next(k for k, l in enumerate(ls) if l.startswith(tail) and k > a)
    return a, b

def ind_of(l):
    return l[:len(l) - len(l.lstrip())]

t = P.read_text(encoding="utf-8")

if 'sandbox_dir=t.get("sandbox_dir")' in t:
    print("[op3] 已接线, 跳过")
else:
    ls = t.split("\n")
    a, b = span(ls, "async def run_task", "def edit_task")
    h = [k for k in range(a, b) if ls[k].strip() == 's = AgentSession(emit, ws, mid, "craft", interactive=False)']
    if len(h) != 1:
        raise SystemExit("op3 锚点%d - 中止" % len(h))
    ls[h[0]] = ind_of(ls[h[0]]) + 's = AgentSession(emit, ws, mid, "craft", interactive=False, sandbox_dir=t.get("sandbox_dir") or "")'
    t = "\n".join(ls)
    save(t, "op3")

if "[:1200]" in t:
    print("[op4] 已是[:1200], 跳过")
else:
    ls = t.split("\n")
    h = [k for k, l in enumerate(ls) if "ensure_ascii=False)[:400]" in l]
    if len(h) != 1:
        raise SystemExit("op4 锚点%d - 中止" % len(h))
    ls[h[0]] = ls[h[0]].replace("[:400]", "[:1200]")
    t = "\n".join(ls)
    save(t, "op4")

ls = t.split("\n")
a, b = span(ls, "def _brief", "def recent_log")
win = ls[a:b]
if any("_strip_sig" in l for l in win):
    print("[op5] 救生艇已在, 跳过")
else:
    c = sum(l.count("[:120]") for l in win)
    if c != 2:
        raise SystemExit("op5 [:120]=%d - 中止" % c)
    win = [l.replace("[:120]", "[:200]") for l in win]
    kr = [i for i, l in enumerate(win) if l.strip() == "return line[:200]"]
    if len(kr) != 1:
        raise SystemExit("op5 裸return%d - 中止" % len(kr))
    j = kr[0]
    ind = ind_of(win[j])
    win[j:j + 1] = [ind + "try:",
                    ind + '    return (_strip_sig(line.split("] ", 1)[1]) or "")[:200]',
                    ind + "except Exception:",
                    ind + "    return line[:200]"]
    ls[a:b] = win
    t = "\n".join(ls)
    save(t, "op5")

def bh(tag, head, tail, logvar):
    ls = P.read_text(encoding="utf-8").split("\n")
    a, b = span(ls, head, tail)
    if any("blocked = any(" in l for l in ls[a:b]):
        print("[%s] blocked已在, 跳过" % tag)
        return
    ko = [k for k in range(a, b) if ls[k].strip() == "ok = bool(fin) and not aborted"]
    ks = [k for k in range(a, b) if ls[k].strip() == 'status = "aborted" if aborted else ("success" if ok else "check_log")']
    ka = [k for k in range(a, b) if ls[k].strip() == 'elif aborted: message = "任务被用户中止"']
    if len(ko) != 1 or len(ks) != 1 or len(ka) != 1:
        raise SystemExit("%s 锚点 ok%d/status%d/aborted%d - 中止" % (tag, len(ko), len(ks), len(ka)))
    ko, ks, ka = ko[0], ks[0], ka[0]
    ls[ka + 1:ka + 1] = [ind_of(ls[ka]) + 'elif blocked and fin: message = "完成△ 部分命令被安全策略拦截: " + _brief(_strip_sig(fin))']
    ls[ks] = ind_of(ls[ks]) + 'status = "aborted" if aborted else ("success" if ok else ("blocked" if blocked else "check_log"))'
    ls[ko:ko] = [ind_of(ls[ko]) + 'blocked = any(("[cmd.done]" in l and \'"code": -1\' in l) for l in ' + logvar + ")"]
    ls[ko + 1] = ind_of(ls[ko + 1]) + "ok = bool(fin) and not aborted and not blocked"
    save("\n".join(ls), tag)

bh("bh1-run_task", "async def run_task", "def edit_task", "logs")
bh("bh2-runs_history", "def runs_history", "def start", "lines")

ls = P.read_text(encoding="utf-8").split("\n")
a, b = span(ls, "async def run_task", "def edit_task")
print("[自证 run_task 总结区]")
for k in range(a + 10, min(a + 24, b)):
    print("  ", k + 1, ls[k])
a2, b2 = span(ls, "def runs_history", "def start")
print("[自证 runs_history]")
for k in range(a2 + 15, min(a2 + 26, b2)):
    print("  ", k + 1, ls[k])
print("[完成] tasks.py 全部 op 落盘且语法 OK")
