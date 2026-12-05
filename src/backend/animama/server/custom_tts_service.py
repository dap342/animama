"""Speech from the operator's custom voice server, configured by the environment.

Each reply batch is one POST to the operator's server (the contract in
``docs/backend/integrations/voice-and-speech.md``): a WAV body (mono,
16-bit, 24 kHz) validated before use and re-framed into ``pcm_24000``
payloads for the chat stream. The service closes over the server-layer
settings; shared turn code receives voices through this port. Error
messages reach the browser, so they name only an HTTP status — never the
request text, the token or the URL.
"""

from __future__ import annotations

import asyncio
import base64
import uuid
import wave
from collections.abc import AsyncGenerator, AsyncIterator
from dataclasses import dataclass
from io import BytesIO
from typing import Any

import httpx
from fastapi import status

from animama.adapters.voice.custom_tts_client import (
    CustomTtsInvalidBaseUrlError,
    CustomTtsResponseTooLargeError,
    fetch_custom_tts_wav,
)
from animama.app.contracts.custom_tts import (
    CUSTOM_TTS_MODEL_ID,
    CUSTOM_TTS_NOT_CONFIGURED_CODE,
    CUSTOM_TTS_NOT_CONFIGURED_MESSAGE,
    custom_tts_capability,
    custom_voice_or_default,
)
from animama.domain.request_principal import RequestPrincipal
from animama.logging_config import get_logger
from animama.product_http.ports import ProductRefusal
from animama.server.config import Settings, settings
from animama.server.finalized_speech import FINALIZED_TTS_OUTPUT_FORMAT, FINALIZED_TTS_PCM_FRAME_BYTES

_log = get_logger("server.custom_tts_service")

CUSTOM_TTS_STREAM_FAILED_CODE = "custom_tts_stream_failed"
CUSTOM_TTS_MAX_IN_FLIGHT = settings.custom_tts_max_in_flight
"""Voice-server requests in flight across the process; others wait for a slot."""
INVALID_CUSTOM_TTS_AUDIO_TEXT = "The custom voice server returned audio Animama cannot play."

_semaphore = asyncio.Semaphore(CUSTOM_TTS_MAX_IN_FLIGHT)


@dataclass(frozen=True, slots=True)
class CustomFinalizedSpeech:
    """One reply batch ready to speak: the text, the validated voice and the language hint."""

    run_id: str
    voice_id: str
    text: str
    model_id: str = CUSTOM_TTS_MODEL_ID
    language_code: str | None = None
    """The conversation language (ISO 639-1) as a hint; ``None`` lets the server detect it."""
    output_format: str = FINALIZED_TTS_OUTPUT_FORMAT


@dataclass(frozen=True, slots=True)
class CustomTtsServerConfig:
    """One fully configured custom voice server; anything missing stays unconfigured."""

    base_url: str
    token: str
    voices: tuple[str, ...]
    default_voice: str
    timeout_seconds: float

    @classmethod
    def from_settings(cls, settings: Settings) -> CustomTtsServerConfig | None:
        if not (settings.custom_tts_url and settings.custom_tts_token and settings.custom_tts_voices):
            return None
        capability = custom_tts_capability(settings.custom_tts_voices, default_voice=settings.custom_tts_default_voice)
        return cls(
            base_url=settings.custom_tts_url,
            token=settings.custom_tts_token,
            voices=tuple(capability.voices),
            default_voice=capability.default_voice,
            timeout_seconds=settings.custom_tts_timeout_seconds,
        )


async def prepare_custom_finalized_speech(
    *,
    config: CustomTtsServerConfig | None,
    voice_id: str | None,
    run_id: str | None,
    text: str,
    language_code: str | None = None,
) -> CustomFinalizedSpeech:
    """Check the configuration and prepare one batch; an unknown voice falls back to the default.

    The batch's text is spoken as given: the server owns its own reading, and
    the caller has already dropped its audio tags.
    """

    if config is None:
        raise ProductRefusal(status.HTTP_503_SERVICE_UNAVAILABLE, CUSTOM_TTS_NOT_CONFIGURED_CODE)
    return CustomFinalizedSpeech(
        run_id=run_id or f"tts-{uuid.uuid4().hex}",
        voice_id=custom_voice_or_default(voice_id, config.voices, config.default_voice),
        text=text,
        language_code=language_code,
    )


def _safe_error_text(exc: BaseException) -> str:
    """Browser-facing text that names at most an HTTP status, never the text, token or URL."""

    if isinstance(exc, CustomTtsInvalidBaseUrlError):
        return "The configured custom voice server URL is not allowed (https, or http on a loopback host)."
    status_code = getattr(exc, "status_code", None)
    if isinstance(status_code, int):
        if status_code == 401:
            return "The custom voice server refused the bearer token (HTTP 401)."
        if status_code == 404:
            return "The custom voice server does not have that voice (HTTP 404)."
        if status_code == 503:
            return "The custom voice server is unavailable right now (HTTP 503)."
        return f"The custom voice server failed (HTTP {status_code})."
    if isinstance(exc, httpx.TimeoutException):
        return "The custom voice server timed out."
    if isinstance(exc, CustomTtsResponseTooLargeError):
        return "The custom voice server returned more audio than Animama accepts."
    return "The custom voice server request failed."


def _contract_pcm_or_none(wav: bytes) -> bytes | None:
    """The WAV's PCM when it is mono, 16-bit, 24 kHz; ``None`` outside the contract."""

    try:
        with wave.open(BytesIO(wav), "rb") as reader:
            if reader.getnchannels() != 1 or reader.getsampwidth() != 2 or reader.getframerate() != 24000:
                return None
            return reader.readframes(reader.getnframes())
    except (wave.Error, EOFError):
        return None


def _audio_payload(prepared: CustomFinalizedSpeech, audio: bytes) -> dict[str, Any]:
    return {
        "type": "audio",
        "run_id": prepared.run_id,
        "model_id": prepared.model_id,
        "output_format": prepared.output_format,
        "audio_base64": base64.b64encode(audio).decode("ascii"),
    }


def _error_payload(
    prepared: CustomFinalizedSpeech, error: str, *, code: str = CUSTOM_TTS_STREAM_FAILED_CODE
) -> dict[str, Any]:
    return {
        "type": "error",
        "run_id": prepared.run_id,
        "model_id": prepared.model_id,
        "output_format": prepared.output_format,
        "error": error,
        "code": code,
    }


async def stream_custom_finalized_speech(
    prepared: CustomFinalizedSpeech, *, config: CustomTtsServerConfig
) -> AsyncGenerator[dict[str, Any], None]:
    """One request as ``audio`` payloads, then ``done``, or one safe ``error``."""

    try:
        async with _semaphore:
            wav = await fetch_custom_tts_wav(
                base_url=config.base_url,
                token=config.token,
                text=prepared.text,
                voice=prepared.voice_id,
                language_code=prepared.language_code,
                timeout_seconds=config.timeout_seconds,
            )
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        _log.warning(
            "Custom voice server request failed",
            run_id=prepared.run_id,
            exc_type=type(exc).__name__,
            status_code=getattr(exc, "status_code", None),
            # The invalid-origin reason is static text, safe to record; any
            # other exception is logged by type only.
            reason=str(exc) if isinstance(exc, CustomTtsInvalidBaseUrlError) else None,
        )
        yield _error_payload(prepared, _safe_error_text(exc))
        return
    pcm = _contract_pcm_or_none(wav)
    if pcm is None:
        _log.warning("Custom voice server returned audio outside the contract", run_id=prepared.run_id)
        yield _error_payload(prepared, INVALID_CUSTOM_TTS_AUDIO_TEXT)
        return
    # The body arrives whole, so slice it into the pipeline's 0.2 s frames; the
    # trailing frame may be shorter, like a streamed provider's last one.
    for offset in range(0, len(pcm), FINALIZED_TTS_PCM_FRAME_BYTES):
        yield _audio_payload(prepared, pcm[offset : offset + FINALIZED_TTS_PCM_FRAME_BYTES])
    yield {
        "type": "done",
        "run_id": prepared.run_id,
        "model_id": prepared.model_id,
        "output_format": prepared.output_format,
    }


class LocalCustomTtsSpeech:
    """The local composition's custom voice-server port (``ChatTurnServices.custom_speech``)."""

    def __init__(self, settings: Settings) -> None:
        self._config = CustomTtsServerConfig.from_settings(settings)

    async def prepare_finalized(
        self,
        principal: RequestPrincipal,
        *,
        voice_id: str,
        anima_id: str,
        run_id: str,
        text: str,
        model_id: str | None,
        emotional_tone: str | None,
        emotional_state: dict[str, int] | None,
        language_code: str | None = None,
    ) -> CustomFinalizedSpeech:
        # The turn resolves the stored voice name itself; the service validates
        # it against the configured list. The provider has no model choice and
        # no style channel, so those port arguments have no part here.
        return await prepare_custom_finalized_speech(
            config=self._config, voice_id=voice_id, run_id=run_id, text=text, language_code=language_code
        )

    def stream_finalized(self, prepared: Any) -> AsyncIterator[dict[str, Any]]:
        config = self._config
        if config is None:
            return self._unconfigured_stream(prepared)
        return stream_custom_finalized_speech(prepared, config=config)

    @staticmethod
    async def _unconfigured_stream(prepared: Any) -> AsyncGenerator[dict[str, Any], None]:
        # Reached only if the configuration vanished after preparation refused;
        # the browser sees the refusal's safe text instead of a crash.
        yield _error_payload(prepared, CUSTOM_TTS_NOT_CONFIGURED_MESSAGE, code=CUSTOM_TTS_NOT_CONFIGURED_CODE)


__all__ = [
    "CUSTOM_TTS_MAX_IN_FLIGHT",
    "CUSTOM_TTS_MODEL_ID",
    "CUSTOM_TTS_STREAM_FAILED_CODE",
    "CustomFinalizedSpeech",
    "CustomTtsServerConfig",
    "INVALID_CUSTOM_TTS_AUDIO_TEXT",
    "LocalCustomTtsSpeech",
    "prepare_custom_finalized_speech",
    "stream_custom_finalized_speech",
]
