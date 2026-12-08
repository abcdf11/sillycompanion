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

Open **Appearance** from the Studio sidebar.

1. Choose a built-in or saved **Theme preset**, or use **Import JSON** to apply a SillyTavern theme file. **Export JSON** downloads the applied preset.
2. Edit the chat style, avatar shape, width, font scale, colors, blur, and shadows. The sample conversation updates as you edit. **Save changes** updates an editable preset, and **Save as new** creates and applies a copy. **Discard edits** restores the preview to its saved values.
3. Edit **Custom CSS** under **Effects and custom CSS**. Saved CSS can use the supported SillyTavern selectors, including `#sheld`, `#chat`, `.mes[is_user="true|false"]`, `.mes_block`, `.mes_text`, `#send_form`, and `#send_textarea`. Use **Apply saved custom CSS** to control whether Studio uses it. **Use default theme** switches back to the default Studio appearance.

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

- **All Call Types (Pet Call Menu & Studio):** Both the Pet overlay's **◉ Call ▾** menu and **Model & prompts → Voice conversations** list all supported call modes: **Gemini Live (Audio)**, **Gemini Live Full (Screen + PC Audio)**, **Chat Model + Whisper + TTS**, **OpenAI Realtime**, **Grok Voice**, **Haru-4B** (`haru.server`), **`speech.cpp` GGUF**, and **Moshi / PersonaPlex**.
- **AI Song Cover & Pet Karaoke (`mason369/AI-RVC`):** Under **Model & prompts → AI Song Cover & Pet Karaoke**, connect a running [mason369/AI-RVC](https://github.com/mason369/AI-RVC) server (`http://127.0.0.1:7860`, local or Kaggle tunnel), upload `.zip`/`.pth`/`.index`/`.wav` models, generate full-song covers or a-cappella conversions (`RMVPE`/`FCPE`/`CREPE`/`Harvest`), or import any audio track directly and click **Sing with Pet** for live avatar lip-sync singing.
- **Live Background Sing-Along (low delay):** Turn on **Start Live Sing-Along** to have her sing along with whatever is playing on your PC. She listens through WASAPI loopback and converts short blocks (default 0.2 s, with 0.5 s of context) through RVC into one continuous, crossfaded output, so she is a few hundred milliseconds behind the song instead of seconds. The status line shows the measured delay, conversion time, and any dropouts.
  - **Speed:** use a local `.pth` voice with an NVIDIA GPU (CUDA PyTorch in the sidecar). On CPU each block can take longer than the block itself and she will fall behind; raise the block length if you see dropouts.
  - **Same speakers:** keep **Echo cancel** on. It finds her own voice in the captured audio and subtracts it so she does not re-sing herself. Headphones avoid the problem entirely.
  - **Perfect sync:** play the song into a virtual cable (for example VB-CABLE), pick the cable as **Background music speaker**, your real speakers as **Her voice output speaker**, and turn on **Music passthrough**. The song is replayed delayed by exactly the same amount as her voice, so they line up; **Remove the original singer** turns it into karaoke. Passthrough refuses to start when capture and output are the same device, because that would feed back.
  - **No delay at all:** for a song you know in advance, use **Generate Cover** to render it once, then **Sing with Pet**.
  - Use a voice model you own or are licensed to use.
- **Audio Hardware & Privacy:** Click **Refresh audio devices** to bind specific built-in or USB microphones and speakers. Screen sharing and PC-audio capture remain **off by default** and run only in explicit 60-second sessions unless stopped early or blocked by **Blindfold**.

---

## 7. Episodic Memory, Data Bank & Multi-Language UI

- **Episodic Memory:** Enable under **Model & prompts → Long-term Episodic Memory** to index past turns (LanceDB + local cosine fallback), search memories, reindex character history, or clear per-character memory.
- **Data Bank (File RAG):** Upload notes or text files in **Workbench** scoped to `global`, a specific `character`, or the current `chat` so relevant chunks inject automatically into prompts.
- **UI Languages (`i18n`):** Switch between English (`en`), Tiếng Việt (`vi`), 日本語 (`ja`), 中文 (`zh`), 한국어 (`ko`), Español (`es`), Français (`fr`), and Deutsch (`de`).

---

## 8. Quick Troubleshooting

- **Local model won't call tools:** Ensure **Backend driver** is `litellm`, **API mode** is `chat`, Ollama models use `ollama_chat/<model>` (not `ollama/`), LM Studio uses `lm_studio/<model>` with `http://127.0.0.1:1234/v1`, and the loaded model supports function calling (e.g., Qwen 2.5/3, Llama 3.1+, Mistral/Devstral, Gemma 4).
- **Thinking models (Gemma 4, Qwen3/3.5, DeepSeek-R1, gpt-oss):** These reason privately before replying. Chat requests add 1,024 tokens of reasoning headroom on top of **Max Reply Tokens**, so the visible reply is not cut short. Other models that stream reasoning get the same headroom after their first reply. Use `ollama_chat/<model>`, not plain `ollama/<model>`, which can show the model's raw "Thinking Process" text in chat.
- **Episodic memory with a local embedding model:** Memories saved before you set an embedding model, or while its server was down, use a built-in fallback vector. They are re-embedded automatically during later recalls once the model server is reachable.
- **Direct text servers (KoboldCpp / llama.cpp `/completion`):** Keep **API mode** on `text` and pick an **Instruct template** matching your model; tool calling is automatically omitted because raw text completion lacks structured OpenAI tool schemas.
- If an imported theme is hard to read, open **Appearance** and choose **Use default theme** or turn off **Apply saved custom CSS**.
- **Legacy PyQt mode needed:** Run `python main.py --legacy` from the repository root.
