"""HTTP client for the operator's custom voice server.

The server contract is documented in
``docs/backend/integrations/voice-and-speech.md``: one ``POST /v1/tts`` per
speech batch with an explicit bearer token, answered by a WAV body. This
client makes exactly one attempt per batch (the repository's provider
policy) and never follows a redirect, so the token cannot travel to another
address; a redirect to another origin is refused outright on top of that.
The base URL must be https, except http on a loopback host for local
testing.

Errors carry at most the HTTP status. This module never logs or raises the
token, the request text or the URL.
"""

from __future__ import annotations

import httpx

from animama.adapters.key_redirects import refuse_cross_origin_redirect_async

CUSTOM_TTS_SPEECH_PATH = "v1/tts"
"""The contract's speech path, relative so a tunnel path prefix keeps working."""
CUSTOM_TTS_MAX_RESPONSE_BYTES = 16 * 1024 * 1024
"""About 349 s of 24 kHz 16-bit mono PCM; a larger answer is refused mid-stream."""
_LOOPBACK_HTTP_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
"""Plain http serves only local testing of a reference server."""


class CustomTtsHttpError(Exception):
    """The server answered with a non-200 status; only that status is carried."""

    def __init__(self, status_code: int) -> None:
        super().__init__(f"the custom voice server answered HTTP {status_code}")
        self.status_code = status_code


class CustomTtsInvalidBaseUrlError(ValueError):
    """The configured URL is not a usable server origin; its message is static and safe."""


class CustomTtsResponseTooLargeError(Exception):
    """The server streamed more audio than one Animama request accepts."""


def validate_custom_tts_base_url(base_url: str) -> httpx.URL:
    """The server origin with a trailing slash; https off loopback, http only on loopback hosts.

    A query or fragment would corrupt every request path, so it is refused
    here rather than failing each synthesis with a confusing status.
    """

    url = httpx.URL(base_url.strip())
    if not url.host:
        raise CustomTtsInvalidBaseUrlError("the custom voice server URL must name a host")
    if url.scheme == "https":
        allowed = True
    elif url.scheme == "http":
        allowed = url.host in _LOOPBACK_HTTP_HOSTS
    else:
        allowed = False
    if not allowed:
        raise CustomTtsInvalidBaseUrlError("the custom voice server URL must be https, or http on a loopback host")
    if url.query or url.fragment:
        raise CustomTtsInvalidBaseUrlError("the custom voice server URL must carry no query or fragment")
    origin = str(url)
    return httpx.URL(origin if origin.endswith("/") else origin + "/")


_client_cache: tuple[tuple[str, str, float], httpx.AsyncClient] | None = None
"""The configuration and the client built for it."""


def _build_client(
    base_url: str, token: str, timeout_seconds: float, transport: httpx.AsyncBaseTransport | None = None
) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        base_url=validate_custom_tts_base_url(base_url),
        timeout=timeout_seconds,
        follow_redirects=False,
        # Refuses even a same-origin redirect: a tunnel that answers one is broken.
        event_hooks={"response": [refuse_cross_origin_redirect_async]},
        transport=transport,
    )


def _shared_client(base_url: str, token: str, timeout_seconds: float) -> httpx.AsyncClient:
    """One client per configuration, so a reply's sentence batches reuse one connection pool.

    The server configuration is process-static (environment settings; a change
    needs a restart), so a client built for an earlier configuration is never
    used again, and nothing here closes it mid-stream.
    """

    global _client_cache
    key = (base_url, token, timeout_seconds)
    if _client_cache is not None and _client_cache[0] == key:
        return _client_cache[1]
    _client_cache = (key, _build_client(base_url, token, timeout_seconds))
    return _client_cache[1]


async def fetch_custom_tts_wav(
    *,
    base_url: str,
    token: str,
    text: str,
    voice: str,
    language_code: str | None,
    timeout_seconds: float,
    transport: httpx.AsyncBaseTransport | None = None,
) -> bytes:
    """One bearer-token POST to the speech endpoint; the capped WAV body.

    Raises :class:`CustomTtsHttpError` for a non-200 answer (only the status
    is carried), :class:`CustomTtsResponseTooLargeError` past the byte cap,
    and the network error itself when the request never completed. The
    request's text and token never appear in any error. ``transport`` exists
    for tests that supply a mock transport.
    """

    headers = {"Authorization": f"Bearer {token}", "Accept": "audio/wav"}
    payload = {"text": text, "voice": voice, "language_code": language_code}
    if transport is None:
        client = _shared_client(base_url, token, timeout_seconds)
    else:
        client = _build_client(base_url, token, timeout_seconds, transport=transport)
    try:
        async with client.stream("POST", CUSTOM_TTS_SPEECH_PATH, headers=headers, json=payload) as response:
            if response.status_code != 200:
                raise CustomTtsHttpError(response.status_code)
            buffer = bytearray()
            async for chunk in response.aiter_bytes():
                buffer.extend(chunk)
                if len(buffer) > CUSTOM_TTS_MAX_RESPONSE_BYTES:
                    raise CustomTtsResponseTooLargeError()
            return bytes(buffer)
    finally:
        if transport is not None:
            await client.aclose()


__all__ = [
    "CUSTOM_TTS_MAX_RESPONSE_BYTES",
    "CUSTOM_TTS_SPEECH_PATH",
    "CustomTtsHttpError",
    "CustomTtsInvalidBaseUrlError",
    "CustomTtsResponseTooLargeError",
    "fetch_custom_tts_wav",
    "validate_custom_tts_base_url",
]
