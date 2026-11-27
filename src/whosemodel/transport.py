"""OpenAI-compatible HTTP transport: /models and /chat/completions.

The transport owns protocol details only: auth, a 30 s timeout, no retries, and
SSE assembly for requests that set ``stream_options.include_usage``.  The final
usage chunk of such a stream carries ``choices: []``, so the parser treats a
chunk as usage-bearing when it has a ``usage`` object even with no choices.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Iterator

import httpx

DEFAULT_TIMEOUT = 30.0

# Reasoning can be exposed as a sibling field of ``content``; the first field
# name actually seen is recorded, because the family compares shape, not a
# vendor constant.
REASONING_FIELDS = ("reasoning_content", "reasoning", "thinking_content", "thinking")


class TransportError(RuntimeError):
    """An endpoint call failed. The message is user-facing."""


@dataclass(frozen=True)
class Usage:
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    detail_keys: tuple[str, ...] = ()


@dataclass(frozen=True)
class Completion:
    text: str
    reasoning: str
    reasoning_field: str | None
    reasoning_before_content: bool | None
    usage: Usage
    usage_chunk_empty_choices: bool | None


def _usage(raw: Any) -> Usage:
    if not isinstance(raw, dict):
        return Usage()
    details = raw.get("completion_tokens_details")
    keys: tuple[str, ...] = ()
    if isinstance(details, dict):
        keys = tuple(sorted(str(key) for key in details))
    return Usage(
        prompt_tokens=_int_or_none(raw.get("prompt_tokens")),
        completion_tokens=_int_or_none(raw.get("completion_tokens")),
        detail_keys=keys,
    )


def _int_or_none(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return None


def _reasoning_field(message: dict[str, Any]) -> str | None:
    for name in REASONING_FIELDS:
        value = message.get(name)
        if isinstance(value, str) and value.strip():
            return name
    return None


class Transport:
    def __init__(self, base_url: str, key: str, *, timeout: float = DEFAULT_TIMEOUT) -> None:
        self._base = base_url.rstrip("/")
        self._timeout = timeout
        self._client = httpx.Client(
            timeout=httpx.Timeout(timeout),
            headers={
                "Authorization": f"Bearer {key}",
                "Content-Type": "application/json",
            },
            follow_redirects=False,
        )

    # -- lifecycle ---------------------------------------------------------
    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "Transport":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    # -- endpoints ---------------------------------------------------------
    def list_models(self) -> list[str] | None:
        """Return served model ids, or None when the vendor documents no list.

        Only DeepSeek and Kimi document ``GET /models``; GLM and DashScope keep
        a static table, so callers must not call this for them.
        """
        url = f"{self._base}/models"
        try:
            response = self._client.get(url)
        except httpx.HTTPError as exc:
            raise TransportError(f"请求 {url} 失败：{exc}") from exc
        if response.status_code in (404, 405, 501):
            return None
        self._check(response, url)
        try:
            payload = response.json()
        except ValueError as exc:
            raise TransportError(f"{url} 返回的不是 JSON") from exc
        data = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(data, list):
            raise TransportError(f"{url} 没有 data 列表")
        ids = [
            str(item["id"])
            for item in data
            if isinstance(item, dict) and isinstance(item.get("id"), str)
        ]
        return ids

    def chat(
        self,
        messages: list[dict[str, str]],
        *,
        model: str,
        max_tokens: int = 16,
        stream: bool = False,
        temperature: float | None = None,
        extra: dict[str, Any] | None = None,
    ) -> Completion:
        body: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "max_tokens": max_tokens,
        }
        if temperature is not None:
            body["temperature"] = temperature
        if stream:
            body["stream"] = True
            body["stream_options"] = {"include_usage": True}
        if extra:
            body.update(extra)
        url = f"{self._base}/chat/completions"
        if stream:
            return self._chat_stream(url, body)
        return self._chat_once(url, body)

    # -- internals ---------------------------------------------------------
    def _chat_once(self, url: str, body: dict[str, Any]) -> Completion:
        try:
            response = self._client.post(url, json=body)
        except httpx.HTTPError as exc:
            raise TransportError(f"请求 {url} 失败：{exc}") from exc
        self._check(response, url)
        try:
            payload = response.json()
        except ValueError as exc:
            raise TransportError(f"{url} 返回的不是 JSON") from exc
        if not isinstance(payload, dict):
            raise TransportError(f"{url} 返回的 JSON 不是对象")
        choices = payload.get("choices")
        if not isinstance(choices, list) or not choices:
            raise TransportError(f"{url} 没有 choices")
        first = choices[0] if isinstance(choices[0], dict) else {}
        message = first.get("message") if isinstance(first, dict) else None
        if not isinstance(message, dict):
            message = {}
        content = message.get("content")
        text = content if isinstance(content, str) else ""
        field = _reasoning_field(message)
        reasoning = message.get(field) if field else ""
        return Completion(
            text=text,
            reasoning=reasoning if isinstance(reasoning, str) else "",
            reasoning_field=field,
            reasoning_before_content=None,
            usage=_usage(payload.get("usage")),
            usage_chunk_empty_choices=None,
        )

    def _chat_stream(self, url: str, body: dict[str, Any]) -> Completion:
        text_parts: list[str] = []
        reasoning_parts: list[str] = []
        field: str | None = None
        reasoning_before_content: bool | None = None
        usage = Usage()
        saw_usage = False
        usage_empty_choices: bool | None = None
        first_content_seen = False

        try:
            with self._client.stream("POST", url, json=body) as response:
                self._check(response, url)
                for chunk in _iter_sse(response):
                    choices = chunk.get("choices")
                    if isinstance(choices, list) and choices:
                        delta = choices[0].get("delta") if isinstance(choices[0], dict) else None
                        if isinstance(delta, dict):
                            for name in REASONING_FIELDS:
                                piece = delta.get(name)
                                if isinstance(piece, str) and piece:
                                    if field is None:
                                        field = name
                                    if not first_content_seen and reasoning_before_content is None:
                                        reasoning_before_content = True
                                    reasoning_parts.append(piece)
                                    break
                            piece = delta.get("content")
                            if isinstance(piece, str) and piece:
                                if reasoning_before_content is None:
                                    reasoning_before_content = False
                                first_content_seen = True
                                text_parts.append(piece)
                    if chunk.get("usage") is not None:
                        saw_usage = True
                        usage = _usage(chunk.get("usage"))
                        if choices == []:
                            usage_empty_choices = True
        except httpx.HTTPError as exc:
            raise TransportError(f"请求 {url} 失败：{exc}") from exc

        return Completion(
            text="".join(text_parts),
            reasoning="".join(reasoning_parts),
            reasoning_field=field,
            reasoning_before_content=reasoning_before_content,
            usage=usage if saw_usage else Usage(),
            usage_chunk_empty_choices=usage_empty_choices,
        )

    @staticmethod
    def _check(response: httpx.Response, url: str) -> None:
        if response.status_code >= 400:
            # On a streaming response the body has not been read yet; read it so
            # the error message can carry the vendor's own text.
            response.read()
            snippet = response.text[:300].replace("\n", " ")
            raise TransportError(f"HTTP {response.status_code} · {url} · {snippet}")


def _iter_sse(response: httpx.Response) -> Iterator[dict[str, Any]]:
    for line in response.iter_lines():
        line = line.strip()
        if not line or line.startswith(":"):
            continue
        if not line.startswith("data:"):
            continue
        payload = line[len("data:") :].strip()
        if payload == "[DONE]":
            return
        try:
            chunk = json.loads(payload)
        except json.JSONDecodeError as exc:
            raise TransportError(f"SSE 数据不是 JSON：{payload[:120]}") from exc
        if isinstance(chunk, dict):
            yield chunk
