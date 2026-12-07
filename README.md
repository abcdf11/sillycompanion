# SillyCompanion

**SillyCompanion** is a standalone, local-first, cross-platform **desktop AI pet and SillyTavern-style workbench** for companion agents.

Built with **Tauri v2 (Rust)**, **React / strict TypeScript**, and a bundled **Python FastAPI AI sidecar**, SillyCompanion pairs a transparent, always-on-top desktop avatar overlay with a multi-backend roleplay studio, World Info engine, episodic memory, voice/Live runtime, and approval-gated MCP / OpenClaw automation—with no external SillyTavern server or system Python required in packaged releases.

> Existing root `python main.py` shortcuts now enter SillyCompanion; `--legacy` preserves the original PyQt application. See [Legacy Merge & Permissions](docs/LEGACY_MERGE.md), [Product Brief](docs/PRODUCT_BRIEF.md), [Architecture & Wire Contracts](docs/ARCHITECTURE.md), and [SillyTavern Compatibility](docs/SILLYTAVERN_COMPATIBILITY.md).

---

## Features

### Transparent Desktop Pet & Modular Avatars
- **Native Click-Through Overlay:** Always-on-top transparent pet window with adaptive native cursor polling and alpha-masked hit regions (`HitRegion` + `AlphaMask`), allowing full click-through over empty space and immediate interaction recovery over opaque pixels.
- **Desktop Embodiment:** Smooth dragging, DPI-safe cursor tracking, hopping roam, anonymous foreground titlebar perching (uses window rectangle geometry only—never reads titles or pixels), eye tracking, breathing/blinking, speech bubbles, head pats, quick-reply pills, keyboard accessibility, and reduced-motion support.
- **Modular Renderers:** Supports layered 2D rigs (`LayeredRenderer`), bounded-FPS sprite sheets (`SpriteRenderer`), lazy-loaded Pixi **Live2D** (`Live2DRenderer`, with user-supplied `live2dcubismcore.min.js` and safe fallbacks), and lazy-loaded Three.js / WebGL2 **3D VRM** (`VrmRenderer`) with emotion/action tags and timed lip-sync visemes.

### SillyTavern-Style Roleplay & Workbench
- **Character Cards & Lineage Chats:** V1/V2/V3 PNG (`chara` + `ccv3` metadata) and JSON import/editor/export preserving unknown extension fields, alternate greetings, message swipes, atomic conversation branching, chat history/rename/delete, and SillyTavern JSONL export/import.
- **World Info / Lorebooks:** Global and embedded card lorebooks with keyword/bounded-regex matching, all four secondary-key logics (`AND_ANY`, `AND_ALL`, `NOT_ANY`, `NOT_ALL`), recursion, timed sticky/cooldown/delay state, inclusion groups/scoring, `>=` token-budget cutoffs, and multi-depth injection.
- **Prompt Workbench & Inspector:** Drag-and-drop reorderable prompt blocks, Author's Note at depth, SillyTavern macros & variables, `tiktoken` token counting, Chat Completion preset JSON import/export, and a live **Prompt Inspector** showing token budgets, block attribution, lorebook activations, episodic memories, and Data Bank hits.
- **Swiss-Army-Knife Workbench Tools:**
  - **Multi-Character Group Chats** (`natural`, `list`, `pooled`, and `manual` speaker turns, muted members, self-response control, per-speaker message attribution).
  - **Regex Post-Processing Scripts** (`user_input`, `ai_output`, `prompt` placements, depth bounds, trim strings).
  - **STscript & Quick Replies** (pipe-chained commands with `{{pipe}}`, `/setvar`, `/getvar`, `/addvar`, `/flushvar`, `/roll`, `/if`, `/echo`, `/emote`, `/action`, `/walk`, `/clear`, `/agent`, `/task`, `/imagine`, `/translate`, `/send`).
  - **Scoped Data Bank (File RAG)** (chunked file/text indexing and retrieval scoped to `global`, `character`, or `chat`).
  - **Built-In Extensions:** Image Generation (`pollinations`, Automatic1111, ComfyUI, OpenAI) served via authenticated `/generated/{filename}` routes, and Translation (`llm`, LibreTranslate, DeepL) per message or manually.
  - **Multi-Language UI (`i18n`):** English (`en`), Tiếng Việt (`vi`), 日本語 (`ja`), 中文 (`zh`), 한국어 (`ko`), Español (`es`), Français (`fr`), and Deutsch (`de`).

### Chat & Direct Text Completion Backends
- **19-Provider Catalog:** Switch cleanly between LiteLLM **Chat Completion** routes (LM Studio, Ollama, OpenAI, Anthropic, Gemini, OpenRouter, etc.) and direct async **Text Completion** drivers (**KoboldCpp**, **llama.cpp**, **Oobabooga / TabbyAPI / vLLM**, **NovelAI**, **AI Horde**).
- **Instruct Templates & Model Presets:** Built-in Instruct formatting (`chatml`, `llama3`, `gemma`, `mistral`, `deepseek`, `raw`), 8 model-family sampler/instruct presets, live backend model discovery, and extended samplers (`DRY`, `XTC`, `Mirostat`, `typical_p`, `top_a`, `tfs`, `smoothing_factor`, banned tokens, stop strings).

### Voice, Vision, Memory & Safe Agent Automation
- **Voice & Gemini Live:** Local Whisper STT push-to-talk/toggle microphone with VAD fallback, modular TTS (**Edge**, **Kokoro**, **ElevenLabs**, **GPT-SoVITS**) with timed visemes (`sil`, `aa`, `ih`, `ou`, `ee`, `oh`), and opt-in **Gemini Live** sessions with selectable models/voices and OpenClaw task tools.
- **Episodic Memory:** Durable SQLite WAL storage paired with semantic long-term memory recall (`LanceDB` with offline cosine fallback), search, reindexing, and per-character clearing.
- **Security & Privacy Guardrails:**
  - Built-in stdio **MCP** client, **OpenClaw** computer-use gateway, opt-in **Heartbeat** triggers (`interval`, `idle`, `app_change`), and task-scoped vision (`vision.py`).
  - Card text, lorebooks, Data Bank excerpts, MCP outputs, and tool results are treated strictly as untrusted data; privileged executions gate on UI approvals (`PermissionBroker` with immutable `call_id` and argument hash verification).
  - Loopback-only (`127.0.0.1`) sidecar binding with per-launch token authentication, origin checks, and secret redaction/boolean masking (`SECRET_KEYS`).
  - One-click **Blindfold** mode immediately revokes vision grants and blocks screen/window sharing.

---

## Architecture & Monorepo Layout

```text
studio/
  apps/desktop/
    src/
      avatar/                 layered, sprite, lazy Live2D, lazy WebGL2 VRM renderers
      lib/                    WebSocket client, Zustand store, i18n, desktop IPC adapter
      pet/                    transparent pet overlay, speech bubble, quick reply, controls
      studio/                 chat, history/branching, workbench, avatars, characters, lorebooks, settings
      protocol.ts             typed requests and Zod-validated server events
    src-tauri/
      src/                    sidecar supervision, alpha hit-testing, titlebar perching, tray/windows
      capabilities/           window permissions
      tauri*.conf.json         development and installer configuration
  sidecar/
    phoebe_sidecar/
      backends/               19-provider catalog, 8 model presets, Instruct templates, direct text drivers
      workbench/              regex scripts, STscript pipes, group chats, Data Bank RAG, image/translation
      agent/                  MCP client, PermissionBroker, OpenClaw gateway, heartbeat, scoped vision
      memory/                 LanceDB + local cosine episodic memory & embeddings
      voice/                  Edge, Kokoro, ElevenLabs, GPT-SoVITS + timed visemes
      legacy/                 adapted voice, Gemini Live, web/screen/PC helpers
      app.py, llm.py, lorebook.py, prompt.py, cards.py, presets.py, store.py, protocol.py
    tests/                    pytest suite (cards, lorebook, M2-M5, workbench, OpenClaw, security)
    tools/                    default card builder and PyInstaller --onedir runtime packager
  tools/
    desktop.mjs               Tauri launcher with Rust PATH discovery
    smoke_ui.py               Playwright + LiteLLM UI integration smoke test
    test_tool_calling_live.py live MCP tool-calling check script
    sillytavern-compat/       cross-check script against an external SillyTavern checkout
  docs/                       ARCHITECTURE.md, PRODUCT_BRIEF.md, SILLYTAVERN_COMPATIBILITY.md, RELEASING.md
```

Both `PetWindow` and `StudioWindow` synchronize over versioned loopback WebSocket frames (`{v:1, type, id, re, ts, payload}`), while Python owns durable SQLite WAL state and Rust manages native windows, system tray, click-through hit testing, and sidecar lifecycle supervision. See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for full schemas and sequence diagrams.

---

## Quick Start (Development)

Prerequisites: **Node.js 22.12+**, **Python 3.11+**, **stable Rust**, and OS Tauri prerequisites (Windows MSVC build tools + WebView2, macOS Xcode tools, or Linux WebKitGTK packages).

From `studio/` (Windows PowerShell):

```powershell
python -m venv sidecar/.venv
./sidecar/.venv/Scripts/python.exe -m pip install -e './sidecar[dev]'
npm ci
npm run dev
```

On macOS/Linux, substitute `sidecar/.venv/bin/python`. Override `PHOEBE_PYTHON` only to point development runs at a custom Python interpreter.

### First Launch Setup
1. Open **Model & prompts** in Studio.
2. Pick a backend preset from the 19-provider catalog (or choose **Backend driver** + **API mode** directly), enter or **Fetch Models**, and save settings.
3. Chat from either the **Studio** dashboard or by clicking the **Desktop Pet** (`Enter` sends, `Shift+Enter` adds a newline, double-click Phoebe to toggle Studio, tray **Quit** exits both windows and the sidecar).

---

## Verification

```powershell
# Frontend TypeScript check & Vite bundle
npm run build:web

# Sidecar pytest suite
./sidecar/.venv/Scripts/python.exe -m pytest sidecar/tests -q

# Native Rust hit-test / shell tests
cargo test --manifest-path apps/desktop/src-tauri/Cargo.toml

# Cross-check SillyTavern card compatibility against an external checkout
npm run check:reference -- <path-to>/sillytavern_ref
```

Optional Playwright UI integration test (temporarily binds port `1420` without another Vite server running):

```powershell
./sidecar/.venv/Scripts/python.exe -m pip install playwright
./sidecar/.venv/Scripts/python.exe -m playwright install chromium
./sidecar/.venv/Scripts/python.exe tools/smoke_ui.py
```

---

## Building a Standalone Installer

Build on the target OS/CPU architecture to bundle Python and all installed dependencies (`sidecar/dist/phoebe-sidecar/`) directly inside the native installer:

```powershell
./sidecar/.venv/Scripts/python.exe sidecar/tools/build_sidecar.py
npm run build
```

Installer artifacts are emitted under `apps/desktop/src-tauri/target/release/bundle/`. Multi-OS CI workflows and signing/notarization steps are documented in [docs/RELEASING.md](docs/RELEASING.md).

---

## Status & Notes

- **Local Data:** SQLite (`phoebe.db` in WAL mode) and logs (`sidecar.log`) live inside Tauri's per-user app data directory (or `--data-dir` for standalone CLI runs).
- **Pending Environment / Release Items:** OS keychain encryption for stored provider credentials (currently persisted in the local database and masked from broadcasts), installing optional `lancedb` + running live hardware tool/voice QA against your target keys, supplying `live2dcubismcore.min.js` separately per Live2D SDK licensing if using Live2D models, and platform code-signing certificates.
- **No Continuous Idle Overhead:** Idle states avoid importing LiteLLM or allocating voice/vector/3D engines; native hit testing adapts polling (`50 ms` near cursor/motion, `250 ms` idle), and reduced-motion/blindfold modes further restrict activity.
