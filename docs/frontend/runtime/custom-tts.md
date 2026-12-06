# Custom Voice TTS Guide

This document describes the `custom_tts` voice in `src/frontend/web`: replies
spoken by the operator's own speech server, whose audio the backend pushes over
`chat:sse`, beside Gemini, ElevenLabs and the on-device voices. The backend
side, the HTTP contract and a reference server for local testing are in
[Voice and speech](../../backend/integrations/voice-and-speech.md#custom-voice-server-tts).

**Privacy:** enabling this provider sends each spoken reply's text out of the
machine to the configured server. It is opt-in and off by default: without the
operator's environment configuration the provider is absent, and it is never
chosen automatically.

## Availability

The provider is offered only when runtime capabilities report `custom_tts`,
which only the local composition (self-hosted web and desktop) does, and only
when the operator configured a server URL, a bearer token and a voice list in
the server environment (see
[configuration](../../backend/integrations/voice-and-speech.md#configuration)).
The browser never receives the token, the URL, or any credential field — there
is nothing to enter in the app. Playback needs only Web Audio.

The capability carries the configured voice ids and the default voice.
`resolvePreferredTtsProvider` keeps a saved `custom_tts` choice only while the
capability is present, and otherwise falls back as for an unsupported provider.

## Runtime Model

The main runtime files are:

- `src/frontend/web/src/lib/speech/tts-provider.ts`
- `src/frontend/web/src/lib/chat/custom-chat-tts-dispatch.ts`
- `src/frontend/web/src/ui/main/chat/useChatSession.ts`
- `src/frontend/web/src/hooks/useTtsPlayback.ts`
- `src/frontend/web/src/hooks/useFinalizedTtsRuntime.ts`

For each TTS-enabled turn, `useChatSession.ts` sends `dispatch_options.tts`
with `{enabled: true, provider: "custom_tts", transport: "auto",
language_code: null, model_id: null, finalized_chunking: "sentence"}`. The
backend speaks each prepared sentence as one request to the operator's server
and pushes the returned audio as `tts.audio` frames (`pcm_24000`,
`provider: "custom_tts"`, `model_id: "custom"`), then one `tts.done`.

`ChatSpeechPolicy.finalizedServerAudio` is true for the server-pushed providers
(Gemini and this one), so the shared session routes `tts.audio`, `tts.done` and
`tts.error` to playback. `useTtsPlayback` prepares the finalized runtime with
the run's provider when the run starts, instead of streaming text. Each frame
is decoded, converted and scheduled through Web Audio exactly as Gemini's; see
[Gemini TTS](gemini-tts.md#runtime-model) for the shared details.

The reply's speech text reaches the server with its audio tags dropped (a
plain-text speech model reads them as words), and the turn's prompt asks the
model for no tags; see
[audio tags](../../backend/integrations/voice-and-speech.md#audio-tags).

## Avatar Timing

Lip-sync plans the mouth from the scheduled audio and each speech part's text,
carried by the first `tts.audio` frame of each batch (`part_text`), exactly as
for Gemini; see [Avatar lip-sync](avatar-lipsync.md). The server sends no
timing data, so each part's words are fitted to that part's own audio.

## Settings

- App Settings → Voice → "Default Text-to-Speech provider" lists the custom
  voice server where it is offered. It has no model choice and no credential
  fields; configuration belongs to the operator's environment.
- The provider never streams text chunks, because the server pushes finalized
  audio.
- Behavior → Voices offers the provider as the Anima's TTS where it is
  offered. With it chosen, a select lists the configured voices; choosing one
  saves `speech.custom_tts.voice`. An unknown saved name shows, and speaks,
  the configured default voice.
- Setup and Anima creation do not offer the provider.
- Exporting a custom-voiced Anima, like a Gemini-voiced one, includes no voice
  binding or provider name.

## Errors

A failure arrives as one `tts.error` with a `code`; the reply text and
`run.completed` still arrive. The browser shows the "Text-to-speech
unavailable" notice with the frame's `error` text and ends speech for that
reply. No other provider takes over: there is no fallback voice, so a reply is
never spoken with a different voice.

| `code`                         | Meaning                                                                        |
| ------------------------------ | ------------------------------------------------------------------------------ |
| `custom_tts_not_configured`    | The server environment is incomplete; the text names the variables to set.    |
| `custom_tts_stream_setup_failed` | Preparing a speech segment failed; the notice gives no detail.               |
| `custom_tts_stream_failed`     | The request failed or the audio was outside the contract; the text names at most the HTTP status. |

A browser without Web Audio shows the shared "Web Audio API is not supported"
reason instead of listing the provider as usable.

## Operations

The server is the operator's: Animama neither hosts it, verifies it, nor keeps
it alive. An unreachable server means no audio for that reply, with the
discreet notice above. Sessions on a hosted free GPU are typically bounded
(hours); a stable tunnel domain avoids reconfiguring Animama on reconnect. See
the backend's
[HTTP contract](../../backend/integrations/voice-and-speech.md#http-contract)
for what the server must answer.
