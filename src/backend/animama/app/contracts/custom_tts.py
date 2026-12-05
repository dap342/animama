"""The operator's custom voice server as an Anima voice (``custom_tts``).

A composition offers the provider only when the operator configured a server
URL, a bearer token and a voice list (the environment settings in
``animama.server.config``). Voices are free-form ids the configured server
knows; nothing about them is checked locally.
"""

from __future__ import annotations

from collections.abc import Sequence

from pydantic import BaseModel

CUSTOM_TTS_NOT_CONFIGURED_CODE = "custom_tts_not_configured"
CUSTOM_TTS_NOT_CONFIGURED_MESSAGE = (
    "The custom voice server is not configured. "
    "Set ANIMAMA_CUSTOM_TTS_URL, ANIMAMA_CUSTOM_TTS_TOKEN and ANIMAMA_CUSTOM_TTS_VOICES."
)
"""The voice error the browser shows when the server environment is incomplete."""

CUSTOM_TTS_MODEL_ID = "custom"
"""Names the fixed server in speech frames; the provider takes no model choice."""


class CustomTtsCapability(BaseModel):
    """Custom voice-server voices a composition offers; absent where the operator did not configure one."""

    voices: list[str]
    default_voice: str


def custom_tts_capability(voices: Sequence[str], *, default_voice: str | None = None) -> CustomTtsCapability:
    """The capability for one configured server; ``voices`` is its non-empty, ordered id list.

    The default voice is the configured one when the list has it, else the
    first voice.
    """

    names: list[str] = []
    for value in voices:
        name = str(value).strip()
        if name and name not in names:
            names.append(name)
    if not names:
        raise ValueError("a custom voice server needs at least one configured voice")
    return CustomTtsCapability(voices=names, default_voice=default_voice if default_voice in names else names[0])


def custom_voice_or_default(value: object, voices: Sequence[str], default_voice: str) -> str:
    """The stored voice when the configured server has it, otherwise the configured default.

    The configured list is passed by the caller (the server layer); shared code
    never reads the server's configuration itself.
    """

    if isinstance(value, str) and value in voices:
        return value
    return default_voice


__all__ = [
    "CUSTOM_TTS_MODEL_ID",
    "CUSTOM_TTS_NOT_CONFIGURED_CODE",
    "CUSTOM_TTS_NOT_CONFIGURED_MESSAGE",
    "CustomTtsCapability",
    "custom_tts_capability",
    "custom_voice_or_default",
]
