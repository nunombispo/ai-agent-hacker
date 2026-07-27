from __future__ import annotations

import json
import sys
from collections.abc import AsyncIterable, Callable
from typing import Any

from pydantic_ai import messages as pai_messages
from pydantic_ai.tools import RunContext

from hacker_agent.deps import HackerDeps

OnLogCallback = Callable[[str, dict[str, Any]], None]

_PREVIEW_LEN = 400
_ARGS_LEN = 300


def _truncate(text: str, limit: int) -> str:
    text = text.replace("\n", " ").strip()
    if len(text) <= limit:
        return text
    return text[:limit] + "..."


def _format_args(args: str | dict[str, Any] | None) -> str:
    if args is None:
        return "{}"
    if isinstance(args, dict):
        raw = json.dumps(args, default=str)
    else:
        raw = args
    return _truncate(raw, _ARGS_LEN)


def _tool_result_preview(content: Any) -> str:
    if content is None:
        return "(empty)"
    if isinstance(content, str):
        return _truncate(content, _PREVIEW_LEN)
    return _truncate(json.dumps(content, default=str), _PREVIEW_LEN)


class RunConsole:
    """Prints agent progress to the terminal during a run."""

    def __init__(self, *, file: Any = None) -> None:
        self._file = file or sys.stdout
        self._step = 0
        self._streaming_text = False
        self._wrote_text = False

    @property
    def on_log(self) -> OnLogCallback:
        return self._log_transcript_entry

    def _write(self, text: str = "", *, end: str = "\n") -> None:
        self._file.write(text)
        self._file.write(end)
        self._file.flush()

    def _log_transcript_entry(self, kind: str, data: dict[str, Any]) -> None:
        if kind == "http_request":
            self._step += 1
            self._write(
                f"[{self._step}] HTTP {data.get('method', '?')} {data.get('url', '?')}"
            )
        elif kind == "http_response":
            body = data.get("body", "")
            self._write(
                f"[{self._step}] HTTP {data.get('status_code', '?')} "
                f"{data.get('url', '?')} ({len(body)} chars)"
            )
            if body:
                self._write(f"      body: {_truncate(body, 200)}")
        elif kind == "http_error":
            self._write(
                f"[{self._step}] HTTP ERROR {data.get('method', '?')} "
                f"{data.get('url', '?')}: {data.get('error', '?')}"
            )
        elif kind == "finding":
            self._write(f"*** FINDING: {data.get('title', 'untitled')} [{data.get('severity', '?')}]")
        elif kind in {"sign_jwt", "decode_jwt", "extract_from_html", "search_text", "remember"}:
            summary = {k: v for k, v in data.items() if k != "note"}
            self._write(f"[tool] {kind} {json.dumps(summary, default=str)}")

    def handle_event(self, event: pai_messages.AgentStreamEvent) -> None:
        if isinstance(event, pai_messages.FunctionToolCallEvent):
            self._finish_streaming_text()
            self._step += 1
            part = event.part
            self._write(
                f"[{self._step}] TOOL {part.tool_name}({_format_args(part.args)})"
            )
        elif isinstance(event, pai_messages.FunctionToolResultEvent):
            preview = _tool_result_preview(event.content or event.part.content)
            self._write(f"[{self._step}] TOOL {event.part.tool_name} done")
            self._write(f"      result: {preview}")
        elif isinstance(event, pai_messages.PartStartEvent):
            if isinstance(event.part, pai_messages.TextPart):
                self._start_streaming_text()
        elif isinstance(event, pai_messages.PartDeltaEvent):
            if isinstance(event.delta, pai_messages.TextPartDelta):
                if not self._streaming_text:
                    self._start_streaming_text()
                self._file.write(event.delta.content_delta)
                self._file.flush()
                self._wrote_text = True
        elif isinstance(event, pai_messages.PartEndEvent):
            if isinstance(event.part, pai_messages.TextPart) and event.part.content:
                if not self._streaming_text:
                    self._start_streaming_text()
                if not self._wrote_text:
                    self._file.write(event.part.content)
                    self._file.flush()
                    self._wrote_text = True
                self._finish_streaming_text()

    def _start_streaming_text(self) -> None:
        if self._streaming_text:
            return
        self._streaming_text = True
        self._write("[agent]", end=" ")

    def _finish_streaming_text(self) -> None:
        if self._streaming_text:
            self._write()
            self._streaming_text = False
            self._wrote_text = False


def build_event_stream_handler(
    console: RunConsole,
) -> Callable[[RunContext[HackerDeps], AsyncIterable[pai_messages.AgentStreamEvent]], Any]:
    async def event_stream_handler(
        _ctx: RunContext[HackerDeps],
        events: AsyncIterable[pai_messages.AgentStreamEvent],
    ) -> None:
        async for event in events:
            console.handle_event(event)

    return event_stream_handler
