# -*- coding: utf-8 -*-
"""doc2md - 万能文档转 md 沉淀工具 (WorkBuddy 知识库一期)
用法: python tools/doc2md.py <文件> [--outdir 目录]   退出码: 0=OK  2=未支持格式
"""
import os, sys, csv, re, html as H, datetime

MAX_ROWS = 500

def esc(s):
    return str(s or "").replace("|", "\\|").replace("\n", " ").strip()

def table_md(rows):
    rows = [r for r in rows if any(str(x).strip() for x in r)]
    if not rows: return ""
    w = max(len(r) for r in rows[:MAX_ROWS])
    rows = [list(r) + [""] * (w - len(r)) for r in rows[:MAX_ROWS]]
    L = ["| " + " | ".join(esc(c) for c in rows[0]) + " |",
         "| " + " | ".join(["---"] * w) + " |"]
    for r in rows[1:]:
        L.append("| " + " | ".join(esc(c) for c in r) + " |")
    if len(rows) > MAX_ROWS:
        L.append("\n> (已达上限 %d 行, 原表更大未全录)" % MAX_ROWS)
    return "\n".join(L)

def c_docx(p):
    from docx import Document
    d, out = Document(p), []
    for pa in d.paragraphs:
        t = pa.text.strip()
        if not t: continue
        m = re.match(r"heading (\d)", (pa.style.name or "").lower())
        out.append(("#" * min(int(m.group(1)) + 1, 6) + " " + t) if m else t)
    for tb in d.tables:
        out.append(table_md([[c.text for c in r.cells] for r in tb.rows]))
    return "\n\n".join(out)

def c_pdf(p):
    from pypdf import PdfReader
    pages = [(pg.extract_text() or "").strip() for pg in PdfReader(p).pages]
    if not any(pages):
        return "> [扫描版 PDF: 无文本层, 未提取到内容 — 可后续走 OCR]"
    return "\n\n".join("--- 第%d页 ---\n%s" % (i + 1, t) for i, t in enumerate(pages) if t)

def c_xlsx(p):
    from openpyxl import load_workbook
    out = []
    for ws in load_workbook(p, data_only=True, read_only=True).worksheets:
        rows = [[("" if c is None else str(c)) for c in r]
                for r in ws.iter_rows(values_only=True)][:MAX_ROWS + 1]
        out.append("### Sheet: %s\n\n%s" % (ws.title, table_md(rows)))
    return "\n\n".join(out)

def c_pptx(p):
    from pptx import Presentation
    out = []
    for i, sl in enumerate(Presentation(p).slides, 1):
        txt = [sh.text.strip() for sh in sl.shapes if sh.has_text_frame and sh.text.strip()]
        if txt: out.append("## 第%d页\n\n%s" % (i, "\n\n".join(txt)))
    return "\n\n".join(out)

def c_html(p):
    raw = open(p, encoding="utf-8", errors="ignore").read()
    raw = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", "", raw)
    raw = re.sub(r"(?i)</(p|div|tr|h[1-6]|li)>", "\n", raw)
    raw = re.sub(r"(?i)</t[dh]>", " | ", raw)
    raw = re.sub(r"<[^>]+>", "", raw)
    return "\n".join(l.strip() for l in H.unescape(raw).splitlines() if l.strip())

def c_csv(p):
    return table_md(list(csv.reader(open(p, encoding="utf-8", errors="ignore", newline=""))))

def c_text(p):
    return open(p, encoding="utf-8", errors="ignore").read()

CONV = {"docx": c_docx, "pdf": c_pdf, "xlsx": c_xlsx, "pptx": c_pptx,
        "html": c_html, "htm": c_html, "csv": c_csv,
        "txt": c_text, "md": c_text, "log": c_text, "json": c_text,
        "py": c_text, "js": c_text, "css": c_text, "java": c_text, "ts": c_text}

def unique(path):
    if not os.path.exists(path): return path
    b, e = os.path.splitext(path); k = 2
    while os.path.exists("%s_%d%s" % (b, k, e)): k += 1
    return "%s_%d%s" % (b, k, e)

def main():
    if len(sys.argv) < 2:
        print("用法: python tools/doc2md.py <文件> [--outdir 目录]"); sys.exit(1)
    src = sys.argv[1]
    outdir = sys.argv[sys.argv.index("--outdir") + 1] if "--outdir" in sys.argv else os.getcwd()
    ext = os.path.splitext(src)[1].lower().lstrip(".")
    if ext not in CONV:
        print("UNSUPPORTED: ." + ext); sys.exit(2)
    body = CONV[ext](src)
    name = os.path.splitext(os.path.basename(src))[0]
    stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    md = ("# %s\n\n> 来源: %s · 格式: %s · 沉淀: %s · 提取: %d 字符\n\n%s\n"
          % (name, os.path.basename(src), ext, stamp, len(body), body))
    os.makedirs(outdir, exist_ok=True)
    out = unique(os.path.join(outdir, name + ".md"))
    open(out, "w", encoding="utf-8").write(md)
    print("OK:", out)

if __name__ == "__main__":
    main()
