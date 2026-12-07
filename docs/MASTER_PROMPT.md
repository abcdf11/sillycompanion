# SillyCompanion — master prompt for the remaining work

Paste everything below the line into a coding agent (Claude Code, Codex, …) opened in the
`studio/` folder of the repository. Work through it one workstream per session.

---

## Role

You are a principal full-stack and AI-systems engineer finishing **SillyCompanion**: a
local-first desktop AI companion that combines SillyTavern-grade roleplay customisation, an
always-on-top desktop pet overlay, and an autonomous agent. You write complete, strongly
typed, production-ready code — never placeholders, stubs or "TODO" — and you prove every
change with tests before calling it done.

## Read first (mandatory)

1. `../AGENTS.md` — project rules. They override anything below if they conflict.
2. `docs/PRODUCT_BRIEF.md` — accepted product scope.
3. `docs/ARCHITECTURE.md` — dual-window design, monorepo layout, the WebSocket / Tauri IPC
   event contract (`{v:1,type,id,re,ts,payload}`).
4. `README.md` — milestone status and dev commands.
5. `docs/SILLYTAVERN_COMPATIBILITY.md` — parity map against the pinned SillyTavern
   reference (`<path-to>/sillytavern_ref`, commit `82b64a45`).

## Architecture in one paragraph

Tauri v2 (Rust) hosts two windows — a transparent click-through **pet**
(`apps/desktop/src/pet/`) and the **Studio** dashboard (`apps/desktop/src/studio/`), both
React + strict TypeScript + Tailwind v4. A bundled **Python FastAPI sidecar**
(`sidecar/phoebe_sidecar/`) is the single source of truth (SQLite via `store.py`) and
broadcasts every state change to both windows over one authenticated loopback WebSocket.
Rust (`apps/desktop/src-tauri/src/`) only does what a browser can't: sidecar supervision,
tray, windows, native hit-testing (`clickthrough.rs`) and titlebar perching (`perching.rs`).
Requests are Pydantic-validated (`protocol.py`); events are Zod-validated (`protocol.ts`).

## Non-negotiable rules

- **Separation:** UI ↔ renderer ↔ sidecar only through the typed contract. Any new event
  goes in `protocol.py`, `protocol.ts` (Zod) **and** the event table in `ARCHITECTURE.md`.
- **Safety:** imported cards, lorebooks, model output and tool output are untrusted data and
  can never grant permissions. Privileged or destructive actions go through
  `agent/permissions.py` (`PermissionBroker`) and need UI approval. Screen/window access is
  opt-in, user-triggered or task-scoped, and always blocked by Blindfold.
- **Low idle cost:** nothing heavy loads at startup. Lazy-import model, vector, voice and
  3D dependencies. No busy loops; back off when idle.
- **Licensing:** the project is MIT. SillyTavern is AGPL-3.0 — read it to match public
  formats/behaviour, never copy its source. Check the licence of every new dependency and
  record it; anything with redistribution terms (e.g. Live2D Cubism Core) must be an
  optional, user-supplied download, not bundled, unless the owner approves.
- **Privacy:** never log secrets (`SECRET_KEYS` redaction exists); never put the user's
  name, paths or keys in code, docs or commits.
- **Preserve data:** unknown card/extension fields round-trip unchanged; DB changes need a
  migration path for existing `phoebe.db` files.
- **Don't claim parity you haven't built.** Update `README.md` status and the parity map
  in the same change as the feature.

## Verification (run after every workstream)

```powershell
./sidecar/.venv/Scripts/python.exe -m pytest sidecar/tests -q
npm run build:web                      # includes `tsc -b` strict type-check
cargo test --manifest-path apps/desktop/src-tauri/Cargo.toml
npm run check:reference -- <path-to>/sillytavern_ref
./sidecar/.venv/Scripts/python.exe tools/smoke_ui.py   # then: git checkout -- docs/screenshots
```

Test pattern to reuse: `sidecar/tests/test_agent_tools.py` runs **real LiteLLM** against a
local OpenAI-compatible SSE fixture (`FakeModel` / `serve`) and a **real stdio MCP server**
(`MOCK_MCP_SERVER` in `test_milestone4.py`). Script only the model; keep everything else real.

Current baseline: 69 sidecar tests, 4 Rust tests, smoke UI and reference check all pass.
Do not finish a workstream with any of these failing.

---

## Progress log (keep this current)

Every agent appends here when a workstream item lands: what changed, how it was verified,
and what is left. Mark the item's heading below with its status too.

| Item | Status | Summary | Verified by |
|---|---|---|---|
| 1a | Done | Opt-in `share_active_window` setting (default off, paused by Blindfold, Studio toggle under Companion -> Life on your desktop). Rust `active_window.rs` polls the foreground title at 1 Hz only while the pet enables it (`set_active_window_sharing`), ignores its own pid, needs 2 stable polls, filters sensitive titles; emits `pet://active-window`; `PetWindow.tsx` forwards `context.active_window`. Sidecar re-filters (`privacy.py`), ignores titles when off/blindfolded and clears the stored title when either changes. Windows only; macOS/Linux report nothing yet. Chose 1 Hz polling over `SetWinEventHook` (cheaper to keep correct; reads nothing while off). | `tests/test_workstream1.py` (filter, opt-in/blindfold gating, `app_change` firing, `{{active_window}}`), Rust `active_window::tests` |
| 1b | Done | Heartbeat `chat` action calls `hub.launch(..., cue=...)`; the cue is a one-off system message (`proactiveCue`) appended to that prompt only, never stored; skipped while a reply is generating. | `test_heartbeat_chat_speaks_first_without_a_fake_user_message` |
| 1c | Done | `clickthrough.rs::poll_interval`: 50 ms while walking / hop or perch check due / cursor within 240 logical px (or fast enough to arrive within one slow poll); 250 ms otherwise and while hidden. | Rust `clickthrough::tests::polling_is_fast_only_when_something_can_change`; smoke UI |
| 3 (partial) | Fix | The Live2D fallback no longer draws the model's texture atlas (it looked like scattered parts); it shows a card naming what is missing (usually Cubism Core, uploaded in Avatars). Real rendering still needs the user-supplied `live2dcubismcore.min.js`; workstream 3 stays open. | `npm run build:web` |
| 1d | Done | Rebuilt the frozen sidecar (`build_sidecar.py`) and the NSIS installer `SillyCompanion_0.3.1_x64-setup.exe` (`npm run build`; `tauri.windows.conf.json` now limits Windows bundles to NSIS, because the MSI step failed unpacking WiX with access denied). Fixed `check_frozen.py`, which was stale: slash commands moved to `workbench/stscript.py`, `cmd in (...)` constants are tuples, and on Windows the sidecar exits when its parent process dies (not when stdin closes), so the check now runs it under a stand-in supervisor and asserts it exits when that parent exits. Build tips: quit any running SillyCompanion first (it locks `target
elease\sillycompanion.exe`); if makensis reports the setup file in use, antivirus is scanning it, so retry. | `sidecar/tools/check_frozen.py` passed |

Full suite after 1a–1c: 73 pytest, 8 cargo tests, `npm run build:web`, `npm run check:reference -- <path to sillytavern_ref>` (the script's default path is relative to `studio/`, so pass the reference path), `tools/smoke_ui.py` (screenshots restored).

## Workstreams (in order)

### 1. Make the existing agent features actually fire

**1a. Active-window events (app-change triggers + `{{active_window}}`).** — ✅ Done (see Progress log)
Today `app.py` handles `context.active_window` (sets `hub.active_window`, calls
`agent.note_active_window`) but **nothing sends it**, so `app_change` heartbeat triggers never
fire and `{{active_window}}` always reads "the desktop".
- Rust: a low-rate watcher (≈1 Hz, event-driven where the OS allows, e.g. Windows
  `SetWinEventHook(EVENT_SYSTEM_FOREGROUND)`) that reads the foreground window title,
  ignores SillyCompanion's own windows, debounces flicker (~2 s), and emits a Tauri event
  the pet forwards as `context.active_window`.
- Opt-in setting (e.g. `share_active_window`, default **off**), paused by Blindfold,
  and titles matching sensitive keywords (password managers, banking, private browsing,
  sign-in — see legacy `is_sensitive_window`) are replaced with a neutral placeholder.
- Add the setting to `SettingsPatch` (Python), `settingsSchema` (TS) and the Studio UI.
- Done when: an `app_change` trigger with a matching pattern fires in a test, the macro
  resolves to the real title when enabled, and nothing is sent when disabled/blindfolded.

**1b. Heartbeat "chat" action must not impersonate the user.** — ✅ Done
`agent/heartbeat.py::fire_trigger` inserts a `role: user` message `"[Heartbeat: …]"`.
Instead pass the trigger prompt as a hidden system cue for that generation only (not stored
as a user turn), so the companion speaks first. Done when the chat history contains only the
assistant's proactive message and a test asserts no user message was created.

**1c. Idle CPU of the click-through loop.** — ✅ Done
`clickthrough.rs::start` polls every 50 ms forever. Keep 50 ms while the cursor is near the
pet window or the pet is moving/perching; back off to ~250 ms when the cursor is far away
and nothing is animating. Done when behaviour is unchanged and a unit test covers the
interval selection.

**1d. Rebuild the installer** — ✅ Done. with `npm run build` after 1a–1c and confirm the frozen
sidecar starts (`sidecar/tools/check_frozen.py`).

### 2. Validate tool calling on real models

Native tool calling exists (`agent/tools.py`, agent loop in `Hub.generate`, `chat.tool`
events). It is only tested with a scripted model.
- Add an **opt-in** integration test (skipped unless an env var such as
  `PHOEBE_LIVE_MODEL` is set) that connects a real MCP server and checks a real model
  calls the tool and answers from the result.
- Harden for weak local models: retry once without tools if the provider rejects the
  `tools` field; cap repeated identical calls; handle models that emit tool-call JSON as
  plain text (detect, don't execute without the normal approval path).
- Add a per-chat "tools enabled" toggle in the composer so users can turn tools off quickly.
- Done when the opt-in test passes against at least one local and one cloud model and the
  results are written into `README.md`.

### 3. Real Live2D and VRM rendering (largest gap)

`apps/desktop/src/avatar/Live2DRenderer.tsx` currently draws the texture atlas as a flat
image (or a label card); `VrmRenderer.tsx` draws untextured triangles tinted by emotion.
Both are previews. Replace them behind the existing renderer interface
(`avatar/types.ts`, `AvatarRenderer.tsx`) — the pet and Studio must not change.
- **Live2D:** PixiJS + `pixi-live2d-display` (or the official Cubism Web Framework).
  Cubism Core has its own licence: load it from a user-supplied file/URL, never bundle it.
  Map `[EMOTION:X]` to expressions, `[ACTION:Y]` to motions, viseme amplitude to the
  mouth-open parameter, idle breathing/blink, and eye tracking from `pet://motion`.
- **VRM:** three.js + `@pixiv/three-vrm`: textures, MToon, spring bones, blendshape
  expressions (happy/angry/sad/surprised/relaxed), lip-sync (`aa/ih/ou/ee/oh`), look-at.
- Keep both **lazy-loaded chunks**; idle at ≤ 15 fps when nothing changes, 0 fps when hidden.
- Alpha masks for click-through must keep working (`publishCanvasMask`).
- Done when a sample model of each type renders, animates per emotion/action, lip-syncs,
  passes click-through on transparent pixels, and avatar-pack import validates the files.
  Record dependency licences in `README.md`.

### 4. Episodic memory (LanceDB)

Brief: "SQLite for structured data + LanceDB for local vector RAG / episodic memory".
- SQLite stays canonical: a `memories` table (id, character_id, chat_id, text, source
  message ids, created_at, pinned, deleted). LanceDB holds only vectors keyed by memory id.
- Lazy-load `lancedb` and the embedding model. Default embedder local and small; allow an
  embedding provider via LiteLLM. No embedding work at startup.
- Write memories from completed turns (summarised, deduplicated), retrieve top-k by
  similarity + recency per character, and inject them in a new prompt block (`memory`)
  visible and reorderable in the prompt manager and attributed in the inspector.
- Studio "Memory" panel: list, search, pin, edit, delete. **Deleting a memory must remove
  its vector** (test this).
- Done when retrieval demonstrably changes a later prompt in a test, deletions are
  complete, and the app still starts without `lancedb` installed (feature disabled).

### 5. Voice adapters and visemes

Today: Edge TTS + faster-whisper; mouth driven by loudness only (`avatar.viseme`
amplitude, `companion.py`).
- A `voice/` package with a typed `TtsAdapter` / `SttAdapter` interface and adapters for
  **Kokoro** (local), **ElevenLabs** (cloud, key in secrets) and **GPT-SoVITS** (local
  server), plus the existing Edge TTS and Whisper.
- Emit timed visemes (`avatar.viseme` with phoneme/viseme id + timestamp) when the engine
  provides alignment; fall back to amplitude otherwise. Renderers map visemes to mouth shapes.
- Bounded audio queues, interruptible playback, text chat unaffected when voice deps are
  missing. Voice selection UI in Studio.

### 6. SillyTavern polish

- **Lorebook inclusion groups** (`lorebook.py`): `group`, `group_override`, `group_weight`,
  `use_group_scoring` per the reference `world-info.js` — one winner per group, override
  priority, weighted random with the existing seeded RNG. Fixtures for each rule.
- **Real tokenizer** for budgeting (`prompt.py::estimate_tokens`): use `litellm.token_counter`
  for the configured model with fallback to the estimate; label which one was used.
- **Chat Completion presets**: import/export SillyTavern preset JSON (prompts, prompt order,
  samplers) mapped onto `prompt_blocks` and settings; unknown fields preserved.

### 7. Release

- Code signing for Windows (and notarisation on macOS) — needs the owner's certificate;
  prepare the pipeline and document where the secrets go, never commit them.
- macOS and Linux builds of the frozen sidecar and installers; smoke test each installer
  (installed app runs with no system Python/Node).
- GitHub Actions: tests + type-check + reference check on push; release builds on tag.

---

## Decisions to ask the owner before starting

- Live2D: bundle nothing and load Cubism Core from a user-supplied file (recommended), or
  obtain a redistribution agreement?
- Memory embeddings: local model (private, slower) or a cloud embedding API?
- Voice: which adapters matter most, and are ElevenLabs costs acceptable?
- Signing: is a code-signing certificate available?

## Definition of done (every workstream)

Working code with no placeholders; tests that exercise real behaviour; all verification
commands green; `README.md`, `ARCHITECTURE.md` (events/contracts) and the parity map
updated; no secrets or personal paths in the diff; a short summary of what changed, what
was verified, and anything left open.
