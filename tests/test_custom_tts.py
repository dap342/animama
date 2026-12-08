"""The custom voice server: contracts, configuration, the HTTP client and the speech service.

The client is driven through ``httpx.MockTransport`` and the service through a
fake fetch, so no network, no token and no operator server is used.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import wave
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from pydantic import ValidationError

from animama.adapters.key_redirects import CrossOriginRedirectError
from animama.adapters.voice import custom_tts_client
from animama.adapters.voice.custom_tts_client import (
    CustomTtsHttpError,
    CustomTtsInvalidBaseUrlError,
    CustomTtsResponseTooLargeError,
    fetch_custom_tts_wav,
    validate_custom_tts_base_url,
)
from animama.app.chat.options import DirectChatTtsOptions, merge_chat_request_options
from animama.app.chat.speech_tags import speech_instruction, speech_tag_provider
from animama.app.contracts.custom_tts import (
    CUSTOM_TTS_NOT_CONFIGURED_CODE,
    CUSTOM_TTS_NOT_CONFIGURED_MESSAGE,
    custom_tts_capability,
    custom_voice_or_default,
)
from animama.app.contracts.dispatch import PyAnimaTtsRunOptions
from animama.domain.audio_tags import ProviderSpeechText
from animama.domain.request_principal import RequestPrincipal
from animama.product_http.ports import ProductRefusal
from animama.product_http.routes import runtime_capabilities
from animama.server import custom_tts_service
from animama.server.config import Settings
from animama.server.custom_tts_service import (
    CustomTtsServerConfig,
    LocalCustomTtsSpeech,
    prepare_custom_finalized_speech,
    stream_custom_finalized_speech,
)
from animama.server.deps import get_async_session, get_current_principal
from tests.local_http_client import local_client
from tests.product_http_support import install_local_ports

TOKEN = "server-token-for-tests"
BASE_URL = "https://voices.example.test/"


def _settings(tmp_path: Path, **updates: Any) -> Settings:
    values: dict[str, Any] = {
        "animama_content_root": tmp_path / "content",
        "animama_data_root": tmp_path / "data",
        "animama_user_file_processing_enabled": False,
    }
    values.update(updates)
    return Settings(**values)


def _configured_settings(tmp_path: Path) -> Settings:
    return _settings(
        tmp_path,
        custom_tts_url=BASE_URL,
        custom_tts_token=TOKEN,
        custom_tts_voices="voice1, voice2, voice1",
    )


def _config() -> CustomTtsServerConfig:
    return CustomTtsServerConfig(
        base_url=BASE_URL,
        token=TOKEN,
        voices=("voice1", "voice2"),
        default_voice="voice1",
        timeout_seconds=5.0,
    )


def _wav(*, frames: int = 4800, sample: bytes = b"\x01\x00") -> bytes:
    """A contract WAV body: mono, 16-bit, 24 kHz, ``frames`` samples of ``sample``."""

    buffer = BytesIO()
    with wave.open(buffer, "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(24000)
        writer.writeframes(sample * frames)
    return buffer.getvalue()


def _wav_with(*, channels: int = 1, sampwidth: int = 2, framerate: int = 24000) -> bytes:
    """A WAV body with one contract property replaced, to be rejected."""

    buffer = BytesIO()
    with wave.open(buffer, "wb") as writer:
        writer.setnchannels(channels)
        writer.setsampwidth(sampwidth)
        writer.setframerate(framerate)
        writer.writeframes(b"\x01\x00" * 4800)
    return buffer.getvalue()


# Contracts


def test_dispatch_accepts_custom_tts_and_rejects_any_model_id() -> None:
    options = PyAnimaTtsRunOptions(enabled=True, provider="custom_tts")
    assert options.provider == "custom_tts"
    assert options.model_id is None
    for model_id in ("gemini-3.8-flash-tts", "eleven_v4_turbo"):
        with pytest.raises(ValidationError):
            PyAnimaTtsRunOptions(enabled=True, provider="custom_tts", model_id=model_id)


def test_chat_options_keep_custom_tts_and_drop_every_model_id() -> None:
    kept = merge_chat_request_options(
        request_opts={"tts": {"enabled": True, "provider": "custom_tts", "finalized_chunking": "sentence"}},
        user_prefs=None,
        anima_prefs=None,
    )
    assert kept.tts is not None
    assert (kept.tts.provider, kept.tts.model_id, kept.tts.finalized_chunking) == ("custom_tts", None, "sentence")
    for model_id in ("gemini-3.8-flash-tts", "eleven_v4_turbo"):
        dropped = merge_chat_request_options(
            request_opts={"tts": {"enabled": True, "provider": "custom_tts", "model_id": model_id}},
            user_prefs=None,
            anima_prefs=None,
        )
        assert dropped.tts is not None
        assert dropped.tts.model_id is None


def test_custom_tts_capability_defaults_and_validation() -> None:
    capability = custom_tts_capability((" voice1 ", "voice2"))
    assert capability.voices == ["voice1", "voice2"]
    assert capability.default_voice == "voice1"
    assert custom_tts_capability(("voice1", "voice2"), default_voice="voice2").default_voice == "voice2"
    assert custom_tts_capability(("voice1", "voice2"), default_voice="unknown").default_voice == "voice1"
    with pytest.raises(ValueError):
        custom_tts_capability(())


def test_custom_voice_or_default_falls_back_to_the_configured_default() -> None:
    voices = ("voice1", "voice2")
    assert custom_voice_or_default("voice1", voices, "voice1") == "voice1"
    assert custom_voice_or_default("voice2", voices, "voice1") == "voice2"
    assert custom_voice_or_default("unknown", voices, "voice1") == "voice1"
    assert custom_voice_or_default(None, voices, "voice1") == "voice1"
    assert custom_voice_or_default("", voices, "voice1") == "voice1"


# Environment configuration


def test_settings_parse_the_custom_tts_environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANIMAMA_CUSTOM_TTS_URL", BASE_URL)
    monkeypatch.setenv("ANIMAMA_CUSTOM_TTS_TOKEN", TOKEN)
    monkeypatch.setenv("ANIMAMA_CUSTOM_TTS_VOICES", "voice1, voice2, voice1,")
    settings = _settings(tmp_path)

    assert settings.custom_tts_url == BASE_URL
    assert settings.custom_tts_token == TOKEN
    assert settings.custom_tts_voices == ("voice1", "voice2")
    assert settings.custom_tts_default_voice is None
    assert settings.custom_tts_timeout_seconds == 60.0
    assert settings.custom_tts_max_in_flight == 2
    # The token is operator-only: it never shows in a settings representation.
    assert TOKEN not in repr(settings)

    monkeypatch.setenv("ANIMAMA_CUSTOM_TTS_DEFAULT_VOICE", "voice2")
    monkeypatch.setenv("ANIMAMA_CUSTOM_TTS_TIMEOUT_SECONDS", "30")
    monkeypatch.setenv("ANIMAMA_CUSTOM_TTS_MAX_IN_FLIGHT", "4")
    overridden = _settings(tmp_path)
    assert overridden.custom_tts_default_voice == "voice2"
    assert overridden.custom_tts_timeout_seconds == 30.0
    assert overridden.custom_tts_max_in_flight == 4


@pytest.mark.parametrize(
    ("updates", "problem"),
    [
        ({"custom_tts_timeout_seconds": 0}, "ANIMAMA_CUSTOM_TTS_TIMEOUT_SECONDS"),
        ({"custom_tts_max_in_flight": 0}, "ANIMAMA_CUSTOM_TTS_MAX_IN_FLIGHT"),
    ],
)
def test_settings_refuse_unusable_custom_tts_limits(tmp_path: Path, updates: dict[str, Any], problem: str) -> None:
    with pytest.raises(ValidationError, match=problem):
        _settings(tmp_path, **updates)


# Runtime capability


async def _local_capabilities(async_session, tmp_path: Path, settings: Settings) -> dict[str, Any]:
    app = FastAPI()
    app.state.runtime_settings = settings
    app.state.local_runtime_paths = SimpleNamespace(included_sources=(), operations_root=tmp_path / "operations")
    app.include_router(runtime_capabilities.router)
    install_local_ports(app, async_session)

    async def principal() -> RequestPrincipal:
        return RequestPrincipal(id="custom-owner")

    async def database():
        yield async_session

    app.dependency_overrides[get_current_principal] = principal
    app.dependency_overrides[get_async_session] = database
    async with local_client(app) as client:
        response = await client.get("/v1/runtime-capabilities")
        capabilities: dict[str, Any] = response.json()
        return capabilities


@pytest.mark.asyncio
async def test_local_runtime_capabilities_offer_custom_tts_only_when_configured(async_session, tmp_path) -> None:
    unconfigured = await _local_capabilities(async_session, tmp_path, _settings(tmp_path))
    assert unconfigured["custom_tts"] is None

    configured = await _local_capabilities(async_session, tmp_path, _configured_settings(tmp_path))
    assert configured["custom_tts"] == {"voices": ["voice1", "voice2"], "default_voice": "voice1"}
    # The capability describes the offer; the token never reaches the browser.
    assert TOKEN not in json.dumps(configured)


# The HTTP client


def test_the_base_url_must_be_https_or_loopback_http() -> None:
    assert str(validate_custom_tts_base_url("https://voices.example.test")) == BASE_URL
    assert validate_custom_tts_base_url("http://127.0.0.1:8010").host == "127.0.0.1"
    assert validate_custom_tts_base_url("http://localhost:9").host == "localhost"
    assert validate_custom_tts_base_url("http://[::1]:9").host == "::1"
    # A query or fragment would corrupt every request path, so it never validates.
    for base_url in (
        "http://voices.example.test",
        "ftp://voices.example.test",
        "not a url",
        "https://voices.example.test?key=1",
        "https://voices.example.test/#section",
    ):
        with pytest.raises(CustomTtsInvalidBaseUrlError):
            validate_custom_tts_base_url(base_url)


def _transport(
    *, status: int = 200, body: bytes = b"", requests: list[httpx.Request] | None = None
) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        if requests is not None:
            requests.append(request)
        return httpx.Response(status, content=body, headers={"Content-Type": "audio/wav"})

    return httpx.MockTransport(handler)


@pytest.mark.asyncio
async def test_fetch_posts_one_bearer_request_and_returns_the_wav() -> None:
    wav = _wav(frames=100)
    requests: list[httpx.Request] = []
    transport = _transport(body=wav, requests=requests)

    audio = await fetch_custom_tts_wav(
        base_url=BASE_URL,
        token=TOKEN,
        text="Hello there.",
        voice="voice1",
        language_code=None,
        timeout_seconds=5.0,
        transport=transport,
    )

    assert audio == wav
    assert len(requests) == 1
    request = requests[0]
    assert request.method == "POST"
    assert str(request.url) == "https://voices.example.test/v1/tts"
    assert request.headers["Authorization"] == f"Bearer {TOKEN}"
    assert request.headers["Accept"] == "audio/wav"
    assert json.loads(request.content) == {"text": "Hello there.", "voice": "voice1", "language_code": None}

    await fetch_custom_tts_wav(
        base_url=BASE_URL,
        token=TOKEN,
        text="こんにちは。",
        voice="voice2",
        language_code="ja",
        timeout_seconds=5.0,
        transport=_transport(body=wav),
    )


@pytest.mark.asyncio
async def test_fetch_keeps_the_url_path_prefix() -> None:
    """A tunnel with a path prefix serves the contract under its own prefix."""

    requests: list[httpx.Request] = []
    await fetch_custom_tts_wav(
        base_url="https://tunnel.example.test/prefix/",
        token=TOKEN,
        text="Hi.",
        voice="voice1",
        language_code=None,
        timeout_seconds=5.0,
        transport=_transport(requests=requests),
    )
    assert str(requests[0].url) == "https://tunnel.example.test/prefix/v1/tts"


@pytest.mark.asyncio
@pytest.mark.parametrize("status_code", [401, 404, 503, 502])
async def test_fetch_maps_non_200_answers_to_status_only_errors(status_code: int) -> None:
    with pytest.raises(CustomTtsHttpError) as failed:
        await fetch_custom_tts_wav(
            base_url=BASE_URL,
            token=TOKEN,
            text="Hello.",
            voice="voice1",
            language_code=None,
            timeout_seconds=5.0,
            transport=_transport(status=status_code, body=b"the server's own words"),
        )
    assert failed.value.status_code == status_code
    assert "the server's own words" not in str(failed.value)


@pytest.mark.asyncio
async def test_fetch_never_follows_a_redirect() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(302, headers={"Location": "https://voices.example.test/elsewhere"})

    with pytest.raises(CustomTtsHttpError) as redirected:
        await fetch_custom_tts_wav(
            base_url=BASE_URL,
            token=TOKEN,
            text="Hello.",
            voice="voice1",
            language_code=None,
            timeout_seconds=5.0,
            transport=httpx.MockTransport(handler),
        )
    assert redirected.value.status_code == 302
    # No redirect was followed, so the token never left the origin.
    assert len(requests) == 1


@pytest.mark.asyncio
async def test_fetch_refuses_a_redirect_to_another_origin() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(302, headers={"Location": "https://other.example.test/v1/tts"})

    with pytest.raises(CrossOriginRedirectError):
        await fetch_custom_tts_wav(
            base_url=BASE_URL,
            token=TOKEN,
            text="Hello.",
            voice="voice1",
            language_code=None,
            timeout_seconds=5.0,
            transport=httpx.MockTransport(handler),
        )
    # The redirect target was never requested, so the token never left the origin.
    assert len(requests) == 1


@pytest.mark.asyncio
async def test_fetch_refuses_oversized_audio(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(custom_tts_client, "CUSTOM_TTS_MAX_RESPONSE_BYTES", 8)
    with pytest.raises(CustomTtsResponseTooLargeError):
        await fetch_custom_tts_wav(
            base_url=BASE_URL,
            token=TOKEN,
            text="Hello.",
            voice="voice1",
            language_code=None,
            timeout_seconds=5.0,
            transport=_transport(body=_wav(frames=100)),
        )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "failure_type",
    [httpx.ConnectTimeout, httpx.ConnectError, httpx.RemoteProtocolError],
)
async def test_fetch_propagates_network_and_timeout_errors(failure_type: type[Exception]) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        raise failure_type("network problem")

    with pytest.raises(failure_type):
        await fetch_custom_tts_wav(
            base_url=BASE_URL,
            token=TOKEN,
            text="Hello.",
            voice="voice1",
            language_code=None,
            timeout_seconds=5.0,
            transport=httpx.MockTransport(handler),
        )


# Preparing a batch


@pytest.mark.asyncio
async def test_prepare_without_configuration_is_refused(tmp_path: Path) -> None:
    service = LocalCustomTtsSpeech(_settings(tmp_path))
    with pytest.raises(ProductRefusal) as refused:
        await prepare_custom_finalized_speech(
            config=None, voice_id="voice1", run_id="run-1", text="Hello.", language_code=None
        )
    assert refused.value.code == CUSTOM_TTS_NOT_CONFIGURED_CODE
    assert refused.value.status_code == 503
    # The port raises the same refusal for a request that still names the provider.
    with pytest.raises(ProductRefusal):
        await service.prepare_finalized(
            RequestPrincipal(id="user-1"),
            voice_id="voice1",
            anima_id="anima-1",
            run_id="run-1",
            text="Hello.",
            model_id=None,
            emotional_tone=None,
            emotional_state=None,
        )


@pytest.mark.asyncio
async def test_prepare_validates_the_voice_against_the_configured_list() -> None:
    config = _config()
    for stored, resolved in (("unknown", "voice1"), ("", "voice1"), ("voice2", "voice2")):
        prepared = await prepare_custom_finalized_speech(
            config=config, voice_id=stored, run_id="run-1", text="Hello.", language_code="ja"
        )
        assert prepared.voice_id == resolved
    anonymous = await prepare_custom_finalized_speech(
        config=config, voice_id="voice1", run_id=None, text="Hello.", language_code=None
    )
    assert anonymous.run_id.startswith("tts-")
    assert anonymous.model_id == "custom"
    assert anonymous.output_format == "pcm_24000"


# Streaming a batch


def _fake_fetch(
    monkeypatch: pytest.MonkeyPatch, *, wav: bytes | None = None, failure: BaseException | None = None
) -> list[dict[str, Any]]:
    """Replace the HTTP fetch; returns the calls it received."""

    calls: list[dict[str, Any]] = []

    async def _fetch(**kwargs: Any) -> bytes:
        calls.append(kwargs)
        if failure is not None:
            raise failure
        return wav or b""

    monkeypatch.setattr(custom_tts_service, "fetch_custom_tts_wav", _fetch)
    return calls


async def _collect(prepared, *, config: CustomTtsServerConfig) -> list[dict[str, Any]]:
    return [payload async for payload in stream_custom_finalized_speech(prepared, config=config)]


async def _prepared(**overrides: Any):
    values: dict[str, Any] = {"run_id": "run-1", "voice_id": "voice1", "text": "Hello there.", "language_code": "ja"}
    values.update(overrides)
    return await prepare_custom_finalized_speech(config=_config(), **values)


@pytest.mark.asyncio
async def test_stream_sends_one_request_and_reframes_the_wav(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _fake_fetch(monkeypatch, wav=_wav(frames=9600))
    prepared = await _prepared()

    payloads = await _collect(prepared, config=_config())

    assert len(calls) == 1
    assert calls[0] == {
        "base_url": BASE_URL,
        "token": TOKEN,
        "text": "Hello there.",
        "voice": "voice1",
        "language_code": "ja",
        "timeout_seconds": 5.0,
    }
    audio = [payload for payload in payloads if payload["type"] == "audio"]
    frames = [base64.b64decode(payload["audio_base64"]) for payload in audio]
    assert [len(frame) for frame in frames] == [9600, 9600]  # 19,200 bytes of PCM as two 0.2 s frames
    assert b"".join(frames) == b"\x01\x00" * 9600
    assert payloads[-1] == {"type": "done", "run_id": "run-1", "model_id": "custom", "output_format": "pcm_24000"}


@pytest.mark.asyncio
async def test_stream_flushes_a_trailing_partial_frame(monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_fetch(monkeypatch, wav=_wav(frames=4801))
    prepared = await _prepared()

    payloads = await _collect(prepared, config=_config())

    audio = [payload for payload in payloads if payload["type"] == "audio"]
    assert len(audio) == 2  # one full frame, then the 2-byte remainder
    assert payloads[-1]["type"] == "done"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status_code", "error"),
    [
        (401, "The custom voice server refused the bearer token (HTTP 401)."),
        (404, "The custom voice server does not have that voice (HTTP 404)."),
        (503, "The custom voice server is unavailable right now (HTTP 503)."),
        (502, "The custom voice server failed (HTTP 502)."),
    ],
)
async def test_stream_reports_http_failures_with_status_only_text(
    monkeypatch: pytest.MonkeyPatch, status_code: int, error: str
) -> None:
    failure = CustomTtsHttpError(status_code)
    _fake_fetch(monkeypatch, failure=failure)
    prepared = await _prepared()

    payloads = await _collect(prepared, config=_config())

    assert payloads == [
        {
            "type": "error",
            "run_id": "run-1",
            "model_id": "custom",
            "output_format": "pcm_24000",
            "error": error,
            "code": "custom_tts_stream_failed",
        }
    ]
    assert all(payload["type"] != "done" for payload in payloads)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("failure", "error"),
    [
        (httpx.ConnectTimeout("connect timed out"), "The custom voice server timed out."),
        (CustomTtsResponseTooLargeError(), "The custom voice server returned more audio than Animama accepts."),
        (RuntimeError(f"configuration drift for {TOKEN}: Hello there."), "The custom voice server request failed."),
    ],
)
async def test_stream_reports_timeouts_oversize_and_setup_failures_safely(
    monkeypatch: pytest.MonkeyPatch, failure: BaseException, error: str
) -> None:
    _fake_fetch(monkeypatch, failure=failure)
    prepared = await _prepared()

    payloads = await _collect(prepared, config=_config())

    assert [payload["error"] for payload in payloads] == [error]
    assert all(TOKEN not in str(payload) and "Hello there" not in str(payload) for payload in payloads)


@pytest.mark.asyncio
async def test_stream_errors_never_log_the_token_or_text(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _fake_fetch(monkeypatch, failure=CustomTtsHttpError(500))
    prepared = await _prepared()
    # Capture at the service logger itself: an earlier logging configuration in
    # the same process can disable loggers that already exist.
    service_logger = custom_tts_service._log.logger
    monkeypatch.setattr(service_logger, "disabled", False)
    caplog.set_level(logging.WARNING, logger=service_logger.name)
    service_logger.addHandler(caplog.handler)
    try:
        payloads = await _collect(prepared, config=_config())
    finally:
        service_logger.removeHandler(caplog.handler)

    assert payloads[0]["type"] == "error"
    assert caplog.records
    assert all(TOKEN not in str(record.__dict__) for record in caplog.records)


@pytest.mark.asyncio
async def test_stream_names_a_disallowed_base_url_safely(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A misconfigured scheme fails every batch, so the browser and the log name the reason.

    The reason is the client's static message; the configured URL itself never
    reaches either.
    """

    disallowed = CustomTtsServerConfig(
        base_url="http://gpu.example.test:8000",
        token=TOKEN,
        voices=("voice1",),
        default_voice="voice1",
        timeout_seconds=5.0,
    )
    prepared = await _prepared()
    service_logger = custom_tts_service._log.logger
    monkeypatch.setattr(service_logger, "disabled", False)
    caplog.set_level(logging.WARNING, logger=service_logger.name)
    service_logger.addHandler(caplog.handler)
    try:
        payloads = await _collect(prepared, config=disallowed)
    finally:
        service_logger.removeHandler(caplog.handler)

    assert [payload["error"] for payload in payloads] == [
        "The configured custom voice server URL is not allowed (https, or http on a loopback host)."
    ]
    assert all("gpu.example.test" not in str(payload) for payload in payloads)
    assert caplog.records
    assert all(
        getattr(record, "reason", None) == "the custom voice server URL must be https, or http on a loopback host"
        for record in caplog.records
    )
    assert all("gpu.example.test" not in str(record.__dict__) for record in caplog.records)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "audio",
    [
        b"RIFFnotawav",
        _wav_with(channels=2),
        _wav_with(sampwidth=1),
        _wav_with(framerate=22050),
    ],
)
async def test_stream_rejects_audio_outside_the_contract(monkeypatch: pytest.MonkeyPatch, audio: bytes) -> None:
    _fake_fetch(monkeypatch, wav=audio)
    prepared = await _prepared()

    payloads = await _collect(prepared, config=_config())

    assert [(payload["type"], payload["code"]) for payload in payloads] == [("error", "custom_tts_stream_failed")]
    assert payloads[0]["error"] == "The custom voice server returned audio Animama cannot play."


# Speech tags


def test_custom_tts_drops_every_speech_tag() -> None:
    speech_text = ProviderSpeechText("custom_tts")
    # A plain-text speech model reads tags as words, so every tag is dropped.
    assert speech_text.prepare("[laughs] Hello [softly] there.") == "Hello there."
    # Even the neutral tags Gemini would respell are dropped, not spelled.
    assert ProviderSpeechText("gemini").prepare("[laughs] Hi.") != "Hi."
    assert speech_text.prepare("[laughs] Hi.") == "Hi."
    # Stray brackets still never reach the server (shared preparation).
    assert speech_text.prepare("A stray ] bracket [ stays plain.") == "A stray bracket stays plain."


def test_custom_tts_neither_requests_nor_performs_tags_in_the_prompt() -> None:
    tts = DirectChatTtsOptions(enabled=True, provider="custom_tts")
    assert speech_tag_provider(tts) is None
    instruction = speech_instruction(tts)
    # The turn still knows a voice reads `speech` aloud, but must not write tags.
    assert "Never write bracketed directions" in instruction
    assert "performs audio tags" not in instruction


# Concurrency


@pytest.mark.asyncio
async def test_stream_bounds_requests_in_flight(monkeypatch: pytest.MonkeyPatch) -> None:
    """Batches share the process-wide in-flight cap; extra requests wait for a slot."""

    in_flight = 0
    peak = 0

    async def _fetch(**_kwargs: Any) -> bytes:
        nonlocal in_flight, peak
        in_flight += 1
        peak = max(peak, in_flight)
        await asyncio.sleep(0.01)
        in_flight -= 1
        return _wav(frames=4800)

    monkeypatch.setattr(custom_tts_service, "fetch_custom_tts_wav", _fetch)
    config = _config()
    prepared = [await _prepared(run_id=f"run-{index}") for index in range(4)]
    streams = [stream_custom_finalized_speech(segment, config=config) for segment in prepared]
    await asyncio.gather(*[_collect_one(stream) for stream in streams])
    assert peak <= custom_tts_service.CUSTOM_TTS_MAX_IN_FLIGHT


async def _collect_one(stream) -> list[dict[str, Any]]:
    return [payload async for payload in stream]


# The not-configured refusal text reaches the browser


def test_the_not_configured_message_names_no_secrets() -> None:
    assert CUSTOM_TTS_NOT_CONFIGURED_MESSAGE == (
        "The custom voice server is not configured. "
        "Set ANIMAMA_CUSTOM_TTS_URL, ANIMAMA_CUSTOM_TTS_TOKEN and ANIMAMA_CUSTOM_TTS_VOICES."
    )
