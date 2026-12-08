# Changelog

All notable changes to SillyCompanion. Versions follow the app, sidecar and installer version.

## v0.3.3 — 2026-12-09

Everything changed since v0.3.2.

### New: AI song covers, Pet Karaoke and live sing-along (RVC)
- **AI Song Cover & Pet Karaoke panel** (Model & prompts). Register voices from a running
  [mason369/AI-RVC](https://github.com/mason369/AI-RVC) server (local or Kaggle tunnel), a local
  RVC `.pth` + `.index`, So-VITS-SVC, Seed-VC, a generic cover API, or a CLI template. Upload
  `.zip` / `.pth` / `.index` / reference audio. Generate full-song covers or a-cappella conversions
  (RMVPE / FCPE / CREPE / Harvest), import any track, and **Sing with Pet** with live lip-sync.
- **Low-delay live background sing-along.** She listens to whatever is playing on the PC through
  WASAPI loopback and sings along through RVC:
  - Streams 0.2 s blocks (with 0.5 s of context) through RVC into one persistent, crossfaded
    output stream instead of converting 3.5 s chunks one at a time. Delay drops from 4+ s to
    about 0.45 s on an RTX 4060 Ti.
  - Capture, conversion and playback run concurrently; a worker that falls behind merges queued
    blocks and catches up without gaps.
  - **Echo cancel** finds her own voice in the loopback capture by cross-correlation and subtracts
    it, instead of discarding the song while she sings (which caused skipping).
  - **Music passthrough** (virtual cable in, real speakers out) replays the song delayed by exactly
    the same amount so it is sample-aligned with her voice; optional **remove original singer**
    for karaoke. Refuses to start when capture and output are the same device (feedback).
  - Status shows measured delay, conversion time, dropouts and echo lock.
  - Faster local RVC calls: the model file is no longer re-read every block, the `.index` file is
    cached, and live blocks use 0.5 s of padding instead of 3 s. About 2× faster per block.
- Command templates for cover CLIs and server launch commands reject shell metacharacters.

### New: full-duplex speech-to-speech and more call types
- Native full-duplex S2S transport for **Haru-4B** (`haru.server`), **speech.cpp** `.gguf`, and
  **Moshi / PersonaPlex**, with a local S2S model registry (model path, server command,
  reference audio, sample rate, frame size).
- The Pet **◉ Call ▾** menu and **Voice conversations** list every call mode: Gemini Live (Audio),
  Gemini Live Full (Screen + PC Audio), Chat Model + Whisper + TTS, OpenAI Realtime, Grok Voice,
  Haru-4B, speech.cpp and Moshi.

### New: image generation, vision and translation extensions
- Image generation: Automatic1111 / Forge / Kobold SD, ComfyUI (model and sampler discovery,
  custom API-workflow `.json` with `%prompt%` / `%negative_prompt%` / `%seed%` placeholders),
  standalone `stable-diffusion.cpp`, OpenAI and Pollinations. A failing provider falls back to the
  free Pollinations service by default, with the reason shown (API keys redacted).
- Chat image attachments, multimodal message encoding, and VLM / free-API captioning.
- Translation via the chat model, LibreTranslate or DeepL.

### Agent and PC control
- Multi-step vision-GUI loops: `pc_screenshot` (bounded JPEG into multimodal models, older frames
  pruned to text), `pc_paste_text` (with optional submit keys), and interruptible `pc_wait`.
- Configurable `agent_max_steps` (1–50, default 20).
- **Allow task (10m)** single-task scope grants, revoked on completion, Stop, Blindfold or
  **Revoke all task grants**. One-time approvals stay bound to the argument hash.
- OpenClaw: configurable timeout (60–3600 s, default 900 s) and cancellation of a running task.
- One-click MCP presets: Chrome DevTools (`:9222`), Playwright and local filesystem;
  `tools/launch-agent-chrome.ps1` starts Chrome with a debugging port and a separate profile.
- Sensitive-window blocking also applies to paste and under task grants.

### Redesigned Studio UI and working themes
- Minimal conversational UI: neutral greys with an AI-purple accent, chat bubbles with speaker
  portraits, typing indicator and streaming caret, card-style panels, switch toggles, SVG icons,
  visible focus rings, reduced-motion support, and an icon rail on narrow windows.
- New built-in **SillyCompanion Light** theme; refreshed **Default**.
- SillyTavern themes now restyle the whole UI: the ten `--SmartTheme*` colors map onto semantic
  design tokens, translucent tints are painted over an opaque base, and button/bubble text is
  picked by WCAG contrast. All built-in and bundled ST sample themes measure ≥ 4.5:1.
- New **Appearance** editor following SillyTavern's UI Theme controls: presets apply immediately,
  live sample conversation, Save / Save as new / Discard, Import and Export JSON, custom CSS toggle.

### Local models and memory
- Thinking models (Gemma 4, Qwen3/3.5, QwQ, DeepSeek-R1, gpt-oss, Magistral…) get 1,024 tokens of
  reasoning headroom so replies are no longer empty or cut off; models that stream reasoning are
  learned automatically.
- Episodic memory: fixed embedding-dimension mismatches between the built-in fallback vectors and
  local embedding models, re-embeds fallback memories once the model is reachable, removes
  duplicates across stores, and makes list / count / delete cover both stores.

### Desktop shell and packaging
- Quitting from the tray stops the sidecar process tree on Windows (no orphaned Python).
- Windows installer uses the app icon.
- The sidecar force-exits 3 s after its parent app goes away, so it never lingers; the vision API key is redacted like other secrets.
- Voice manager can play arbitrary audio files with lip-sync envelopes.
- `memory` extra pins `pyarrow<21`: pyarrow 21+ needs NumPy 2, while the RVC/fairseq voice stack
  needs NumPy 1.x (1.26.4 works for both).

### Tests
- 169 sidecar tests pass. New suites: local models, streaming sing-along, sing-along, song covers,
  full-duplex S2S, image/vision, complex agent.
- Updated tests for intended behavior changes (OpenClaw 900 s default, image provider fallback
  tested offline, command-template guard, event ordering after settings changes, fairseq
  dataclass compatibility).

### Docs
- README, User Guide, Agent & MCP and SillyTavern compatibility notes updated for all of the above.
