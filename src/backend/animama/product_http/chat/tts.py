"""Speech for a chat reply: an ElevenLabs realtime session, or finalized audio pushed in the stream.

ElevenLabs speaks with Eleven v4 Turbo through a realtime session the browser
opens. Finalized audio — Gemini's models, or the operator's custom voice
server — comes through the composition's optional speech ports. The
composition's ports make every provider call. This module decides when
speech starts, batches the reply's prepared speech segments for a finalized
provider and resolves the Anima's voice from the owner's settings (an Anima
the caller does not own, including an unowned one, is not found).
"""

from __future__ import annotations

import asyncio
import base64
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from contextlib import suppress
from dataclasses import dataclass, field
from typing import Any

from fastapi import HTTPException, status

from animama.app.chat.options import (
    DEFAULT_FINALIZED_TTS_CHUNKING,
    DirectChatFinalizedTtsChunking,
    DirectChatOptions,
    DirectChatTtsOptions,
)
from animama.app.contracts.custom_tts import (
    CUSTOM_TTS_MODEL_ID,
    CUSTOM_TTS_NOT_CONFIGURED_CODE,
    CUSTOM_TTS_NOT_CONFIGURED_MESSAGE,
)
from animama.app.contracts.elevenlabs import (
    PyElevenLabsAnimaVoiceProfileInput,
    PyElevenLabsRealtimeTtsSessionResponse,
    PyElevenLabsVoice,
)
from animama.app.contracts.gemini import (
    DEFAULT_GEMINI_TTS_MODEL_ID,
    GEMINI_TTS_MISSING_CREDENTIAL_CODE,
    GEMINI_TTS_MISSING_CREDENTIAL_MESSAGE,
    SUPPORTED_GEMINI_TTS_MODEL_IDS,
    gemini_voice_or_default,
)
from animama.domain.audio_tags import ProviderSpeechText
from animama.logging import get_logger
from animama.product_http.ports import (
    FinalizedSpeechPort,
    ProductRefusal,
    ProductRepositories,
    ProductSpeech,
    VoiceResolver,
)

from .setup_helpers import TurnSessions
from .sse_events import (
    SsePreparedTtsSpeechSegment,
    SseTextState,
    format_tts_audio_event,
    format_tts_done_event,
    format_tts_error_event,
    format_tts_session_error_event,
    format_tts_session_event,
    speakable_text,
)

_log = get_logger("product_http.chat.tts")
FINALIZED_TTS_PARAGRAPH_MAX_SEGMENTS = 4
FINALIZED_TTS_PARAGRAPH_MAX_VISIBLE_CHARS = 600
FINALIZED_TTS_PARAGRAPH_LEADING_PAUSE_SEC = 0.4
FINALIZED_TTS_PCM_SAMPLE_RATE = 24000

# Voices the server itself speaks: ElevenLabs realtime plus the finalized providers.
_SERVER_SPOKEN_PROVIDERS = frozenset({"elevenlabs", "gemini", "custom_tts"})


def resolve_realtime_voice_from_preferences(preferences: dict[str, Any] | None) -> PyElevenLabsVoice:
    """The ElevenLabs voice an Anima's settings name, or 409 when they name none."""

    speech = preferences.get("speech") if isinstance(preferences, dict) else None
    elevenlabs = speech.get("elevenlabs") if isinstance(speech, dict) else None
    if not isinstance(elevenlabs, dict):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Anima does not have an ElevenLabs voice profile",
        )

    try:
        profile = PyElevenLabsAnimaVoiceProfileInput.model_validate(elevenlabs)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Anima does not have a usable ElevenLabs voice profile",
        ) from exc

    primary_voice = profile.primary_voice
    if primary_voice.voice_id.strip():
        return primary_voice

    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail="Anima does not have a usable ElevenLabs voice profile",
    )


async def anima_elevenlabs_voice(
    repositories: ProductRepositories, *, user_id: str, anima_id: str
) -> PyElevenLabsVoice:
    """The owned Anima's ElevenLabs voice; any other Anima is not found."""

    if not await repositories.animas.is_owned_by_user(user_id=user_id, anima_id=anima_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Anima not found")
    anima_settings = await repositories.anima_settings.get(user_id=user_id, anima_id=anima_id)
    return resolve_realtime_voice_from_preferences(anima_settings.preferences if anima_settings is not None else {})


def anima_voice_resolver(sessions: TurnSessions, anima_id: str) -> VoiceResolver:
    """Resolve the Anima's voice in a short read session when the speech port asks for it."""

    async def resolve() -> PyElevenLabsVoice:
        async with sessions.read() as session:
            return await anima_elevenlabs_voice(
                sessions.repositories(session), user_id=sessions.principal.id, anima_id=anima_id
            )

    return resolve


async def anima_gemini_voice(repositories: ProductRepositories, *, user_id: str, anima_id: str) -> str:
    """The owned Anima's Gemini prebuilt voice, or the default; any other Anima is not found."""

    if not await repositories.animas.is_owned_by_user(user_id=user_id, anima_id=anima_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Anima not found")
    anima_settings = await repositories.anima_settings.get(user_id=user_id, anima_id=anima_id)
    preferences = anima_settings.preferences if anima_settings is not None else {}
    speech = preferences.get("speech") if isinstance(preferences, dict) else None
    gemini = speech.get("gemini") if isinstance(speech, dict) else None
    return gemini_voice_or_default(gemini.get("voice") if isinstance(gemini, dict) else None)


async def anima_custom_voice(repositories: ProductRepositories, *, user_id: str, anima_id: str) -> str:
    """The owned Anima's stored custom voice-server voice name; any other Anima is not found.

    The name is passed to the speech port as given; its service validates the
    value against the configured voice list, which only the server layer knows.
    """

    if not await repositories.animas.is_owned_by_user(user_id=user_id, anima_id=anima_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Anima not found")
    anima_settings = await repositories.anima_settings.get(user_id=user_id, anima_id=anima_id)
    preferences = anima_settings.preferences if anima_settings is not None else {}
    speech = preferences.get("speech") if isinstance(preferences, dict) else None
    custom = speech.get("custom_tts") if isinstance(speech, dict) else None
    voice = custom.get("voice") if isinstance(custom, dict) else None
    return voice if isinstance(voice, str) else ""


def gemini_finalized_tts_model_id(chat_options: DirectChatOptions) -> str:
    """The requested Gemini TTS model, or the default."""

    model_id = chat_options.tts.model_id if chat_options.tts is not None else None
    return model_id if model_id in SUPPORTED_GEMINI_TTS_MODEL_IDS else DEFAULT_GEMINI_TTS_MODEL_ID


def gemini_finalized_tts_requested(chat_options: DirectChatOptions) -> bool:
    """Whether the reply asks for Gemini speech, so the turn reads its Gemini speech port."""

    tts_options = chat_options.tts
    return tts_options is not None and tts_options.enabled is True and tts_options.provider == "gemini"


def custom_finalized_tts_requested(chat_options: DirectChatOptions) -> bool:
    """Whether the reply asks for the custom voice server, so the turn reads its custom speech port."""

    tts_options = chat_options.tts
    return tts_options is not None and tts_options.enabled is True and tts_options.provider == "custom_tts"


FinalizedVoiceResolver = Callable[[ProductRepositories, str, str], Awaitable[str]]
"""Resolves the Anima's voice for a finalized provider: ``(repositories, user_id, anima_id)``."""


@dataclass(frozen=True, slots=True)
class FinalizedTtsProviderSpec:
    """One finalized voice provider's names, speech policy and port for a run.

    The finalized pipeline is shared; every provider difference lives here:
    its frames' provider name, its error codes and refusal texts, its
    speech-tag policy, its model id for frames and preparation, and how the
    Anima's voice is resolved.
    """

    provider: str
    label: str
    setup_failed_code: str
    stream_failed_code: str
    refusal_messages: Mapping[str, str]
    """Provider refusal codes the browser may be told how to fix, mapped to safe texts."""
    speech_text: ProviderSpeechText
    speech: FinalizedSpeechPort
    model_id: str
    resolve_voice: FinalizedVoiceResolver


async def _resolve_gemini_voice(repositories: ProductRepositories, user_id: str, anima_id: str) -> str:
    return await anima_gemini_voice(repositories, user_id=user_id, anima_id=anima_id)


async def _resolve_custom_voice(repositories: ProductRepositories, user_id: str, anima_id: str) -> str:
    return await anima_custom_voice(repositories, user_id=user_id, anima_id=anima_id)


def _gemini_finalized_spec(chat_options: DirectChatOptions, speech: FinalizedSpeechPort) -> FinalizedTtsProviderSpec:
    return FinalizedTtsProviderSpec(
        provider="gemini",
        label="Gemini TTS",
        setup_failed_code="gemini_tts_stream_setup_failed",
        stream_failed_code="gemini_tts_stream_failed",
        refusal_messages={GEMINI_TTS_MISSING_CREDENTIAL_CODE: GEMINI_TTS_MISSING_CREDENTIAL_MESSAGE},
        # Gemini performs its own spelling of the reply's audio tags (#479).
        speech_text=ProviderSpeechText("gemini"),
        speech=speech,
        model_id=gemini_finalized_tts_model_id(chat_options),
        resolve_voice=_resolve_gemini_voice,
    )


def _custom_finalized_spec(speech: FinalizedSpeechPort) -> FinalizedTtsProviderSpec:
    return FinalizedTtsProviderSpec(
        provider="custom_tts",
        label="Custom voice TTS",
        setup_failed_code="custom_tts_stream_setup_failed",
        stream_failed_code="custom_tts_stream_failed",
        refusal_messages={CUSTOM_TTS_NOT_CONFIGURED_CODE: CUSTOM_TTS_NOT_CONFIGURED_MESSAGE},
        # A plain-text speech model reads tags as words, so they are dropped.
        speech_text=ProviderSpeechText("custom_tts"),
        speech=speech,
        model_id=CUSTOM_TTS_MODEL_ID,
        resolve_voice=_resolve_custom_voice,
    )


def elevenlabs_tts_options(chat_options: DirectChatOptions) -> DirectChatTtsOptions | None:
    tts_options = chat_options.tts
    if tts_options is None:
        return None
    if tts_options.enabled is not True:
        return None
    if tts_options.provider != "elevenlabs":
        return None
    return tts_options


def tts_speech_payload_enabled(chat_options: DirectChatOptions) -> bool:
    """Whether the server speaks this reply and so queues its speech segments.

    Client-spoken voices (Pocket TTS, browser speech) also send their provider,
    only so the prompt's Speech section knows a voice reads the reply.
    """

    tts = chat_options.tts
    return tts is not None and tts.enabled is True and tts.provider in _SERVER_SPOKEN_PROVIDERS


async def resolve_realtime_tts_session_for_stream(
    *,
    speech: ProductSpeech,
    sessions: TurnSessions,
    anima_id: str,
    language_code: str | None,
    model_id: str | None,
) -> PyElevenLabsRealtimeTtsSessionResponse:
    return await speech.realtime_session(
        sessions.principal,
        voice=anima_voice_resolver(sessions, anima_id),
        language_code=language_code,
        model_id=model_id,
    )


SessionListener = Callable[[PyElevenLabsRealtimeTtsSessionResponse | None], None]
"""Told the run's realtime session once it resolves, or ``None`` when it was declined or failed."""


@dataclass(slots=True)
class TtsSessionBootstrap:
    """Owns request-local ElevenLabs realtime session setup for one SSE run."""

    run_id: str
    anima_id: str
    task: asyncio.Task[Any] | None = None
    on_session: SessionListener | None = None

    @classmethod
    def start_if_requested(
        cls,
        *,
        chat_options: DirectChatOptions,
        speech: ProductSpeech,
        sessions: TurnSessions,
        anima_id: str,
        run_id: str,
        on_session: SessionListener | None = None,
    ) -> TtsSessionBootstrap:
        tts_options = elevenlabs_tts_options(chat_options)
        if tts_options is None:
            return cls(run_id=run_id, anima_id=anima_id)
        model_id = tts_options.model_id
        task = asyncio.create_task(
            resolve_realtime_tts_session_for_stream(
                speech=speech,
                sessions=sessions,
                anima_id=anima_id,
                language_code=tts_options.language_code,
                model_id=model_id,
            ),
            name=f"direct-chat-tts-session-{run_id}",
        )
        return cls(run_id=run_id, anima_id=anima_id, task=task, on_session=on_session)

    def pop_ready_frame(self) -> str | None:
        if self.task is None or not self.task.done():
            return None
        task = self.task
        self.task = None
        return self._frame_from_completed_task(task)

    def pending_setup(self) -> asyncio.Task[Any] | None:
        """The setup whose frame is still unsent; a stream waits on it to send the frame once ready."""

        return self.task

    async def finish_frame(self) -> str | None:
        if self.task is None:
            return None
        task = self.task
        self.task = None
        try:
            tts_session = await task
        except Exception as exc:
            return self._error_frame(exc)
        return self._session_frame(tts_session)

    async def cancel(self) -> None:
        task = self.task
        if task is None:
            return
        task.cancel()
        with suppress(asyncio.CancelledError, Exception):
            await task
        # A wait cut short by the caller's own cancellation keeps the task for the next cancel.
        if task.done():
            self.task = None

    def _frame_from_completed_task(self, task: asyncio.Task[Any]) -> str:
        try:
            tts_session = task.result()
        except Exception as exc:
            return self._error_frame(exc)
        return self._session_frame(tts_session)

    def _session_frame(self, tts_session: PyElevenLabsRealtimeTtsSessionResponse) -> str:
        if self.on_session is not None:
            self.on_session(tts_session)
        return format_tts_session_event(run_id=self.run_id, session=tts_session)

    def _error_frame(self, exc: Exception) -> str:
        if self.on_session is not None:
            self.on_session(None)
        _log.warning(
            "HTTP Anima Direct Chat SSE TTS Session Setup Failed",
            anima_id=self.anima_id,
            run_id=self.run_id,
            error=str(exc),
        )
        return format_tts_session_error_event(run_id=self.run_id, exc=exc)


@dataclass(frozen=True, slots=True)
class FinalizedTtsSegmentBatch:
    """Speech segments sent to a finalized provider as one request, with the text it speaks."""

    segments: tuple[SsePreparedTtsSpeechSegment, ...]
    text: str

    @property
    def part_index(self) -> int:
        return self.segments[0].part_index if self.segments else 0

    @property
    def starts_new_paragraph(self) -> bool:
        return bool(self.segments and self.segments[0].paragraph_break_before)


class FinalizedTtsSegmentBatcher:
    """Converts sentence-level prepared speech segments into finalized TTS requests.

    With ``speech_text``, each batch's text is prepared for the provider: its
    audio tags respelled or dropped, with the reply's sound cap counted in order.
    A batch left with nothing to speak is skipped.
    """

    def __init__(
        self, chunking: DirectChatFinalizedTtsChunking, *, speech_text: ProviderSpeechText | None = None
    ) -> None:
        self._chunking = chunking
        self._speech_text = speech_text
        self._pending: list[SsePreparedTtsSpeechSegment] = []
        self._ready: list[FinalizedTtsSegmentBatch] = []
        self._closed = False

    def add_segment(self, segment: SsePreparedTtsSpeechSegment) -> None:
        if self._closed:
            return
        if self._chunking == "sentence":
            self._append_batch((segment,), segment.tts_text)
            return

        if segment.paragraph_break_before and self._pending:
            self._flush_pending()

        self._pending.append(segment)
        if (
            len(self._pending) >= FINALIZED_TTS_PARAGRAPH_MAX_SEGMENTS
            or self._pending_visible_char_count() >= FINALIZED_TTS_PARAGRAPH_MAX_VISIBLE_CHARS
        ):
            self._flush_pending()

    def close(self) -> None:
        self._closed = True
        self._flush_pending()

    def pop_ready(self) -> FinalizedTtsSegmentBatch | None:
        if not self._ready:
            return None
        return self._ready.pop(0)

    def _flush_pending(self) -> None:
        if not self._pending:
            return
        segments = tuple(self._pending)
        self._pending = []
        # Joined from the visible text, which keeps the spaces between sentences.
        self._append_batch(segments, speakable_text("".join(segment.visible_text for segment in segments)))

    def _append_batch(self, segments: tuple[SsePreparedTtsSpeechSegment, ...], text: str) -> None:
        if self._speech_text is not None:
            text = self._speech_text.prepare(text)
        if not any(character.isalnum() for character in text):
            return
        self._ready.append(FinalizedTtsSegmentBatch(segments=segments, text=text))

    def _pending_visible_char_count(self) -> int:
        return len("".join(segment.visible_text for segment in self._pending).strip())


@dataclass(slots=True)
class FinalizedTtsStreamBootstrap:
    """Starts and drains a finalized provider's audio pushed in the reply's stream for one run.

    The provider's spec (``FinalizedTtsProviderSpec``) names its port and its
    policy. A bootstrap without one — ElevenLabs realtime (``TtsSessionBootstrap``),
    a client-spoken voice, or a composition without the port — stays inactive:
    no model and no speech.
    """

    spec: FinalizedTtsProviderSpec | None
    sessions: TurnSessions
    anima_id: str
    run_id: str
    finalized_chunking: DirectChatFinalizedTtsChunking = DEFAULT_FINALIZED_TTS_CHUNKING
    language_code: str | None = None
    """The conversation language every batch is spoken with; ``None`` lets the provider detect it."""
    task: asyncio.Task[None] | None = None
    completed: bool = False
    resolved_voice_id: str | None = None
    queue: asyncio.Queue[str | None] = field(default_factory=asyncio.Queue)

    @classmethod
    def start_if_requested(
        cls,
        *,
        chat_options: DirectChatOptions,
        sessions: TurnSessions,
        anima_id: str,
        run_id: str,
        gemini_speech: FinalizedSpeechPort | None = None,
        custom_speech: FinalizedSpeechPort | None = None,
    ) -> FinalizedTtsStreamBootstrap:
        tts_options = chat_options.tts
        spec: FinalizedTtsProviderSpec | None = None
        if tts_options is not None and tts_options.enabled is True:
            if tts_options.provider == "gemini" and gemini_speech is not None:
                spec = _gemini_finalized_spec(chat_options, gemini_speech)
            elif tts_options.provider == "custom_tts" and custom_speech is not None:
                spec = _custom_finalized_spec(custom_speech)
        if spec is None or tts_options is None:
            # No finalized voice for this reply, or a composition that does not offer it.
            return cls(
                spec=None,
                sessions=sessions,
                anima_id=anima_id,
                run_id=run_id,
            )
        return cls(
            spec=spec,
            sessions=sessions,
            anima_id=anima_id,
            run_id=run_id,
            finalized_chunking=tts_options.finalized_chunking or DEFAULT_FINALIZED_TTS_CHUNKING,
            language_code=tts_options.language_code,
        )

    def start_if_ready(self, state: SseTextState) -> None:
        if self.spec is None or self.task is not None or self.completed:
            return
        if state.emotional_tone is None:
            return
        if not self._has_prepared_speech(state):
            return
        self._start(state)

    async def finish_frames(self, state: SseTextState) -> AsyncIterator[str]:
        spec = self.spec
        if spec is None:
            return
        state.tts_speech_segments_closed = True
        if self.task is None and not self.completed:
            if not self._has_prepared_speech(state):
                self.completed = True
                yield format_tts_error_event(
                    run_id=self.run_id,
                    model_id=self._model_id,
                    error=self._missing_text_error(),
                    code="missing_tts_text",
                    provider=spec.provider,
                )
                return
            self._start(state)

        while not self.completed:
            frame = self.pop_ready_frame()
            if frame is not None:
                yield frame
                continue
            if self.completed:
                break
            item = await self.queue.get()
            if item is None:
                self._mark_completed()
                continue
            yield item

    def pop_ready_frame(self) -> str | None:
        while not self.queue.empty():
            item = self.queue.get_nowait()
            if item is None:
                self._mark_completed()
                continue
            return item
        return None

    async def cancel(self) -> None:
        task = self.task
        if task is None:
            return
        self.completed = True
        task.cancel()
        with suppress(asyncio.CancelledError, Exception):
            await task
        # A wait cut short by the caller's own cancellation keeps the task for the next cancel.
        if task.done():
            self.task = None

    @staticmethod
    def _has_prepared_speech(state: SseTextState) -> bool:
        return any(segment.tts_text.strip() for segment in state.tts_speech_segments)

    def _start(self, state: SseTextState) -> None:
        emotional_state = dict(state.emotional_state) if state.emotional_state is not None else None
        self.task = asyncio.create_task(
            self._run(
                state=state,
                emotional_tone=state.emotional_tone,
                emotional_state=emotional_state,
            ),
            name=f"direct-chat-finalized-tts-{self.run_id}",
        )

    async def _run(
        self,
        *,
        state: SseTextState,
        emotional_tone: str | None,
        emotional_state: dict[str, int] | None,
    ) -> None:
        spec = self.spec
        if spec is None:  # An inactive bootstrap never starts its task.
            return
        try:
            next_segment_index = 0
            streamed_any = False
            # The provider's policy spells or drops the reply's audio tags (#479).
            batcher = FinalizedTtsSegmentBatcher(self.finalized_chunking, speech_text=spec.speech_text)
            while True:
                segment = self._segment_at(state, next_segment_index)
                if segment is None:
                    if state.tts_speech_segments_closed:
                        batcher.close()
                        while True:
                            batch = batcher.pop_ready()
                            if batch is None:
                                break
                            if self._should_emit_paragraph_leading_pause(batch, streamed_any):
                                await self._queue_paragraph_leading_pause()
                            ok = await self._stream_batch(
                                batch,
                                emotional_tone=emotional_tone,
                                emotional_state=emotional_state,
                            )
                            if not ok:
                                return
                            streamed_any = True
                        if streamed_any:
                            await self.queue.put(
                                format_tts_done_event(
                                    run_id=self.run_id,
                                    payload={
                                        "model_id": self._model_id,
                                        "output_format": "pcm_24000",
                                    },
                                    provider=spec.provider,
                                )
                            )
                        else:
                            await self.queue.put(
                                format_tts_error_event(
                                    run_id=self.run_id,
                                    model_id=self._model_id,
                                    error=self._missing_text_error(),
                                    code="missing_tts_text",
                                    provider=spec.provider,
                                )
                            )
                        return
                    await asyncio.sleep(0.01)
                    continue

                next_segment_index += 1
                batcher.add_segment(segment)
                while True:
                    batch = batcher.pop_ready()
                    if batch is None:
                        break
                    if self._should_emit_paragraph_leading_pause(batch, streamed_any):
                        await self._queue_paragraph_leading_pause()
                    ok = await self._stream_batch(
                        batch,
                        emotional_tone=emotional_tone,
                        emotional_state=emotional_state,
                    )
                    if not ok:
                        return
                    streamed_any = True
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            _log.warning(
                "HTTP Anima Direct Chat SSE finalized TTS task failed",
                anima_id=self.anima_id,
                run_id=self.run_id,
                error=str(exc),
            )
            await self.queue.put(
                format_tts_error_event(
                    run_id=self.run_id,
                    model_id=self._model_id,
                    error=self._error_text(exc, "failed"),
                    # A composition that declines a streamed segment names why.
                    code=exc.code if isinstance(exc, ProductRefusal) else spec.stream_failed_code,
                    provider=spec.provider,
                )
            )
        finally:
            await self.queue.put(None)

    @staticmethod
    def _segment_at(
        state: SseTextState,
        index: int,
    ) -> SsePreparedTtsSpeechSegment | None:
        if index < len(state.tts_speech_segments):
            return state.tts_speech_segments[index]
        return None

    def _should_emit_paragraph_leading_pause(
        self,
        batch: FinalizedTtsSegmentBatch,
        streamed_any: bool,
    ) -> bool:
        return self.finalized_chunking == "paragraph" and streamed_any and batch.starts_new_paragraph

    async def _queue_paragraph_leading_pause(self) -> None:
        spec = self.spec
        if spec is None:
            return
        frame = format_tts_audio_event(
            run_id=self.run_id,
            payload={
                "model_id": self._model_id,
                "output_format": "pcm_24000",
                "audio_base64": _finalized_tts_silence_audio_base64(
                    duration_sec=FINALIZED_TTS_PARAGRAPH_LEADING_PAUSE_SEC,
                    sample_rate=FINALIZED_TTS_PCM_SAMPLE_RATE,
                ),
            },
            provider=spec.provider,
        )
        if frame is not None:
            await self.queue.put(frame)

    async def _stream_batch(
        self,
        batch: FinalizedTtsSegmentBatch,
        *,
        emotional_tone: str | None,
        emotional_state: dict[str, int] | None,
    ) -> bool:
        spec = self.spec
        if spec is None:  # An inactive bootstrap never starts a batch.
            return False
        speech = spec.speech
        try:
            # Later segments reuse the voice the first one resolved.
            if self.resolved_voice_id is None:
                self.resolved_voice_id = await self._resolve_voice()
            prepared = await speech.prepare_finalized(
                self.sessions.principal,
                voice_id=self.resolved_voice_id,
                anima_id=self.anima_id,
                run_id=self.run_id,
                text=batch.text,
                model_id=spec.model_id,
                emotional_tone=emotional_tone,
                emotional_state=emotional_state,
                language_code=self.language_code,
            )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            _log.warning(
                "HTTP Anima Direct Chat SSE finalized TTS segment setup failed",
                anima_id=self.anima_id,
                run_id=self.run_id,
                part_index=batch.part_index,
                error=str(exc),
            )
            await self.queue.put(
                format_tts_error_event(
                    run_id=self.run_id,
                    model_id=self._model_id,
                    error=self._error_text(exc, "setup failed"),
                    # A composition that declines this reply's speech names why.
                    code=exc.code if isinstance(exc, ProductRefusal) else spec.setup_failed_code,
                    provider=spec.provider,
                )
            )
            return False

        # The batch's first frame names its text, so lip-sync plans each batch
        # against its own audio.
        part_text: str | None = batch.text
        async for payload in speech.stream_finalized(prepared):
            payload_type = payload.get("type")
            if payload_type == "audio":
                frame = format_tts_audio_event(
                    run_id=self.run_id, payload=payload, provider=spec.provider, part_text=part_text
                )
                if frame is not None:
                    await self.queue.put(frame)
                    part_text = None
            elif payload_type == "done":
                return True
            elif payload_type == "error":
                error = payload.get("error")
                code = payload.get("code")
                await self.queue.put(
                    format_tts_error_event(
                        run_id=self.run_id,
                        model_id=prepared.model_id,
                        output_format=prepared.output_format,
                        error=(error if isinstance(error, str) and error else self._failure_text("failed")),
                        code=code if isinstance(code, str) and code else spec.stream_failed_code,
                        provider=spec.provider,
                    )
                )
                return False
        return True

    @property
    def _model_id(self) -> str:
        spec = self.spec
        return spec.model_id if spec is not None else DEFAULT_GEMINI_TTS_MODEL_ID

    @property
    def _label(self) -> str:
        spec = self.spec
        return spec.label if spec is not None else ""

    def _missing_text_error(self) -> str:
        return f"{self._label} did not receive prepared speech text for this response."

    def _failure_text(self, what: str) -> str:
        return f"{self._label} {what}."

    def _error_text(self, exc: Exception, what: str) -> str:
        """The browser-facing text for a failed reply's speech; a provider's own error text is never shown."""

        spec = self.spec
        if isinstance(exc, ProductRefusal) and spec is not None:
            return spec.refusal_messages.get(exc.code) or self._failure_text(what)
        return self._failure_text(what)

    async def _resolve_voice(self) -> str:
        spec = self.spec
        if spec is None:
            return ""
        async with self.sessions.read() as session:
            return await spec.resolve_voice(
                self.sessions.repositories(session), self.sessions.principal.id, self.anima_id
            )

    def _mark_completed(self) -> None:
        self.completed = True
        if self.task is not None and self.task.done():
            with suppress(Exception):
                self.task.result()
            self.task = None


def _finalized_tts_silence_audio_base64(*, duration_sec: float, sample_rate: int) -> str:
    sample_count = max(0, round(duration_sec * sample_rate))
    return base64.b64encode(b"\x00\x00" * sample_count).decode("ascii")


__all__ = [
    "FinalizedTtsProviderSpec",
    "FinalizedTtsSegmentBatcher",
    "FinalizedTtsStreamBootstrap",
    "TtsSessionBootstrap",
    "anima_custom_voice",
    "anima_elevenlabs_voice",
    "anima_gemini_voice",
    "custom_finalized_tts_requested",
    "elevenlabs_tts_options",
    "gemini_finalized_tts_requested",
    "resolve_realtime_voice_from_preferences",
    "tts_speech_payload_enabled",
]
