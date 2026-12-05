# Custom voice server TTS as a finalized voice (`custom_tts`)

Status: Agreed (owner, 2026-12-05, plan-mode approval of this spec and its
ExecPlan). Publication of the owning GitHub issue is deferred by the owner
until the implementation is functional (2026-12-05, D6); this file is the
authoritative spec until publication.

Authoritative source: this document, pre-publication. Once published, the
owning parent issue becomes authoritative and this file becomes its snapshot.

## Problem and intended users

Voice is limited to ElevenLabs and Gemini in the cloud and to on-device
voices locally. An installation owner who has trained their own speech models
— for example self-trained voice finetunes served from a remote GPU the owner
controls — cannot use them as an Anima's voice. The owner's own machine may
have no GPU, so inference has to happen on the remote host, not locally.

This change serves the local installation owner. It adds `custom_tts` as a
selectable voice provider: a self-hosted HTTP speech server that the operator
configures through environment variables, with per-sentence synthesis
streamed through the existing finalized-speech pipeline (the same path
Gemini uses today).

## Goals, scope and non-goals

Include:

- A generic HTTP contract, documented in this repository, between Animama
  and any operator-run speech server: bearer-token authenticated
  `POST /v1/tts` and `GET /health`, with a minimal reference server suitable
  for local testing without a GPU.
- `custom_tts` as a selectable voice provider, offered only when the operator
  has configured a server URL, a token and a voice list.
- A static voice list from environment configuration, with the voice chosen
  per Anima.
- Per-sentence synthesis during the chat stream, played through the existing
  finalized playback path with lip-sync.
- Clean failure behaviour: an unavailable or failed server never breaks the
  chat; the reply still shows and a voice error is visible. There is no
  fallback voice.

Exclude:

- Animama hosting or packaging any speech model, or downloading model
  assets: the server is the operator's and nothing about it is verified or
  stored offline.
- Runtime-editable server URL, token or voice list: environment
  configuration only, changed by restarting the stack.
- A live voice list fetched from the server's `/health` (deferred; the list
  is static per environment).
- Voice samples in the picker and caching of repeated sentences.
- Any specific server implementation inside this repository. The operator's
  own server (for example an F5-TTS notebook on a hosted GPU) lives outside
  this repository and outside this record.

## Required behavior

### R1 — Provider and dispatch

- `custom_tts` is an accepted TTS provider in chat dispatch, beside `browser`,
  `pocket_tts`, `elevenlabs` and `gemini`, with no `model_id`: a request that
  names one is rejected like any other provider/model mismatch.
- Requests use sentence chunking on the finalized path.
- The speech-tag policy for this provider is drop: speech tags are removed
  from the text sent to the server (a plain-text model reads them as words),
  and no tag section is added to the model prompt for a turn using it.

### R2 — Operator configuration and capability

- The provider is configured only through the server environment:

  - `ANIMAMA_CUSTOM_TTS_URL` — the server base URL;
  - `ANIMAMA_CUSTOM_TTS_TOKEN` — the bearer token (owner-only secrets file);
  - `ANIMAMA_CUSTOM_TTS_VOICES` — a CSV of voice ids;
  - `ANIMAMA_CUSTOM_TTS_DEFAULT_VOICE` — optional; the first voice when unset;
  - `ANIMAMA_CUSTOM_TTS_TIMEOUT_SECONDS` — optional; default 60;
  - `ANIMAMA_CUSTOM_TTS_MAX_IN_FLIGHT` — optional; default 2.

- The `custom_tts` runtime capability (`voices`, `default_voice`) is reported
  only when URL, token and a non-empty voice list are all configured. Without
  the capability the frontend does not offer the provider, and a request that
  still names it produces no speech and does not break the chat.
- The token goes only to the configured server; it is never logged, never
  persisted outside the environment or the owner-only secrets file, and
  never reaches the browser.

### R3 — Synthesis and playback

- Each sentence batch is POSTed to `POST /v1/tts` with the bearer token and a
  body `{"text": str, "voice": str, "language_code": str|null}`; the server
  contract caps `text` at 2000 characters and answers `200 audio/wav`
  (mono, 16-bit, 24 kHz). Animama validates the WAV before use.
- Valid audio is re-framed into `tts.audio` SSE frames (base64 PCM16, 24 kHz)
  exactly like the Gemini path, with one `tts.done` or `tts.error` per run.
- The Anima's voice is read from its `speech.custom_tts.voice` preference and
  validated against the configured list; an unknown or missing value falls
  back to the configured default voice.
- Audio is ephemeral: nothing is persisted, and there is no schema change.

### R4 — Failure behaviour

- The client follows the repository's no-retry policy: one attempt per batch.
- A refused token (HTTP 401), an unknown voice (404), a busy or loading
  server (503), a timeout, or an invalid WAV maps to a provider error with a
  safe message that names at most the HTTP status — never the request text,
  the token or the URL.
- Failures never break the chat: the reply text still streams and completes,
  and a voice error is visible in the client.

### R5 — Security of the outbound call

- The configured URL must be https, except http on loopback hosts for local
  testing; redirects are refused (the client never follows them, including
  cross-origin redirects).
- The response is size-capped (about 16 MB) and each request uses the
  configured timeout.

### R6 — Client and settings

- The provider appears in the voice settings and per Anima only when the
  runtime capability is present; it is never chosen automatically.
- The client plays `custom_tts` audio through the finalized server-audio path
  with lip-sync, exactly as it plays Gemini audio.
- The docs disclose the privacy property: enabling this provider sends the
  reply text out of the machine to the configured server. It is off by
  default.

## Constraints

- **No new dependencies:** the HTTP client is `httpx` (already a dependency);
  WAV validation uses the stdlib `wave` module.
- **Layering:** shared code (`app/`, `domain/`, `product_http/`) never
  imports `server/`; the service closes over the environment configuration
  in the `server` layer, and shared code receives voices through the port
  object and validated contract values.
- **Generated client:** the OpenAPI client is regenerated offline with
  `pnpm openapi-ts` and never hand-edited.
- **Hosted composition unchanged:** a hosted composition reports no
  `custom_tts` capability and supplies no port.
- **No model asset:** `reset.sh` verifies nothing for this provider; it is
  operator configuration, not a downloadable asset.
- **No database change:** per-Anima voice choice lives in the existing
  preferences JSON.

## Acceptance criteria

- [ ] A chat request that asks for `custom_tts` against a working contract
      server streams `tts.audio`/`tts.done` frames in the Anima's configured
      voice, in frame order, and the client plays them with lip-sync.
      Evidence: backend route tests against a fake contract server; frontend
      playback tests.
- [ ] 401, 404, 503, a timeout and an invalid WAV each produce a single safe
      `tts.error` (status-only text) with the reply still complete.
      Evidence: service tests.
- [ ] Unconfigured (URL, token or voices missing) reports no capability; the
      client does not offer the provider; a direct request produces no speech
      without breaking the chat. Evidence: capability tests; route test.
- [ ] The voice falls back to the configured default when the stored
      preference is unknown. Evidence: service test.
- [ ] The provider is offered in settings and per Anima only with the
      capability and never automatically; the per-Anima picker lists the
      configured voices and saves `speech.custom_tts.voice`. Evidence: UI
      tests.
- [ ] The outbound call is https-only off loopback, follows no redirects,
      caps the response, uses one attempt, and never leaks the token, the
      request text or the URL into frames, logs or responses. Evidence:
      client and error-text tests.
- [ ] The voice docs and the HTTP contract (with the minimal reference
      server) are published in the repository. Evidence: docs review.
- [ ] The owner hears their Anima speak through their own server. Evidence:
      owner listening check, recorded as a PR gate at publication.

## Open questions and decisions

Agreed with the owner, 2026-12-05 (plan mode):

- **D1 (remote inference):** the owner's machine may be CPU-only; inference
  happens on the owner's remote GPU server, never locally.
- **D2 (no fallback):** an unavailable server means no audio plus a discreet
  notice; there is no fallback to another voice or provider.
- **D3 (multi-voice, static list):** the server may expose several voices;
  the list is static per environment, not fetched live from `/health`.
- **D4 (languages):** the request body carries a `language_code` hint; the
  owner's use case is Japanese and English speech.
- **D5 (config, not UI):** URL, token and voices are environment
  configuration; the token lives in the owner-only secrets file. Runtime
  editing is out of scope.
- **D6 (publication deferred):** the owner deferred issue/PR publication
  until the implementation is functional (2026-12-05); the local spec and
  ExecPlan are the agreed record until then.

## Spec

This document before publication; the owning issue once it is published.

## ExecPlan

[custom-tts-execplan.md](custom-tts-execplan.md).

## Delivery links

Publication of the parent issue and the PR is deferred (D6); this section
carries them when the work is published.
