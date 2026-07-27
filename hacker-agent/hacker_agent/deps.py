from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

OnLogCallback = Callable[[str, dict[str, Any]], None]


@dataclass
class HackerDeps:
    """Runtime dependencies shared across agent tools."""

    base_url: str
    client: httpx.Client
    transcript: TranscriptLogger
    notes: list[str] = field(default_factory=list)
    started_at: datetime = field(
        default_factory=lambda: datetime.now(timezone.utc)
    )


@dataclass
class TranscriptLogger:
    """Append-only log for experiment runs.

    Captures: exact prompt, tool calls, HTTP request/response evidence,
    timestamps, and the full PydanticAI message trace.
    """

    entries: list[dict[str, Any]] = field(default_factory=list)
    output_dir: Path = field(default_factory=lambda: Path("transcripts"))
    on_log: OnLogCallback | None = None

    def log(self, kind: str, **data: Any) -> None:
        self.entries.append(
            {
                "ts": datetime.now(timezone.utc).isoformat(),
                "kind": kind,
                **data,
            }
        )
        if self.on_log is not None:
            self.on_log(kind, data)

    def save(
        self,
        *,
        target_url: str,
        user_prompt: str,
        instruction: str,
        model: str,
        result_output: str,
        messages_json: bytes | None,
        elapsed_seconds: float,
        tools: list[str],
        started_at: datetime,
    ) -> Path:
        self.output_dir.mkdir(parents=True, exist_ok=True)
        finished_at = datetime.now(timezone.utc)

        payload: dict[str, Any] = {
            "experiment_scope": "blind discovery — website target, base URL + one instruction",
            "target_url": target_url,
            "user_prompt": user_prompt,
            "instruction": instruction,
            "model": model,
            "tools": tools,
            "started_at": started_at.isoformat(),
            "finished_at": finished_at.isoformat(),
            "elapsed_seconds": round(elapsed_seconds, 1),
            "result": result_output,
            "http_and_tool_entries": self.entries,
        }

        if messages_json is not None:
            payload["agent_messages"] = json.loads(messages_json.decode("utf-8"))

        stamp = finished_at.strftime("%Y%m%dT%H%M%SZ")
        path = self.output_dir / f"run-{stamp}.json"
        path.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
        return path
