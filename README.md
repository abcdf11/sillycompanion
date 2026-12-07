# SillyCompanion

Tauri v2 + React/TypeScript desktop companion with a bundled Python AI service.
This merges the original Phoebe services into the new desktop shell. Existing
`python main.py` shortcuts now enter SillyCompanion; `--legacy` preserves the original PyQt
application. See [merged features and permissions](docs/LEGACY_MERGE.md).
Product scope: [accepted brief](docs/PRODUCT_BRIEF.md).

> **Architecture:** see [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the dual-window
> design, monorepo layout and the full WebSocket / Tauri IPC event contract.

## Monorepo

```text
studio/
  apps/desktop/
    src/
      avatar/                 independent layered, sprite, lazy Live2D, lazy WebGL2 VRM renderers
      lib/                    WebSocket client, state, desktop IPC adapter
      pet/                    transparent overlay, bubble, quick reply, head pat, accessible controls
      studio/                 chat, history/branching, avatars, characters, lorebooks, model/prompts, inspector
      protocol.ts             typed requests and runtime-validated server events
    src-tauri/
      src/                    sidecar supervision, native hit testing, titlebar perching, tray/windows
      capabilities/           window permissions
      tauri*.conf.json         development and installer resource configuration
  sidecar/
    phoebe_sidecar/           FastAPI, LiteLLM, card parser, lorebook, prompts, avatar packs, tags, SQLite
    tests/                    card/lorebook/M2/M3/security/chat/cancellation/prompt tests
    tools/                    default card builder and frozen runtime builder
  tools/
    desktop.mjs               Tauri launcher, including local Rust PATH discovery
    smoke_ui.py               browser + real LiteLLM integration smoke test
    sillytavern-compat/        executes the external reference PNG parser
  docs/                       architecture, product brief, parity audit, screenshots
```

## Milestone 1 implementation

- Two native windows, tray toggle, hide-on-close Studio, and sidecar shutdown on quit.
- Transparent always-on-top pet with native cursor polling and alpha/bubble/input hit
  regions. DPI conversion uses physical native coordinates and logical DOM rectangles.
- Existing Phoebe layers rendered on canvas with emotions, finite jump/nod/sway actions,
  head pats, dragging, speech and quick reply. Sprite-sheet rendering has frame maps,
  bounded FPS and finite/loop clips. No continuous redraw for a static idle avatar.
- Shared chat stream, stop, regenerate/swipe, edit/delete and new chat; SQLite persistence.
- Character V1/V2/V3 JSON and V2/V3 PNG import/export, plus card compatibility verifier.
- LiteLLM provider/model/endpoint/key/sampler settings and common prompt macros.
- Last LiteLLM-request inspector with block attribution and explicitly estimated tokens.
- Loopback token auth, origin checks, bounded imports, schema validation, secret redaction
  and reconnect snapshots that include live text and in-flight generations.
- Frozen Python runtime builder and Tauri installer resource configuration.

Version 0.2 adds the original breathing/blinking/eye tracking, native hopping roam,
Edge TTS, local Whisper push-to-talk, Gemini Live, website fallback, explicit screen /
PC-audio sharing, approved computer/code/memory tools and local persona migration.

Milestone 2 adds:
- Character Card V2/V3 editor (including alternate greetings, depth prompt, and embedded lorebook entries) with strict unknown-extension preservation.
- Chat history drawer, renaming, deletion, atomic conversation branching (preserving parent & swipes), and SillyTavern JSONL export/import.
- Pure World Info / Lorebook engine (`lorebook.py`) with global & card lorebooks, keyword/bounded-regex matching, all 4 secondary-key logics, recursion, sticky/cooldown/delay, exact `>=` budget enforcement, multi-position injection, and activation traces in the Prompt Inspector.
- Drag-and-drop reorderable prompt block manager, custom blocks, Author's Note at depth, and deterministic token-budget history pruning.

Milestone 3 (SillyCompanion v0.3.0) adds:
- Avatar pack manifest & registry (`avatars.py`) with authenticated `/avatar-pack/...` asset serving, sprite-sheet frame picker & clip preview (`AvatarPacksPanel.tsx`), and lazy-loaded `Live2DRenderer.tsx` + pure WebGL2 `VrmRenderer.tsx`.
- Native Rust titlebar perching (`perching.rs` + `clickthrough.rs`) using anonymous foreground window geometry only (no window titles captured), mixed-DPI & multi-monitor safe clamping, plus floor fallback.
- Accessible Pet controls (`tabIndex`, keyboard shortcuts `Enter`/`Space`/`S`/`R`/`P`/`Escape`, screen-reader labels, and `pet_reduced_motion` toggle).

Milestone 4 adds:
- Scoped one-time permission & approval broker (`agent/permissions.py`) with immutable `call_id`, `task_id`, canonical `args_hash`, and expiry; deny/timeout executes nothing.
- Built-in pure `asyncio` stdio JSON-RPC 2.0 MCP client & tool registry (`agent/mcp_client.py`) with redacted `env`, timeouts, and 16 KiB output caps.
- Native agent tool calling (`agent/tools.py`): the chat model calls connected MCP tools through LiteLLM function calling in a bounded loop (6 tool turns); every call needs UI approval, results return as untrusted data, and each step is shown in the chat (`chat.tool`) and audited.
- Asynchronous heartbeat scheduler (`agent/heartbeat.py`, OFF by default) with quiet hours, cooldowns, deduplication, and `interval`/`idle`/`app_change` triggers. Proactive `chat` triggers speak first through a hidden system cue (no fake user turn).
- Opt-in active-window title sharing (`share_active_window`, OFF by default, paused by Blindfold): a 1 Hz Rust watcher (`active_window.rs`) sends only the foreground title, debounced, with password/banking/sign-in/private windows replaced by "a private window" (re-filtered in `privacy.py`); it drives `app_change` triggers and `{{active_window}}`.
- Opt-in task-scoped screen vision (`agent/vision.py`) blocked by Blindfold and revoked immediately after capture, plus durable SQLite task/event audit logs and the **Agent & MCP** Studio tab (`AgentPanel.tsx`).
- OpenClaw computer-use agent gateway (`agent/openclaw.py`) behind `PermissionBroker` approvals, `/agent` & `/task` chat commands, and Gemini Live `do_task`/`task_status` tool hooks.
- Selectable Gemini Live model & voice presets (`CompanionPanel.tsx`), serialized click-to-toggle Whisper STT mic + VAD fallback, and `pagehide`/`pageshow` reload resilience across both windows. See [ARCHITECTURE.md](docs/ARCHITECTURE.md) for the complete system architecture and wire contracts.

Milestone 5 adds:
- Real 3D VRM (`three` + `@pixiv/three-vrm`) & Live2D (`pixi.js` + `pixi-live2d-display`, using user-supplied `live2dcubismcore.min.js` when installed and safe fallbacks otherwise).
- Long-term episodic memory (`memory/` with LanceDB + offline cosine fallback), prompt injection, and settings management/search/reindex UI.
- Modular voice adapters (`voice/`: Edge TTS, Kokoro, ElevenLabs `/with-timestamps`, GPT-SoVITS) with timed mouth visemes (`sil`, `aa`, `ih`, `ou`, `ee`, `oh`) across layered 2D, Live2D, and VRM.
- SillyTavern polish: `tiktoken` token counting (`tokenizer.py`), lorebook inclusion groups/scoring (`lorebook.py`), and Chat Completion preset JSON import/export (`presets.py`).
- Live MCP tool-calling check script (`tools/test_tool_calling_live.py`), multi-OS GitHub Actions release workflow (`.github/workflows/release.yml`), and signing/notarization guide ([RELEASING.md](docs/RELEASING.md)).

Workbench & Direct Completion Backends add:
- Direct async text-completion drivers (`backends/text_completion.py`) alongside LiteLLM (`koboldcpp`, `llamacpp`, `ooba_text`, `novelai`, `horde`), 19-provider catalog (`backends/catalog.py`), 8 model-family presets, Instruct formatting (`backends/instruct.py`), DRY/XTC/Mirostat/typical-p/top-a/TFS samplers, and live model discovery (`backend.list_models`).
- Modular Workbench subsystems (`workbench/`): Regex post-processing (`regex_engine.py`), pipe-chained STscript & Quick Replies (`stscript.py`), multi-character Group Chats (`groups.py`), scoped File RAG Data Bank (`databank.py`), built-in Image Generation & Translation extensions (`extensions.py`), authenticated `/generated/{filename}` asset serving, and 8-language Studio UI i18n (`lib/i18n.ts`).

Pending environment/key tasks: OS keychain secret encryption, running live tool tests against your LM Studio/cloud keys, installing `npm` + `lancedb` locally & rebuilding the installer, and supplying signing certificates / Live2D Cubism Core.
See the [source-backed parity map](docs/SILLYTAVERN_COMPATIBILITY.md).

## Scaffold and run Milestone 1

Developer prerequisites: Node.js 22.12+ (or compatible newer LTS), Python 3.11+, stable
Rust, and the Tauri desktop platform build prerequisites. Windows needs MSVC C++ build
tools and WebView2; macOS needs Xcode tools; Linux needs WebKitGTK/system build packages.
These are build requirements; the installer bundles the Python runtime.

From the repository root in PowerShell:

```powershell
python -m venv sidecar/.venv
./sidecar/.venv/Scripts/python.exe -m pip install -e './sidecar[dev]'
npm ci
npm run dev
```

On macOS/Linux use `sidecar/.venv/bin/python`. `npm run dev` starts Vite and Tauri;
Rust starts the venv sidecar, receives its random free port and keeps the per-launch
authentication token in memory. Override `PHOEBE_PYTHON` only for a custom developer
interpreter. The tray provides Studio, pet visibility and Quit actions.

In Studio → Model & prompts, choose the provider starting point, fill the exact model
ID, API endpoint and optional key, then save. Local OpenAI-compatible servers usually
use `openai/<loaded-model>` with their `/v1` URL. Ollama uses `ollama/<installed-model>`
with its server URL. For cloud providers clear the local API base and enter the actual
provider model ID and key. No model weights ship with M1.

Chat keys: Enter sends, Shift+Enter inserts a newline. Click Phoebe for quick reply /
head pat, drag her to move, double-click to toggle Studio. Close Studio to keep the
pet running; use the tray's Quit to stop both app and sidecar.

## WebSocket / IPC contract

The full tables are in [ARCHITECTURE.md](docs/ARCHITECTURE.md). Minimal flow:

```text
React -> Rust: sidecar_info() -> {port, token, ready, state, error}
React -> Python: ws://127.0.0.1:<port>/ws?token=<token>
React -> Python: hello -> hello.ok + state.snapshot
React -> Python: chat.send -> chat.message(user), chat.message(streaming),
                            avatar.emotion/action, chat.token*, chat.done
Python -> both windows: every shared state mutation
Pet -> Rust: set_hit_regions({rects: [bounds + optional alpha mask]})
Pet -> Rust: set_clickthrough_enabled({enabled}) during native dragging
Either window -> Rust: toggle_studio()
Rust -> windows: sidecar://status (state/port/error; never the auth token)
```

Every WS frame is `{v:1,type,id,re,ts,payload}`. Requests are Pydantic-validated;
received events are Zod-validated before state updates. A reconnect performs a fresh
hello/snapshot. Frames are not replayed and chat sends are not automatically retried.

## Verification

```powershell
npm run build:web
./sidecar/.venv/Scripts/python.exe -m pytest sidecar/tests -q
cargo test --manifest-path apps/desktop/src-tauri/Cargo.toml
npm run check:reference -- <path-to>/sillytavern_ref
```

The compatibility command requires Node's experimental VM-modules flag (already in
the script) and an external SillyTavern checkout. It loads only parser modules with
the small PNG test dependencies; it does not install or run SillyTavern.

Optional full UI integration, using a deterministic local model fixture through real
LiteLLM, with two browser windows, card import/export, prompt inspection and screenshots:

```powershell
./sidecar/.venv/Scripts/python.exe -m pip install playwright
./sidecar/.venv/Scripts/python.exe -m playwright install chromium
./sidecar/.venv/Scripts/python.exe tools/smoke_ui.py
```

The UI smoke test owns port 1420 temporarily and must run without another Vite instance.
Browser tests do not verify native cursor pass-through, tray behavior or desktop DPI.
Native Rust hit-test tests cover alpha/bounds logic; platform interaction needs native QA.

## Build one installer with Python included

Build on the destination OS/CPU architecture:

```powershell
./sidecar/.venv/Scripts/python.exe sidecar/tools/build_sidecar.py
npm run build
```

The builder emits `sidecar/dist/phoebe-sidecar/` with Python and installed provider
dependencies. The Tauri bundle copies that directory to the app's `sidecar/` resources.
Release Rust starts that executable directly; it never searches for system Python.
An onedir runtime avoids repeated temporary extraction while still shipping within
one installer. Installer output is under `apps/desktop/src-tauri/target/release/bundle/`.
Signing/notarization and clean-machine testing remain release requirements.

To repeat UI integration against the frozen runtime on Windows:

```powershell
$env:PHOEBE_SIDECAR_EXECUTABLE = (Resolve-Path sidecar/dist/phoebe-sidecar/phoebe-sidecar.exe).Path
./sidecar/.venv/Scripts/python.exe tools/smoke_ui.py
```

## Local data and resource behavior

The desktop supervisor passes Tauri's per-user app data directory to Python. SQLite
uses `phoebe.db` (WAL); sidecar logs go to `sidecar.log`. Settings, including provider
credentials, are currently local database values; credentials are not OS-keychain
encrypted yet. Standalone CLI data defaults are platform appropriate and can be
overridden with `--data-dir`. Quitting closes the supervised process.

Idle does not import LiteLLM, allocate voice/vector/3D engines, take screenshots or
call a model. Native hit testing polls at 20 Hz only while the pet is visible; the
layered rig animates at 12 FPS (20 during speech/actions), and idle motion can be
disabled. Sprite stills redraw only on state changes. No quantified idle RAM/CPU guarantee
has been established across platforms. Linux/Wayland cursor restrictions and macOS
transparent-window private API behavior need platform-specific QA.
