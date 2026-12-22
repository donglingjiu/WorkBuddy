import glob, os, json, sys
sys.path.insert(0, r"C:\Users\ghfan\WorkBuddy")
from backend.connectors import wechat_ilink as W
digs = sorted(glob.glob(r"C:\Users\ghfan\WorkBuddy\data\digest\*.md"), key=os.path.getmtime)
if not digs: print("无digest"); raise SystemExit(1)
p = digs[-1]; name = os.path.basename(p)
txt = open(p, encoding="utf-8").read().strip()
if len(txt) > 1800: txt = txt[:1800] + "\n...(已截断)"
r = W.send_text("晨报 %s\n%s" % (name, txt))
print(name, "->", r if isinstance(r, dict) else repr(r))
