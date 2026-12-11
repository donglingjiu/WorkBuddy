# -*- coding: utf-8 -*-
from pathlib import Path

def dump(path, lo, hi, tag):
    ls = open(path, encoding="utf-8").read().split("\n")
    print("==== %s %d-%d ====" % (tag, lo, min(hi, len(ls))))
    for k in range(lo - 1, min(hi, len(ls))):
        print(k + 1, ls[k])

p = Path("backend/scheduler/tasks.py")
t = p.read_text(encoding="utf-8")

print("[json import]", t.count("import json"))
if t.count("import json") == 0:
    raise SystemExit("json 未导入 - 异常中止")

o1 = "message = _brief(fin)"
n1 = "message = _brief(_strip_sig(fin))"
o2 = 'message = "失败: " + _brief(err)'
n2 = 'message = "失败: " + _brief(_strip_sig(err))'
c1, c2 = t.count(o1), t.count(o2)
print("[op1] fin模式 %d 处 / err模式 %d 处 (预期2/2)" % (c1, c2))
if c1 != 2 or c2 != 2:
    raise SystemExit("op1 计数异常(fin=%d err=%d) - 中止" % (c1, c2))

ls = t.split("\n")
defs = [k for k, ln in enumerate(ls) if ln.startswith("def _brief")]
print("[op2] def _brief @", [k + 1 for k in defs])
if len(defs) != 1:
    raise SystemExit("op2 _brief 锚点 %d 处 - 中止" % len(defs))
helper = [
    'def _strip_sig(line):',
    '    # v1.9.3: 剥离 [agent.final]/[agent.error] 前缀; JSON则提取text',
    '    if not line:',
    '        return line',
    '    for _pfx in ("[agent.final]", "[agent.error]"):',
    '        if line.startswith(_pfx):',
    '            line = line[len(_pfx):].strip()',
    '            break',
    '    try:',
    '        _j = json.loads(line)',
    '        if isinstance(_j, dict) and _j.get("text"):',
    '            return str(_j["text"])',
    '    except Exception:',
    '        pass',
    '    return line',
    '',
]
ls[defs[0]:defs[0]] = helper
t = "\n".join(ls)
t = t.replace(o1, n1).replace(o2, n2)
p.write_text(t, encoding="utf-8")

ls = t.split("\n")
hits = [k for k, ln in enumerate(ls) if "_strip_sig" in ln]
print("[自证] _strip_sig 出现 %d 行:" % len(hits))
for k in hits:
    print("  ", k + 1, ls[k].strip()[:130])

c = Path("frontend/css/main.css")
ct = c.read_text(encoding="utf-8")
oc = "padding:16px;overflow:hidden}"
cc = ct.count(oc)
print("[op3] css锚点 %d 处" % cc)
if cc != 1:
    print("[op3 诊断]", [ln for ln in ct.split("\n") if ".panel{" in ln][:3])
    raise SystemExit("op3 锚点异常 - 中止")
c.write_text(ct.replace(oc, "padding:16px;overflow-y:auto}"), encoding="utf-8")
print("[ok] 三补丁全部落地")

dump("frontend/index.html", 70, 95, "任务表单(复选框备料)")
aj = open("frontend/js/app.js", encoding="utf-8").read().split("\n")
h = [k for k, l in enumerate(aj) if ("tk-desktop" in l) or ("push_channel" in l) or ("checkbox" in l)]
print("[app.js 接线命中]", [k + 1 for k in h])
rng = sorted(set([x for k in h for x in range(max(0, k - 1), min(len(aj), k + 3))]))
for k in rng[:20]:
    print("  ", k + 1, aj[k].strip()[:140])
