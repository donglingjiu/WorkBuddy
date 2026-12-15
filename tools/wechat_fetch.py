# -*- coding: utf-8 -*-
"""wechat_fetch - 微信文件 下载/解密/验证/投递 KnowledgeInbox
用法: python tools/wechat_fetch.py              # 按 last_message.json 最新 file_item 全流程
      python tools/wechat_fetch.py --bin <文件> # 用已下载密文块跳过下载(解密+验证+落盘)
解密: aes_key=base64(hex字符串) -> 16字节密钥; AES-128-ECB; PKCS7 去垫 (与连接器上传镜像对称)
验证: PK 头 + md5 + 长度
"""
import os, sys, json, base64, hashlib, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LM = os.path.join(ROOT, "logs", "last_message.json")
OUTDIR = os.path.join(os.path.expanduser("~"), "KnowledgeInbox")

def _key_from_b64(s):
    raw = base64.b64decode(s)
    try:
        hx = raw.decode("ascii").strip()
        if len(hx) == 32:
            return bytes.fromhex(hx)
    except Exception:
        pass
    if len(raw) == 16:
        return raw
    raise ValueError("无法识别 aes_key 编码 (raw=%d字节)" % len(raw))

def _unpad(d):
    n = d[-1] if d else 0
    if isinstance(n, int) and 1 <= n <= 16 and d[-n:] == bytes([n]) * n:
        return d[:-n]
    return d

def _decrypt(blob, aes_b64):
    from Crypto.Cipher import AES
    return _unpad(AES.new(_key_from_b64(aes_b64), AES.MODE_ECB).decrypt(blob))

def _deliver(data, fi):
    name = os.path.basename(fi.get("file_name") or "wechat_file")
    stem, ext = os.path.splitext(name)
    stem = "".join(c for c in stem if c not in '\\/:*?"<>|').strip() or "wechat_file"
    if fi.get("len") and len(data) != int(fi["len"]):
        print("[warn] 长度不符: 解密%d vs 标注%s" % (len(data), fi["len"]))
    if fi.get("md5"):
        got = hashlib.md5(data).hexdigest()
        print("[md5] %s vs 标注 %s %s" % (got, fi["md5"], "OK" if got == str(fi["md5"]).lower() else "MISMATCH(仍落盘)"))
    os.makedirs(OUTDIR, exist_ok=True)
    out = os.path.join(OUTDIR, "wechat_" + stem + (ext or ".bin"))
    k = 2
    while os.path.exists(out):
        out = os.path.join(OUTDIR, "wechat_%s_%d%s" % (stem, k, ext or ".bin")); k += 1
    open(out, "wb").write(data)
    return out

def main():
    if not os.path.exists(LM):
        print("ERR: 无 logs/last_message.json"); sys.exit(3)
    j = json.load(open(LM, encoding="utf-8"))
    fis = [it.get("file_item") for it in (j.get("item_list") or []) if it.get("file_item")]
    if not fis:
        print("ERR: last_message.json 无 file_item"); sys.exit(3)
    fi = fis[-1]
    media = fi.get("media") or {}
    if "--bin" in sys.argv:
        blob = open(sys.argv[sys.argv.index("--bin") + 1], "rb").read()
        print("[bin] 本地密文 %d 字节" % len(blob))
    else:
        url = media.get("full_url") or ""
        if not url:
            print("ERR: 无 full_url"); sys.exit(3)
        print("[fetch] %s (标注 %s)" % (fi.get("file_name"), fi.get("len")))
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=120) as r:
            blob = r.read()
        print("[fetch] 下载 %d 字节" % len(blob))
    if not media.get("aes_key"):
        print("ERR: 无 aes_key"); sys.exit(3)
    data = _decrypt(blob, media["aes_key"])
    print("[dec] %d -> %d 字节" % (len(blob), len(data)))
    if not data.startswith(b"PK"):
        print("ERR: 解密后非 PK 头: %s" % data[:4].hex()); sys.exit(2)
    print("OK:", _deliver(data, fi))

if __name__ == "__main__":
    main()
