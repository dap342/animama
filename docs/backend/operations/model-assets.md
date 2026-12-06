# Shared speech model setup

Development, the in-app `parakeet-stt` model asset set and model publication
use the exact
Parakeet INT8 inputs recorded in
[`models/parakeet-tdt-0.6b-v2/manifest.json`](../../../models/parakeet-tdt-0.6b-v2/manifest.json).
The five upstream files are pinned to full Hugging Face commits, sizes and
SHA-256 digests. Animama's README and attribution complete the seven-file set.
`acquire` downloads the pinned upstream files and uses the checked-in notices;
until `downloads.animama.ai` is disconnected, `--source animama` fetches
Animama's content-addressed objects instead, and a missing object never falls
back to upstream. No Cloud checkout, Hugging Face account or API credential is
needed. The SenseVoice-Small sets
for Japanese, Korean and Chinese use the same store and commands; see
[SenseVoice multilingual sets](#sensevoice-multilingual-sets).

The operator's custom voice server (`custom_tts`) is not a model asset:
nothing about it is downloaded, staged or verified here. It is server
environment configuration pointing at a speech server the operator runs; see
[Voice and speech](../integrations/voice-and-speech.md#custom-voice-server-tts).

## Acquire once, verify offline

From the repository root, with Python 3.11 or newer:

```bash
python3 scripts/models/parakeet.py acquire
python3 scripts/models/browser_speech.py acquire
python3 scripts/models/parakeet.py verify
python3 scripts/models/browser_speech.py verify
python3 scripts/models/parakeet.py path
./reset.sh
```

`acquire` downloads only the pinned files over HTTPS. It bounds each download,
checks its size and hash, and promotes the complete set atomically. Concurrent
acquisitions of the same version coordinate through a lock. Failed or interrupted
attempts leave no active partial set; retries safely restart incomplete work.
There is no second Hugging Face download cache maintained by this command.

`verify` and `path` never use the network. `path` prints the absolute verified
directory or exits with an actionable error. A cache hit is still hash-verified;
normal application startup and serving never fetch models or change versions.
For an explicitly offline acquisition/reuse check:

```bash
python3 scripts/models/parakeet.py acquire --offline
```

## Storage and existing copies

The default store root is `~/Library/Caches/Animama/models` on macOS and
`${XDG_CACHE_HOME:-$HOME/.cache}/animama/models` on Linux, including WSL. Native
Windows uses `%LOCALAPPDATA%\Animama\models`, giving a complete version path of
`%LOCALAPPDATA%\Animama\models\parakeet-tdt-0.6b-v2\<manifest-digest>`. Override it with
`ANIMAMA_MODEL_ROOT` or the CLI's `--root` option, using an absolute directory
writable by the setup user. Do not run a privileged downloader.

On native Windows, use `py -3` in place of `python3`. The acquisition CLI has
Windows locking and file-safety handling; it does not make the Bash/Compose
workflow a native PowerShell workflow. The packaged app does not use this
store: it keeps its downloaded speech models under its own data folder
(`%LOCALAPPDATA%\Animama\data` on Windows). The Windows developer store
sits inside the app's `%LOCALAPPDATA%\Animama` folder, so removing the app's data
also removes it.

Each immutable set lives at
`<root>/parakeet-tdt-0.6b-v2/<sha256-of-manifest-bytes>/`. Different manifest
versions coexist. Worktrees using identical manifests resolve the same bytes;
there are no repository symlinks or per-worktree model copies. Python virtual
environments, node modules, databases and content remain independently owned.

To adopt the model directory retained from an older checkout:

```bash
python3 scripts/models/parakeet.py acquire --offline \
  --import-from /absolute/path/to/old/parakeet-tdt-0.6b-v2
python3 scripts/models/parakeet.py verify
```

Import verifies every payload against the same manifest. Keep the old copy until
the new store verifies and its consumers have been switched. This operation does
not remove old files, rewrite Git history or prune old LFS objects. The retained
source notices remain under `models/parakeet-tdt-0.6b-v2/`; their bytes are included
in the assembled model set.

## Persistent self-hosting and named stacks

Choose persistent storage owned by the setup user, for example an appropriately
provisioned `/var/lib/animama/models`, then run:

```bash
export ANIMAMA_MODEL_ROOT=/var/lib/animama/models
python3 scripts/models/browser_speech.py acquire
ANIMAMA_WEB_BUILD_MODE=production ./reset.sh --name home --base-port 8200
source .animama-stack.env
docker compose -p "$COMPOSE_PROJECT_NAME" restart animama-server
```

Acquisition is the networked setup step. The subsequent verification, startup and
restart reuse local bytes offline. Built self-host does not use host
speech-to-text sets; install offline speech in the app (see
[Downloaded model assets](#downloaded-model-assets)). Docker images/dependencies must also already
be available for a fully offline rebuild; model reuse alone does not cache those.
Container replacement preserves the external model directory and database volume.

`reset.sh` checks each model set before changing the selected stack and writes
`ANIMAMA_MODEL_ROOT` plus the derived `ANIMAMA_PARAKEET_MODEL_DIR`,
`ANIMAMA_PARAKEET_WEBGPU_MODEL_DIR`, `ANIMAMA_SENSEVOICE_MODEL_DIR`,
`ANIMAMA_SENSEVOICE_WEBGPU_MODEL_DIR` and `ANIMAMA_BROWSER_MODEL_DIR` into the
stack record; the speech-to-text directories stay empty in built mode. Every
set is optional. An unacquired set is recorded as empty and warns: Compose then
mounts its checked-in notices directory, a missing Parakeet or SenseVoice set in
development sets `ANIMAMA_PARAKEET_STT_ENABLED=false` or
`ANIMAMA_SENSEVOICE_STT_ENABLED=false` so dictation reports that engine as not
installed, and a missing browser speech
set builds/serves only the pinned package files, leaving Pocket TTS and Smart Turn
unavailable. A present set that fails verification stops the reset before any
mutation, except a WebGPU add-on, which only warns. Source the record before
project-scoped Compose commands. For a direct
Compose configuration check with acquired models, derive the paths first:

```bash
export ANIMAMA_PARAKEET_MODEL_DIR="$(python3 scripts/models/parakeet.py path)"
export ANIMAMA_BROWSER_MODEL_DIR="$(python3 scripts/models/browser_speech.py path)"
docker compose -f docker-compose.yml config --quiet
docker compose -f docker-compose.yml -f docker-compose.development.yml config --quiet
```

Development uses read-only bind mounts that refuse to create a missing host
path, and Vite serves the speech-to-text sets at `/__client-parakeet-models`,
`/__client-sensevoice-models` and their `-webgpu-models` counterparts. Built
mode does not resolve or mount host speech-to-text sets: the app downloads them
through the backend model-asset service. The browser never downloads from Hugging Face. Keep the application
loopback/private-service boundaries unchanged. Acquiring bytes does not repair
unrelated missing starter animation assets.

Direct host Vite resolves the same store offline at startup. Production frontend builds verify and copy the browser speech assets into `dist`;
speech-to-text sets are not build inputs. Unit checks that do not build or start an
application need no model acquisition. Packaged desktop and built self-host
download speech-to-text sets in the app and do not depend on this cache.
See [desktop runtime staging](../../frontend/desktop/runtime-staging.md).

## Recovery and deliberate cleanup

For a network error or throttling, retry explicit acquisition when access returns.
For insufficient space, free space you own or choose another store root. Do not
disable integrity checks, substitute a moving branch or change model versions
to make setup pass. Offline mode fails clearly if complete verified bytes are absent.

A corrupt existing version is not overwritten under running consumers. Identify
and stop consumers of that exact directory, preserve any evidence you need, and
move that version aside before reacquiring. Other valid versions stay intact.
Never edit a verified set in place. Re-run verification before restarting consumers.

Inspect model paths in active stack records/mounts and desktop producer jobs before
removing unused versions. Cleanup is explicit; the application does not evict model versions. OS cache eviction may require reacquisition for development;
self-host operators needing durable availability should choose persistent storage.
Installed desktop packs remain separately owned under Application Support.

## Downloaded model assets

The final release turns downloads off (`MODEL_DOWNLOADS_OFFERED` in
`src/backend/animama/server/model_assets.py`): the model-asset list then reports
`downloads_offered: false`, an install of an asset that is not installed is
refused with `model_downloads_ended`, and startup discards staged bytes, which
could never resume. Assets installed earlier keep working, are served and
leased as before, and can be removed. Until then the downloader works as
described below.

The backend's shared downloader installs pinned files and multi-file sets on
demand through [`/v1/model-assets`](../architecture/http-api.md#model-assets).
It is the same FastAPI code on desktop and self-host, and it needs no restart.

- Only files in the release's packaged catalog
  (`src/backend/animama/resources/model-assets.v1.json`) are fetched, over
  HTTPS from `downloads.animama.ai` on the default port, without following
  redirects or accepting compressed transfer encodings.
- Each file is streamed to
  `<data_root>/staging/model-assets/<asset_id>/<version>/` and checked for its
  exact size and SHA-256. A single file is then renamed into
  `<data_root>/internal/model-assets/<asset_id>/<sha256>`; a set's complete
  staging directory is renamed into
  `<data_root>/internal/model-assets/<asset_id>/<manifest_sha256>/` in one step,
  replacing any previous version. A failed or cancelled download leaves nothing
  installed, and a partial set is never served.
- Staged bytes survive failures and restarts. A retry rehashes them and
  requests only the remainder with an HTTP range (a `200` reply restarts that
  file). A body that breaks mid-stream is resumed automatically, waiting 1, 2
  and then 4 seconds; an attempt that stages more bytes restarts that
  schedule, and the install fails as `asset_download_failed` only when the
  waits run out. Each resume and the final failure are logged with the
  transport error (for example `ReadTimeout` or `RemoteProtocolError`). A
  failure before a body arrives (an HTTP error, a refused host or a mismatched
  range) is not retried. A file failing its size or digest is discarded and
  downloaded again on the next install; Remove/cancel discards all staged
  bytes, including during a resume wait. Startup deletes stored assets whose
  IDs left the catalog and staging that cannot resume (all staging, once
  downloads have ended).
- `<data_root>` is `ANIMAMA_DATA_ROOT`: `<userData>/data` on desktop and
  `/var/lib/animama/data` in Compose (the `ANIMAMA_DATA_HOST_PATH` bind
  mount), so installs persist with that data. There is no quota; an install
  starts only with its remaining bytes plus 64 MiB free on that filesystem.
- `scripts/backup-local.sh` and restore rollbacks omit installed and staged
  model assets. A restore keeps the installation's installed sets in place and
  discards staged bytes.

Each catalog URL names an object published once under
`https://downloads.animama.ai/models/<model-id>/<file-sha256>/<file-name>`,
with the entry's `size` and `sha256` copied from the model's tracked manifest.
A set entry lists every manifest file (`files`) and the digest of the
manifest's bytes (`manifest_sha256`), and may name `requires`.
Tests bind the entry to that manifest, and the
[model publish command](../../frontend/desktop/releases.md#model-objects)
refuses to publish a set whose objects do not match the catalog. Publish the
object before a release ships its catalog entry; until then an install fails
as `asset_download_failed`.

Current catalog entries are the Parakeet sets `parakeet-stt` (base, seven
files) and `parakeet-stt-webgpu` (three files; requires `parakeet-stt`, which
cannot be removed while it is installed), the SenseVoice sets `sensevoice-stt`
(base, five files) and `sensevoice-stt-webgpu` (three files; requires
`sensevoice-stt`), and the 35 downloadable Pocket TTS
voices (`pocket-voice-<id>`, set `models/pocket-tts-voices`). FastAPI serves
installed speech-to-text sets and reports them in runtime capabilities under the
default `ANIMAMA_PARAKEET_SOURCE=asset-store`, which selects the source for
both engines; development Compose sets `operator`, where Vite serves the host
sets instead. The voices install on
desktop and self-host when a user picks one, explicitly downloads it, or a saved
voice is first needed. The separate `pocket-tts-voice-cloning-encoder` asset is
downloaded on an explicit cloning/download action. Ordinary playback and saved
clones do not need that encoder. Setup and Voice settings also expose download,
cancel, retry and removal without changing the selected provider or voice.

Use the downloader for restart-free data files the running app can pick up,
such as optional voices and the speech-to-text sets. Bundles that need a service
switch, such as the expanded Included content pack, stay in Electron's pack
manager.

Use the app's Remove action before reinstalling. Never edit an installed file in
place. A renderer using an installed speech-to-text set holds a short use lease, and removal
is refused while it is live.

## Optional Parakeet WebGPU encoder

With English as the UI Locale, the **Offline (WebGPU · Experimental)** choice
in App Settings → **Voice** → **Speech-to-Text** uses an optional FP16 encoder
set (about 1.24 GB), stored under
`parakeet-tdt-0.6b-v2-webgpu/<manifest-digest>/` in the same root.

- It pairs with the base Parakeet decoder, preprocessor and vocabulary, which
  are still required.
- Packaged desktop and built self-host install it as the `parakeet-stt-webgpu`
  model asset set, which requires the installed `parakeet-stt` set.

Acquire it only when you want to test WebGPU speech:

```bash
python3 scripts/models/parakeet_webgpu.py acquire
python3 scripts/models/parakeet_webgpu.py path
```

A change to the tracked `ATTRIBUTION.md` or `README.md` changes the manifest
digest, so an older store directory no longer resolves. Reuse its encoder
without downloading again by copying the current notices and the old
`encoder-model.fp16.onnx` into one directory, then running
`python3 scripts/models/parakeet_webgpu.py acquire --offline --import-from DIRECTORY`.

`reset.sh` resolves it offline and records `ANIMAMA_PARAKEET_WEBGPU_MODEL_DIR`
when it exists; only the development Compose selection mounts it. Missing the
set never fails startup:

- development Compose mounts the tracked notices directory instead, which
  contains no encoder;
- the setting then reports the GPU model as not installed;
- speech keeps using WASM.

Where each build gets it:

- **Vite development stacks** (including `desktop:dev`) serve this
  operator-provided set at `/__client-parakeet-webgpu-models/`. Acquire it on
  the host and rerun `reset.sh` for a running stack.
- **Built self-host** downloads it in the app as the `parakeet-stt-webgpu`
  model asset set, from its published objects under `models/` on
  `downloads.animama.ai`, into the data root (see
  [Downloaded model assets](#downloaded-model-assets)). The former single-file
  `parakeet-tdt-0.6b-v2-webgpu-encoder` asset is removed at startup and must be
  downloaded again. The host model store is not used, and a host that cannot
  reach `downloads.animama.ai` cannot enable WebGPU.
- **Packaged desktop** downloads it the same way as built self-host, and
  FastAPI serves it at `/onnx/models/parakeet-tdt-0.6b-v2-webgpu/`.

The GPU add-on is always shown beneath the CPU model; its action is disabled,
with a stated reason, until CPU speech is installed and a WebGPU adapter exists.
Retained files remain removable on unsupported devices. Downloading never selects
a provider or automatically downloads CPU speech. The browser probes the encoder
with `HEAD`; a 404 means not installed.

## SenseVoice multilingual sets

Offline speech recognition under the Japanese, Korean and Chinese UI Locales
uses SenseVoice-Small
([ADR 0029](../../adr/0029-sensevoice-offline-speech-recognition.md)). Its sets
are pinned to the sherpa-onnx export
`csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17` and licensed
under the FunASR Model License 1.1, which requires attributing the source and
author and keeping the model name:

- [`models/sensevoice-small/manifest.json`](../../../models/sensevoice-small/manifest.json)
  (model asset `sensevoice-stt`, about 240 MB): the INT8 graph for the CPU, its
  token table, `metadata.json` (the graph's front-end parameters, which the
  browser runtime cannot read from ONNX) and the two notices.
- [`models/sensevoice-small-webgpu/manifest.json`](../../../models/sensevoice-small-webgpu/manifest.json)
  (model asset `sensevoice-stt-webgpu`, about 938 MB): the upstream FP32 graph
  for WebGPU, where the INT8 graph's quantized operators have no kernels. It
  requires the base set, whose tokens and metadata it uses.

Both sets are published on `downloads.animama.ai`, where in-app installs fetch
them. The default `acquire` source downloads the pinned upstream revision, as
for Parakeet; until the cut-off, `--source animama` fetches the published
objects instead:

```bash
python3 scripts/models/sensevoice.py acquire
python3 scripts/models/sensevoice_webgpu.py acquire  # optional, for WebGPU
python3 scripts/models/sensevoice.py path
```

`sensevoice_webgpu.py` always acquires from upstream, like
`parakeet_webgpu.py`. `reset.sh` resolves both sets offline in development and
records `ANIMAMA_SENSEVOICE_MODEL_DIR` and `ANIMAMA_SENSEVOICE_WEBGPU_MODEL_DIR`.
A missing base set sets `ANIMAMA_SENSEVOICE_STT_ENABLED=false`, so non-English
dictation reports its model as not installed; a base set that fails
verification stops the reset. Vite serves the sets at
`/__client-sensevoice-models/` and `/__client-sensevoice-webgpu-models/`; rerun
`reset.sh` after acquiring them for a running stack.

Packaged desktop and built self-host install both sets in the app through
[Downloaded model assets](#downloaded-model-assets), and FastAPI serves them at
`/onnx/models/sensevoice-small/` and `/onnx/models/sensevoice-small-webgpu/`.
Runtime capabilities report them as `offline_multilingual_speech_enabled`,
`offline_multilingual_speech_asset_version` and
`offline_multilingual_speech_gpu_asset_version`.
`ANIMAMA_SENSEVOICE_STT_ENABLED=false` turns SenseVoice off even with its sets
installed, independently of `ANIMAMA_PARAKEET_STT_ENABLED`.

## Browser speech assets and dependency inputs

The ten reviewed Pocket TTS and Smart Turn core files share the same model root,
under `browser-speech/<manifest-digest>/`. The Pocket files are:

- the `english_2026-04` ONNX bundle (INT8 flow LM; FP32 flow head, Mimi decoder
  and text conditioner), with its tokenizer, `bundle.json` and
  `bos_before_voice.npy`;
- three Kyutai precomputed voice states, Eve (the default), Azelma and Michael,
  pinned on Hugging Face.

The other 35 voices are not in this store. The app installs them on demand
through `/v1/model-assets` (the `pocket-voice-<id>` catalog entries), as
described under Downloaded model assets.

Mimi voice conditioning is also separate. `pocket_cloning.py acquire` prepares
the optional 39,768,446-byte encoder and its two notices for authoring/release
work. Ordinary builds need neither it nor the optional voice set. In the app,
first-use cloning offers a download and retains the selected recording in memory
until the verified encoder is available. Saving a named clone still persists its
original recording and encoded catalog; removing the encoder preserves both.

Their manifest preserves the exact upstream commits, hashes and per-file
licenses. `browser_speech.py` allows the release host only for entries with a
`release` source, bound to the exact `<sha256>/<voice>.safetensors` URL.
All Pocket files are CC-BY-4.0, which permits commercial use with attribution;
`pocket-tts-attribution.txt` names each voice's source recording. Kyutai's
model-card prohibited-use terms still apply. Acquisition grants no new usage
rights.
Acquire them explicitly with `python3 scripts/models/browser_speech.py acquire`;
`verify` and `path` are offline. To reuse an older checkout:

```bash
python3 scripts/models/browser_speech.py acquire --offline \
  --import-from /absolute/old-checkout/src/frontend/web/public/onnx
```

`models/browser-runtime/manifest.json` binds all 21 browser assets, including nine
ORT 1.24.2 files from the exact `onnxruntime-web-assets` dependency alias and two
VAD 0.0.30 files from the existing pinned dependency. Existing ORT imports retain
their separately locked versions. Do not replace a public runtime variant merely
because one browser does not load it. Package managers supply dependency assets;
the browser only requests the existing same-origin paths.

Reset verifies both model sets offline before mutations. Development mounts the
browser store read-only and resolves dependency files inside its own Node
installation. Built self-host uses the verified directory as the `browser_models`
BuildKit additional context, mounted read-only during the web build. Built outputs
contain all 21 verified assets and work without that developer store at runtime.
Installed desktop likewise retains its own required distribution copies. No host
pnpm or uv installation is needed for a Compose-only journey; Python setup and
Docker perform that journey. Direct `docker build` of the built application must
pass `--build-context browser_models="$(python3 scripts/models/browser_speech.py path)"`.

The derived `ANIMAMA_BROWSER_MODEL_DIR` is recorded for Compose follow-up commands;
use `ANIMAMA_MODEL_ROOT` to select host storage. Builds and serving never acquire
models implicitly. Different manifest revisions occupy distinct directories and
are resolved once for each serving process; keep old versions while consumers
still use them.

Without a recorded browser path, Compose's fallback points at the tracked manifest
directory. Web development and production builds then serve only the pinned
package files; the embedded desktop build and `pnpm verify:tts-assets` still
require the full set. Rerun `reset.sh` after acquisition to record the verified
model directory and rebuild. No empty model directory is created implicitly.

### Changing the Pocket voice set

`scripts/voices/voices.py` curates, encodes and releases voices from pinned
sources. Prepare the verified browser core and optional cloning inputs first.
Run encoding with `uv run --locked --script scripts/voices/voices.py <command>`,
which uses its own locked environment. For reproducing the current release rather
than curating new voices, use the
[release bootstrap](../../../scripts/models/README.md#release-only-bootstrap).

1. `pin`, then `fetch`: record and download the pinned candidates.
2. `encode --check`: confirm the encoder still reproduces Kyutai's VCTK states.
3. `encode`, `screen`, `listen`: encode, score and review candidates.
4. Edit `scripts/voices/selection.json` with the chosen voices.
   Each voice is `core` (shipped) or `download` (installed on demand).
5. `release --model-inputs /absolute/verified/browser-core`: regenerate every derived file:
   - the browser speech manifest (core voices);
   - the hosted set `models/pocket-tts-voices/`: every downloadable state,
     `ATTRIBUTION.md` and `README.md`;
   - the `pocket-voice-*` entries in the packaged asset catalog;
   - the app's `voice-catalog.ts`, the attribution notice and the licence
     records;
   - offline import directories for both stores.

   Import both stores with the printed `acquire --offline --import-from`
   commands to test locally before publication.
6. Publish the hosted set with the model publication flow:
   - `pnpm --filter animama-desktop models:stage -- --model pocket-tts-voices`;
   - `release:scan`, then `models:publish --dry-run`, then
     `--confirm-publication`.

   Objects under `models/` are create-only and locked, so a changed state
   gets a new hash path; nothing is overwritten.

Publish before shipping a catalog that references new objects. The desktop
release publisher can publish missing model objects before app artifacts;
standalone model publication remains available. Until publication, ordinary
acquisition and app downloads fail. A changed encoded-state hash fails `encode`;
`--rehash` is a separate intentional review action, never a release bootstrap fix.
