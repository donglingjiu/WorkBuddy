import asyncio, json, random, httpx
from backend import config as cfg
class LLMError(Exception): pass
async def _chat_stream_one(messages, model_id, on_delta=None, temperature=0.3, max_tokens=4096, max_retries=3, cancel_check=None):
    reg = cfg.models_registry().get(model_id)
    if not reg: raise LLMError("未知模型: %s" % model_id)
    key = cfg.model_api_key(model_id)
    if not key: raise LLMError("模型 %s 未配置 API Key，请在设置页填入" % reg.get("name", model_id))
    base = (reg.get("base_url") or "").rstrip("/")
    if not base: raise LLMError("模型 %s 未配置 base_url，请编辑 config/models.yaml" % reg.get("name", model_id))
    payload = {"model": reg.get("model") or "default", "messages": messages,
               "stream": True, "temperature": temperature, "max_tokens": max_tokens}
    headers = {"Authorization": "Bearer " + key, "Content-Type": "application/json"}
    full = ""
    for attempt in range(max_retries + 1):
        try:
            async with httpx.AsyncClient(timeout=120) as client:
                async with client.stream("POST", base + "/chat/completions", json=payload, headers=headers) as resp:
                    if resp.status_code == 429:
                        body = (await resp.aread()).decode("utf-8", "replace")[:400]
                        biz = ""
                        try:
                            biz = str((json.loads(body).get("error") or {}).get("code") or "")
                        except Exception:
                            pass
                        if biz in ("1113", "1308", "1310", "1313"):
                            raise LLMError("%s 429[%s] 额度/欠费类限流, 重试无效(查控制台用量与费用明细): %s" % (reg.get("name"), biz, body[:200]))
                        if attempt < max_retries:
                            _ra = resp.headers.get("Retry-After", "")
                            wait = float(_ra) if (_ra and _ra.replace(".", "").isdigit()) else 2 * (2 ** attempt)
                            await asyncio.sleep(wait + random.uniform(0, wait * 0.5))
                            continue
                        raise LLMError("%s 限流429[%s]: %s (已重试%d次)" % (reg.get("name"), biz, body[:200], max_retries))
                    if resp.status_code != 200:
                        body = (await resp.aread()).decode("utf-8", "replace")[:400]
                        raise LLMError("%s HTTP %s: %s" % (reg.get("name"), resp.status_code, body))
                    async for line in resp.aiter_lines():
                        if cancel_check and cancel_check(): return full
                        if not line.startswith("data:"): continue
                        data = line[5:].strip()
                        if data == "[DONE]": break
                        try:
                            piece = json.loads(data)["choices"][0].get("delta", {}).get("content") or ""
                        except Exception:
                            piece = ""
                        if piece:
                            full += piece
                            if on_delta: on_delta(piece)
                    return full
        except LLMError:
            raise
        except (httpx.TransportError, httpx.ReadTimeout, ConnectionError) as e:
            if attempt < max_retries:
                await asyncio.sleep(2 * (2 ** attempt))
                continue
            raise LLMError("网络异常（已重试 %d 次）: %s" % (max_retries, e))
    return full

# ===== v1.11.2 模型兜底链 (免费优先; 链表在此可调; 异源模型配key后在此手动加链尾) =====
_FALLBACK_CHAINS = {
    "zhipu-flash":   ["zhipu-flash53", "zhipu-plus", "zhipu54", "zhipu"],
    "zhipu-flash53": ["zhipu-flash", "zhipu-plus", "zhipu54", "zhipu"],
    "zhipu-plus":    ["zhipu-flash", "zhipu-flash53", "zhipu54", "zhipu"],
    "zhipu54":       ["zhipu-flash", "zhipu-flash53", "zhipu-plus", "zhipu"],
    "zhipu":         ["zhipu-flash", "zhipu-flash53", "zhipu-plus", "zhipu54"],
}

async def chat_stream(messages, model_id, on_delta=None, temperature=0.3, max_tokens=4096, max_retries=3, cancel_check=None):
    reg_all = cfg.models_registry() or {}
    chain = [model_id] + [m for m in _FALLBACK_CHAINS.get(model_id, [])
                          if m != model_id and m in reg_all and cfg.model_api_key(m)]
    tried, last = [], None
    for mid in chain:
        try:
            out = await _chat_stream_one(messages, mid, on_delta=on_delta, temperature=temperature,
                                         max_tokens=max_tokens, max_retries=max_retries, cancel_check=cancel_check)
            if mid != model_id:
                print("[llm] 已由备用模型 %s 兜底完成 (主选 %s 失败)" % (mid, model_id))
            return out
        except LLMError as e:
            tried.append(mid)
            last = e
            print("[llm] %s 失败: %s" % (mid, str(e)[:120]))
    raise LLMError("兜底链全灭[%s]: %s" % (">".join(tried), str(last)[:200]))
