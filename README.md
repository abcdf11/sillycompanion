# SillyCompanion

**SillyCompanion** is a standalone, local-first, cross-platform **desktop AI pet and SillyTavern-style workbench** for companion agents.

Built with **Tauri v2 (Rust)**, **React / strict TypeScript**, and a bundled **Python FastAPI AI sidecar**, SillyCompanion pairs a transparent, always-on-top desktop avatar overlay with a multi-backend roleplay studio, World Info engine, episodic memory, voice/Live runtime, and approval-gated MCP / OpenClaw automation—with no external SillyTavern server or system Python required in packaged releases.

> Existing root `python main.py` shortcuts now enter SillyCompanion; `--legacy` preserves the original PyQt application. See [Legacy Merge & Permissions](docs/LEGACY_MERGE.md), [Product Brief](docs/PRODUCT_BRIEF.md), [Architecture & Wire Contracts](docs/ARCHITECTURE.md), and [SillyTavern Compatibility](docs/SILLYTAVERN_COMPATIBILITY.md).

## Documentation

- **[Documentation Hub](docs/README.md)** — Overview of all guides and technical specs
- **[User Guide](docs/USER_GUIDE.md)** — Desktop Pet, models & samplers, roleplay cards/lorebooks, SillyTavern `.json` themes, Live2D/VRM avatars, voice/Live calls, and episodic memory
- **[Agent, Fast PC & MCP Guide](docs/AGENT_AND_MCP.md)** — Two-tier computer control (Fast PC + OpenClaw), local model tool calling, stdio MCP servers, Heartbeat, and security guardrails
- **[Architecture & Wire Contracts](docs/ARCHITECTURE.md)** — Dual-window Tauri v2 + React + Python FastAPI/WebSocket design
- **[SillyTavern Compatibility](docs/SILLYTAVERN_COMPATIBILITY.md)** — Inspected reference behavior and compatibility matrix
- **[Building, Signing & Releasing](docs/RELEASING.md)** — Bundled sidecar builds, signing secrets, and Windows release gates

---

## Features

### Transparent Desktop Pet & Modular Avatars
- **Native Click-Through Overlay:** Always-on-top transparent pet window with adaptive native cursor polling and alpha-masked hit regions (`HitRegion` + `AlphaMask`), allowing full click-through over empty space and immediate interaction recovery over opaque pixels.
- **Desktop Embodiment:** Smooth dragging, DPI-safe cursor tracking, hopping roam, anonymous foreground titlebar perching (uses window rectangle geometry only—never reads titles or pixels), eye tracking, breathing/blinking, speech bubbles, region-aware head pats (`PAT`) vs cheek pokes (`POKE`), quick-reply pills, keyboard accessibility, and reduced-motion support.
- **Modular Renderers & Live Tuning:** Supports layered 2D rigs (`LayeredRenderer`), bounded-FPS sprite sheets (`SpriteRenderer`), lazy-loaded Pixi **Live2D** (`Live2DRenderer`, ZIP/folder importer + runtime Cubism Core uploader), and lazy-loaded Three.js / WebGL2 **3D VRM** (`VrmRenderer`) with emotion/action tags, timed lip-sync visemes, and an interactive **Live Preview, Hit-Area & Expression Tuning** studio card.

### SillyTavern-Style Roleplay & Workbench
- **Character Cards & Lineage Chats:** V1/V2/V3 PNG (`chara` + `ccv3` metadata) and JSON import/editor/export preserving unknown extension fields, alternate greetings, message swipes (including `←`/`→` keyboard shortcuts), atomic conversation branching, chat history search/rename/delete, character search, and SillyTavern JSONL export/import.
- **Minimal Conversational UI:** Neutral greys with an AI-purple accent (Default and Light built-in themes), chat bubbles with companion portraits, a typing indicator and streaming caret while a reply is written, card-style settings panels, switch toggles, SVG icons, visible focus rings, reduced-motion support, and a collapsing icon rail on narrow windows. Every color is a design token, so imported SillyTavern themes recolor the entire Studio.
- **Rich Chat UX & Direct SillyTavern Themes:** Safe React Markdown renderer with code-block copy buttons, blockquotes, lists, `*action*` & `"dialogue"` & `__underline__` roleplay styling, `/slash` command autocomplete, automatic or manual **Rolling Chat Summarization**, and direct import/live execution/export of SillyTavern theme `.json` files (`--SmartTheme*` colors, chat display modes, avatar shapes, scale/blur/shadows, and sanitized `custom_css`).
- **World Info / Lorebooks:** Global and embedded card lorebooks with keyword/bounded-regex matching, all four secondary-key logics (`AND_ANY`, `AND_ALL`, `NOT_ANY`, `NOT_ALL`), recursion, timed sticky/cooldown/delay state, inclusion groups/scoring, `>=` token-budget cutoffs, multi-depth injection, and **Vectorized Lorebooks** (embedding similarity fallback activation).
- **Prompt Workbench, Saved Preset Library & Tokenizers:** Saved named presets library (`preset.save` / one-click `preset.apply` / `preset.delete`), drag-and-drop reorderable prompt blocks, Author's Note at depth, SillyTavern macros & variables, multi-family tokenizers (OpenAI `tiktoken`, Llama 3/SentencePiece, Qwen 151k, Gemma/Gemini 256k, DeepSeek, Claude, plus optional local HuggingFace/SentencePiece files), Chat Completion preset JSON import/export, and a live **Prompt Inspector**.
- **Swiss-Army-Knife Workbench Tools:**
  - **Multi-Character Group Chats** (`natural`, `list`, `pooled`, and `manual` speaker turns, muted members, self-response control, per-speaker message attribution).
  - **Regex Post-Processing Scripts** (`user_input`, `ai_output`, `prompt` placements, depth bounds, trim strings).
  - **STscript & Quick Replies** (pipe-chained commands with `{{pipe}}`, `/setvar`, `/getvar`, `/addvar`, `/flushvar`, `/roll`, `/if`, `/echo`, `/emote`, `/action`, `/walk`, `/clear`, `/agent`, `/task`, `/imagine`, `/translate`, `/send`).
  - **Scoped Data Bank (File RAG)** (chunked file/text indexing and retrieval scoped to `global`, `character`, or `chat`).
  - **Built-In Extensions (Custom Local Image Gen, Vision & Translation):** SillyTavern-style image generation supporting **Automatic1111 / Forge / Kobold SD**, **ComfyUI** (local model/sampler discovery + custom API workflow `.json` import with `%prompt%`/`%negative_prompt%`/`%seed%` placeholders), standalone **`stable-diffusion.cpp`** (`sd-cli` / server for `.gguf` & `.safetensors`), and **OpenAI-compatible** servers—plus automatic fallback to the default free **Pollinations** API, `/sd` scene prompting, and **Chat Vision** (attach, paste `Ctrl+V`, or drag images with native multimodal VLM delivery, auto-captioning for text-only LLMs, and free Pollinations Vision API fallback) served via authenticated `/generated/{filename}` and `/attachments/{filename}` routes, alongside Translation (`llm`, LibreTranslate, DeepL).
  - **Multi-Language UI (`i18n`):** English (`en`), Tiếng Việt (`vi`), 日本語 (`ja`), 中文 (`zh`), 한국어 (`ko`), Español (`es`), Français (`fr`), and Deutsch (`de`).

### Chat & Direct Text Completion Backends
- **19-Provider Catalog:** Switch cleanly between LiteLLM **Chat Completion** routes (LM Studio, Ollama, OpenAI, Anthropic, Gemini, OpenRouter, etc.) and direct async **Text Completion** drivers (**KoboldCpp**, **llama.cpp**, **Oobabooga / TabbyAPI / vLLM**, **NovelAI**, **AI Horde**).
- **Instruct Templates & Model Presets:** Built-in Instruct formatting (`chatml`, `llama3`, `gemma`, `mistral`, `deepseek`, `raw`), 8 model-family sampler/instruct presets, live backend model discovery, and extended samplers (`DRY`, `XTC`, `Mirostat`, `typical_p`, `top_a`, `tfs`, `smoothing_factor`, banned tokens, stop strings).

### Voice, Vision, Memory & Safe Agent Automation
- **Voice conversations, Full-Duplex S2S & AI Song Covers (`mason369/AI-RVC`).** Use local Whisper and the selected TTS engine (**Edge TTS**, **Kokoro**, **ElevenLabs**, **GPT-SoVITS**, or imported local Piper/Kokoro/ref audio), connect to **Gemini Live** (Audio or Full Screen+PC Audio), **OpenAI Realtime**, **Grok Voice**, or local full-duplex S2S (**Haru-4B** `haru.server`, **`speech.cpp`** `.gguf`, **Moshi / PersonaPlex**) — all listed directly in the Pet **Call** menu and Studio **Voice conversations** picker. Generate AI song covers via **`mason369/AI-RVC`** (`:7860`, RVC `.pth`/`.index`, So-VITS-SVC, Seed-VC, CLI templates), import tracks for Pet Karaoke, or turn on **Live Background Sing-Along (RVC Karaoke)** to listen to your PC's music via WASAPI loopback, isolate vocals, and stream them through RVC in short crossfaded blocks into one continuous output (about 0.3–0.5 s behind the song on an NVIDIA GPU), with echo cancellation of her own voice, optional in-sync music passthrough from a virtual cable, and synced Pet lip-sync. A pre-rendered cover has no delay at all. Each call stays with the chat and character it started from.
- **Episodic Memory:** Durable SQLite WAL storage paired with semantic long-term memory recall (`LanceDB` with offline cosine fallback), search, reindexing, and per-character clearing.
- **Security & Privacy Guardrails:**
  - Built-in two-tier computer automation (**Tier 1 Fast Local PC Actions** for sub-second `open_url`/YouTube/app launch/media/window/input plus multi-step `pc_screenshot`/`pc_paste_text`/`pc_wait` vision-GUI loops up to `agent_max_steps` (`1–50`) + **Tier 2 OpenClaw** gateway with configurable `60–3600s` timeout and task cancellation), stdio **MCP** client with one-click Chrome DevTools (`:9222`), Playwright, and Filesystem presets, opt-in **Heartbeat** triggers (`interval`, `idle`, `app_change`), and task-scoped vision (`vision.py`).
  - Card text, lorebooks, Data Bank excerpts, MCP outputs, screenshots, and tool results are treated strictly as untrusted data; privileged executions gate on UI approvals (`PermissionBroker` with one-time `Allow once` argument hashes and optional single-task **Allow task (10m)** scope grants that revoke immediately on completion, Stop, or Blindfold).
  - Enable **Fast local PC actions** in **Agent & MCP**. A direct request such as “Open YouTube in the browser” uses the approval-gated local browser action in chat, Whisper, OpenAI Realtime, and Grok Voice. Spoken requests in Gemini Live use its `open_url` tool.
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

### Choose or add a voice model

Open **Desktop companion → Voice conversations**. Choose **Current chat model** to use your existing local or cloud backend with Whisper and your configured text-to-speech provider. Download Whisper from Desktop companion settings if it is not cached yet. Click **Mic** to record and again to send.

Use **Add Live model** to save a Gemini Live, OpenAI Realtime, or Grok Voice profile. Enter the model ID, voice ID, and provider key. OpenAI- and Grok-compatible servers can use a custom `wss://` endpoint or `ws://` on loopback. Enter the full WebSocket path without query parameters. Save the profile, then choose **Start voice call** in Studio or **Call** on the pet. In OpenAI Realtime and Grok Voice calls, the Mic button starts and submits a recording.

Consult the provider's API documentation for model IDs, available voices, and account requirements. [Gemini Live](https://aistudio.google.com/docs/live-api) · [OpenAI Realtime](https://developers.openai.com/api/docs/guides/realtime-conversations) · [Grok Voice](https://docs.grok.com/developers/model-capabilities/audio/speech-to-speech)

Native calls send the selected character and user persona at setup. Enabled global and card lorebooks use the same keyword, recursion, and budget evaluator as chat. OpenAI Realtime and Grok Voice use the completed transcript to update lore before requesting a reply. Gemini Live sends its initial lore in the session instructions and uses the ongoing transcription for incremental lore. Start a new call to load persona edits or switch the call to another chat.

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
