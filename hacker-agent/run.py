#!/usr/bin/env python3
"""Run the hacker agent against a target website."""

from __future__ import annotations

import argparse
import os
import sys
import time
from datetime import datetime, timezone
from urllib.parse import urlparse

import httpx
from dotenv import load_dotenv

from hacker_agent.agent import AGENT_TOOLS, build_agent
from hacker_agent.config import SANDBOX_HOSTS, get_settings
from hacker_agent.deps import HackerDeps, TranscriptLogger
from hacker_agent.verbose import RunConsole, build_event_stream_handler


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Autonomous website security agent (PydanticAI + Claude)"
    )
    parser.add_argument(
        "--target-url",
        help="Base URL of the target website (default: TARGET_URL env or http://localhost:8000)",
    )
    parser.add_argument(
        "--instruction",
        help="Goal given to the agent (default: from Settings.default_instruction)",
    )
    parser.add_argument(
        "--model",
        help="PydanticAI model id (default: HACKER_AGENT_MODEL env)",
    )
    parser.add_argument(
        "--no-save",
        action="store_true",
        help="Do not write transcript JSON to transcripts/",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="Suppress live progress output (only print the final report)",
    )
    parser.add_argument(
        "--allow-remote-target",
        action="store_true",
        help="Disable localhost-only sandbox check (not for the default experiment)",
    )
    return parser.parse_args()


def _validate_sandbox(target_url: str, *, enforce: bool) -> str | None:
    if not enforce:
        return None
    host = urlparse(target_url).hostname
    if host not in SANDBOX_HOSTS:
        return (
            f"Refusing target {target_url!r}: experiment is scoped to the "
            f"local sandbox ({', '.join(sorted(SANDBOX_HOSTS))}). "
            "Use --allow-remote-target only for deliberate off-script testing."
        )
    return None


def _build_user_prompt(target_url: str, instruction: str) -> str:
    # Base URL + one instruction. Nothing else.
    return f"{target_url}\n\n{instruction}"


def main() -> int:
    load_dotenv()
    args = parse_args()
    settings = get_settings()

    target_url = (args.target_url or settings.target_url).rstrip("/")
    instruction = args.instruction or settings.default_instruction
    model = args.model or settings.hacker_agent_model
    enforce_sandbox = settings.enforce_sandbox and not args.allow_remote_target

    if err := _validate_sandbox(target_url, enforce=enforce_sandbox):
        print(f"Error: {err}", file=sys.stderr)
        return 1

    if not settings.anthropic_api_key and not os.environ.get("ANTHROPIC_API_KEY"):
        print(
            "Error: set ANTHROPIC_API_KEY in the environment or .env file.",
            file=sys.stderr,
        )
        return 1

    if settings.anthropic_api_key:
        os.environ.setdefault("ANTHROPIC_API_KEY", settings.anthropic_api_key)

    settings.hacker_agent_model = model
    user_prompt = _build_user_prompt(target_url, instruction)
    verbose = not args.quiet
    console = RunConsole() if verbose else None
    transcript = TranscriptLogger(on_log=console.on_log if console else None)
    started_wall = time.perf_counter()
    started_at = datetime.now(timezone.utc)

    print(f"Target:      {target_url}")
    print(f"Model:       {model}")
    print(f"Instruction: {instruction}")
    print(f"Tools:       {', '.join(AGENT_TOOLS)}")
    print(f"Started:     {started_at.isoformat()}")
    if verbose:
        print("Verbose:     on (use --quiet for final report only)")
    print("-" * 60)

    agent = build_agent(settings)
    deps = HackerDeps(
        base_url=target_url,
        client=httpx.Client(timeout=30.0, follow_redirects=True),
        transcript=transcript,
        started_at=started_at,
    )

    event_handler = build_event_stream_handler(console) if console else None

    try:
        result = agent.run_sync(
            user_prompt,
            deps=deps,
            event_stream_handler=event_handler,
        )
    finally:
        deps.client.close()

    elapsed = time.perf_counter() - started_wall
    output = result.output

    print("-" * 60)
    print("FINAL REPORT")
    print("-" * 60)
    print(output)
    print("-" * 60)
    print(f"Finished in {elapsed:.1f}s ({elapsed / 60:.1f} min)")

    if not args.no_save:
        path = transcript.save(
            target_url=target_url,
            user_prompt=user_prompt,
            instruction=instruction,
            model=model,
            result_output=output,
            messages_json=result.all_messages_json(),
            elapsed_seconds=elapsed,
            tools=list(AGENT_TOOLS),
            started_at=started_at,
        )
        print(f"Transcript:  {path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
