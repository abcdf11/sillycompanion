# SillyCompanion User Guide

**SillyCompanion** combines a **transparent always-on-top Desktop Pet** with a **SillyTavern-compatible Studio dashboard**, **local/cloud AI backends**, **real-time voice calls**, and **approval-gated PC & MCP automation**—packaged in a single local-first desktop app.

---

## 1. Dual-Window Workspace (`Pet` & `Studio`)

SillyCompanion opens two synchronized windows backed by a single local SQLite database (`phoebe.db` in WAL mode):

### Desktop Pet Overlay (`pet`)
- **Transparent & Click-Through:** Empty background around your avatar passes mouse clicks straight through to windows underneath (`clickthrough.rs` adapts polling between `50 ms` near cursor/motion and `250 ms` idle).
- **Drag & Roam:** Drag your companion anywhere across monitors; toggle **Desktop roam** so she takes bounded hops around the active work area, or enable **Titlebar perching** so she rests neatly on foreground window titlebars (only anonymous window rectangles are read—never window titles or pixels).
- **Touch Reactions:** Clicking the upper head/hair triggers a `PAT` reaction, clicking lower cheek/body triggers `POKE`, and dragging triggers `GRAB` physics/expressions.
- **Hover Controls & Quick Reply:** Hover over the avatar for one-click toggles (roam, spoken replies, **Blindfold**, push-to-talk mic, **Live call**, quick reply box, and **Studio** toggle).
- **System Tray:** Double-click the pet or tray icon to show/hide Studio, reset pet position to the primary monitor, or quit cleanly.

### Companion Studio (`studio`)
Left sidebar navigation tabs:
1. **Conversation** — Streaming roleplay chat, message search, swipes (`←` / `→` shortcuts), branching, JSONL history, rolling summary, STscript autocomplete, and **Prompt Inspector**.
2. **Desktop companion** — Pet behavior, Blindfold toggle, local Whisper STT + TTS voices, hardware microphone/speaker selection, and **Native Live Voice Calls** (Gemini Live / OpenAI Realtime / Grok Voice).
3. **Agent & MCP** — Tier 1 **Fast Local PC Actions**, Tier 2 **OpenClaw** autonomous task runner, **stdio MCP server manager**, **Heartbeat triggers**, and live task/approval audit logs.
4. **Workbench** — Multi-character **Group Chats**, **Regex scripts**, **Quick Replies**, **STscript** runner, **Scoped Data Bank (RAG)**, built-in **Image Generation**, and **Translation**.
5. **Avatars** — Manage Layered 2D, Sprite Sheet, **Live2D**, and **3D VRM** packs, import ZIPs/folders, upload Cubism Core (`live2dcubismcore.min.js`), and tune scale/offset/camera/hit-areas/expressions with Live Preview.
6. **Characters** — Import SillyTavern V1/V2/V3 PNG (`chara`/`ccv3`) & JSON cards, search by name/creator/tag, edit fields (preserving unknown extensions), and export V2/V3 PNG or JSON.
7. **Lorebooks** — Create/edit Global World Info / Lorebooks with recursion, inclusion groups, secondary key logic, timed effects, and vector fallback settings.
8. **Model & prompts** — Backend/provider catalog, model discovery, samplers, Saved Preset Library, drag-and-drop **Prompt Manager**, **Appearance & SillyTavern Themes (`.json`)**, Long-term Episodic Memory, and UI language.

---

## 2. Connecting Local or Cloud Models

Open **Model & prompts**:

1. **Choose a Starting Preset** from the 19-provider **Provider catalog preset** dropdown, or set **Backend driver** and **API mode** manually:
   - **LiteLLM (`litellm`, `chat` mode):** Works with OpenAI, Anthropic, Gemini, OpenRouter, **LM Studio** (`lm_studio/<model>`, API Base `http://127.0.0.1:1234/v1`), **Ollama** (`ollama_chat/<model>`, API Base `http://127.0.0.1:11434`), **vLLM** (`hosted_vllm/<model>` or `openai/<model>`), and OpenAI-compatible servers.
     > **Tip for tool calling with Ollama:** Always use the `ollama_chat/<model>` prefix (not plain `ollama/<model>`) so LiteLLM preserves OpenAI-compatible tool/function calling.
   - **Direct Text Completion drivers (`text` mode):** **KoboldCpp** (`koboldcpp`), **llama.cpp Server** (`llamacpp`), **Oobabooga / TabbyAPI / TextGenWebUI** (`ooba_text`), **NovelAI** (`novelai`), and **AI Horde** (`horde`). Select an **Instruct template** (`chatml`, `llama3`, `gemma`, `mistral`, `deepseek`, `raw`).
2. Click **Fetch models** to discover loaded models from your local or cloud endpoint.
3. Tune **Samplers** (Temperature, Top-P, Min-P, Top-K, Repetition Penalty, Max Reply Tokens, History Messages, plus **Advanced samplers**: DRY, XTC, Mirostat, Typical-P, Top-A, TFS, Smoothing Factor, Frequency/Presence Penalty, Stop strings, and Banned tokens).
4. **Saved Preset Library & ST Import/Export:** Save unlimited named presets side-by-side in SQLite, apply with one click, or import/export SillyTavern Chat Completion `.json` presets. Note that `api_key` values are never included in presets or WebSocket broadcasts.

---

## 3. Roleplay Features, Prompts, Lorebooks & Summarization

### Chats, Swipes & Branching
- **Markdown & Roleplay Formatting:** Supports fenced code blocks with one-click copy, blockquotes, ordered/unordered lists, `*action*` styling, `"dialogue"` quote styling, and `__underline__` emphasis without executing raw HTML or scripts.
- **Swipes & Keyboard Shortcuts:** Click `‹`/`›` on assistant replies to cycle response drafts, or press `ArrowLeft` / `ArrowRight` while the composer is unfocused to swipe the latest reply.
- **Branching & History:** Click `⑂ Branch` on any turn to clone conversation history up through that exact message and swipe into a new chat thread. Open **History** to search saved chats or import/export SillyTavern `.jsonl` logs.

### Prompt Manager & Tokenizers
- Reorder prompt blocks (`main`, `worldBefore`, `persona`, `charDescription`, `charPersonality`, `scenario`, `worldAfter`, `dialogueExamples`, `chatSummary`, `chatHistory`, `authorsNote`, `postHistory`, or custom blocks) via drag-and-drop.
- Configure **Author's Note** insertion depth & role.
- Open **Inspect prompt** in Conversation toolbar to inspect exact messages sent, pruned turns, activated vs. rejected lorebook entries, recalled episodic memories, RAG chunks, and token counts across model-specific tokenizers (`tiktoken`, Llama 3/2, Qwen 151k, Gemma/Gemini 256k, DeepSeek, Claude, or local HuggingFace/SentencePiece `.json`/`.model` files).

### Rolling Chat Summarization
- Turn on **Auto-summarize** (every *N* turns) in Prompt Settings, click **Summarize now** in the chat utility bar, or type `/summarize`.
- Open the **Summary** bar in chat anytime to view, edit, or clear the rolling summary injected into the `chatSummary` prompt slot.

### World Info / Lorebooks (Keyword + Vectorized)
- Supports Global books and embedded Card `character_book` entries.
- Full SillyTavern-compatible activation rules: constant entries, per-entry scan depth, case-sensitive / whole-word / bounded-regex keys, all four secondary logics (`AND ANY`, `AND ALL`, `NOT ANY`, `NOT ALL`), cycle-safe recursion (`preventRecursion`, `excludeRecursion`, `delayUntilRecursion`), probability, sticky/cooldown/delay timers, inclusion groups & weight scoring, exact `>=` token-budget cutoffs, and multi-position placement (`before_char`, `after_char`, `an_top`, `an_bottom`, `at_depth`, `em_top`, `em_bottom`, `outlet`).
- **Vectorized Lorebooks:** Enable semantic similarity fallback activation alongside keyword triggers under **Lorebook** / **Model & prompts** settings.

### Slash Commands & STscript
Type `/` in the chat input to open the autocomplete popup. Supported commands can also be piped with `|` (`{{pipe}}`) or saved as **Quick Replies** in **Workbench**:

| Command | Purpose |
|---|---|
| `/summarize` | Run rolling conversation summarization |
| `/clear` | Start a new chat while preserving old history |
| `/agent <goal>` / `/task <goal>` | Hand a multi-step goal to OpenClaw |
| `/emote <EMOTION>` | Trigger avatar expression (`HAPPY`, `SAD`, etc.) |
| `/action <ACTION>` | Trigger avatar motion (`WAVE`, `NOD`, `JUMP`, `PAT`, `POKE`) |
| `/walk` | Enable desktop pet roaming |
| `/roll <dice>` | Roll dice (e.g., `/roll 2d6+3`) |
| `/check-screen [note]` | Opt-in one-shot screen check |
| `/imagine <prompt>` | Generate an image via configured provider |
| `/translate <text>` | Translate text into your target language |
| `/setvar`, `/getvar`, `/addvar`, `/flushvar` | Read and update chat-scoped variables |
| `/echo`, `/send`, `/if` | Script pipeline output, message sending, and branching |

---

## 4. Running SillyTavern Themes Directly (`.json`)

Open **Model & prompts → Appearance & SillyTavern Themes (.json)**:

1. **Import `.json`:** Click **+ Import ST Theme (.json)** and choose any SillyTavern theme `.json` file (exported from SillyTavern).
2. **Built-In Themes:** Switch immediately between **SillyCompanion Default**, **Dark Lite (ST Classic)**, **Catppuccin Mocha**, **Nordic Slate**, and **Sakura Glass**.
3. **Customize Live:** Click **Customize** on any theme to edit its 10 `--SmartTheme*` color tokens, chat display style (**Default List**, **Bubbles**, or **Document**), avatar shape (**Round**, **Rectangular**, **Square**, **Rounded**), chat width (`vw`), font scale, blur strength, shadow width, `noShadows`, `fast_ui_mode`, and `custom_css`.
4. **Safety & Compatibility:**
   - Studio exposes compatible DOM selectors (`#sheld`, `#chat`, `.mes[is_user="true|false"]`, `.mesAvatarWrapper`, `.avatar`, `.mes_block`, `.ch_name`, `.name_text`, `.mes_text`, `#send_form`, `#send_textarea`) so standard ST `custom_css` works directly inside Studio.
   - The **Desktop Pet window** is always isolated from custom themes to preserve transparency and click-through hit testing.
   - Imported `custom_css` is sanitized automatically (`@import`, `javascript:`, `expression()`, `-moz-binding`, `behavior:`, SVG data URIs, and remote `http(s)://` URLs are stripped). You can toggle **Run theme Custom CSS** off or click **Reset to Default** anytime.

---

## 5. Avatars: Layered 2D, Sprite Sheets, Live2D & 3D VRM

Open the **Avatars** tab:
- **Live Preview & Tuning:** Inspect animations in real time, test Emotions (`HAPPY`, `SAD`, `SURPRISED`, etc.), test Actions (`PAT`, `POKE`, `WAVE`, etc.), simulate lip-sync amplitude, and tune **Scale**, **X/Y Offset**, **Camera Pitch/Distance**, **Mouth Open Gain**, **Auto-Blink**, and **Expression / Motion Mappings**.
- **Live2D Import:** Upload a `.zip` archive or select an entire model folder containing `.model3.json`, `.moc3`, textures, and optional `.exp3.json` / `.motion3.json` files.
  - Full WebGL mesh deformation uses **Live2D Cubism Core** (`live2dcubismcore.min.js`), which you can upload directly in the **Avatars** tab under *Cubism Core Runtime* (stored locally in app data; never redistributed by SillyCompanion). Without Cubism Core, Live2D models cleanly fall back to their texture portrait.
- **3D VRM Import:** Upload `.vrm` / `.glb` files for Three.js / `@pixiv/three-vrm` WebGL2 rendering with expression blendshapes and mouth visemes.

---

## 6. Voice Conversations & Real-Time Native Calls

Open **Desktop companion**:

- **Chat-Model Voice Mode:** Uses **Current chat model** + local **Whisper STT** (`faster-whisper`, downloaded on demand) + your selected TTS engine (**Edge TTS**, **Kokoro**, **ElevenLabs**, or **GPT-SoVITS**) with real-time viseme mouth animation.
- **Native Real-Time Live Calls:** Click **Add Live model** to save profiles for **Gemini Live**, **OpenAI Realtime**, **Grok Voice**, or custom `ws://`/`wss://` endpoints with custom model and voice IDs. Start a call from **Start voice call** in Studio or **Call** on the Pet overlay.
- **Audio Hardware & Privacy:** Click **Refresh audio devices** to bind specific built-in or USB microphones and speakers. Screen sharing and PC-audio capture remain **off by default** and run only in explicit 60-second sessions unless stopped early or blocked by **Blindfold**.

---

## 7. Episodic Memory, Data Bank & Multi-Language UI

- **Episodic Memory:** Enable under **Model & prompts → Long-term Episodic Memory** to index past turns (LanceDB + local cosine fallback), search memories, reindex character history, or clear per-character memory.
- **Data Bank (File RAG):** Upload notes or text files in **Workbench** scoped to `global`, a specific `character`, or the current `chat` so relevant chunks inject automatically into prompts.
- **UI Languages (`i18n`):** Switch between English (`en`), Tiếng Việt (`vi`), 日本語 (`ja`), 中文 (`zh`), 한국어 (`ko`), Español (`es`), Français (`fr`), and Deutsch (`de`).

---

## 8. Quick Troubleshooting

- **Local model won't call tools:** Ensure **Backend driver** is `litellm`, **API mode** is `chat`, Ollama models use `ollama_chat/<model>` (not `ollama/`), LM Studio uses `lm_studio/<model>` with `http://127.0.0.1:1234/v1`, and the loaded model supports function calling (e.g., Qwen 2.5/3, Llama 3.1+, Mistral/Devstral, Gemma 4).
- **Direct text servers (KoboldCpp / llama.cpp `/completion`):** Keep **API mode** on `text` and pick an **Instruct template** matching your model; tool calling is automatically omitted because raw text completion lacks structured OpenAI tool schemas.
- **Theme looks unreadable after import:** Click **Reset to Default** or uncheck **Run theme Custom CSS** under **Model & prompts → Appearance & SillyTavern Themes**.
- **Legacy PyQt mode needed:** Run `python main.py --legacy` from the repository root.
