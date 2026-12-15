# -*- coding: utf-8 -*-
"""doc2md v2 - 万能文档转 md 沉淀工具
退出码: 0=OK  2=UNSUPPORTED(原文件留 _raw)  3=ERR(可重试, 留收件箱)  1=用法错误
"""
import os, sys, csv, re, json, html as H, datetime, urllib.request

MAX_ROWS = 500
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

class ConvErr(Exception):
    pass  # 可重试错误(网络/限流/API) -> ERR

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

# ---- v2: 图片 -> GLM-4V-Flash (key 自动定位 backend config) ----
def _vision_key():
    try:
        sys.path.insert(0, ROOT)
        from backend import config as C
        for mid in ("glm-4v-flash", "glm-4v", "glm-4v-plus", "vision"):
            try:
                k = C.model_api_key(mid)
            except Exception:
                k = ""
            if k:
                print("[vision] 使用 api_keys[%s]" % mid)
                return k
        for v in (C.get("api_keys") or {}).values():
            if v:
                print("[vision] 使用 api_keys 首个可用 key")
                return v
    except Exception as e:
        print("[vision] backend.config 不可用:", e)
    try:
        import yaml
        d = yaml.safe_load(open(os.path.join(ROOT, "config", "config.yaml"), encoding="utf-8")) or {}
        for v in (d.get("api_keys") or {}).values():
            if v:
                return v
    except Exception as e:
        print("[vision] config.yaml 不可用:", e)
    return ""

def c_image(p):
    key = _vision_key()
    if not key:
        raise ConvErr("未找到智谱 API key(config.api_keys 为空?)")
    import base64
    ext = os.path.splitext(p)[1].lower().lstrip(".")
    mime = {"jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png",
            "webp": "image/webp", "bmp": "image/bmp", "gif": "image/gif"}.get(ext, "image/jpeg")
    b64 = base64.b64encode(open(p, "rb").read()).decode()
    payload = {
        "model": "glm-4v-flash", "temperature": 0.1,
        "messages": [{"role": "user", "content": [
            {"type": "image_url", "image_url": {"url": b64}},
            {"type": "text", "text": "请用markdown输出两个小节: '## 文字内容'(OCR图中全部文字, 保持原结构, 无文字写(无)) 和 '## 内容描述'(2-3句话描述这张图片)"}]}],
    }
    req = urllib.request.Request(
        "https://open.bigmodel.cn/api/paas/v4/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + key})
    with urllib.request.urlopen(req, timeout=60) as r:
        d = json.loads(r.read().decode("utf-8"))
    txt = ((d.get("choices") or [{}])[0].get("message") or {}).get("content", "")
    if not txt:
        raise ConvErr("视觉模型空回复: " + json.dumps(d, ensure_ascii=False)[:200])
    return txt

# ---- v2: .doc -> Word COM 转 docx 再解析 ----
def c_doc(p):
    tmp = os.path.join(os.environ.get("TEMP", os.getcwd()), "doc2md_tmp.docx")
    try:
        import win32com.client as w
        word = w.Dispatch("Word.Application")
        word.Visible = False
        doc = word.Documents.Open(os.path.abspath(p))
        doc.SaveAs2(os.path.abspath(tmp), FileFormat=16)
        doc.Close(False)
        word.Quit()
        return c_docx(tmp)
    except ImportError:
        print("UNSUPPORTED: .doc 需要 pywin32(未安装)")
        sys.exit(2)
    except Exception as e:
        print("UNSUPPORTED: .doc 转换失败(本机装 Word 了吗?): %s" % e)
        sys.exit(2)
    finally:
        try:
            if os.path.exists(tmp): os.remove(tmp)
        except Exception:
            pass

CONV = {"docx": c_docx, "pdf": c_pdf, "xlsx": c_xlsx, "pptx": c_pptx,
        "html": c_html, "htm": c_html, "csv": c_csv, "doc": c_doc,
        "jpg": c_image, "jpeg": c_image, "png": c_image, "webp": c_image,
        "bmp": c_image, "gif": c_image,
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
    force = "--force" in sys.argv
    _out0 = os.path.join(outdir, os.path.splitext(os.path.basename(src))[0] + ".md")
    if not force and os.path.exists(_out0):
        print("EXISTS: %s (已沉淀, 跳过; --force 可覆盖)" % _out0)
        sys.exit(0)

    ext = os.path.splitext(src)[1].lower().lstrip(".")
    if ext not in CONV:
        print("UNSUPPORTED: ." + ext); sys.exit(2)
    try:
        body = CONV[ext](src)
    except SystemExit:
        raise
    except ConvErr as e:
        print("ERR: %s" % e); sys.exit(3)
    except Exception as e:
        print("ERR: %s: %s" % (type(e).__name__, e)); sys.exit(3)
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
