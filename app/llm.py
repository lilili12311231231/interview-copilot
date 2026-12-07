from __future__ import annotations

import json
from typing import AsyncIterator

import httpx


class LLMError(RuntimeError):
    pass


class LLM:
    def __init__(self, cfg: dict):
        self.base_url = str(cfg.get("base_url", "")).rstrip("/")
        key = str(cfg.get("api_key", "")).strip()
        # 占位符（含中文）一律当作没填，避免发出非法请求头
        self.api_key = key if key.isascii() and key else ""
        self.model = str(cfg.get("model", ""))
        self.temperature = float(cfg.get("temperature", 0.6))
        self.max_tokens = int(cfg.get("max_tokens", 800))

    @property
    def ready(self) -> bool:
        return bool(self.api_key) and bool(self.base_url) and bool(self.model)

    def describe(self) -> dict:
        return {"model": self.model, "base_url": self.base_url, "has_key": bool(self.api_key)}

    async def stream(self, messages: list[dict], temperature: float | None = None,
                     max_tokens: int | None = None) -> AsyncIterator[str]:
        if not self.ready:
            raise LLMError("还没有配置 API Key：打开 config.yaml，把 llm.api_key 换成你自己的 Key，然后重启程序")

        payload = {
            "model": self.model,
            "messages": messages,
            "stream": True,
            "temperature": self.temperature if temperature is None else temperature,
            "max_tokens": self.max_tokens if max_tokens is None else max_tokens,
        }
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        url = f"{self.base_url}/chat/completions"

        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(120.0, connect=15.0)) as client:
                async with client.stream("POST", url, json=payload, headers=headers) as resp:
                    if resp.status_code >= 400:
                        body = (await resp.aread()).decode("utf-8", "replace")[:400]
                        raise LLMError(f"模型接口返回 {resp.status_code}: {body}")
                    async for line in resp.aiter_lines():
                        if not line or not line.startswith("data:"):
                            continue
                        data = line[5:].strip()
                        if data == "[DONE]":
                            break
                        try:
                            obj = json.loads(data)
                        except json.JSONDecodeError:
                            continue
                        for choice in obj.get("choices") or []:
                            delta = choice.get("delta") or {}
                            piece = delta.get("content")
                            if piece:
                                yield piece
        except httpx.TimeoutException as exc:
            raise LLMError(f"模型请求超时：{type(exc).__name__}") from exc
        except httpx.HTTPError as exc:
            detail = str(exc) or type(exc).__name__
            raise LLMError(f"模型连接失败：{detail}") from exc
