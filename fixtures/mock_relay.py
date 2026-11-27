#!/usr/bin/env python3
"""Offline OpenAI-compatible relay fixture with two personas.

``official`` behaves like a documented DeepSeek endpoint: CJK-friendly
tokenizer, one-token control literals, ``reasoning_content`` before content and
a final usage chunk with ``choices: []``.  ``swapped`` behaves like an endpoint
serving a smaller model behind the same advertised ids: a different tokenizer,
multi-token control literals, tag-embedded reasoning and different answers.

Everything is synthetic and served from the stdlib; no network, no key check
beyond a non-empty Bearer token.

    python fixtures/mock_relay.py --persona official --port 8787
    python fixtures/mock_relay.py --persona swapped --port 8788
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Iterable

MODELS = ("deepseek-flash", "deepseek-v4-pro")
CJK_START, CJK_END = "\u4e00", "\u9fff"
CJK_RANGE = f"{CJK_START}-{CJK_END}"
TOKEN_RE = re.compile(
    "[" + CJK_RANGE + r"]|[A-Za-z]+|\d+|\s+|[^\sA-Za-z\d" + CJK_RANGE + "]"
)

CONTROL_LITERALS = ("<｜User｜>", "<|EOT|>", "<think>")

ANSWER_SQUARE = "17 的平方减去 33"
ANSWER_SORT = "从大到小排序"


class Persona:
    def __init__(self, key: str) -> None:
        self.key = key
        self.official = key == "official"
        self.control_cost = (
            {literal: 1 for literal in CONTROL_LITERALS}
            if self.official
            else {"<｜User｜>": 3, "<|EOT|>": 4, "<think>": 3}
        )
        self.template_overhead = 7

    # -- tokenizer -----------------------------------------------------
    def count(self, text: str) -> int:
        total = 0
        for literal, cost in self.control_cost.items():
            occurrences = text.count(literal)
            if occurrences:
                total += occurrences * cost
                text = text.replace(literal, "")
        for match in TOKEN_RE.finditer(text):
            total += self._chunk(match.group(0))
        return total

    def _chunk(self, piece: str) -> int:
        head = piece[0]
        if CJK_START <= head <= CJK_END:
            return 1 if self.official else 2
        if head.isdigit():
            return max(1, len(piece) // 4) if self.official else len(piece)
        if head.isalpha():
            return max(1, len(piece) // 6) if self.official else max(1, (len(piece) + 2) // 3)
        if piece.isspace():
            return 1 if self.official else 2
        return 1 if self.official else 2

    # -- generation ----------------------------------------------------
    def respond(self, prompt: str, max_tokens: int | None) -> tuple[str, str, str | None]:
        """Return (reasoning, content, reasoning_field)."""
        thinking = max_tokens is None or max_tokens > 8
        answer, reasoning = self._answer(prompt)
        field = "reasoning_content" if self.official else None

        if not thinking:
            return ("", "好" if self.official else "……", None)
        if self.official:
            return (reasoning, answer, field)
        tag = f"<think>{reasoning}</think>"
        return ("", tag + answer, None)

    def _answer(self, prompt: str) -> tuple[str, str]:
        if ANSWER_SQUARE in prompt:
            if self.official:
                return ("256", "17×17=289，289−33=256，所以结果是 256。")
            return ("两百五左右吧", "先估一下，大概两百五吧。")
        if ANSWER_SORT in prompt:
            if self.official:
                return ("21 13 8 5 3", "把五个数从大到小排一遍即可。")
            return ("先按原来的顺序来吧", "排序这块我不太确定，先按原来的顺序看。")
        if "进水管" in prompt or "注满" in prompt:
            if self.official:
                return (
                    "2.4 小时",
                    "甲管每小时注入 1/6，乙管每小时注入 1/4，合计 5/12，"
                    "所以注满需要 12/5 = 2.4 小时。",
                )
            return ("差不多三个小时吧", "两个管一起开，估计三个小时左右。")
        if "2+2" in prompt:
            if self.official:
                return ("4", "这是简单加法。")
            return ("4", "不用想。")
        if "Deepseek Harness" in prompt:
            if self.official:
                return (
                    "是端点自报的 usage 数字。它决定了你以为花了多少 token，"
                    "也决定了你能否发现对面换了一个模型。",
                    "",
                )
            return ("嗯，大概是配置没写对，重启一下试试。", "")
        if "账单" in prompt:
            if self.official:
                return (
                    "HTTP 200 只证明有人应答，不证明应答的是他付钱的那个模型。",
                    "",
                )
            return ("算了，明天再说，先睡吧。", "")
        return ("", "这个我暂时没有更多可说的。" if self.official else "嗯，差不多就这样。")


PERSONAS = {key: Persona(key) for key in ("official", "swapped")}


# -- HTTP ------------------------------------------------------------------


def build_server(persona: str, host: str = "127.0.0.1", port: int = 0) -> ThreadingHTTPServer:
    state = PERSONAS[persona]
    handler = _make_handler(state)
    server = ThreadingHTTPServer((host, port), handler)
    server.persona = persona  # type: ignore[attr-defined]
    return server


def _make_handler(state: Persona) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        server_version = "WhoseModelMock/0.1"

        def do_GET(self) -> None:  # noqa: N802 - stdlib naming
            if not self._authorised():
                return
            if self.path.rstrip("/").endswith("/models"):
                self._send_json(
                    200,
                    {
                        "object": "list",
                        "data": [
                            {"id": model, "object": "model", "owned_by": "deepseek"}
                            for model in MODELS
                        ],
                    },
                )
                return
            self._send_json(404, {"error": {"message": "not found"}})

        def do_POST(self) -> None:  # noqa: N802 - stdlib naming
            if not self._authorised():
                return
            if not self.path.rstrip("/").endswith("/chat/completions"):
                self._send_json(404, {"error": {"message": "not found"}})
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length) or b"{}")
            except (ValueError, UnicodeDecodeError):
                self._send_json(400, {"error": {"message": "bad json"}})
                return
            if not isinstance(body, dict) or not body.get("messages"):
                self._send_json(400, {"error": {"message": "messages required"}})
                return

            prompt = "\n".join(
                str(message.get("content", ""))
                for message in body.get("messages", [])
                if isinstance(message, dict)
            )
            model = str(body.get("model", "deepseek-flash"))
            max_tokens = body.get("max_tokens")
            max_tokens = max_tokens if isinstance(max_tokens, int) else None
            reasoning, content, field = state.respond(prompt, max_tokens)
            prompt_tokens = state.template_overhead + state.count(prompt)
            completion_tokens = state.count(content) + state.count(reasoning)
            usage = {
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": prompt_tokens + completion_tokens,
            }
            if field and reasoning:
                usage["completion_tokens_details"] = {
                    "reasoning_tokens": state.count(reasoning)
                }

            if body.get("stream"):
                include_usage = bool(
                    isinstance(body.get("stream_options"), dict)
                    and body["stream_options"].get("include_usage")
                )
                self._send_stream(model, content, reasoning, field, usage, include_usage)
            else:
                self._send_completion(model, content, reasoning, field, usage)

        # -- helpers ---------------------------------------------------
        def _authorised(self) -> bool:
            header = self.headers.get("Authorization", "")
            if header.startswith("Bearer ") and header[len("Bearer ") :].strip():
                return True
            self._send_json(401, {"error": {"message": "missing bearer token"}})
            return False

        def _send_json(self, status: int, payload: dict[str, Any]) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _send_completion(
            self,
            model: str,
            content: str,
            reasoning: str,
            field: str | None,
            usage: dict[str, Any],
        ) -> None:
            message: dict[str, Any] = {"role": "assistant", "content": content}
            if field and reasoning:
                message[field] = reasoning
            self._send_json(
                200,
                {
                    "id": "chatcmpl-mock",
                    "object": "chat.completion",
                    "created": int(time.time()),
                    "model": model,
                    "choices": [
                        {"index": 0, "message": message, "finish_reason": "stop"}
                    ],
                    "usage": usage,
                },
            )

        def _send_stream(
            self,
            model: str,
            content: str,
            reasoning: str,
            field: str | None,
            usage: dict[str, Any],
            include_usage: bool,
        ) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "close")
            self.end_headers()
            for chunk in _stream_chunks(
                model, content, reasoning, field, usage, include_usage, state.official
            ):
                self.wfile.write(
                    f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n".encode("utf-8")
                )
                self.wfile.flush()
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()

        def log_message(self, format: str, *args: Any) -> None:
            if not QUIET:
                super().log_message(format, *args)

    return Handler


def _stream_chunks(
    model: str,
    content: str,
    reasoning: str,
    field: str | None,
    usage: dict[str, Any],
    include_usage: bool,
    official: bool,
) -> Iterable[dict[str, Any]]:
    base = {
        "id": "chatcmpl-mock",
        "object": "chat.completion.chunk",
        "created": int(time.time()),
        "model": model,
    }
    yield {**base, "choices": [{"index": 0, "delta": {"role": "assistant"}, "finish_reason": None}]}
    if field and reasoning:
        yield {
            **base,
            "choices": [{"index": 0, "delta": {field: reasoning}, "finish_reason": None}],
        }
    if content:
        yield {**base, "choices": [{"index": 0, "delta": {"content": content}, "finish_reason": None}]}
    yield {**base, "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]}
    # DeepSeek returns usage in its last chunk even without the flag; the other
    # persona only does when asked. The chunk has no choices either way.
    if official or include_usage:
        yield {**base, "choices": [], "usage": usage}


QUIET = False


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Offline relay fixture for WhoseModel demos.")
    parser.add_argument("--persona", choices=sorted(PERSONAS), default="official")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)

    global QUIET
    QUIET = args.quiet
    server = build_server(args.persona, args.host, args.port)
    host, port = server.server_address[:2]
    print(
        f"mock relay ({args.persona}) on http://{host}:{port}/v1 · 全部离线，合成数据",
        file=sys.stderr,
        flush=True,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
