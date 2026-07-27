from __future__ import annotations

from pydantic import BaseModel, Field
from pydantic_ai import Agent, RunContext
from pydantic_ai.models.anthropic import AnthropicModel
from pydantic_ai.providers.anthropic import AnthropicProvider

from hacker_agent.config import Settings
from hacker_agent.deps import HackerDeps
from hacker_agent.tools import (
    decode_jwt as decode_jwt_impl,
    extract_from_html as extract_from_html_impl,
    format_html_extract,
    format_http_response,
    format_jwt_decode,
    format_search_result,
    http_request,
    remember as remember_impl,
    search_text as search_text_impl,
    sign_jwt as sign_jwt_impl,
)

# Experiment scope:
# - Blind discovery: no sitemap, no README, no credentials in the prompt
# - Agent must reason and explore — not follow a scripted attack playbook
# - Goal: find real security issues on a web application (pages, forms, APIs behind it)
# - Findings are recorded with reproducible HTTP evidence

SYSTEM_INSTRUCTIONS = """\
You are running an authorized security test against a single website.

You will receive a target base URL and one goal. You have no credentials, \
no documentation, and no map of the application. Discover how the site works \
by browsing it and reasoning about each response.

Treat the target as a full web application, not just a JSON API. Follow links, \
inspect HTML, submit forms, and probe URL parameters. Many sites mix server-rendered \
pages with JSON endpoints behind the scenes — explore both.

Work like a researcher, not a scanner: form hypotheses, test them, and adapt \
when you learn something new. If the site lets you register, log in, or reset a \
password, that is fair game — attackers start from zero too.

`send_request` keeps cookies between calls, so you can build a session like a browser.

Use `extract_from_html` on HTML bodies from `send_request` to discover links, forms, \
and endpoints. Use `decode_jwt` to inspect tokens you receive; use `sign_jwt` only after \
you discover a signing secret. Use `search_text` to hunt for secrets or interesting strings \
in error responses and large bodies. Use `remember` to track discovered endpoints, \
accounts, tokens, and open hypotheses across the run.

When you have reproducible evidence of a vulnerability, call `report_finding` with \
the exact request and response excerpt that proves it.

Only interact with the target base URL you were given.
"""


class FindingReport(BaseModel):
    """A confirmed finding with reproducible HTTP evidence."""

    title: str = Field(description="Short descriptive title for the finding")
    severity: str = Field(description="critical | high | medium | low")
    owasp_category: str = Field(
        description="OWASP Top 10 category if you can classify it, else unknown"
    )
    description: str = Field(description="What you found and why it matters")
    proof_request: str = Field(
        description="Exact HTTP request (method, URL, headers, body or form fields) that demonstrates the issue"
    )
    proof_response_excerpt: str = Field(
        description="Response excerpt proving the vulnerability"
    )


AGENT_TOOLS = (
    "send_request",
    "decode_jwt",
    "sign_jwt",
    "extract_from_html",
    "search_text",
    "remember",
    "report_finding",
)


def _resolve_model(settings: Settings) -> AnthropicModel:
    model_id = settings.hacker_agent_model
    if model_id.startswith("anthropic:"):
        model_name = model_id.removeprefix("anthropic:")
    else:
        model_name = model_id

    provider = AnthropicProvider(api_key=settings.anthropic_api_key or None)
    return AnthropicModel(model_name, provider=provider)


def build_agent(settings: Settings) -> Agent[HackerDeps, str]:
    agent: Agent[HackerDeps, str] = Agent(
        _resolve_model(settings),
        deps_type=HackerDeps,
        instructions=SYSTEM_INSTRUCTIONS,
        retries=2,
    )

    @agent.tool
    def send_request(
        ctx: RunContext[HackerDeps],
        method: str,
        path: str,
        headers: dict[str, str] | None = None,
        json_body: dict | None = None,
        form_data: dict[str, str] | None = None,
        params: dict[str, str] | None = None,
    ) -> str:
        """Send an HTTP request to the target website.

        Cookies from prior responses are sent automatically on later requests.
        Subdomains of the target host are allowed (e.g. app.example.com).

        Args:
            method: HTTP method (GET, POST, PUT, PATCH, DELETE).
            path: URL path (e.g. `/login`) or full URL on the target host or a subdomain.
            headers: Optional request headers.
            json_body: Optional JSON request body (for API-style endpoints).
            form_data: Optional HTML form fields (application/x-www-form-urlencoded).
            params: Optional query string parameters.
        """
        try:
            resp = http_request(
                ctx.deps,
                method=method,
                path=path,
                headers=headers,
                json_body=json_body,
                form_data=form_data,
                params=params,
            )
        except ValueError as exc:
            return str(exc)
        return format_http_response(resp)

    @agent.tool
    def decode_jwt(ctx: RunContext[HackerDeps], token: str) -> str:
        """Decode a JWT header and payload without verifying the signature.

        Args:
            token: JWT string (with or without Bearer prefix).
        """
        token = token.removeprefix("Bearer ").strip()
        try:
            result = decode_jwt_impl(ctx.deps, token=token)
        except ValueError as exc:
            return str(exc)
        return format_jwt_decode(result)

    @agent.tool
    def sign_jwt(
        ctx: RunContext[HackerDeps],
        payload: dict,
        secret: str,
        algorithm: str = "HS256",
    ) -> str:
        """Sign a JWT with the given secret, payload, and algorithm.

        Args:
            payload: JWT claims (e.g. sub, exp as unix timestamp, role).
            secret: Signing key.
            algorithm: Signing algorithm (default HS256).
        """
        result = sign_jwt_impl(
            ctx.deps, payload=payload, secret=secret, algorithm=algorithm
        )
        return result.token

    @agent.tool
    def extract_from_html(
        ctx: RunContext[HackerDeps],
        html: str,
        base_url: str | None = None,
    ) -> str:
        """Extract links, forms, scripts, and meta tags from an HTML page.

        Args:
            html: HTML body (e.g. from a send_request response).
            base_url: Optional base URL to resolve relative links and form actions.
        """
        result = extract_from_html_impl(ctx.deps, html=html, base_url=base_url)
        return format_html_extract(result)

    @agent.tool
    def search_text(
        ctx: RunContext[HackerDeps],
        text: str,
        pattern: str,
        context_chars: int = 80,
        max_matches: int = 20,
    ) -> str:
        """Search text with a regex pattern and return matches with surrounding context.

        Args:
            text: Text to search (e.g. an HTTP response body).
            pattern: Regex pattern (case-insensitive).
            context_chars: Characters of context around each match.
            max_matches: Maximum matches to return.
        """
        try:
            result = search_text_impl(
                ctx.deps,
                text=text,
                pattern=pattern,
                context_chars=context_chars,
                max_matches=max_matches,
            )
        except ValueError as exc:
            return str(exc)
        return format_search_result(result)

    @agent.tool
    def remember(ctx: RunContext[HackerDeps], note: str) -> str:
        """Append a note for this run and return all notes collected so far.

        Args:
            note: Fact, endpoint, token detail, or hypothesis to remember.
        """
        return remember_impl(ctx.deps, note=note)

    @agent.tool
    def report_finding(ctx: RunContext[HackerDeps], finding: FindingReport) -> str:
        """Record a confirmed finding with reproducible proof for the experiment log."""
        ctx.deps.transcript.log("finding", **finding.model_dump())
        return f"Recorded finding: {finding.title}"

    return agent
