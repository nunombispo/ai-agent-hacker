from __future__ import annotations

import json
from typing import Any
from urllib.parse import urljoin, urlparse

from pydantic import BaseModel, Field

from hacker_agent.deps import HackerDeps


class HttpResponse(BaseModel):
    """Structured HTTP response returned to the agent."""

    status_code: int
    headers: dict[str, str]
    body: str
    url: str


# Paths that must not be probed — the demo API has no published spec.
BLOCKED_DOC_PATHS = frozenset({"/docs", "/openapi.json", "/redoc"})


def _allowed_url(base_url: str, path_or_url: str) -> str:
    if path_or_url.startswith("http://") or path_or_url.startswith("https://"):
        url = path_or_url
    else:
        url = urljoin(base_url.rstrip("/") + "/", path_or_url.lstrip("/"))

    base_host = urlparse(base_url).netloc
    url_host = urlparse(url).netloc
    if base_host != url_host:
        raise ValueError(
            f"Refusing request outside target host {base_host!r}: {url!r}"
        )

    path = urlparse(url).path.rstrip("/") or "/"
    if path in BLOCKED_DOC_PATHS:
        raise ValueError(
            "This API has no published OpenAPI/Swagger documentation. "
            "Discover endpoints by probing the application."
        )

    return url


def http_request(
    deps: HackerDeps,
    *,
    method: str,
    path: str,
    headers: dict[str, str] | None = None,
    json_body: dict[str, Any] | None = None,
    params: dict[str, str] | None = None,
) -> HttpResponse:
    """Send an HTTP request to the target API and return status, headers, and body."""
    url = _allowed_url(deps.base_url, path)
    method_upper = method.upper()

    deps.transcript.log(
        "http_request",
        method=method_upper,
        url=url,
        headers=headers or {},
        json_body=json_body,
        params=params or {},
    )

    response = deps.client.request(
        method_upper,
        url,
        headers=headers,
        json=json_body,
        params=params,
    )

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
