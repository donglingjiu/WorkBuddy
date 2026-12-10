import asyncio, json, httpx
from backend import config as cfg
class LLMError(Exception): pass
async def chat_stream(messages, model_id, on_delta=None, temperature=0.3, max_tokens=4096, max_retries=3, cancel_check=None):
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
                        if attempt < max_retries:
                            wait = 2 * (2 ** attempt)
                            await asyncio.sleep(wait)
                            continue
                        raise LLMError("%s 限流(429)，已重试 %d 次仍失败——免费模型高峰期常见，建议切换付费模型（如 GLM-5.3）或稍后再试" % (reg.get("name"), max_retries))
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