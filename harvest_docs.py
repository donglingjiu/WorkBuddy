# harvest_docs.py — 知识沉淀收割机 v1.1（确定性脚本，LLM 只做归纳）
import asyncio, hashlib, json, re, sys
import datetime as dt
from pathlib import Path

try: sys.stdout.reconfigure(encoding="utf-8")   # 防 GBK 控制台被 ✓/→ 噎死
except Exception: pass

ROOTS = [r"C:/Users/ghfan/Documents", r"C:/Users/ghfan/Downloads",
         r"C:/Users/ghfan/OneDrive", r"C:/Users/ghfan/SecondBrain"]  # 全盘改 ROOTS=["C:/"]，建议目录制
EXCLUDE = {"__pycache__","node_modules","AppData","$Recycle.Bin","_trash",".git",".venv","WorkBuddy","quizduck"}
EXTS = {".pdf",".docx",".xlsx",".pptx",".md",".txt",".csv",".html"}  # 旧 .doc/.ppt 二期走 comtypes
OUT = Path(r"C:/Users/ghfan/SecondBrain/harvest")
STATE = OUT / ".harvest_state.jsonl"
MAX_PER_NIGHT, MAX_CHARS, MAX_MB = 15, 12000, 50

try: import pymupdf4llm; PDF_OK = True          # 没装→PDF 跳过但不入账(明早重试)
except Exception: PDF_OK = False

def fp(p: Path) -> str:
    st = p.stat()
    return hashlib.sha256(f"{p}|{st.st_size}|{st.st_mtime_ns}".encode()).hexdigest()[:16]

def candidates():
    for root in ROOTS:
        rp = Path(root)
        if rp.exists():
            for p in rp.rglob("*"):
                if (p.is_file() and p.suffix.lower() in EXTS
                        and not any(x in EXCLUDE for x in p.parts)
                        and p.stat().st_size <= MAX_MB*1048576):
                    yield p

def parse(p: Path) -> str:
    ext = p.suffix.lower()
    try:
        if ext in {".md",".txt",".csv",".html"}: return p.read_text("utf-8", errors="replace")
        if ext == ".pdf" and PDF_OK:
            return pymupdf4llm.to_markdown(str(p))
        if ext == ".docx":
            import docx; return "\n".join(x.text for x in docx.Document(str(p)).paragraphs)
        if ext == ".xlsx":
            import openpyxl
            wb = openpyxl.load_workbook(str(p), read_only=True, data_only=True); rows=[]
            for ws in wb.worksheets[:5]:
                rows.append(f"## sheet: {ws.title}")
                for r in ws.iter_rows(max_row=60, values_only=True):
                    rows.append(" | ".join("" if v is None else str(v) for v in r))
            return "\n".join(rows)
        if ext == ".pptx":
            from pptx import Presentation
            pr = Presentation(str(p))
            return "\n".join(s.text_frame.text for sl in pr.slides for s in sl.shapes if s.has_text_frame)
    except Exception as e:
        return f"[解析失败 {ext}: {e}]"
    return ""

PROMPT = ('你是文档归纳器。只输出JSON: {"tldr":"三句内摘要","points":["要点≤8条"],'
          '"tags":["标签≤5个"]}\n标题: {t}\n---\n{b}')

async def _call(prompt: str) -> str:
    from backend.agent import llm                     # 复用重试梯子+兜底链
    msgs = [{"role":"user","content":prompt}]
    if hasattr(llm, "chat_stream"):
        return await llm.chat_stream(msgs, "zhipu-flash", temperature=0.2, max_tokens=1200)
    if hasattr(llm, "chat"):
        return await llm.chat(msgs, "zhipu-flash")
    raise RuntimeError("backend/llm.py 无 chat_stream/chat 入口——把实际函数名告诉我，改一行即可")

async def summarize(title: str, body: str) -> str:
    if len(body) > MAX_CHARS: body = body[:MAX_CHARS] + "\n...[截断]"
    return await _call(PROMPT.replace("{t}", title).replace("{b}", body))

def sink(p: Path, raw: str) -> Path:
    OUT.mkdir(parents=True, exist_ok=True)
    try: j = json.loads(raw[raw.find("{"): raw.rfind("}")+1])
    except Exception: j = {"tldr": raw[:300], "points": [], "tags": []}
    slug = (re.sub(r"[^\w\u4e00-\u9fff]+","-",p.stem)[:40].strip("-") or "doc")
    dest = OUT / f"{dt.date.today():%Y%m%d}_{slug}.md"
    st = p.stat()
    dest.write_text(f'---\ntitle: "{p.stem}"\nsource: "{p.as_posix()}"\ndate: {dt.date.today()}\n'
        f'tags: [{", ".join(j.get("tags", []))}]\n---\n\n> **TL;DR**: {j.get("tldr","")}\n\n## 要点\n'
        + "\n".join("- "+x for x in j.get("points", []))
        + f'\n\n## 原文\n`{p.as_posix()}`（{st.st_size//1024}KB，{dt.date.fromtimestamp(st.st_mtime):%Y-%m-%d}）\n', "utf-8")
    return dest

def main():
    OUT.mkdir(parents=True, exist_ok=True)
    done = set()
    if STATE.exists():
        done = {json.loads(l)["fp"] for l in STATE.read_text("utf-8").splitlines() if l.strip()}
    todo = [p for p in candidates() if fp(p) not in done]
    if not todo:
        print("本轮无新文档需要沉淀。")            # 声音定理：空结果必须开口
        return
    lines, ok = [f"待处理 {len(todo)} 份，今夜 ≤{MAX_PER_NIGHT}"], 0
    if not PDF_OK: lines.append("⚠ PDF 解析器未安装（pip install pymupdf4llm），本轮 PDF 跳过且不入账")
    for p in todo[:MAX_PER_NIGHT]:
        if p.suffix.lower()==".pdf" and not PDF_OK: continue
        body = parse(p)
        if body.startswith("[解析失败") or len(body.strip()) < 40:
            STATE.open("a",encoding="utf-8").write(json.dumps({"fp":fp(p),"path":str(p),"skip":body[:80]},ensure_ascii=False)+"\n")
            lines.append(f"✗ 跳过 {p.name}（解析失败/过短，已记账不再重试）"); continue
        try:
            dest = sink(p, asyncio.run(summarize(p.stem, body)))
            STATE.open("a",encoding="utf-8").write(json.dumps({"fp":fp(p),"path":str(p),"out":str(dest)},ensure_ascii=False)+"\n")
            ok += 1; lines.append(f"✓ {p.name} → {dest.name}")
        except Exception as e:
            lines.append(f"✗ {p.name} 归纳失败（明日自动重试）: {str(e)[:60]}")   # LLM错误不入账→次日重试
    lines.insert(1, f"沉淀 {ok} 份"); print("\n".join(lines))

if __name__ == "__main__":
    main()
