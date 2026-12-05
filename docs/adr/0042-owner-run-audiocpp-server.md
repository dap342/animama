# 0042: Animama connects to an audio.cpp server the owner runs, and never bundles one

- Status: proposed (for owner acceptance with the pull request)
- Recorded: 2026-11-29
- Retrospective: no
- Original decision date: 2026-11-28 (owner decisions D20 and D21 in the
  [specification snapshot](../plans/audiocpp-tts/audiocpp-tts-spec.md), and
  owner approval of the
  [execution plan](../plans/audiocpp-tts/audiocpp-tts-execplan.md) in
  [issue #962](https://github.com/raymond-van/animama/issues/962))
- Decision basis: D20 and D21, and plan decisions P19 and P21.
- Amended: 2026-12-05 with D22 (decision 5) and plan decisions P24 and P25.

## Context

[audio.cpp](https://github.com/0xShug0/audio.cpp) runs many text-to-speech
models locally behind one HTTP server, including the Pocket TTS model that
Animama's browser engine runs. Animama can speak through it on desktop and
self-hosted installations.

The stock `audiocpp_server` has no security model, by the maintainer's design
([0xShug0/audio.cpp#1093](https://github.com/0xShug0/audio.cpp/issues/1093),
[#1151](https://github.com/0xShug0/audio.cpp/issues/1151)):

- no authentication, and no Host or Origin check, so a web page can send it
  blind cross-site requests and DNS rebinding gives a page full access;
- request fields that name files on the host, including one that writes files;
- error messages that include host paths.

An optional `bearer_auth` server-frontend module requires a bearer token
(leaving `/health` public), but the upstream release binaries and Docker
images are built without it.

Bundling the server would make Animama responsible for that exposure on every
installation, and would add a native build, signing, staging and size to the
final desktop release.

## Decision

1. **The owner runs the server; Animama connects to it.** Animama never
   bundles, starts, builds or downloads audio.cpp or its models, on any
   platform (D20). App Settings → Voice saves the server's address, which must
   be on this computer: `localhost`, a loopback address, or
   `host.docker.internal` from Compose. Only the backend talks to the server;
   the browser never does.
2. **An optional token for a protected server** (D21). A server built with
   `bearer_auth` gets its token from the desktop vault or, on self-hosted web,
   the backend's environment. It is sent only to the origin it was saved for,
   and is never logged, returned to the browser or stored in the database.
   While a server answers without one, App Settings warns that any program or
   web page on this computer can use it, and the guide shows how to require
   one.
3. **No file paths cross the boundary** (P21). Requests name voices only by
   validated name or carry a reference recording inline, and accept only
   option types that cannot name a file. The server's error text never reaches
   the browser: the backend maps each failure to an `audiocpp_*` code and logs
   only the code and HTTP status.
4. **Pocket TTS keeps its browser engine.** When the server has a Pocket model,
   the Pocket choice speaks through it, and any reply the server cannot finish
   is spoken by the browser engine instead.
5. **The desktop app can write the server's config, into a folder the owner
   picks** (D22). App Settings → Voice → audio.cpp → **Make a config** opens
   the system's folder picker. Animama matches the folder's `.gguf` files to
   its family table, writes `animama-tts.json` with loopback-only settings
   (`127.0.0.1`, a free port other than 8080, never `--cors-origins`,
   `--ui-management` or another host), and can copy Animama's Pocket voices
   into `embeddings/` beside a Pocket model, verifying each file's pinned size
   and SHA-256. It writes nothing else there and replaces an existing config or
   a different voice file only after the owner agrees. The folder's path stays
   in the desktop main process, which hands it to a frozen-runtime command
   (P24); the renderer gets only what the owner sees (file names, the config's
   path in the start command, the port), and the backend and logs never get it
   (P25). The owner still starts the server. Self-hosted installations use the
   guide and the voice command.

## Consequences

- The owner installs, runs and updates audio.cpp, and adds its models, by
  following the [guide](../backend/operations/local-models.md#run-an-audiocpp-server).
  On the desktop app Animama writes the config for the models it recognizes;
  other models need the hand-written config.
  The macOS release is not notarized, so its first run needs the owner's
  approval.
- Requiring a token needs a source build with the server frontends; Animama
  can only warn about a server without one.
- Animama targets the server API of audio.cpp v0.9.6 and later releases that
  keep it. A server it does not understand reports a clear reason.
- Hosted Animama offers no audio.cpp voice; its chat-turn services return no
  audio.cpp port.

## Alternatives considered

- **Bundle and start the server inside the desktop app.** Rejected for the
  security reasons above and the release work it adds.
- **In-app model downloads** (D5). Superseded with bundling: the owner manages
  the server's models with audio.cpp's own tools.
