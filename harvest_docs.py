# harvest_docs.py — 知识沉淀收割机 v1.2（修复:自食/空返回/截断/兜底失声）
import asyncio, hashlib, json, re, sys
import datetime as dt
from pathlib import Path

try: sys.stdout.reconfigure(encoding="utf-8")
except Exception: pass

ROOTS = [r"C:/Users/ghfan/Documents", r"C:/Users/ghfan/Downloads",
         r"C:/Users/ghfan/OneDrive", r"C:/Users/ghfan/SecondBrain"]
EXCLUDE = {"__pycache__","node_modules","AppData","$Recycle.Bin","_trash",".git",".venv","WorkBuddy","quizduck"}
EXTS = {".pdf",".docx",".xlsx",".pptx",".md",".txt",".csv",".html"}
OUT = Path(r"C:/Users/ghfan/SecondBrain/3-Resources/harvest")   # v1.2: 迁入PARA资源区
STATE = OUT / ".harvest_state.jsonl"
MAX_PER_NIGHT, MAX_CHARS, MAX_MB, MAX_TOKENS = 15, 12000, 50, 3000

try: import pymupdf4llm; PDF_OK = True
except Exception: PDF_OK = False

def fp(p: Path) -> str:
    st = p.stat()
    return hashlib.sha256(f"{p}|{st.st_size}|{st.st_mtime_ns}".encode()).hexdigest()[:16]

def candidates():
    out_res = OUT.resolve()
    for root in ROOTS:
        rp = Path(root)
        if not rp.exists(): continue
        for p in rp.rglob("*"):
            try:
                if not p.is_file() or p.suffix.lower() not in EXTS: continue
                if out_res in p.resolve().parents: continue        # v1.2: 不吃自己的产出
                if any(x in EXCLUDE for x in p.parts): continue
                if p.stat().st_size > MAX_MB*1048576: continue
                yield p
            except Exception: continue

def parse(p: Path) -> str:
    ext = p.suffix.lower()
    try:
        if ext in {".md",".txt",".csv",".html"}: return p.read_text("utf-8", errors="replace")
        if ext == ".pdf" and PDF_OK: return pymupdf4llm.to_markdown(str(p))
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

PROMPT = ('你是文档归纳器。只输出一个JSON对象，禁止输出JSON以外的任何文字。'
          '字段: {"tldr":"不超过80字的摘要","points":["要点,最多8条,每条不超过40字"],"tags":["标签,最多5个"]}\n'
          '标题: {t}\n---\n{b}')

async def _call(prompt: str) -> str:
    from backend.agent import llm
    msgs = [{"role":"user","content":prompt}]
    if hasattr(llm, "chat_stream"):
        raw = await llm.chat_stream(msgs, "zhipu-flash", temperature=0.2, max_tokens=MAX_TOKENS)
    elif hasattr(llm, "chat"):
        raw = await llm.chat(msgs, "zhipu-flash")
    else: raise RuntimeError("llm入口未匹配")
    if not (raw or "").strip(): raise RuntimeError("LLM空返回(疑似审查/限流)")
    return raw

def extractive(body: str) -> dict:                       # v1.2: 机械兜底,永不交白卷
    heads = [l.lstrip("#").strip() for l in body.splitlines()
             if l.startswith("#") and len(l.strip()) > 1][:8]
    para = next((l.strip() for l in body.splitlines() if len(l.strip()) >= 30),
                body[:150].replace("\n", " "))
    return {"tldr": para[:160], "points": (heads or [para[:100]])[:8], "tags": ["extractive"]}

def sink(p: Path, j: dict) -> Path:
    OUT.mkdir(parents=True, exist_ok=True)
    slug = (re.sub(r"[^\w\u4e00-\u9fff]+","-",p.stem)[:40].strip("-") or "doc")
    dest = OUT / f"{dt.date.today():%Y%m%d}_{slug}.md"
    st = p.stat()
    dest.write_text(f'---\ntitle: "{p.stem}"\nsource: "{p.as_posix()}"\ndate: {dt.date.today()}\n'
        f'tags: [{", ".join(j.get("tags", []))}]\n---\n\n> **TL;DR**: {j.get("tldr","")}\n\n## 要点\n'
        + "\n".join("- "+x for x in j.get("points", []))
        + f'\n\n## 原文\n`{p.as_posix()}`（{st.st_size//1024}KB，{dt.date.fromtimestamp(st.st_mtime):%Y-%m-%d}）\n', "utf-8")
    return dest

def to_dict(raw: str) -> dict:
    return json.loads(raw[raw.find("{"): raw.rfind("}")+1])

def main():
    OUT.mkdir(parents=True, exist_ok=True)               # v1.2: 记账路径先铺砖
    done = set()
    if STATE.exists():
        done = {json.loads(l)["fp"] for l in STATE.read_text("utf-8").splitlines() if l.strip()}
    todo = [p for p in candidates() if fp(p) not in done]
    if not todo:
        print("本轮无新文档需要沉淀。"); return
    lines, n_llm, n_ext = [f"待处理 {len(todo)} 份，今夜 ≤{MAX_PER_NIGHT}"], 0, 0
    if not PDF_OK: lines.append("⚠ PDF 解析器未安装,本轮 PDF 跳过且不入账")
    for p in todo[:MAX_PER_NIGHT]:
        if p.suffix.lower()==".pdf" and not PDF_OK: continue
        body = parse(p)
        if body.startswith("[解析失败") or len(body.strip()) < 40:
            STATE.open("a",encoding="utf-8").write(json.dumps({"fp":fp(p),"path":str(p),"skip":body[:80]},ensure_ascii=False)+"\n")
            lines.append(f"✗ 跳过 {p.name}(解析失败/过短,已记账)"); continue
        mode = "llm"
        try:
            j = to_dict(asyncio.run(_call(PROMPT.replace("{t}",p.stem).replace("{b}",body[:MAX_CHARS]))))
            if not isinstance(j, dict) or not j.get("tldr"): raise ValueError("JSON缺tldr")
        except Exception as e:
            j = extractive(body); mode = f"extractive({str(e)[:36]})"
        dest = sink(p, j)
        STATE.open("a",encoding="utf-8").write(json.dumps({"fp":fp(p),"path":str(p),"out":str(dest),"mode":mode},ensure_ascii=False)+"\n")
        if mode == "llm": n_llm += 1; lines.append(f"✓ {p.name} → {dest.name}")
        else: n_ext += 1; lines.append(f"△ {p.name} → {dest.name} [{mode}]")
    lines.insert(1, f"沉淀 {n_llm+n_ext} 份(llm {n_llm} / 机械兜底 {n_ext})")
    print("\n".join(lines))

if __name__ == "__main__":
    main()
