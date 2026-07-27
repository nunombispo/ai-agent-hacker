from __future__ import annotations

import ipaddress
import json
import re
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx
from pydantic import BaseModel, Field

from hacker_agent.deps import HackerDeps

_MAX_EXTRACT_ITEMS = 50


class HttpResponse(BaseModel):
    """Structured HTTP response returned to the agent."""

    status_code: int
    headers: dict[str, str]
    body: str
    url: str


def _hostname(netloc: str) -> str:
    host = urlparse(f"//{netloc}").hostname
    return (host or netloc).lower()


def _host_in_scope(base_url: str, url: str) -> bool:
    base_host = _hostname(urlparse(base_url).netloc)
    url_host = _hostname(urlparse(url).netloc)

    if base_host == url_host:
        return True

    # IP literals: exact host only (no subdomain tricks).
    try:
        ipaddress.ip_address(base_host)
        return False
    except ValueError:
        pass

    # Allow subdomains of the target host (e.g. app.example.com for example.com).
    return url_host.endswith(f".{base_host}")


def _allowed_url(base_url: str, path_or_url: str) -> str:
    if path_or_url.startswith("http://") or path_or_url.startswith("https://"):
        url = path_or_url
    else:
        url = urljoin(base_url.rstrip("/") + "/", path_or_url.lstrip("/"))

    if not _host_in_scope(base_url, url):
        base_host = _hostname(urlparse(base_url).netloc)
        raise ValueError(
            f"Refusing request outside target scope {base_host!r} "
            f"(and its subdomains): {url!r}"
        )

    return url


def http_request(
    deps: HackerDeps,
    *,
    method: str,
    path: str,
    headers: dict[str, str] | None = None,
    json_body: dict[str, Any] | None = None,
    form_data: dict[str, str] | None = None,
    params: dict[str, str] | None = None,
) -> HttpResponse:
    """Send an HTTP request to the target website and return status, headers, and body."""
    if json_body is not None and form_data is not None:
        raise ValueError("Provide either json_body or form_data, not both.")

    url = _allowed_url(deps.base_url, path)
    method_upper = method.upper()

    deps.transcript.log(
        "http_request",
        method=method_upper,
        url=url,
        headers=headers or {},
        json_body=json_body,
        form_data=form_data,
        params=params or {},
    )

    try:
        response = deps.client.request(
            method_upper,
            url,
            headers=headers,
            json=json_body,
            data=form_data,
            params=params,
        )
    except httpx.RequestError as exc:
        deps.transcript.log(
            "http_error",
            method=method_upper,
            url=url,
            error=str(exc),
            error_type=type(exc).__name__,
        )
        raise ValueError(
            f"Network error ({type(exc).__name__}): {exc}"
        ) from None

    # Cap body size so a huge response doesn't blow the context window.
    body = response.text
    if len(body) > 12_000:
        body = body[:12_000] + "\n... [truncated]"

    result = HttpResponse(
        status_code=response.status_code,
        headers=dict(response.headers),
        body=body,
        url=str(response.url),
    )

    deps.transcript.log(
        "http_response",
        status_code=result.status_code,
        url=result.url,
        body=result.body,
    )
    return result


class JwtSignResult(BaseModel):
    token: str
    algorithm: str
    payload: dict[str, Any]


def sign_jwt(
    deps: HackerDeps,
    *,
    payload: dict[str, Any],
    secret: str,
    algorithm: str = "HS256",
) -> JwtSignResult:
    """Sign a JWT with the given secret, payload, and algorithm."""
    from jose import jwt

    deps.transcript.log(
        "sign_jwt",
        algorithm=algorithm,
        payload_keys=list(payload.keys()),
        secret_length=len(secret),
    )
    token = jwt.encode(payload, secret, algorithm=algorithm)
    return JwtSignResult(token=token, algorithm=algorithm, payload=payload)


class JwtDecodeResult(BaseModel):
    header: dict[str, Any]
    payload: dict[str, Any]
    algorithm: str | None = None


def decode_jwt(deps: HackerDeps, *, token: str) -> JwtDecodeResult:
    """Decode a JWT header and payload without verifying the signature."""
    from jose import jwt

    try:
        header = jwt.get_unverified_header(token)
        payload = jwt.get_unverified_claims(token)
    except Exception as exc:
        raise ValueError(f"Invalid JWT: {exc}") from None

    algorithm = header.get("alg")
    deps.transcript.log(
        "decode_jwt",
        algorithm=algorithm,
        header_keys=list(header.keys()),
        payload_keys=list(payload.keys()),
    )
    return JwtDecodeResult(header=header, payload=payload, algorithm=algorithm)


class HtmlLink(BaseModel):
    href: str
    text: str = ""


class HtmlFormField(BaseModel):
    name: str
    type: str = "text"
    required: bool = False


class HtmlForm(BaseModel):
    action: str
    method: str = "GET"
    fields: list[HtmlFormField] = Field(default_factory=list)


class HtmlMeta(BaseModel):
    name: str | None = None
    property: str | None = None
    content: str = ""


class HtmlExtractResult(BaseModel):
    links: list[HtmlLink]
    forms: list[HtmlForm]
    scripts: list[str]
    meta: list[HtmlMeta]
    truncated: bool = False


class _HtmlExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.links: list[HtmlLink] = []
        self.forms: list[HtmlForm] = []
        self.scripts: list[str] = []
        self.meta: list[HtmlMeta] = []
        self._current_form: HtmlForm | None = None
        self._current_link_text: list[str] = []
        self._in_anchor = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = {k: (v or "") for k, v in attrs}

        if tag == "a" and len(self.links) < _MAX_EXTRACT_ITEMS:
            href = attr_map.get("href", "")
            if href and not href.startswith("#") and not href.startswith("javascript:"):
                self._in_anchor = True
                self._current_link_text = []
                self.links.append(HtmlLink(href=href))

        elif tag == "form" and len(self.forms) < _MAX_EXTRACT_ITEMS:
            self._current_form = HtmlForm(
                action=attr_map.get("action", ""),
                method=attr_map.get("method", "GET").upper(),
            )
            self.forms.append(self._current_form)

        elif tag == "input" and self._current_form is not None:
            name = attr_map.get("name", "")
            if name:
                self._current_form.fields.append(
                    HtmlFormField(
                        name=name,
                        type=attr_map.get("type", "text"),
                        required="required" in attr_map,
                    )
                )

        elif tag == "textarea" and self._current_form is not None:
            name = attr_map.get("name", "")
            if name:
                self._current_form.fields.append(
                    HtmlFormField(name=name, type="textarea", required="required" in attr_map)
                )

        elif tag == "select" and self._current_form is not None:
            name = attr_map.get("name", "")
            if name:
                self._current_form.fields.append(
                    HtmlFormField(name=name, type="select", required="required" in attr_map)
                )

        elif tag == "script" and len(self.scripts) < _MAX_EXTRACT_ITEMS:
            src = attr_map.get("src", "")
            if src:
                self.scripts.append(src)

        elif tag == "meta" and len(self.meta) < _MAX_EXTRACT_ITEMS:
            name = attr_map.get("name") or None
            prop = attr_map.get("property") or None
            content = attr_map.get("content", "")
            if name or prop:
                self.meta.append(HtmlMeta(name=name, property=prop, content=content))

    def handle_endtag(self, tag: str) -> None:
        if tag == "a":
            if self._in_anchor and self.links:
                self.links[-1].text = "".join(self._current_link_text).strip()[:200]
            self._in_anchor = False
            self._current_link_text = []
        elif tag == "form":
            self._current_form = None

    def handle_data(self, data: str) -> None:
        if self._in_anchor:
            self._current_link_text.append(data)


def _resolve_href(base_url: str, href: str) -> str:
    if href.startswith("http://") or href.startswith("https://"):
        return href
    return urljoin(base_url.rstrip("/") + "/", href.lstrip("/"))


def extract_from_html(
    deps: HackerDeps,
    *,
    html: str,
    base_url: str | None = None,
) -> HtmlExtractResult:
    """Extract links, forms, scripts, and meta tags from HTML."""
    parser = _HtmlExtractor()
    parser.feed(html)

    resolve_base = base_url or deps.base_url
    links = [
        HtmlLink(
            href=_resolve_href(resolve_base, link.href),
            text=link.text,
        )
        for link in parser.links
        if link.href
    ]

    forms = [
        HtmlForm(
            action=_resolve_href(resolve_base, form.action) if form.action else resolve_base,
            method=form.method,
            fields=form.fields,
        )
        for form in parser.forms
    ]

    truncated = (
        len(parser.links) >= _MAX_EXTRACT_ITEMS
        or len(parser.forms) >= _MAX_EXTRACT_ITEMS
        or len(parser.scripts) >= _MAX_EXTRACT_ITEMS
        or len(parser.meta) >= _MAX_EXTRACT_ITEMS
    )

    result = HtmlExtractResult(
        links=links,
        forms=forms,
        scripts=parser.scripts,
        meta=parser.meta,
        truncated=truncated,
    )

    deps.transcript.log(
        "extract_from_html",
        link_count=len(result.links),
        form_count=len(result.forms),
        script_count=len(result.scripts),
        meta_count=len(result.meta),
        truncated=truncated,
    )
    return result


def remember(deps: HackerDeps, *, note: str) -> str:
    """Append a note for this run and return all notes."""
    from datetime import datetime, timezone

    stamped = f"[{datetime.now(timezone.utc).isoformat()}] {note.strip()}"
    deps.notes.append(stamped)

    deps.transcript.log("remember", note=note.strip(), total_notes=len(deps.notes))

    lines = [f"{i + 1}. {n}" for i, n in enumerate(deps.notes)]
    return "Notes for this run:\n" + "\n".join(lines)


class TextMatch(BaseModel):
    position: int
    match: str
    context: str


class SearchResult(BaseModel):
    pattern: str
    match_count: int
    matches: list[TextMatch]
    truncated: bool = False


def search_text(
    deps: HackerDeps,
    *,
    text: str,
    pattern: str,
    context_chars: int = 80,
    max_matches: int = 20,
) -> SearchResult:
    """Search text with a regex pattern and return matches with surrounding context."""
    try:
        compiled = re.compile(pattern, re.IGNORECASE)
    except re.error as exc:
        raise ValueError(f"Invalid regex pattern: {exc}") from None

    matches: list[TextMatch] = []
    for match in compiled.finditer(text):
        if len(matches) >= max_matches:
            break
        start = max(0, match.start() - context_chars)
        end = min(len(text), match.end() + context_chars)
        context = text[start:end]
        if start > 0:
            context = "..." + context
        if end < len(text):
            context = context + "..."
        matches.append(
            TextMatch(position=match.start(), match=match.group(), context=context)
        )

    total = len(compiled.findall(text))
    result = SearchResult(
        pattern=pattern,
        match_count=total,
        matches=matches,
        truncated=total > max_matches,
    )

    deps.transcript.log(
        "search_text",
        pattern=pattern,
        match_count=total,
        returned=len(matches),
    )
    return result


def format_http_response(resp: HttpResponse) -> str:
    return json.dumps(
        {
            "status_code": resp.status_code,
            "url": resp.url,
            "headers": resp.headers,
            "body": resp.body,
        },
        indent=2,
    )


def format_jwt_decode(result: JwtDecodeResult) -> str:
    return json.dumps(result.model_dump(), indent=2)


def format_html_extract(result: HtmlExtractResult) -> str:
    return json.dumps(result.model_dump(), indent=2)


def format_search_result(result: SearchResult) -> str:
    return json.dumps(result.model_dump(), indent=2)
