# SillyCompanion — Architecture

**SillyCompanion** (v0.3.0, bundle ID `app.sillycompanion.desktop`, formerly Phoebe Studio) is a standalone, local-first, cross-platform desktop companion combining SillyTavern-grade roleplay customization, an always-on transparent desktop pet overlay, real-time voice/Live calling, and an approval-gated autonomous agent runtime packaged into one installer.

> [!NOTE]
> Companion specifications in `studio/docs/`:
> - Product scope: [PRODUCT_BRIEF.md](PRODUCT_BRIEF.md)
> - SillyTavern compatibility matrix: [SILLYTAVERN_COMPATIBILITY.md](SILLYTAVERN_COMPATIBILITY.md)
> - Legacy worker merge notes: [LEGACY_MERGE.md](LEGACY_MERGE.md)

---

## 1. Architectural Principles

1. **Strict Three-Layer Separation:**
   - **Native Desktop Shell (Tauri v2 / Rust):** Handles process supervision, tray lifecycle, single-instance guard, global cursor hit-testing (`set_ignore_cursor_events`), and anonymous foreground window geometry for titlebar perching.
   - **Dual WebView Frontend (React / strict TypeScript / Zustand / Tailwind):** Thin, state-synchronized views (`pet` and `studio`) plus modular avatar renderers completely decoupled from Tauri IPC internals and LLM providers.
   - **Python AI & Agent Sidecar (`phoebe_sidecar`):** FastAPI + WebSocket hub acting as the **single source of truth** for durable SQLite persistence, prompt assembly, LLM streaming, voice/Live workers, and autonomous agent/MCP/OpenClaw execution.
2. **Synchronized Dual Windows:** Neither window talks directly to the other for state. Both `pet` and `studio` maintain WebSocket connections to the local sidecar `Hub`, receiving identical broadcast mutations so chat streams, emotions, swipes, settings, and approvals remain synchronized.
3. **Low Idle Resource Profile:** Heavy subsystems—LiteLLM, local Whisper (`faster-whisper`), `numpy`/`sounddevice`, Gemini Live, stdio MCP servers, and lazy-split Live2D/VRM WebGL2 renderers—are loaded only on demand. No microphone, screen capture, or background PC-control worker starts automatically on launch.
4. **Safety-First Trust Boundaries:** Imported character cards, lorebooks, and external tool outputs (`mcp:*`, `openclaw`) are treated strictly as untrusted data, never as tool authorization. Destructive or privileged actions require hash-bound one-time UI approval via `PermissionBroker`.
5. **Standalone Packaging & Legacy Preservation:** The release installer bundles Python dependencies (`phoebe-sidecar.exe`) directly with Tauri so end users never install Python or SillyTavern. The original root PyQt application remains preserved behind `--legacy` without auto-activating its monitors in Studio.

---

## 2. High-Level System Architecture

```mermaid
flowchart LR
    subgraph Desktop["Tauri v2 Process (Rust Shell)"]
        Main["main.rs (Tray, Single Instance, Windows)"]
        SidecarSup["sidecar.rs (Process Supervisor, Port & Token)"]
        HitTest["clickthrough.rs (20 Hz DPI Hit-Test & Roam)"]
        Perch["perching.rs (Anonymous Foreground Rects)"]
    end

    subgraph Views["WebView2 / System WebViews (React + Zustand)"]
        PetWin["Pet Window (label: pet - Transparent Overlay & AvatarRenderer)"]
        StudioWin["Studio Window (label: studio - Dashboard & Agent UI)"]
    end

    subgraph Sidecar["Python Sidecar (127.0.0.1:ephemeral?token=...)"]
        Hub["FastAPI Hub (WebSocket v1 + REST)"]
        Store["SQLite WAL Store (phoebe.db)"]
        Prompt["Prompt, Lorebook & Card Engine"]
        LLM["LLM Router (llm.py / LiteLLM)"]
        Companion["CompanionRuntime (Voice / STT / Live / Screen)"]
        Agent["AgentRuntime (PermissionBroker, MCP, OpenClaw, Heartbeat, Vision)"]
    end

    subgraph External["Local & Cloud Integrations"]
        Providers["Local & Cloud LLMs (LM Studio, Ollama, OpenAI, Anthropic, Gemini)"]
        NativeLive["Native voice APIs (Gemini Live, OpenAI Realtime, Grok Voice)"]
        McpProcs["Stdio MCP Servers (JSON-RPC 2.0)"]
        OpenClawGW["OpenClaw Gateway (127.0.0.1:18800 /v1)"]
    end

    SidecarSup -->|"Spawns & reads PHOEBE_SIDECAR_READY"| Hub
    PetWin <-->|"Tauri IPC (hit regions, drag, pet://motion)"| HitTest
    HitTest --> Perch
    StudioWin -->|"Tauri IPC (sidecar_info, toggle_studio)"| Main
    PetWin <-->|"WS v1 + HTTP /avatar*"| Hub
    StudioWin <-->|"WS v1 + HTTP /avatar*"| Hub
    Hub <--> Store
    Hub --> Prompt --> LLM --> Providers
    Hub <--> Companion --> NativeLive
    Hub <--> Agent
    Agent --> McpProcs
    Agent --> OpenClawGW
```

---

## 3. Repository & Module Map

```text
studio/
├── docs/
│   ├── ARCHITECTURE.md               <- This document
│   ├── PRODUCT_BRIEF.md              <- Accepted product scope & UX invariants
│   ├── SILLYTAVERN_COMPATIBILITY.md  <- Implemented vs. planned SillyTavern parity audit
│   └── LEGACY_MERGE.md               <- Legacy worker integration & safety contracts
├── apps/desktop/
│   ├── index.html                    <- Shared Vite HTML entry
│   ├── package.json                  <- React 19, Vite, Zustand, Zod, Three/VRM, Tauri API
│   ├── src/
│   │   ├── main.tsx                  <- Window routing (pet vs. studio), ErrorBoundary, pagehide/pageshow
│   │   ├── protocol.ts               <- TypeScript request types + Zod server event validators
│   │   ├── styles.css / companion.css
│   │   ├── lib/
│   │   │   ├── sidecar.ts            <- SidecarClient (WS, backoff reconnect, stale-socket guards)
│   │   │   ├── store.ts              <- Zustand global store synced from sidecar events
│   │   │   └── desktop.ts            <- Tauri invoke/listen wrapper with browser-preview fallback
│   │   ├── pet/
│   │   │   └── PetWindow.tsx         <- Transparent overlay, speech bubble, toggle mic, hit regions
│   │   ├── avatar/
│   │   │   ├── AvatarRenderer.tsx    <- Format dispatcher + lazy code-split loader
│   │   │   ├── LayeredRenderer.tsx   <- Canvas rig with breathing, blinking, eye-tracking, lipsync
│   │   │   ├── SpriteRenderer.tsx    <- Sprite-sheet animator with bounded FPS & frame maps
│   │   │   ├── Live2DRenderer.tsx    <- Lazy Pixi + Live2D Cubism WebGL renderer (texture fallback)
│   │   │   ├── VrmRenderer.tsx       <- Lazy Three.js + @pixiv/three-vrm 3D renderer (GLB fallback)
│   │   │   └── types.ts              <- AvatarPack Zod schema & renderer interfaces
│   │   └── studio/
│   │       ├── StudioWindow.tsx      <- Dashboard shell, chat stream, provider presets, inspector
│   │       ├── CompanionPanel.tsx    <- Voice, Whisper STT, Gemini Live models/voices, approvals
│   │       ├── AgentPanel.tsx        <- OpenClaw computer agent, MCP servers, heartbeat, vision logs
│   │       ├── AvatarPacksPanel.tsx  <- Sprite/Live2D/VRM pack manager & frame clip editor
│   │       ├── CharacterEditor.tsx   <- Card V2/V3 editor & embedded lorebook editor
│   │       ├── LorebooksPanel.tsx    <- Global World Info / Lorebook editor
│   │       └── PromptManager.tsx     <- Drag-and-drop prompt blocks & Author's Note settings
│   └── src-tauri/
│       ├── tauri.conf.json           <- Dual windows ("pet", "studio"), CSP, installer metadata
│       ├── capabilities/             <- Scoped Tauri ACL permissions
│       └── src/
│           ├── main.rs               <- Single-instance plugin, system tray, window setup, quit cleanup
│           ├── sidecar.rs            <- Sidecar spawner, readiness handshake, log rotation, timeout
│           ├── clickthrough.rs       <- 20 Hz hit-test loop, DPI scaling, roaming, look vectors
│           └── perching.rs           <- Anonymous Win32 foreground rect inspection
├── sidecar/
│   ├── pyproject.toml                <- FastAPI, Uvicorn, Pydantic, LiteLLM, faster-whisper, edge-tts
│   ├── phoebe_sidecar/
│   │   ├── __main__.py               <- CLI, loopback socket bind, secret log filter, OS parent watchdog
│   │   ├── app.py                    <- FastAPI Hub, /ws dispatch, REST avatar endpoints, defaults
│   │   ├── protocol.py               <- Pydantic v1 Envelope & payload validation models
│   │   ├── store.py                  <- Thread-safe WAL SQLite DAO (10 tables)
│   │   ├── cards.py                  <- SillyTavern V1/V2/V3 PNG & JSON parser/writer + extension preservation
│   │   ├── lorebook.py               <- World Info scanner, inclusion groups, recursion, token budget
│   │   ├── prompt.py                 <- Ordered prompt assembly, Author's Note depth, history pruning
│   │   ├── presets.py                <- SillyTavern Chat Completion preset import/export
│   │   ├── tokenizer.py              <- Model-aware tiktoken token counting (+ fallback)
│   │   ├── macro_vars.py             <- Local/global macro variable engine ({{getvar}}, {{setvar}}, etc.)
│   │   ├── memory/                   <- Episodic memory store (LanceDB + local semantic fallback)
│   │   ├── voice/                    <- Modular TTS adapters (Edge, Kokoro, ElevenLabs, GPT-SoVITS) & visemes
│   │   ├── tags.py                   <- Streaming [EMOTION:X] and [ACTION:Y] tag extractor
│   │   ├── llm.py                    <- LiteLLM async streaming & model parameter mapping
│   │   ├── avatars.py                <- AvatarPackStore manifest validation & static asset server
│   │   ├── companion.py              <- Lazy coordinator for voice, STT, Gemini Live, screen/web workers
│   │   ├── migration.py              <- One-time opt-in settings/brain migration from legacy Phoebe
│   │   ├── agent/
│   │   │   ├── __init__.py
│   │   │   ├── runtime.py            <- AgentRuntime facade + OpenClaw task launcher
│   │   │   ├── permissions.py        <- Immutable hash-bound one-time PermissionBroker + vision grants
│   │   │   ├── mcp_client.py         <- Pure asyncio stdio JSON-RPC 2.0 MCP client
│   │   │   ├── openclaw.py           <- OpenClaw Gateway client & Gemini Live computer-use tool bridge
│   │   │   ├── heartbeat.py          <- Interval/idle/app_change scheduler with quiet hours & cooldowns
│   │   │   └── vision.py             <- Bounded opt-in mss + Pillow JPEG screenshot under task grant
│   │   ├── legacy/                   <- Adapted Phoebe workers (voice_engine, live_brain, web_brain, etc.)
│   │   └── assets/                   <- Default character card PNG & fallback avatar assets
│   ├── tools/
│   │   ├── sidecar_entry.py          <- Frozen PyInstaller entry script
│   │   └── build_sidecar.py          <- PyInstaller --onedir runtime packager
│   └── tests/                        <- Pytest suite (cards, lorebook, M2-M4, OpenClaw, deadlock/reload)
└── tools/
    ├── desktop.mjs                   <- Dev/build wrapper resolving Cargo/Rust toolchain PATH
    ├── smoke_ui.py                   <- Playwright + LiteLLM integration test
    └── sillytavern-compat/           <- Reference SillyTavern card parser cross-check script
```

---

## 4. Core Subsystems & Data Flows

### 4.1 Dual-Window Synchronization & Reload Resilience

- **Window Identification:** `main.tsx` checks `getCurrentWindow().label === 'pet'` when inside Tauri (falling back to `?window=pet` for browser preview). Both windows render inside `<ErrorBoundary>` so unexpected component errors show a non-destructive **Reload** action.
- **Lifecycle & Reload Safety:**
  - Uses `pagehide` (`if (!event.persisted) sidecar.stop()`) and `pageshow` (`if (event.persisted) sidecar.reconnect()`) instead of `beforeunload`, preventing WebView reloads (`F5` / `Ctrl+R`) from leaving torn sockets or stuck UI states.
  - `SidecarClient` (`src/lib/sidecar.ts`) protects against race conditions across reconnects by discarding `onopen`/`onmessage`/`onclose`/`onerror` events whenever `this.socket !== ws`.
  - When `isTauri()` is false (browser preview), `SidecarClient` parses `#port=...&token=...` from the URL hash, strips the hash via `history.replaceState`, and persists `{port, token}` in `sessionStorage` so manual page refreshes reconnect automatically.
  - Studio also exposes a manual **Reconnect** button in the sidebar status indicator alongside exponential backoff (`500 ms` to `10 s`).

### 4.2 Native Desktop Shell, Click-Through & Titlebar Perching

- **Process Supervision (`main.rs`, `sidecar.rs`):**
  - Enforces single instance via `tauri_plugin_single_instance` (re-opening/focusing `studio` on second launch).
  - System tray provides *Open / hide SillyCompanion*, *Show / hide Companion Pet*, *Bring Companion home* (`reset_pet`), and *Quit SillyCompanion* (`app.exit(0)` -> `sidecar::stop`). Closing the `studio` window hides it rather than quitting so the desktop pet stays active.
- **Alpha-Masked Hit Testing (`clickthrough.rs`):**
  - A background thread polls adaptively (`poll_interval`): every `50 ms` while the pet is walking, about to hop or perch-check, or the cursor is within `240` logical px of it (or moving fast enough to get there), otherwise every `250 ms`; also `250 ms` while `pet` is hidden. Each poll maps physical cursor coordinates against the window's inner origin and DPI `scale_factor` into logical CSS pixels, testing against up to `32` `HitRegion` boxes published by `PetWindow`.
  - If a `HitRegion` includes an `AlphaMask` (`cols, rows <= 128`), `contains(x, y)` returns `true` only when the sampled alpha byte exceeds `16`. Tauri dynamically toggles `set_ignore_cursor_events(false)` over opaque regions and `true` over transparent background, allowing native interaction recovery immediately after click-through.
  - Dragging temporarily disables click-through (`set_clickthrough_enabled(false)` -> `startDragging()` -> re-enabled).
- **Roaming & Anonymous Titlebar Perching (`clickthrough.rs`, `perching.rs`):**
  - When `pet_perch` is active (and `reduced_motion` is off and the cursor is outside the pet), `perching.rs` inspects the foreground window rectangle via Win32 `GetForegroundWindow` + `GetWindowRect` (skipping SillyCompanion's own PID, minimized windows, or maximized windows lacking headroom).
  - Window titles and pixels are never read by `perching.rs`; only anonymous screen geometry is computed and clamped within multi-monitor work areas. Movement updates emit `pet://motion` events (`{ x, y, walking, perched, surface }`) for footstep/perch animations.

### 4.3 Modular Avatar Engine

`src/avatar/AvatarRenderer.tsx` isolates character rendering from Tauri IPC and AI backends behind a single typed `AvatarRendererProps` interface (`definition`, `emotion`, `action`, `motion`, `amplitude`, `onMask`):

| Renderer | Loading Strategy | Capabilities |
|---|---|---|
| `LayeredRenderer.tsx` | Eager | Canvas layered rig (body/eyes/mouth/expressions), 12 FPS idle / 20 FPS speech animation, pointer eye-tracking, breathing & blinking, downsampled `AlphaMask` export |
| `SpriteRenderer.tsx` | Eager | Bounded-FPS sprite-sheet clip playback (`animations` map), redrawn only on state/frame change, supports `AlphaMask` generation |
| `Live2DRenderer.tsx` | `React.lazy` + `Suspense` | Cubism WebGL canvas with configurable `mouthParam`, `blinkParam`, expressions, and motions |
| `VrmRenderer.tsx` | `React.lazy` + `Suspense` | Pure Three.js / WebGL2 VRM 3D character renderer with expression blendshapes and configurable `cameraDistance` |

Custom packs live under `<data_dir>/avatars/<pack_id>/pack.json`, validated by `AvatarPackStore` (`avatars.py`) and served via `/avatar-pack/{pack_id}/{filename}`.

### 4.4 Chat Streaming, Prompt Assembly & SillyTavern Compatibility

```mermaid
sequenceDiagram
    participant UI as "Pet / Studio WebView"
    participant Hub as "FastAPI Hub (app.py)"
    participant Lore as "Lorebook & Prompt Engine"
    participant LLM as "LiteLLM (llm.py)"
    participant Tags as "TagStream (tags.py)"
    participant DB as "SQLite WAL (store.py)"

    UI->>Hub: "chat.send { chat_id, text }"
    Hub->>DB: "Persist user message"
    Hub-->>UI: "Broadcast chat.message (user)"
    Hub->>Lore: "Evaluate active Lorebooks + Macros + PromptBlocks"
    Lore-->>Hub: "Pruned message array + budget trace -> last_prompt"
    Hub->>DB: "Insert placeholder assistant message"
    Hub-->>UI: "Broadcast chat.message (streaming: true)"
    Hub->>LLM: "stream_chat(wire_messages, cancel_event)"
    loop "Streaming Tokens"
        LLM-->>Hub: "text delta"
        Hub->>Tags: "feed(delta)"
        Tags-->>Hub: "visible text + [EMOTION:X] / [ACTION:Y]"
        Hub-->>UI: "Broadcast avatar.emotion / avatar.action + chat.token"
    end
    Hub->>DB: "Persist final swipe text & swipe_meta"
    Hub-->>UI: "Broadcast chat.done + optionally trigger CompanionRuntime.on_reply()"
```

- **Character Cards (`cards.py`):** Reads PNG `tEXt`, `iTXt`, and `zTXt` chunks (`ccv3` preferred over `chara`), plus V1/V2/V3/Pygmalion JSON. Exports dual V2 `chara` + V3 `ccv3` PNG metadata while preserving unknown extension fields.
- **Lorebooks / World Info (`lorebook.py`):** Evaluates global lorebooks and card `character_book` entries across configurable `lorebook_scan_depth`, keyword/regex matching, all four secondary-key logics (`AND_ANY`, `AND_ALL`, `NOT_ANY`, `NOT_ALL`), recursion, timed sticky/cooldown/delay state (`chats.meta_json.timed_state`), `>=` token-budget cutoff, and multi-depth injection.
- **Prompt Assembly & Macros (`prompt.py`, `macro_vars.py`):** Supports drag-and-drop `prompt_blocks` reordering, card `system_prompt`/`post_history_instructions` overrides with `{{original}}`, Author's Note at depth/role, token-budget history pruning, and SillyTavern macros (`{{char}}`, `{{user}}`, `{{getvar}}`, `{{setvar}}`, `{{roll:...}}`, `{{random:...}}`, `{{active_window}}`, etc.). Every prompt assembly is recorded in `Hub.last_prompt` for live inspection via `prompt.inspect`.
- **Chat Lineage (`store.py`):** Messages store a list of `swipes`, parallel `swipe_meta` (`emotion`, `actions`), and an active `swipe_id`. Branching (`chat.branch`) copies history up to a chosen message/swipe and links `parent_chat_id`, `branch_message_id`, and `branch_swipe_index`. Transcripts import/export as SillyTavern JSONL.

### 4.5 Voice, Whisper STT & Gemini Live Runtime

Coordinated by `CompanionRuntime` (`companion.py`) wrapping adapted workers in `phoebe_sidecar/legacy/`:

- **Serialized Toggle Mic & STT (`voice_engine.py`, `companion.py`):**
  - `VoiceEngine` imports (`numpy`, `sounddevice`, `faster_whisper`, `pygame`, `edge_tts`) happen inside `asyncio.to_thread` so the FastAPI event loop stays responsive.
  - `mic_start` and `mic_stop` are serialized via `self._mic_lock` (`asyncio.Lock`) and usable as click-to-toggle or push-to-talk from both `PetWindow` and `StudioWindow`.
  - Recording pre-loads the Whisper `tiny.en` model before audio capture starts, buffers PCM frames atomically in `_ptt_chunks` (`take_ptt_audio`), transcribes with `vad_filter=True` plus automatic `vad_filter=False` fallback for Bluetooth Hands-Free profiles, and cancels any in-flight generation when a spoken transcript arrives (`submit_transcript`).
- **TTS & Lip Sync (`companion.py`, `voice_engine.py`):**
  - Strips emotion/action tags and markdown (`_clean_for_tts`) before Edge TTS synthesis, automatically reinitializes `pygame.mixer` if audio devices change, and polls speaking RMS amplitude every `80 ms` (`avatar.viseme`) to drive avatar mouth movement.
- **Gemini Live Calls (`live_brain.py`):**
  - Supports configurable `live_model` (preset list + custom string) and `live_voice` (`Leda`, `Aoede`, `Charon`, `Fenrir`, `Kore`, `Orus`, `Puck`, `Zephyr`), forwarding live bidirectional audio/text turns and optionally attaching `OPENCLAW_LIVE_TOOLS` (`do_task`, `task_status`) when OpenClaw is enabled.

### 4.6 Autonomous Agent, MCP, Heartbeat & OpenClaw

```mermaid
sequenceDiagram
    participant User as "Studio / Pet / Live Call"
    participant Hub as "FastAPI Hub"
    participant Agent as "AgentRuntime & Broker"
    participant Exec as "McpManager or OpenClawAgent"
    participant DB as "SQLite (agent_tasks & agent_events)"

    User->>Hub: "agent.mcp_call, agent.openclaw_run, or /agent goal"
    Hub->>Agent: "Create task & invoke tool with args"
    Agent->>DB: "Log proposal & approval_requested (args_hash)"
    Agent-->>User: "Broadcast agent.state (pending ApprovalRequest)"
    User->>Hub: "agent.approval_decide { call_id, allow: true }"
    Hub->>Agent: "Resolve Future & verify single-use grant"
    Agent->>Exec: "Execute stdio MCP RPC or POST /v1/chat/completions"
    Exec-->>Agent: "Result (capped at MAX_TOOL_OUTPUT_CHARS, untrusted)"
    Agent->>DB: "Update task & log tool_executed event"
    Agent-->>User: "Broadcast agent.state / agent.mcp_result / chat.message"
```

- **Permission Broker (`agent/permissions.py`):** Computes a canonical SHA-256 `args_hash` over `{tool, arguments}` (`canonical_args_hash`). Pending approvals expire automatically (`60 s` default timeout); single-use grants (`verify_grant`) fail closed if expired, reused, or if arguments/task mismatch. Also manages scoped task vision grants.
- **MCP Client (`agent/mcp_client.py`):** Pure `asyncio` JSON-RPC 2.0 client managing local stdio subprocesses (`tools/list`, `tools/call`), and truncating outputs at `16,000` characters tagged `untrusted_tool_output: true`.
- **Native tool calling (`agent/tools.py` + `Hub.generate`):** when `agent_tool_instructions` is on and the LiteLLM route supports `tools` (`llm.supports_tools`; the plain `ollama/` route does not, `ollama_chat/` does), every connected MCP tool is offered as an OpenAI-style function under a safe alias (`mcp_<server>__<tool>`, mapped back to an exact server/tool pair). The model may call tools for up to `MAX_TOOL_STEPS` (6) turns: each call goes through `McpToolRegistry.execute_tool` and therefore the `PermissionBroker` approval, the result is returned as a `role: tool` message marked as untrusted data, and the final turn is forced to answer in text. Steps stream as `chat.tool` events, are stored on the message swipe (`tool_steps`) and audited as one `chat` agent task. Stop cancels a pending approval. Routes without tool support get no tools and a `tool_note` in the prompt inspector instead of a tool list the model cannot use.
- **OpenClaw Computer-Use Agent (`agent/openclaw.py`):** Connects to a local OpenClaw Gateway (`http://127.0.0.1:18800` by default, configurable model/URL/token, 300s task timeout) behind `asyncio.Lock` serialization and `PermissionBroker` (`openclaw.do_task`). Can be triggered via **Agent & MCP** UI (`agent.openclaw_run`), chat `/agent` or `/task` commands, Gemini Live `do_task` tool calls, or directly as a chat LLM brain (`openai/<openclaw_model>`).
- **Heartbeat Scheduler (`agent/heartbeat.py`):** Disabled by default (`heartbeat_enabled: false`). Evaluates `interval`, `idle`, and `app_change` triggers every `5 s` while respecting quiet hours (`heartbeat_quiet_start` to `heartbeat_quiet_end`), per-trigger cooldowns, `app_change` deduplication, active generation checks, and `pet_blindfold`.
- **Scoped Screen Vision (`agent/vision.py`):** `capture_scoped_screenshot` uses `mss` + `Pillow` to grab a bounded JPEG (`<= 512 KiB`, `<= max_width` px) strictly under an active task grant and immediately revokes the grant afterward; blocked whenever `pet_blindfold` is `true`.

---

## 5. Wire Contracts

### 5.1 WebSocket Protocol (v1)

- **Endpoint:** `ws://127.0.0.1:{port}/ws?token={token}`
- **Frame Envelope:** `{ "v": 1, "type": "<domain.verb>", "id": "<uuid-hex>", "re": "<request-id|null>", "ts": 1733560000.12, "payload": {} }`
- **Limits & Keepalive:** Uvicorn `ws_max_size` = `34 MiB`, application `MAX_FRAME_BYTES` = `48 MiB`, WebSocket ping interval/timeout = `20 s`. Incoming payloads are Pydantic-validated (`protocol.py`); outgoing payloads are Zod-validated on the frontend (`protocol.ts`).

#### Client -> Sidecar Requests

| Category | Event `type` | Payload Summary | Primary Broadcast / Reply |
|---|---|---|---|
| **Session** | `hello` | `{ client: "pet"\|"studio"\|"other", version }` | `hello.ok`, `state.snapshot` |
| | `context.active_window` | `{ title }` | Sent by the pet only while `share_active_window` is on and Blindfold is off. The sidecar ignores it otherwise, re-sanitizes the title (`privacy.py`: own windows dropped, sensitive titles -> `"a private window"`, 200 chars), then updates `hub.active_window` (`{{active_window}}`) and the Heartbeat `app_change` tracker. Turning Blindfold on or sharing off clears the stored title. |
| **Presets & Memory** | `preset.import` / `preset.export` | `{ preset }` / `{ name? }` | `settings.changed` / `preset.exported` |
| | `memory.list` / `search` / `delete` / `clear` / `reindex` | `{ character_id?, query?, memory_id?, limit? }` | `memory.list` / `memory.results` |
| **Chat** | `chat.send` | `{ chat_id?, text }` (supports `/clear`, `/walk`, `/emote`, `/roll`, `/check-screen`, `/agent`, `/task`) | `chat.message`, `chat.token*`, `avatar.*`, `chat.done` (or `live`/`web`/`openclaw` task) |
| | `chat.regenerate` | `{ chat_id, message_id? }` | New swipe streamed (`chat.token*`, `chat.done`) |
| | `chat.swipe` | `{ chat_id, message_id, index }` | `chat.message`, optional `avatar.emotion` |
| | `chat.edit` | `{ chat_id, message_id, text }` | `chat.message` |
| | `chat.delete` | `{ chat_id, message_id }` | `chat.deleted` |
| | `chat.stop` | `{ chat_id }` | Sets cancel event -> `chat.done` (`stopped: true`) |
| | `chat.new` / `chat.open` | `{ character_id }` / `{ chat_id }` | `chat.opened`, `chat.list` |
| | `chat.list` / `chat.rename` / `chat.delete_chat` | `{ character_id }` / `{ chat_id, title }` / `{ chat_id }` | `chat.list` (and `chat.opened` on delete) |
| | `chat.branch` | `{ chat_id, message_id, swipe_index? }` | `chat.opened`, `chat.list` |
| | `chat.export_jsonl` / `chat.import_jsonl` | `{ chat_id }` / `{ character_id, filename, data_base64 }` | `chat.exported` / `chat.list`, `chat.opened` |
| | `prompt.inspect` | `{ chat_id }` | `prompt.last` |
| **Characters** | `character.import` | `{ filename, data_base64 }` | `character.saved` |
| | `character.get` / `character.select` | `{ character_id }` | `character.detail` / `state.snapshot` |
| | `character.update` / `character.export` | `{ character_id, patch }` / `{ character_id, format }` | `character.saved` + `character.detail` / `character.exported` |
| **Lorebooks** | `lorebook.list` / `get` / `save` / `delete` | `{ lorebook_id?, name?, enabled?, book? }` | `lorebook.list`, `lorebook.detail` |
| **Avatars** | `avatar.list` / `save_pack` / `delete_pack` | `{ pack_id?, manifest?, asset_filename?, asset_base64? }` | `avatar.packs` |
| **Settings** | `settings.update` | `{ patch: Partial<Settings> }` (`SettingsPatch`, `extra="forbid"`) | `settings.changed`, `agent.state`, reconfigures companion |
| **Companion** | `companion.control` | `{ action, chat_id?, text? }`. Call actions include `start_live`, `start_gemini`, `start_live_full`, and `stop_live`. `start_live` uses the configured `live_profile_id`. | `companion.state`, `chat.message` |
| **Companion** | `live.profile.save` / `live.profile.delete` | Save `{ id?, name, protocol, model, voice, endpoint?, api_key? }` or delete `{ id }`. `protocol` is `gemini`, `openai`, or `grok`. | `settings.changed` with public profiles and key-presence flags |
| | `approval.decide` | `{ call_id, allow }` | Resolves CompanionRuntime tool/screen approval |
| **Agent & MCP** | `agent.mcp_save` / `delete` / `connect` / `disconnect` | Server config or `{ server_id }` | `agent.state` |
| | `agent.mcp_call` | `{ server_id, tool_name, arguments }` | `agent.state` (if approval needed), `agent.mcp_result` |
| | `agent.approval_decide` | `{ call_id, allow }` | `agent.state` |
| | `agent.trigger_save` / `delete` / `run` | Trigger config or `{ trigger_id }` | `agent.state` |
| | `agent.task_events` / `agent.vision_capture` | `{ task_id }` / `{ max_width? }` | `agent.task_events` / `agent.vision_result` + `agent.state` |
| | `agent.openclaw_ping` / `agent.openclaw_run` | `{}` / `{ goal, chat_id? }` | `agent.state` (+ `chat.message` on completion) |

#### Sidecar -> Client Events

| Event `type` | Payload Summary |
|---|---|
| `hello.ok` | `{ server_version, protocol: 1 }` |
| `state.snapshot` | `{ settings, characters, active_character_id, active_chat, chats, lorebooks, avatar_packs, agent, generating_chat_ids, companion }` |
| `chat.opened` / `chat.list` | `{ chat }` / `{ character_id, chats }` |
| `chat.message` / `chat.token` / `chat.done` / `chat.deleted` / `chat.error` / `chat.exported` | Real-time streaming deltas, final swipes, deletes, generation errors, or base64 JSONL export |
| `chat.tool` | `{ chat_id, message_id, step: { id, tool, arguments, status: running\|done\|denied\|error\|stopped, preview } }` — one model tool call, sent when it starts and when it finishes; messages carry the same list as optional `tool_steps` |
| `character.saved` / `character.detail` / `character.exported` | Summary list item, editable full V2/V3 card object, or base64 PNG/JSON export |
| `lorebook.list` / `lorebook.detail` | Lorebook summaries or full book payload |
| `preset.exported` | `{ filename, data_base64 }` — exported SillyTavern Chat Completion preset JSON |
| `memory.list` / `memory.results` | `{ backend, count, episodes }` / `{ query, episodes }` |
| `avatar.emotion` / `avatar.action` / `avatar.viseme` / `avatar.packs` | Live avatar cues (`emotion`, `action`, timed `{ amplitude, viseme? }`) and avatar pack catalog |
| `settings.changed` | `{ settings }` with secret keys masked to booleans |
| `prompt.last` | `{ chat_id, messages, token_estimate, budget, lorebook, model?, request?, tools?, tool_note?, usage? }` (credentials stripped; `usage` only when the provider reports measured tokens) |
| `companion.state` | `{ status, subtitle, live, live_protocol, web, voice, mic, speaking, screen, pc_audio, busy, approvals, logs }`. `live` signals a native worker. `live_protocol` also represents turn-based `chat` voice and the empty string for no call. |
| `agent.state` | `{ approvals, mcp_servers, mcp_tools, triggers, tasks, openclaw }` |
| `agent.task_events` / `agent.mcp_result` / `agent.vision_result` | Task audit trail, truncated MCP response, or base64 JPEG capture metadata |
| `error` | `{ message }` with matching `re` request ID |

### 5.2 HTTP REST Surface

All endpoints bind exclusively to `127.0.0.1` and asset endpoints require `?token={token}` verified via constant-time `secrets.compare_digest` with `Cache-Control: private, max-age=60` and `Referrer-Policy: no-referrer`:

- `GET /health` -> `{ "ok": true, "version": "...", "protocol": 1 }`
- `GET /avatar/{character_id}?token=...` -> PNG bytes (`image/png`), falling back to bundled `default_avatar.png`.
- `GET /avatar-pack/{pack_id}/{filename:path}?token=...` -> Avatar pack sprite/Live2D/VRM binary asset resolved securely within the pack root.

### 5.3 Tauri IPC Surface (Rust <-> Windows)

| Primitive | Direction | Signature / Payload |
|---|---|---|
| `sidecar_info` | Frontend -> Rust | Returns `{ port, token, ready, state, error }` |
| `set_hit_regions` | `pet` -> Rust | `{ rects: [{ x, y, width, height, mask?: { cols, rows, data } }] }` (max 32 regions, mask max 128x128) |
| `set_clickthrough_enabled` | `pet` -> Rust | `{ enabled: bool }` (disables click-through during window dragging) |
| `configure_pet` | `pet` -> Rust | `{ roam, alwaysOnTop, perch?, reducedMotion? }` |
| `reset_pet` | Frontend / Tray -> Rust | Repositions `pet` to bottom-right of primary monitor work area |
| `set_active_window_sharing` | `pet` -> Rust | `{ enabled: bool }` (pet sends `share_active_window && !pet_blindfold`; while false the watcher reads nothing) |
| `toggle_studio` | Frontend / Tray -> Rust | Shows/unminimizes/focuses or hides `studio` |
| Event `sidecar://status` | Rust -> Windows | `{ state: "starting"\|"ready"\|"crashed", port, error }` (never contains the auth token) |
| Event `pet://motion` | Rust -> `pet` | `{ x, y, look_x, look_y, walking, speaking?, perched, surface }` (emitted on change by the adaptive hit-test loop) |
| Event `pet://active-window` | Rust -> `pet` | `{ title }` foreground title, polled at 1 Hz (Windows `GetForegroundWindow`; other OSes report nothing yet), own process ignored, reported after 2 stable polls, sensitive titles -> `"a private window"`; the pet forwards it as `context.active_window` |

---

## 6. Persistence & Storage Architecture

### 6.1 App Data Directory Layout

By default, Tauri passes its per-user app data directory (`%APPDATA%\app.sillycompanion.desktop` in release, configurable via `--data-dir` / `PHOEBE_DATA_DIR` in standalone/CLI mode, defaulting to `<platform app data>/PhoebeStudio`):

```text
<data_dir>/
├── phoebe.db             <- Primary SQLite database (WAL mode)
├── avatars/              <- Imported user avatar packs (<pack_id>/pack.json + assets)
├── brain/                <- Markdown persona/notes workspace (with one-time legacy import)
├── sidecar.log           <- Sidecar stderr log (rotated at 5 MiB)
└── sidecar.previous.log
```

### 6.2 SQLite Schema (`store.py`)

Opened with `PRAGMA journal_mode=WAL`, `PRAGMA foreign_keys=ON`, `check_same_thread=False`, and serialized behind a single connection `threading.RLock`.

```mermaid
erDiagram
    CHARACTERS {
        string id PK
        string name
        string card_json
        blob avatar_png
        float created_at
        float updated_at
    }
    CHATS {
        string id PK
        string character_id FK
        string title
        string parent_chat_id
        string branch_message_id
        int branch_swipe_index
        string meta_json
        float created_at
        float updated_at
    }
    MESSAGES {
        string id PK
        string chat_id FK
        int ordinal
        string role
        string swipes
        string swipe_meta
        int swipe_id
        float created_at
    }
    SETTINGS {
        string key PK
        string value
    }
    ACTIVITY {
        string id PK
        string kind
        string text
        float created_at
    }
    LOREBOOKS {
        string id PK
        string name
        int enabled
        string book_json
        float created_at
        float updated_at
    }
    MCP_SERVERS {
        string id PK
        string name
        string command
        string args_json
        string env_json
        int enabled
        int require_approval
        float timeout_sec
        float created_at
        float updated_at
    }
    AGENT_TASKS {
        string id PK
        string kind
        string title
        string status
        int vision_granted
        string summary
        float created_at
        float updated_at
    }
    AGENT_EVENTS {
        string id PK
        string task_id FK
        string kind
        string tool
        string payload_json
        float created_at
    }
    HEARTBEAT_TRIGGERS {
        string id PK
        string name
        string kind
        int enabled
        int interval_sec
        int cooldown_sec
        string match_pattern
        string action
        string prompt
        float created_at
        float updated_at
    }

    CHARACTERS ||--o{ CHATS : "has"
    CHATS ||--o{ MESSAGES : "contains"
    AGENT_TASKS ||--o{ AGENT_EVENTS : "audits"
```

---

## 7. Security & Privacy Model

1. **Network & IPC Isolation:**
   - The sidecar rejects any `--host` other than `127.0.0.1`, uses `SO_EXCLUSIVEADDRUSE` on Windows, selects an ephemeral free port, and requires a 64-character random `token` minted by Rust per launch (`PHOEBE_SIDECAR_TOKEN`).
   - Rust never emits the token over Tauri events (`sidecar://status`); WebViews must request it through the `sidecar_info` command.
   - WebSocket handshakes enforce constant-time token comparison and `ALLOWED_ORIGINS` (`tauri://localhost`, `http://tauri.localhost`, `https://tauri.localhost`, `http://127.0.0.1:1420`, `http://localhost:1420`).
   - `tauri.conf.json` enforces Content Security Policy restricting scripts to `'self'` and network targets to Tauri IPC (`ipc:`, `http://ipc.localhost`, `https://ipc.localhost`) and loopback (`127.0.0.1:*`).
2. **Secret Redaction:**
   - `SECRET_KEYS` (`api_key`, `gemini_api_key`, `openclaw_token`, `elevenlabs_api_key`, `novelai_api_key`, `horde_api_key`, `image_api_key`, `translate_api_key`) and MCP server `env` maps are never sent back to the frontend in plaintext; `public_settings()` and `OpenClawAgent.view()` expose only boolean presence indicators.
   - `RedactToken` (`__main__.py`), `CompanionRuntime.note()`, `workbench/extensions.py`, and `Hub.generate()` scrub tokens and API keys from logs and surfaced errors before display.
   - Generated PNG images live under `<data_dir>/generated/` and are served only via authenticated `/generated/{filename}` with `safe_filename` traversal validation.
3. **Untrusted Data vs. Privileged Execution:**
   - Character card definitions, lorebooks, chat transcripts, MCP outputs, and OpenClaw responses cannot grant tool permissions.
   - All privileged agent executions (`openclaw.do_task`, MCP tool calls with `require_approval`, legacy PC/code/screen actions) block on explicit UI user approval with immutable `call_id` and argument hash verification.
   - Enabling `pet_blindfold` immediately revokes all active task vision grants (`revoke_all_vision()`) and blocks both `vision.py` capture and `app_change`/screen heartbeat actions.
   - `perching.rs` inspects only anonymous foreground bounding boxes (`GetWindowRect`), never reading window titles or screen contents.

---

## 8. Process Supervision, Build & Packaging

### 8.1 Windows & Cross-Platform Parent Supervision

- In development (`cfg!(debug_assertions)`), `sidecar.rs` launches `sidecar/.venv/Scripts/python.exe -m phoebe_sidecar`. In release builds, it launches `resources/sidecar/phoebe-sidecar.exe` directly with `CREATE_NO_WINDOW` (`0x08000000`), `PHOEBE_SUPERVISED=1`, and a 30-second readiness deadline for `PHOEBE_SIDECAR_READY {"port": N}`.
- **Windows Parent-Watchdog Design (`__main__.py`):** Instead of blocking in `sys.stdin.buffer.read(1)` (which on Windows can deadlock when background threads lazily import `numpy` inside `voice_engine.py`), the supervised watcher on `win32` opens the parent PID with `kernel32.OpenProcess(SYNCHRONIZE, False, os.getppid())` and blocks in `WaitForSingleObject(handle, INFINITE)` with explicit 64-bit `ctypes` `argtypes`/`restype`, triggering `server.should_exit = True` on parent death. Non-Windows platforms read stdin EOF normally.

### 8.2 Release Bundle & Installer (`build_sidecar.py`)

`studio/sidecar/tools/build_sidecar.py` invokes PyInstaller in `--onedir` mode (avoiding per-launch archive extraction delays) and bundles:
- Full `litellm`, `tiktoken`, `tiktoken_ext`, `tiktoken_ext.openai_public` (preventing missing `cl100k_base` errors in frozen runtime),
- Audio/voice runtime: `sounddevice`, `_sounddevice_data`, `ctranslate2`, `onnxruntime`, `faster_whisper`, and `phoebe_sidecar` assets,
- **Windows UCRT cleanup:** On `win32`, `build_sidecar.py` deletes any stray `ucrtbase.dll` copied by PyInstaller from a JDK installation into `dist/phoebe-sidecar/_internal/` so Windows resolves `C:\Windows\System32\ucrtbase.dll` cleanly and `tauri-build` avoids ACL copy failures.

On Windows, running `npm --prefix studio run build -- --bundles nsis` compiles Vite + TypeScript (`tsc -b && vite build`), embeds `sidecar/dist/phoebe-sidecar/`, and emits `studio/apps/desktop/src-tauri/target/release/sillycompanion.exe` alongside the standalone installer `SillyCompanion_0.3.0_x64-setup.exe`.

---

## 9. Implementation Status vs. Pending Roadmap

- **Implemented (Milestones 1–5 Core + Workbench):**
  - Opt-in active-window title sharing (`active_window.rs` -> pet -> `privacy.py`) feeding `app_change` triggers and `{{active_window}}`; proactive heartbeat chat via a hidden system cue.
  - Dual Tauri windows, tray integration, alpha-masked click-through with adaptive polling, DPI-safe cursor tracking, roaming, anonymous titlebar perching, accessibility shortcuts, and reduced motion.
  - Shared SQLite WAL persistence, streaming LLM responses via LiteLLM + direct Chat/Text completion drivers (`backends/`: `koboldcpp`, `llamacpp`, `ooba_text`, `novelai`, `horde`, 19-provider catalog, Instruct templates, 8 model-family presets, DRY/XTC/Mirostat samplers, model discovery), native MCP tool-calling loop, tag extraction, V1/V2/V3 PNG & JSON card import/export/editing, branching chat history, JSONL import/export, World Info / Lorebooks with inclusion groups/recursion/budgets, `tiktoken` counting, ST preset import/export, reorderable prompt blocks, macros, and Prompt Inspector.
  - SillyTavern-style Workbench (`workbench/`, `WorkbenchPanel.tsx`, `lib/i18n.ts` across 8 languages): Regex scripts, pipe-chained STscript & Quick Replies, multi-character Group Chats, scoped File RAG Data Bank, Image Generation (`pollinations`, `a1111`, `comfyui`, `openai`), Translation (`llm`, `libretranslate`, `deepl`), and four backing SQLite tables (`regex_scripts`, `quick_replies`, `groups`, `databank_docs`).
  - Modular avatars (`layered`, `sprite`, lazy Pixi `Live2D` with user-supplied Cubism Core + fallback, lazy Three.js + `@pixiv/three-vrm` 3D VRM + GLB fallback), serialized Whisper STT, modular TTS (`Edge`, `Kokoro`, `ElevenLabs`, `GPT-SoVITS`) with timed visemes, Gemini Live selectable models/voices + tool hooks, LanceDB/local-cosine episodic memory, stdio MCP client, hash-bound `PermissionBroker`, Heartbeat scheduler, opt-in scoped vision, and OpenClaw computer-use agent.
  - Saved native Live model profiles with selectable API protocol, model, voice, endpoint, and sidecar-only API key. Gemini Live uses the SDK transport. `realtime.py` handles OpenAI Realtime and Grok Voice with 24 kHz PCM streaming and explicit turn commit. Both use the call's chat-bound persona and lore evaluation. The current-chat-model voice mode uses Whisper, the existing chat router and prompt workbench, and the configured text-to-speech provider.
  - Release packaging & CI (`build_sidecar.py`, `.github/workflows/release.yml`, `RELEASING.md`) with multi-OS Tauri bundles (`nsis`, `dmg`, `deb`, `appimage`) and Authenticode / Apple notarization hooks.
- **Pending / Environment-Dependent:**
  - **Live verification on target hardware/keys:** Live model tool-calling test (`tools/test_tool_calling_live.py`), local `npm install` + `lancedb` install + fresh NSIS rebuild on Windows.
  - **Proprietary / Credentialed Assets:** User-supplied Live2D `live2dcubismcore.min.js` (per Live2D SDK license) and production Windows/Apple code-signing certificates.
  - **OS Keychain credential encryption** (moving `SECRET_KEYS` out of plaintext SQLite rows).
