# Accepted SillyCompanion product brief

SillyCompanion (formerly Phoebe Studio) combines SillyTavern-style roleplay customization,
an interactive desktop pet, and an autonomous agent. It is local-first, cross-platform,
and installed as one app, with no separate SillyTavern server or user-managed Python environment.

## Architecture

1. Tauri v2/Rust + React + TypeScript + Tailwind. Two synchronized windows:
   - Pet: transparent, borderless, always on top; dynamic cursor pass-through using
     avatar bounds/alpha; floating speech, quick reply, dragging, head pats, and
     eventually physics and sitting on active-window titlebars.
   - Companion Studio: tray/double-click toggle; chat history, character editor,
     prompt block manager/inspector, agent logs, and settings.
2. Independent renderer interface for sprite sheets, Live2D Cubism/PixiJS, and VRM/
   Three.js. LLM emotion/action tags drive animation; voice emits viseme events.
3. Bundled Python FastAPI/WebSocket sidecar. LiteLLM routes Ollama, llama.cpp/GGUF
   servers, and OpenAI, Anthropic, OpenRouter and other cloud APIs. Expose temperature,
   min-p, top-k, repetition penalty and other provider-supported samplers. SQLite
   stores settings, characters and conversation trees; LanceDB adds episodic RAG.
   Modular Whisper STT and Kokoro, ElevenLabs, GPT-SoVITS TTS adapters follow.

## SillyTavern compatibility

- Import/export Character Card V2/V3 JSON and PNG embedded base64 JSON metadata.
- Lorebooks: keyword/regex activation, scan depth, priorities, and token budgets.
- Regeneration/swipes, inline edit/delete, and conversation branching.
- Slash commands: `/walk`, `/check-screen`, `/clear`, `/roll`, `/emote`.
- Macros include `{{char}}`, `{{user}}`, `{{time}}`, `{{active_window}}`.
- Reorderable prompt blocks: main system, character/persona, lorebook, author's note/
  post-history instructions, tool instructions, history. Inspect the actual last
  request and token accounting; distinguish estimates from measured usage.

## Agent behavior and permissions

- Built-in MCP client for user-configured external tool servers, including filesystem,
  browser, terminal, music and calendars. External servers remain optional tools.
- Async heartbeat and configurable idle/app-change/timer triggers. Tasks may animate,
  remain silent, do permitted work, or initiate conversation. Avoid busy polling.
- Screen vision is opt-in: capture only on explicit request or a permission scoped
  to a currently active task. No passive screenshot capture by default.
- Show an approval modal/toast before destructive or privileged tool execution.
  Model output and imported cards cannot grant permissions.

## Delivery expectations and milestones

Keep UI, renderer, and sidecar separated by typed REST/WebSocket schemas. Optimize
idle overhead, provide complete code, and ship runnable increments. Start with:

1. Transparent click-through pet, Studio, basic LiteLLM streaming chat, PNG V2 parser,
   local persistence, typed events and bundled-sidecar build tooling.
2. Character editor, chat history/branches, prompt block editing, lorebook engine and
   prompt budgeting; differential compatibility tests against the pinned reference.
3. Sprite animation packs, Live2D/VRM, physics/titlebar perching and accessible controls.
4. Permission broker, MCP tools, task logs, heartbeat, scoped screen vision.
5. Voice/visemes, LanceDB retrieval, resource tuning, signing and platform releases.

See `SILLYTAVERN_COMPATIBILITY.md` for evidence and the detailed implementation map.
