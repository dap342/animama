# Custom voice server TTS execution plan

Status: Authorized by the owner's plan approval on 2026-12-05. In progress.
GitHub publication (issue, push, PR) is deferred by the owner until the
implementation is functional (spec D6); this plan tracks the work locally on
the task branch.

Source agreement: [spec](custom-tts-spec.md), agreed by the owner on
2026-12-05 in plan mode (D1–D6).

Authorized scope: phases 1–3 and the final integration review. Explicit
gates:

- **Owner listening check** with the owner's own server — recorded as a PR
  gate at publication, not held by implementation.
- **Manual E2E** on a task stack with the documented reference server before
  the final candidate.

Exact-candidate merge approval stays separate (and deferred with
publication).

Starting source: `c9a7b2d3` on branch `feat/custom-tts-server-provider`,
worktree `../animama-worktrees/custom-tts` (created from `origin/main`).

## Purpose and context

After this plan, an installation owner who runs their own speech server can
configure it through environment variables, choose `custom_tts` as the
Anima's voice provider, and pick one of the configured voices per Anima. The
backend synthesizes each sentence batch during the chat SSE stream by
calling the operator's server, and pushes `tts.audio` frames through the
existing finalized-speech pipeline, exactly as it does for Gemini. The client
plays them with lip-sync. An unavailable or failed server produces a visible
voice error and never breaks the chat, with no fallback voice.

The server itself is the operator's. This repository documents the HTTP
contract and a minimal reference server for local testing; no model, key or
server code ships with Animama.

Ownership and boundaries:

- **Backend** (`src/backend/animama/`): contracts and validation, the
  environment configuration, the outbound HTTP client, the finalized-speech
  service implementing the existing `FinalizedSpeechPort`, the provider seam
  in the finalized TTS bootstrap, and composition gating.
- **Frontend** (`src/frontend/`): the generated client, provider options and
  dispatch, playback wiring, the settings tab and the per-Anima voice picker,
  and i18n.
- **Docs**: the provider contract with a reference server, the runtime doc,
  and voice/provider list updates.
- **Rules:** no internal retries for provider calls; safe, status-only error
  text; secrets stay server-side; shared code never imports `server/`; the
  generated client is regenerated offline, never hand-edited.

## Progress

- [x] Phase 1: backend provider, service and contracts. Done 2026-12-05;
      review passed (4 optional findings fixed, recheck passed); commit
      `cba9ce45`.
- [x] Phase 2: generated client, frontend wiring, settings UI and i18n.
      Done 2026-12-05; checks recorded below; review passed 2026-12-06
      (no required findings; F1 and F2 fixed, F3 rejected; recheck passed);
      commit `7ab9b1f1`.
- [x] Phase 3: documentation. Done 2026-12-05; a light docs-only phase,
      covered by the final integration review instead of its own review;
      commit `6428c35c`.
- [x] Final integration review. Passed 2026-12-06: pass on the code
      integration (no required code findings); the required docs finding and
      two optional ones fixed in repair round 1, verified by the coordinator
      under the trivial-repair rule; manual E2E passed on the task stack
      (recorded below). Remaining: the full pre-push suite on the final
      candidate, and the owner listening check at publication.

## Surprises & Discoveries

Planning, 2026-12-05. Code was read at `1abeb548`; `main` later moved to
`c9a7b2d3` (Linux desktop packaging and README docs) with **no `src/backend`
changes**, so every backend touch point below is unchanged. In the frontend
only `ApplicationSettingsModal.tsx` (settings-menu work) moved; it is
re-read in Phase 2.

- **The finalized flow is already provider-shaped.**
  `product_http/chat/tts.py` (`FinalizedTtsStreamBootstrap`, batching,
  silence insertion, queueing, cancellation, frame ordering) is shared, and
  `product_http/chat/sse_events.py`'s `format_tts_audio/done/error_event`
  already take `provider` as a parameter. The single-provider assumption
  lives in the module constants (`_FINALIZED_PROVIDER`, `_FINALIZED_LABEL`,
  the setup-failed code; lines 68–76), in `start_if_requested`'s hardwired
  `gemini_speech` port (lines 392–420), in the `model_id is None` inactive
  marker (lines 423/432), in `anima_gemini_voice` (line 131), in
  `ProviderSpeechText("gemini")` (line 508) and in `_SERVER_SPOKEN_PROVIDERS`
  (line 72).
- **The Gemini service is the template.**
  `server/gemini_tts_service.py` implements `FinalizedSpeechPort`
  (`product_http/ports.py:265`) with `prepare_finalized`/`stream_finalized`,
  a process semaphore, `_safe_error_text` (status-only) and `ProductRefusal`
  for a missing key. `server/finalized_speech.py` exposes
  `pop_pcm_audio_frame` for re-framing.
- **Per-Anima storage is already free-form.**
  `PyAnimaSettingsUpdate.preferences` is `dict[str, Any]` JSON; the Gemini
  voice lives at `speech.gemini.voice`. `speech.custom_tts.voice` needs no
  settings-contract change and no migration.
- **Capabilities gate the offer.**
  `app/contracts/runtime_capabilities.py` carries `gemini_tts:
  GeminiTtsCapability | None` (line 119) and
  `server/runtime_capabilities.py` sets it at line 81;
  `app/contracts/gemini.py` is the pattern for the new
  `app/contracts/custom_tts.py` (capability, error codes with safe messages,
  voice-or-default resolution taking the configured list as an argument).
- **Speech tags need a drop policy.**
  `domain/audio_tags.py` types `SpeechTagProvider = Literal["gemini",
  "elevenlabs"]` (line ~255–328) with per-provider `_accepted` policies;
  `app/chat/speech_tags.py::speech_tag_provider` returns `None` for Pocket
  and browser. A plain-text custom model reads tags as words, so
  `custom_tts` gets a drop policy and no prompt section.
- **The frontend has the exact pattern to mirror.**
  `web/src/lib/speech/tts-provider.ts` (provider set, Web Audio support
  check, capability-gated offers, explicit-only resolution),
  `web/src/lib/chat/gemini-chat-tts-dispatch.ts` (dispatch builder),
  `web/src/hooks/useTtsPlayback.ts` (`isFinalizedServerProvider` line 246,
  `finalizedServerSpeechText` line 99, `finalizedProviderRef` line 336),
  `web/src/hooks/useFinalizedTtsRuntime.ts` (`provider: "gemini"` hardcoded
  in `emitSpeechPcm`, lines 312/319),
  `web/src/ui/main/chat/useChatSession.ts` (`geminiTtsOffered` ~325,
  `finalizedServerAudio` ~417), and `VoiceLoadoutSection.tsx` for the
  per-Anima picker.
- **Sample rate matches.** The finalized client path is PCM16 24 kHz
  (`FINALIZED_SAMPLE_RATE = 24000`); a server returning 24 kHz WAV needs no
  client-side resampling.

## Decision Log

Spec decisions D1–D6 are in the [spec](custom-tts-spec.md#open-questions-and-decisions).
Planning decisions:

- **P1 (identifiers).** Provider `custom_tts`; capability field `custom_tts`
  (`CustomTtsCapability{voices: list[str], default_voice: str}`); per-Anima
  voice at `speech.custom_tts.voice`; error codes
  `custom_tts_not_configured`, `custom_tts_stream_setup_failed`,
  `custom_tts_stream_failed`; environment names as in spec R2.
- **P2 (provider seam).** Replace the single-provider constants in
  `product_http/chat/tts.py` with a per-provider
  `FinalizedTtsProviderSpec` (id, label, error codes, speech-tag policy,
  port, voice resolver). `start_if_requested` selects the spec by
  `tts_options.provider` (gemini → `services.gemini_speech`, custom_tts →
  `services.custom_speech`), and the bootstrap's active marker is decoupled
  from `model_id` (which Gemini uses and custom_tts does not). Batching,
  silence, queueing, cancellation and frame ordering stay shared.
- **P3 (speech tags).** `custom_tts` joins `SpeechTagProvider` with a
  drop policy (`_accepted` always `None`), and `speech_tag_provider` maps it
  to `None` (no tag prompt section), consistent with drop.
- **P4 (HTTP client).** `adapters/voice/custom_tts_client.py` mirrors
  `gemini_client.py`'s discipline with `httpx.AsyncClient`: origin validated
  at construction (https required; http allowed only for loopback hosts),
  `follow_redirects=False` plus the shared cross-origin redirect refusal,
  explicit `Authorization: Bearer`, the configured timeout, one attempt (no
  internal retries), and a ~16 MB response cap.
- **P5 (service).** `server/custom_tts_service.py` implements
  `FinalizedSpeechPort` as `LocalCustomTtsSpeech` with
  `CustomFinalizedSpeech` (run_id, voice_id, model_id `"custom"`, text,
  output_format `"pcm_24000"`). `prepare_finalized` refuses with
  `ProductRefusal` (503, `custom_tts_not_configured`) when the environment is
  incomplete; `stream_finalized` POSTs, validates the WAV with stdlib
  `wave` (mono, 16-bit, 24 kHz), re-frames with `pop_pcm_audio_frame`, and
  emits audio/done/error payloads. A process semaphore bounds in-flight
  requests; `_safe_error_text` stays status-only. The service closes over
  the environment configuration (server layer); shared code receives voices
  through the port object and contract values.
- **P6 (voices).** The voice list is parsed once from
  `ANIMAMA_CUSTOM_TTS_VOICES`; the default is
  `ANIMAMA_CUSTOM_TTS_DEFAULT_VOICE` when it names a listed voice, else the
  first. `custom_voice_or_default` validates against the list passed as an
  argument (shared code never reads server config). The capability is
  reported only when URL, token and voices are all present.
- **P7 (no model_id).** `custom_tts` dispatch carries no `model_id`; the
  existing provider/model validator and the options whitelist gain only the
  provider.
- **P8 (frontend).** Mirrors Gemini everywhere: Web Audio support check;
  capability-gated offer; explicit-only resolution (never automatic);
  `finalizedServerAudio` and `isFinalizedServerProvider` accept
  `custom_tts`; the playback runtime threads the run's provider instead of
  hard-coding `"gemini"`; the per-Anima picker is a simple select without
  samples; backend errors are verbalized by error code, not by rendering
  backend text.
- **P9 (docs).** The full HTTP contract plus a minimal (~30-line) FastAPI
  reference server for loopback testing live in
  `docs/backend/integrations/voice-and-speech.md`, so the contract stands
  alone without any private server implementation.
- **P10 (owner server).** The owner's own server implementation (notebook on
  a hosted GPU) is built outside this repository and this plan, without the
  SDLC record; only the generic contract intersects with Animama.

## Implementation orientation

Backend paths are under `src/backend/animama/`, tests under `tests/`.

- **Contracts:** `app/contracts/custom_tts.py` (new; mirror
  `app/contracts/gemini.py`); `app/contracts/dispatch.py:17` (provider
  `Literal`); `app/contracts/runtime_capabilities.py:119` (capability field);
  `app/chat/options.py` `_normalize_tts_options` (~line 192, provider
  whitelist).
- **Config:** `server/config.py` (`_env_text`/`_env_int` pattern).
- **Client:** `adapters/voice/custom_tts_client.py` (new; redirect refusal in
  `adapters/key_redirects.py::refuse_cross_origin_redirect_async`).
- **Service:** `server/custom_tts_service.py` (new; mirror
  `server/gemini_tts_service.py`); shared re-framing in
  `server/finalized_speech.py`.
- **Bootstrap:** `product_http/chat/tts.py` (lines 68–76, 131, 392–432, 508,
  719); `product_http/chat/stream.py:321–326` (pass the selected provider's
  port); `server/product_ports.py:176` (`LocalChatTurnServices.custom_speech`
  beside `gemini_speech`).
- **Tags:** `domain/audio_tags.py` (~255–328); `app/chat/speech_tags.py`.
- **Capabilities:** `server/runtime_capabilities.py:81`.
- **Tests to mirror:** `tests/test_gemini_tts.py` (service suite),
  `tests/test_anima_chat_sse.py` (finalized route cases),
  `tests/test_anima_chat_sse_transport.py` (loopback fake server pattern).
- **Frontend** (`src/frontend/`): `web/src/lib/settings/preferences.ts:42`
  (`TtsProviderPreference`); `web/src/lib/speech/tts-provider.ts`;
  `web/src/lib/chat/chat-tts-dispatch.ts` +
  `web/src/lib/chat/custom-chat-tts-dispatch.ts` (new);
  `web/src/ui/main/chat/useChatSession.ts` (~325, ~417);
  `web/src/hooks/useTtsPlayback.ts` (99, 246, 336);
  `web/src/hooks/useFinalizedTtsRuntime.ts` (312, 319);
  `web/src/ui/sidebar/ApplicationSettingsModal.tsx` (re-read at the new
  base; provider tab without credential fields);
  `web/src/ui/animas/VoiceLoadoutSection.tsx` (per-Anima picker);
  i18n `web/src/locales/{en,ja,ko,zh-Hans,zh-Hant}/voice.json` and
  `src/frontend/i18n/terms.json`.
- **Tests to mirror (frontend):** `web/src/lib/speech/tts-provider.test.ts`,
  `web/src/lib/chat/chat-tts-dispatch.test.ts`,
  `web/src/hooks/useTtsPlayback.test.tsx`,
  `web/src/hooks/useFinalizedTtsRuntime.test.tsx`;
  new `custom-chat-tts-dispatch.test.ts`.

## Setup and execution rules

1. Workspace is done (2026-12-05): worktree
   `../animama-worktrees/custom-tts`, branch
   `feat/custom-tts-server-provider`, from `origin/main` at `c9a7b2d3`. The
   parent issue is deferred (D6): when publication happens, create it from
   the spec with the parent form's content contract, then update this plan
   and the snapshot with the issue URL.
2. Nothing is pushed to GitHub until the owner asks (D6). Phase commits stay
   local on the task branch.
3. Work test-first. Offline tests use a fake contract server
   (`httpx.MockTransport` or a loopback server) — never the network and never
   the owner's real server or token.
4. Before each phase commit: the phase's checks and a bounded code review
   (one full review, at most two repair rounds). Commit as
   `<type>(voice)[p#]: <summary>`, with the phase's plan records in the same
   commit.
5. High-risk change (shared contracts, API surface, generated clients):
   the full pre-push suite runs once on the final candidate through the
   heavy-job wrapper (`python3 scripts/heavy-slot.py -- make check-test`),
   plus the frontend suites (`pnpm verify`, `pnpm prettier:check`,
   `pnpm i18n:check`) when `src/frontend` changed.
6. Manual E2E before the final candidate: a named task stack
   (`./reset.sh --name customtts --base-port 8200`) with a loopback instance
   of the documented reference server; chat and confirm audible replies.
   The owner's real listening check is the PR gate at publication.
7. No `pnpm e2e:test` full run: no content-package or import changes.

## Phased implementation

### Phase 1: backend provider, service and contracts

Requirements: R1–R5 (backend halves). Decisions: P1–P7.

Outcome: a chat request that asks for `custom_tts` against a contract server
streams `tts.audio`/`tts.done` frames in the Anima's configured voice, and
fails cleanly without breaking the chat; the capability appears only when
configured; the generated client reflects the new contract.

1. **Contracts.** `app/contracts/custom_tts.py`: `CustomTtsCapability`,
  `custom_tts_capability()`, the error codes with safe (status-only)
  messages, and `custom_voice_or_default` validating against a list passed
  as an argument. Add `custom_tts` to `app/contracts/dispatch.py`'s provider
  `Literal` and to `_normalize_tts_options`' whitelist
  (`app/chat/options.py`); no `model_id` (P7).
2. **Environment.** `server/config.py`: the six `ANIMAMA_CUSTOM_TTS_*`
  settings with the P1 names and defaults; voices parsed as a CSV list.
3. **Capability.** `app/contracts/runtime_capabilities.py` gains
  `custom_tts: CustomTtsCapability | None = None`;
  `server/runtime_capabilities.py` reports it only with URL, token and a
  non-empty voice list.
4. **Client.** `adapters/voice/custom_tts_client.py` (P4): one POST per
  batch, health never required at runtime; loopback http allowed, https
  otherwise; redirects refused; response capped; timeout configured.
5. **Service.** `server/custom_tts_service.py` (P5): the port
  implementation, WAV validation (mono/16-bit/24 kHz via stdlib `wave`),
  re-framing through `pop_pcm_audio_frame`, the in-flight semaphore, and
  status-only errors. Wire `LocalChatTurnServices.custom_speech`
  (`server/product_ports.py`).
6. **Provider seam.** Generalize `product_http/chat/tts.py` (P2):
  `FinalizedTtsProviderSpec`; `start_if_requested` selects the port by
  provider; active marker decoupled from `model_id`; `_SERVER_SPOKEN_PROVIDERS`
  gains `custom_tts`; `anima_custom_voice()` reads
  `speech.custom_tts.voice`; the speech-text policy comes from the spec.
  Pass the selected provider's port in `product_http/chat/stream.py`.
7. **Tags.** `domain/audio_tags.py`: `custom_tts` with the drop policy;
  `app/chat/speech_tags.py`: `speech_tag_provider` → `None` for it.
8. **Client regeneration.** `pnpm openapi-ts` offline; type fallout fixed
  for `pnpm check`.

Tests: `tests/test_custom_tts.py` (mirror `test_gemini_tts.py`): capability
present only configured; contracts and options validation; voice fallback;
prepare refusal when unconfigured; stream success → audio/done frames in
order; 401/404/503/timeout → single safe `tts.error`; invalid WAV rejected;
no-port → no speech; token never in logs, frames or errors. Route cases in
`tests/test_anima_chat_sse.py`: a spoken reply with `custom_tts` (frames in
order, `run.completed` last), a provider failure (one `tts.error`, reply
kept), no capability/port (no frames, reply kept).

Checks: focused tests, `uv run ruff check`, `make format-check`,
`uv run --no-sync python scripts/repository-boundary/check-python-imports.py`,
`pnpm openapi-ts:check` after regeneration.

Completion: tests pass; review leaves no blocker.

Phase record: branch `feat/custom-tts-server-provider`, starting source
`c9a7b2d3`; GitHub publication deferred (D6).

Results (2026-12-05, working tree, pre-commit):

- **Implementation:** `app/contracts/custom_tts.py` (capability, codes, safe
  messages, voice-or-default); `custom_tts` in the dispatch `Literal` and
  the options whitelist (no `model_id`: any one is rejected and dropped);
  `RuntimeCapabilities.custom_tts` reported only with URL+token+voices
  (`server/runtime_capabilities.py`); the six `ANIMAMA_CUSTOM_TTS_*`
  settings in `server/config.py` (CSV voice parsing, positive-limit
  validation, token excluded from `repr`); `adapters/voice/custom_tts_client.py`
  (one attempt, https-or-loopback-http origin, redirects never followed plus
  the shared cross-origin refusal, 16 MB cap, status-only errors);
  `server/custom_tts_service.py` (`CustomFinalizedSpeech`, the port with
  `ProductRefusal` 503 when unconfigured, WAV validation via stdlib `wave`
  mono/16-bit/24 kHz, 0.2 s frame slicing, process semaphore, status-only
  `_safe_error_text`, no token/text in logs); `product_http/chat/tts.py`
  generalized to `FinalizedTtsProviderSpec` (gemini and custom_tts specs;
  active marker decoupled from `model_id`; `anima_custom_voice` reads
  `speech.custom_tts.voice`; `_SERVER_SPOKEN_PROVIDERS` gains `custom_tts`);
  `custom_speech` on `ChatTurnServices`/`LocalChatTurnServices` and the
  stream call; `SpeechTagProvider` gains `custom_tts` with a drop policy
  (prompt section stays the no-tags one, shared `speech_tag_provider`
  already returns `None` for it); Compose passes the new environment
  through; the generated client is regenerated offline.
- **Tests:** `tests/test_custom_tts.py` (41): contracts and options,
  capability defaults/fallback, environment parsing and limit refusals,
  capability only when configured (token absent from the response),
  base-url scheme rules, one bearer POST with the exact body, path-prefix
  tunnels, non-200 status-only errors, redirects never followed and
  cross-origin redirects refused, oversize refusal, network/timeout
  propagation, prepare refusal + voice fallback, request re-framing and
  trailing frames, HTTP error texts per status, timeout/oversize/setup
  texts, log secrecy, WAV contract rejection, tag dropping, in-flight cap,
  the not-configured message. Route cases in `tests/test_anima_chat_sse.py`:
  sentence streaming with the stored voice and language, unconfigured
  refusal with the reply kept, no-port drop, provider failure with the
  reply kept (129 in the file, including every Gemini and ElevenLabs
  regression case). Fakes: `custom_speech` on the test doubles; a
  configured-server monkeypatch for route tests (the test environment
  configures none).
- **Checks** (all on this working tree): `uv run pytest tests/test_custom_tts.py
  tests/test_anima_chat_sse.py` 170 passed; focused neighbours
  (`test_gemini_tts`, `test_audio_tags`, `test_chat_sse_golden`,
  `test_main_structured_response`, `test_conversation_language`,
  `test_product_http_chat_turns`) 292 passed;
  `test_product_http_ports` + `test_product_http_chat_turns` 51 passed;
  `uv run ruff check` clean; `make format-check` clean (after formatting my
  three files); `make mypy` Success (979 files);
  `check-python-imports.py` 0 forbidden edges; `pnpm openapi-ts` +
  `pnpm check` (with `NODE_OPTIONS=--max-old-space-size=8192`; the plain
  run crashed with SIGABRT under this machine's default heap) exit 0,
  including i18n key extraction.
- **Not run this phase:** the full `make check-test` suite (once, on the
  final candidate via `heavy-slot.py`); frontend vitest (phase 2); manual
  E2E (final); the owner's real listening check (publication gate).

#### Code Review #1 Findings

Independent reviewer (analysis) plus an independent checks rerun, both over
the uncommitted working tree. Checks: 7/7 pass on their own runs (438 focused
tests in one pass, ruff, format, boundary 0 edges, mypy 979 files,
`openapi-ts:check` SDK current, `pnpm check` exit 0; the reviewer could not
resolve `pnpm` from its shell and relied on shape inspection plus the
implementer's recorded run for the generated client). **Result: pass, no
blocking findings.** Verified in depth: token secrecy end to end (config
`repr=False`, capability JSON, frames, log extras through the logger
adapter, conftest scrub), Gemini/ElevenLabs regressions frame by frame, the
layering audit of every touched file, capability gating, WAV and cap
behavior, redirect and origin rules.

- **P1-R1-F1 (optional):** `_shared_client`'s docstring claimed httpx closes
  a dropped client on garbage collection; no such mechanism exists.
- **P1-R1-F2 (optional):** the `"custom"` frame model id was duplicated
  between the shared bootstrap spec and the server service; nothing tied
  them.
- **P1-R1-F3 (optional):** a base URL with a query or fragment validated but
  silently corrupted every request path, failing each synthesis with a
  confusing generic status.
- **P1-R1-F4 (optional):** a disallowed scheme (http off loopback) was
  offered as a capability and then failed every batch invisibly — the
  static, safe ValueError message never reached the browser or the log.

#### Code Review #1 Revisions

All four accepted and fixed (they are cheap and improve operator
diagnosability):

- **F1 (fixed):** the docstring now says the configuration is process-static
  and a replaced client is never used again; it makes no GC claim.
- **F2 (fixed):** `CUSTOM_TTS_MODEL_ID` lives in
  `app/contracts/custom_tts.py`; the bootstrap spec and the service both
  import it.
- **F3 (fixed):** `validate_custom_tts_base_url` rejects a query or fragment
  with `CustomTtsInvalidBaseUrlError` ("...must carry no query or fragment");
  the validation test covers both.
- **F4 (fixed):** `CustomTtsInvalidBaseUrlError` (the client's static,
  secret-free messages) is caught explicitly: the browser sees "The
  configured custom voice server URL is not allowed (https, or http on a
  loopback host)." and the service log records the static reason (as a
  `reason` extra — `message` is overwritten by the logging formatter). A
  service test drives a disallowed scheme through the real client and pins
  both texts and the URL's absence from payloads and log records. Capability
  gating stays intent-based (URL+token+voices), per spec R2, so a broken URL
  shows a precise error rather than silently switching voices.
- Also reordered `ProviderSpeechText._accepted` so the custom_tts drop check
  runs before the neutral-tag lookup (the reviewer noted the dead local).

Verification: `tests/test_custom_tts.py` 42 passed (new invalid-origin case
and extended base-URL rejections), `tests/test_anima_chat_sse.py` 129 and
`tests/test_audio_tags.py` pass; ruff and format clean; `make mypy` Success
(979 files).

Repair budget: one of two rounds used (targeted recheck follows).

#### Code Review #1 Recheck (repair round 1)

Same reviewer, targeted recheck on tree `13be930e4530a33c98a513343f95adcd4c3551af`.
**Result: pass — all four revisions resolve their findings, no regressions,
no new findings.** It confirmed: the docstring matches actual behavior; the
model id has a single shared source (contract, re-exported by the service);
the query/fragment raise happens before the client cache assignment, so a
misconfigured URL cannot poison the shared client; the `reason` log kwarg is
dropped for other failures (the adapter skips `None`) and `message` was
correctly avoided (reserved by logging); the unmocked-client test pins all
three secrecy claims; the tag reorder touches nothing else. Its own runs on
the tree: 303 focused tests pass, ruff clean, boundary 0 edges. Phase 1 is
review-complete; the phase commit follows.

### Phase 2: generated client, frontend wiring, settings UI and i18n

Requirements: R6; R3's playback half. Decisions: P8.

Outcome: the owner can select `custom_tts` in App Settings (only with the
capability), pick the per-Anima voice, and hear replies with lip-sync; an
unavailable server shows the voice-unavailable notice with the reply intact.

1. `TtsProviderPreference` gains `custom_tts`; `tts-provider.ts` gains the
   provider set entry, `isCustomTtsSupported` (Web Audio only),
   capability-gated offer and explicit-only resolution.
2. `custom-chat-tts-dispatch.ts` (mirror of the Gemini builder): `{enabled:
   true, provider: "custom_tts", transport: "auto", language_code: null,
   model_id: null, finalized_chunking: "sentence"}`; router case in
   `chat-tts-dispatch.ts`.
3. `useChatSession.ts`: `customTtsOffered`; `finalizedServerAudio` accepts
   `custom_tts`.
4. `useTtsPlayback.ts`: `isFinalizedServerProvider` accepts `custom_tts`;
   the finalized speech-text policy for it drops tags (the TS mirror of the
   backend policy).
5. `useFinalizedTtsRuntime.ts`: thread the run's provider through
   `emitSpeechPcm` instead of hard-coding `"gemini"`.
6. UI: a provider tab in `ApplicationSettingsModal` (description only, no
   credential fields — configuration is environmental) and a per-Anima
   voice select in `VoiceLoadoutSection` fed by
   `capabilities.custom_tts.voices`, saved at `speech.custom_tts.voice`.
7. i18n: `voice.json` in all five locales plus `terms.json`; backend errors
   are verbalized by error code, never by rendering backend text.

Tests: provider options with and without the capability; dispatch payload;
playback start/duration/end signals for `custom_tts`; the dispatch builder
(new `custom-chat-tts-dispatch.test.ts`); voice select saving and reloading;
error notice with the reply intact; Gemini and ElevenLabs cases unchanged.

Checks: `pnpm check`, `pnpm web:lint`, focused vitest, `pnpm i18n:check`,
`pnpm prettier:check`; a visual check of the settings tab and the voice
section at desktop size on the task stack.

Completion: checks pass; visual check matches existing styling; review
leaves no blocker.

Phase record: starting source `cba9ce45` (plus the regenerated client already
committed there); GitHub publication deferred (D6).

Results (2026-12-05, working tree):

- **Wiring:** `TtsProviderPreference` and `TTS_PROVIDERS` gain `custom_tts`;
  `TtsProviderOffers.customTts`; `isCustomTtsSupported` (Web Audio only, shared
  with Gemini's check); capability-gated option in `getTtsProviderOptions`;
  explicit-only resolution (never automatic, and excluded from the automatic
  fallback alongside Gemini). `SpeechPcmProvider` (the lip-sync tap) and the
  capture-file provider list gain `custom_tts`. `chatTtsDispatchOptions` gains
  the case, delegating to the new `buildCustomChatTtsDispatchOptions` (no
  model id). `useChatSession` passes `customTtsOffered`, includes the provider
  in `finalizedServerAudio` and the viseme provider set;
  `ChatSpeechPolicy.provider` (product-ui `session-bindings.ts`) widens to the
  provider union. `useTtsPlayback` accepts the provider in
  `finalizedServerSpeechText` (custom drops every tag — the TS mirror
  `createProviderSpeechText("custom_tts")` of the backend policy), treats
  custom runs as server-pushed, offers resolution with both offers, and
  prepares the finalized runtime with the run's provider.
  `useFinalizedTtsRuntime` threads the run's provider into its PCM tap events
  (no more hard-coded `"gemini"`); `prepareRun(runId, provider)` names it and
  later calls reuse the runtime. The composer's speech-engine line and both
  settings-modal offer sites include the capability. `VoiceLoadoutSection`
  offers the provider as the Anima's TTS, lists the configured voices in a
  simple select (saved at `speech.custom_tts.voice`, unknown names fall back
  to the configured default) and gates the provider choice on the capability.
- **i18n:** `providers.tts.customVoice` (label, description) in
  `voice.json` and `voices.customVoice` (name, sectionLabel, listLabel, note,
  saved, saveFailed) in `animas.json`, all five locales (en, ja, ko, zh-Hans,
  zh-Hant); the i18n extractor's canonical ordering applied via
  `pnpm i18n:extract` and `resources.d.ts` regenerated. Review revision F1
  adds `tts.warnings.customVoiceUnsupported` and
  `tts.warnings.customVoiceMissingAnima` in `app.json`, same five locales.
- **Tests:** new `custom-chat-tts-dispatch.test.ts` (payload shape);
  `chat-tts-dispatch.test.ts` covers the case; `tts-provider.test.ts` gains a
  "Custom voice server" suite (offer gating, Web Audio requirement,
  explicit-only resolution); `useTtsPlayback.test.tsx` gains a
  "playing custom voice-server audio" suite (pushed audio with tag dropping
  asserted through `onSpeechText`, provider in audio signals, no preparation
  without the offer) and its resolver mock covers the custom offer;
  `useFinalizedTtsRuntime.test.tsx` asserts the tap events name the run's
  provider; new `VoiceLoadoutSection.custom.test.tsx` (voices listed, unknown
  saved name falls back, saves `speech.custom_tts.voice`, no offer without
  the capability). Review revision F2 extends the shared audio-tag fixture
  with `custom_tts` golden rows asserted by both sides (backend 132 cases,
  frontend consumer included in the 134-case rerun).
- **Checks** (this working tree): `pnpm check` exit 0 (with
  `NODE_OPTIONS=--max-old-space-size=8192`); `pnpm web:lint` exit 0;
  `pnpm prettier:check` clean after formatting three files;
  `pnpm i18n:check` clean; targeted vitest over the touched areas
  (`src/lib/chat`, `src/lib/speech`, playback + finalized-runtime hooks,
  `src/ui/animas`, `src/ui/sidebar`, `src/lib/lipsync`): 853 passed.
- **Environmental limits (verified on the clean tree, not this change):** the
  full `pnpm web:test` (2026-12-06, 748 files, 7110 passed) fails 32 cases
  in exactly four files, all with the same root cause — happy-dom gets no
  `window.localStorage` under this machine's Node 26 ("--localstorage-file
  was not provided"): `useDesktopShortcutPermission.test.tsx`,
  `useDesktopVoiceShortcuts.test.tsx`,
  `src/ui/action-editor/ActionEditorPage.draft.test.tsx` and
  `src/ui/content-creator/useCreatorSave.hook.test.tsx` (`useDesktopPipShortcut`
  passes). The same four files fail with the same 32 cases on the stashed
  clean tree at the same revision, confirmed 2026-12-06 by a pathspec rerun
  on both trees; none of them is in this change's areas, and the earlier
  11-case subset report covered only the two shortcut files. They pass in the
  repository's pinned CI Node. Every touched-area suite passes: the 853
  targeted vitest cases and all files this change adds or edits. The
  product-ui browser lifecycle suite needs Playwright's Chromium, being
  downloaded for this verification; recorded below when run.

#### Code Review #2 Findings

Independent reviewer (analysis), over the same uncommitted working tree as the
Phase 2 results. **Result: pass, no required findings; three optional.**
Verified in depth: capability gating and explicit-only resolution across all
offer sites (settings, sidebar, composer, loadout); contract coherence with
the Phase 1 generated client (`CustomTtsCapability`, dispatch options,
`model_id: null`); the tag-policy mirror (backend `_accepted` order and TS
`accepted` order match, same space substitution and tidy); provider threading
into the PCM tap and playback (start-run ordering rules out stale provider
refs); the error path (skip set, no fallback voice, reply and `run.completed`
untouched); Gemini/ElevenLabs regression review of every shared edit; secrecy
(no URL/token read, stored, displayed or sent anywhere in `src/frontend` or
`packages/product-ui`); boundaries (generated client untouched at HEAD,
product-ui provider-union widening breaks no consumer); i18n key sets
identical across all five locales; the tree boundary stayed frozen during the
review. The reviewer independently reran: prettier, i18n (one transient
ENOENT that did not reproduce on rerun), `openapi-ts:check`, `web:lint`,
`pnpm check`, and focused vitest (69 files/729 cases plus `src/ui/animas`
23 files/128 cases) — all green.

- **P2-R1-F1 (optional):** the new warning reasons `custom_tts_unsupported`
  and `custom_tts_missing_persona` fell through to the generic wording in
  `tts-warnings.ts`'s switch, where the Gemini and ElevenLabs reasons have
  their own localized texts.
- **P2-R1-F2 (optional):** the shared audio-tag fixture
  (`tests/fixtures/audio-tag-cases.json`) carried no `custom_tts` rows, so
  provider parity rested on one inline TS case plus the backend tests; rows
  would protect against future divergence of the drop policy.
- **P2-R1-F3 (optional, observation):** the plan's step 7 mentioned
  `terms.json`, which was not modified; the reviewer verified the precedent
  (no TTS provider is a glossary term) and per-locale consistency of the new
  strings — no user-visible inconsistency.

#### Code Review #2 Revisions

F1 and F2 accepted (cheap, and they keep the new provider at the same quality
bar as the existing ones); F3 rejected.

- **F1 (fixed):** `tts-warnings.ts` gains the two cases, keyed
  `tts.warnings.customVoiceUnsupported` and
  `tts.warnings.customVoiceMissingAnima` in `app.json` across all five
  locales, phrased after the Gemini lines with the provider's own label
  (en: "Custom voice TTS needs the Web Audio API, which this browser lacks."
  / "…requires an Anima context for this response."). `pnpm i18n:extract`
  canonicalized the catalogs and regenerated `resources.d.ts`; `pnpm
  i18n:check` clean.
- **F2 (fixed):** computing the drop policy over the fixture first showed it
  differs from `stripAudioTags` on 5 of 23 rows (stray brackets, digit spans
  and Markdown labels keep their words but lose their bracket characters), so
  the field is not redundant. Every case row gained a `custom_tts` golden
  array generated from the backend implementation and eyeballed, the fixture
  description names what they pin, and both consumers assert them
  (`tests/test_audio_tags.py` and
  `src/frontend/web/tests/speech/audioTagCases.test.ts`). Verification:
  backend audio-tags suite 132 passed; frontend `audioTagCases.test.ts` plus
  `useTtsPlayback.test.tsx` 134 passed.
- **F3 (rejected):** matches established precedent — no TTS provider is a
  glossary term — and the reviewer verified the new strings are internally
  consistent per locale; no change.

#### Code Review #2 Recheck (repair round 1)

Same reviewer, targeted recheck on tree
`51599e4b0d999dd755195fdad23a9881d0ca5f10`. **Result: pass — both revisions
resolve their findings, F3 unchanged as agreed, no new findings.** The
reviewer diffed the whole working tree against its first-pass state: the only
files new or changed beyond the described repairs are exactly the repair
files, plus the expected `resources.d.ts` regeneration; the `docs/**` set
(out of scope) did not change. F1: the two switch cases sit inside the
existing reason group, no existing case touched, `default` intact; key names
match end to end (calls, all five `app.json` catalogs in canonical order,
regenerated `resources.d.ts`), and the wording reuses each locale's provider
label. F2: all 23 rows carry the golden column programmatically verified,
the five rows differing from `stripped` are real and sensible (angle span,
digit span, Markdown label, >64-char span, tag-before-paren), both consumers
assert the column, and the reviewer reran both suites on this tree: backend
132 passed, frontend 134 passed, `i18n:check` and `prettier:check` exit 0 —
so the TS drop policy ≡ the backend policy is now proven through the shared
fixture. The repairs are data-only additions; no runtime path beyond the two
new switch returns changed, and no `tts-warnings` test existed before
(none needed updating).

Review #2 is closed: pass, one of two repair rounds used. The phase commits
follow.

### Phase 3: documentation

Requirements: every acceptance criterion's evidence.

1. `docs/backend/integrations/voice-and-speech.md`: the `custom_tts`
   provider section — composition, configuration, the no-retry policy, safe
   errors, WAV handling — plus the full HTTP contract and the minimal
   reference server (P9).
2. `docs/frontend/runtime/custom-tts.md` (mirror of `gemini-tts.md`):
   availability and configuration, dispatch and playback, per-Anima voice,
   error codes, and the privacy note (reply text leaves the machine to the
   configured server; opt-in, off by default). Indexed in the frontend docs
   entrypoints.
3. `docs/frontend/runtime/voice.md`: the provider row/section.
4. `docs/backend/operations/model-assets.md`: one line — this provider is
   operator configuration, not a model asset.

Checks: docs review (docs-sync tier).

Completion: docs reviewed; no blocker.

Phase record: same working tree as Phase 2; a docs-only light phase, reviewed
by the final integration review instead of a dedicated review round.

Results (2026-12-05):

- `voice-and-speech.md` gains "Custom voice server TTS": composition and
  gating, the six environment variables in a table, the full HTTP contract
  (`POST /v1/tts` and `GET /health`) and a minimal FastAPI reference server
  that speaks a tone over loopback, matching the contract exactly (a 422 for
  empty or over-long text, 401/404 elsewhere); behavior (finalized flow, one
  attempt, redirects refused, status-only errors, frame details, tag dropping)
  and the not-a-model-asset pointer.
- `docs/frontend/runtime/custom-tts.md` (mirrors `gemini-tts.md`): the privacy
  note up front (reply text leaves the machine; opt-in, off by default),
  availability, the runtime model, avatar timing, settings, the error-code
  table and an operations section. Indexed in `docs/frontend/README.md`.
- `voice.md`: the provider joins the TTS provider matrix and gets its own
  short section beside Gemini's.
- `model-assets.md`: the intro notes the provider is operator configuration,
  not a model asset, and links the contract.

Addendum (2026-12-06): E2E preparation exposed an arity bug in the documented
reference server — `_wav(seconds, frequency)` was called with one argument,
so every real synthesis raised `TypeError`. Fixed in the doc (the call now
passes the tone frequency, 54 samples per radian ≈ 71 Hz) and the server
verified executable offline with FastAPI's TestClient: `POST /v1/tts` answers
200 with a contract-shaped WAV (mono, 16-bit, 24 kHz), 401 on a wrong token,
404 on an unknown voice, `GET /health` answers the voice list.

## Final integration review

Run after Phase 3, with at most two repair rounds. It covers: the frame
contract between backend synthesis and frontend playback across both
finalized providers; capability gating and the unconfigured path; Gemini and
ElevenLabs regressions (including the golden SSE frames); failure isolation;
token and URL secrecy end to end; and the layering boundary (shared code
never importing `server/`). Reuse still-valid phase evidence.

Then the full pre-push suite once on the final candidate through
`heavy-slot.py`, with the frontend suites after any frontend change.

### Final Integration Review Results (2026-12-06)

Independent reviewer over `git diff c9a7b2d3..HEAD` (all three phase
commits) plus the plan-records-only working-tree edit. **Verdict: pass on the
code integration — no required code findings.** Verified in depth: the frame
contract per provider (spec-carried provider/model id/`part_text`, 9600-byte
slicing, no residual hard-coded `"gemini"` in the emission paths, frontend
provider threading with no stale-provider window); capability gating from
settings through the generated SDK to all four offer sites, explicit-only
resolution, and the unconfigured 503 path pinned by route tests; Gemini and
ElevenLabs regressions (golden SSE suite rerun by the reviewer: 49 passed
including the 7 golden cases; Gemini spec fields reproduce the old constants
verbatim; ElevenLabs untouched and still the only realtime path); failure
isolation (one status-only `tts.error`, per-run skip set, `run.completed`
kept); token/URL secrecy end to end (no credential in capability JSON,
frames, error texts or log records; the only free-text log extra is the
static invalid-URL reason; redirects refused before the client cache is
touched); layering (0 forbidden edges, TS↔Python tag parity proven through
the shared fixture, `openapi-ts:check` current). The Phase 3 docs were
reviewed as that phase's review of record: all five docs pass against the
committed code except the findings below.

- **INT-R1-F1 (required, docs):** the documented reference server's
  `/health` never checked the bearer token, contradicting the contract
  bullet above it and the "matches the contract exactly" claim; anyone
  copying the template would ship an unauthenticated health route leaking
  the voice list.
- **INT-R1-F2 (optional, docs):** the contract presented "text is at most
  2000 characters" as a guarantee of what Animama sends, but nothing enforces
  it — a single long unpunctuated sentence can exceed it and a conforming
  server answers 422, surfacing as a synthesis failure the docs never
  explained.
- **INT-R1-F3 (optional, plan record):** the Phase 3 addendum's tone
  frequency figure was wrong (54 samples per radian at 24 kHz is ≈71 Hz, not
  444).

#### Final Integration Review Revisions (repair round 1)

All three accepted. The first is a one-line docs fix whose verification the
coordinator reran itself (trivial-repair rule: the offline TestClient check
of the embedded server), so no reviewer recheck round is spent.

- **F1 (fixed):** `health()` in the reference server now takes the request
  and calls `_bearer(request)`. Verified offline: `/health` answers 401
  with no token and with a wrong token, 200 with the right one;
  `POST /v1/tts` unchanged (200 contract WAV, 401 without token, 422 for
  over-long text). The fixed server is also redeployed in the running task
  stack's backend container, where it answers the same.
- **F2 (fixed):** the contract bullet now states the server may refuse text
  over 2000 characters with a 422, that Animama sends one sentence batch per
  request but a long unpunctuated sentence can still exceed it, and that such
  a refusal is that reply's synthesis failure with the reply itself
  unaffected. Truncating spoken text silently or splitting mid-sentence were
  rejected as worse behavior than the already-isolated, honest failure.
- **F3 (fixed):** the addendum now says "54 samples per radian ≈ 71 Hz".

### Manual E2E (gate, 2026-12-06)

Task stack `customtts` (base port 8200, project `animama-customtts`,
application at `http://animama-customtts.localhost:8200`), built from the
committed tree at `6428c35c`, with the reference server running inside the
backend container's own network namespace (`docker cp` + `exec -d uvicorn` on
`127.0.0.1:8001`, reached exactly through the loopback-only URL the client
validates), `ANIMAMA_LLM_SKIP=1` (deterministic `MockModelClient` replies, no
API keys), the token in the owner-only secrets file and the rest in the
worktree `.env`, both selected through `COMPOSE_ENV_FILES`.

- **Capability and offers:** `/v1/runtime-capabilities` reports
  `custom_tts {voices: ["voice1", "voice2"], default_voice: "voice1"}` and no
  credential. App Settings → Voice lists the provider beside PocketTTS,
  ElevenLabs and Gemini; selecting it saves the default preference. The
  setup wizard's voice step offers only PocketTTS and ElevenLabs — the
  provider is correctly absent from setup.
- **Per-Anima voice:** Behavior → Voices shows the inherited "Custom voice
  (app)" provider, the server-voice select lists exactly the configured
  voices, and choosing `voice2` saves (`speech.custom_tts.voice`) with the
  "Voice saved." notice and the privacy line under it.
- **Spoken reply:** with the voice chosen, a chat turn flows end to end —
  the backend POSTs the sentence batch (reference-server log: `POST /v1/tts
  200 OK`), and the browser's own PCM tap (installed for the check through a
  dynamic import of `speech-pcm-tap`) captures seven chunks, all
  `provider: "custom_tts"` at 24000 Hz: the first carries the reply text as
  `partText` for lip-sync, then 4800-sample (0.2 s) frames with a 1200-sample
  tail — the exact `FINALIZED_TTS_PCM_FRAME_BYTES` slicing of the reference
  WAV's 1.175 s. No error notice appears.
- **Failure isolation:** with the reference server stopped, the next turn
  still streams its reply text and `run.completed`; the "Text-to-speech
  unavailable" notice shows the backend's status-only reason ("The custom
  voice server request failed."), the PCM tap records zero events, and no
  fallback voice plays (no Pocket events either).
- **Secrecy in the running system:** zero occurrences of the token anywhere
  in the backend container logs after all turns.

Not performed here, by design: the owner's real listening check with their
own server (publication gate); `pnpm e2e:test` browser journeys (no content
or import changes).

### Full pre-push run (2026-12-06, candidate `f4035d6c`)

`python3 scripts/heavy-slot.py -- make check-test` (audit-typed-content,
format-check, lint, mypy, full pytest with 2 xdist workers): the audit,
format, lint and mypy stages all green (mypy: 979 files); pytest:
**6703 passed, 29 skipped, 3 failed** in 18:11.

- **One failure was this change's** (found by the boundary suite, working as
  intended): `test_accountless_repository_boundaries` flagged
  `test_custom_tts.py` for its synthetic `Bearer {TOKEN}` assertion — the
  check keeps route tests from restoring header-authentication fixtures, and
  the file was not in its documented allowlist. The assertion is the same
  class the list already documents ("assert which synthetic credential each
  outbound request carries"): the token goes to the operator's speech server,
  never to a local route. Fixed by adding the file to the allowlist with its
  docstring sentence (`tests/test_accountless_repository_boundaries.py`);
  the suite then passes 8/8, and ruff, format and mypy stay green.
- **Two failures are environmental, verified against the clean base tree**
  (`c9a7b2d3` in a throwaway worktree, same venv from the uv cache): the
  synthetic-docs PDF renderer finds no installed system font covering the
  fixture's codepoints (this machine lacks the CJK font CI installs), and
  the benchmark judge's SIGTERM test fails at the same assertion — both
  reproduce identically without this change and are recorded as machine
  limits, not findings of this task, per the repo's flaky/environmental
  policy.

Frontend suites follow below.

### Frontend pre-push evidence (final candidate `d30bd041`, 2026-12-06)

The frontend subtree is byte-identical from the `feat(voice)[p2]` commit
through the final candidate (`git diff 7ab9b1f1..d30bd041 -- src/frontend` is
empty — the later commits touch only docs and one backend test), so today's
full runs on that source are evidence for the candidate: `pnpm check` exit 0,
`pnpm web:lint` exit 0, `pnpm build` exit 0, the full `pnpm web:test`
(748 files, 7110 passed; the 32 failures adjudicated environmental above),
the 853 targeted vitest cases, and the independent review's own reruns.
Rerun on the final candidate itself: `pnpm prettier:check` clean (covers the
docs edits too) and `pnpm i18n:check` clean.

**Unperformed:** the product-ui browser lifecycle suite
(`node --test tests/*.test.mjs` in `packages/product-ui`) needs Playwright's
Chromium build, and this machine cannot fetch it: the official CDN stalls
below usable speeds (two attempts, zero progress over ~40 minutes each), and
the npmmirror binary mirror has no artifact for Playwright 1.58's
Chrome-for-Testing layout (404). Recorded as a machine network limit; the
suite is not part of `pnpm verify` or `make check-test`, and the product-ui
sources it exercises are covered by the targeted vitest suites above.

`pnpm e2e:test` browser journeys: not run (no content-package or import
changes), per the plan.

## Validation and acceptance

| Spec criterion | Evidence | Phase |
| --- | --- | --- |
| Spoken reply in the configured voice with lip-sync | route tests + fake server; frontend playback tests; manual E2E; owner listening check | 1, 2, gate |
| 401/404/503/timeout/invalid WAV → single safe `tts.error`, reply kept | service tests | 1 |
| Unconfigured → no capability, no offer, no speech, chat intact | capability + route tests; frontend tests | 1, 2 |
| Unknown stored voice → configured default | service test | 1 |
| Offered only with capability, never automatic; picker saves `speech.custom_tts.voice` | UI tests | 2 |
| https-only off loopback, no redirects, one attempt, capped response, no leaks | client + error-text tests | 1 |
| Docs and contract (with reference server) published | docs review | 3 |
| Owner hears their own server | owner listening check (PR gate at publication) | gate |

## Idempotence and recovery

- **Reverting a phase:** revert its commits. Animas saved with
  `custom_tts` then have an unknown provider; the client falls back to a
  supported provider and the backend drops the dispatch, as Gemini does
  today.
- **Removing configuration:** unsetting the environment variables only
  disables the provider; the capability disappears and nothing else reads
  those variables.
- **No schema change:** no database reset is needed.
- **Task stack:** the manual-check stack (`customtts`, base port 8200) is
  disposable; `reset.sh --purge` removes its volumes when the owner wants.
