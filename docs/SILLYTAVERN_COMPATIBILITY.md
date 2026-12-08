# SillyTavern reference audit and implementation map

Inspected on 2026-12-07. Reference: `<path-to>/sillytavern_ref`, clean
checkout at **82b64a45c34facbc98ff4b9f33c067d3ccab6a17** (release 1.19.1 merge,
2026-11-19). This is the checked local pull, not a claim about upstream HEAD.

This audit records the M1 baseline and parity gaps. The subsequent 0.2 legacy merge
implements pet motion, voice, sharing and per-action approvals described in
[`LEGACY_MERGE.md`](LEGACY_MERGE.md); the SillyTavern lorebook/branch/prompt-manager gaps
below remain open.

Phoebe implements public formats independently. No SillyTavern implementation source
is bundled. The development-only verifier loads the original parser from the external
checkout, without editing it or starting a SillyTavern server. The reference is AGPL-3.0;
reusing its implementation would require a separate distribution/license decision.

## Character cards: verified against executable source

Reference: `src/character-card-parser.js` (`read`, `write`, `parse`),
`src/endpoints/characters.js` around lines 550–720 (normalization/world-info conversion).

- PNG `tEXt` keywords are matched case-insensitively; base64 decodes UTF-8 JSON.
- `ccv3` wins over `chara` if both exist. Reference export strips both old metadata
  chunks, then writes V2 `chara` and V3 `ccv3` immediately before `IEND`.
- The reference writer's opening comment says V3 is unsupported, but its executable
  code **does** emit V3. Phoebe follows the code, not that stale comment.
- Exported V3 changes `spec`/`spec_version` to `chara_card_v3`/`3.0` while retaining data.
- Normalization handles string/array alternate greetings, system and post-history
  overrides, character books, depth prompt settings, talkativeness and favorite state.

Implemented in `sidecar/phoebe_sidecar/cards.py`: V1/V2/V3 JSON; Pygmalion imports;
V2/V3 PNG read/write; original PNG avatar; Unicode; unknown top-level/data/extension
fields; `iTXt` and `zTXt` as additional accepted inputs. Checksum/truncation validation,
24 MiB file limit and 4 MiB metadata/decompression bounds protect the importer.

The executable verifier performs Phoebe → reference → Phoebe → reference round trips,
with Unicode and an unknown nested extension. Run from `studio/`:

```powershell
npm run check:reference -- <path-to>\sillytavern_ref
```

This verifies card interchange, not the whole V3 ecosystem. Asset URI resolution,
embedded ZIP/CHARX collections, V3 group-only greetings and every third-party extension
are future compatibility work. Unknown fields are preserved without executing them.

## Prompt assembly: current subset and exact gaps

Reference: `public/scripts/PromptManager.js` (default prompts near line 2001,
relative/absolute injection near the top), `public/scripts/openai.js`
(`preparePromptsForChatCompletion` around 1367, request preparation around 1567,
`ChatCompletion` token-budget accounting around 3961), and
`default/content/presets/openai/Default.json`.

| Behavior | Phoebe now | Remaining work |
|---|---|---|
| Ordered main/world-before/persona/character/personality/scenario/world-after/examples/history/post-history slots | Implemented in `prompt.py` with drag-and-drop reordering, custom blocks (`PromptManager.tsx`), and ST Chat Completion preset JSON import/export (`presets.py`) | Multiple preset slots saved side-by-side in SQLite |
| Card main/post-history override and `{{original}}` | Implemented | Preset migration, override UI attribution |
| `<START>` example dialogues, start-chat/example separators | Implemented | Exact group-chat/name behavior and transcript modes |
| Character note & Author's Note inserted at configured depth/role | Implemented (`depthPrompt` + `authorsNote` in `prompt.py`) | Extension placement |
| Default persona order | Included | Reference has multiple order profiles: group/solo/persona settings must be explicit |
| History limit | Message-count cap + deterministic `context_limit` token-budget pruning (`assemble_prompt`) using `tiktoken` (`tokenizer.py`, `cl100k_base`/`o200k_base` with fallback) | Provider-specific non-OpenAI tokenizers (e.g. SentencePiece / Anthropic) |
| Inspector | Actual arguments passed to LiteLLM, block attribution, `tiktoken` prompt tokens, budget report, lorebook activation/rejection trace, recalled episodic memory trace, and measured `usage` when reported | Provider-transformed raw network body |

The inspector deliberately labels estimates. `~4 chars/token` is not an exact tokenizer
and cannot enforce a model's context window. The default main prompt in Phoebe uses
`{{charIfNotGroup}}`; the checked reference preset uses `{{char}}`. These are equivalent
in current single-character chats; group semantics are not implemented.

Suggested M2 prompt data model: stable block ID, identifier, role, content, enabled,
position (relative/absolute), depth, order and origin (preset/card/agent). Save presets
in SQLite. Evaluate macros once per generation into an immutable prompt snapshot;
preserve provenance, input estimates, pruned blocks and final serialized request.

## Lorebooks / world info: preservation exists, activation is pending

Reference: `public/scripts/world-info.js` (logic enum near line 33, key matching around
269–470, timed effects around 500–780, position enum around 855, card mappings around
2690, activation scan around 4700–5200); `src/endpoints/characters.js` around 650–720.

The checked engine includes much more than a keyword lookup:

1. Scope: global, character, persona and chat books; explicit constant activation.
2. Scan buffers and per-entry depth; case sensitivity, whole-word matching and regex;
   primary/secondary keys and AND ANY, AND ALL, NOT ANY, NOT ALL logic.
3. Character/persona/scenario/note matching options and activation filters.
4. Recursion, recursion exclusion/prevention, delayed recursion and minimum activations.
5. Entry ordering, probability, inclusion groups, group weights and scoring.
6. Sticky durations, cooldowns and delayed activation, persisted with chat metadata.
7. Context-percentage budget with absolute cap; ignore-budget overrides; over-budget
   entries can be skipped while scanning continues. The checked overflow comparison
   uses `>=`, so exact-boundary behavior needs a test rather than an assumption.
8. Injection positions: before/after character, top/bottom author's note, at history
   depth, top/bottom examples and named outlets. Position is not just before/after.

Phoebe now implements `lorebook.py` as a pure evaluator (`ScanContext`, `LoreEntry`,
`LoreResult`, `EntryDecision`, deterministic seeded RNG) plus SQLite global
`lorebooks`, Studio UI editor (`LorebooksPanel.tsx`), and card `character_book`
evaluation. Supported behaviors: disabled/constant entries, per-entry scan depth,
case/whole-word/bounded-regex matching, all four secondary-key logics, ordering,
probability, cycle-safe recursion (`preventRecursion`, `excludeRecursion`,
`delayUntilRecursion`), sticky/cooldown/delay persisted in `chat_meta`, exact `>=`
budget boundary + `ignoreBudget`, inclusion groups (`group`, `groupOverride`, `groupWeight`, `useGroupScoring`), and multi-position injection (`before_char`,
`after_char`, `an_top`, `an_bottom`, `at_depth`, `em_top`, `em_bottom`, `outlet`).
Vectorized World Info remains future work.

M2 acceptance fixtures must cover: disabled/constant entries; recent versus out-of-depth
keywords; all four secondary-key logics; regex errors/timeouts; conflicting priorities;
exact budget boundary; multiple books; recursive cycles and bounded iterations;
sticky/cooldown across swipes and branches; and each supported injection position.
Document unsupported reference fields without discarding them on export.

## Chat, swipes, history and branching

Reference: `public/script.js` (`swipes`, `swipe_id`, `swipe_info`, `saveReply`),
`public/scripts/bookmarks.js` (`getBranchChatSnapshot` around 172, `createBranch` around
187), `src/endpoints/chats.js` and `public/scripts/chats.js`.

Reference messages keep alternative texts, selected index and per-swipe metadata.
Branches clone the prefix **through the selected message**, can choose its swipe, and
mint new integrity/parent metadata. This is not equivalent to deleting the later turns.

Phoebe now implements Milestone 2 chat management in `store.py` and `StudioWindow.tsx`:
`parent_chat_id`, `branch_message_id`, `branch_swipe_index`, atomic prefix cloning
(`branch_chat`), `chat.list`, `chat.open`, `chat.branch`, `chat.rename`,
`chat.delete_chat`, and SillyTavern JSONL export/import (`export_chat_jsonl` /
`import_chat_jsonl`), alongside swipes, regeneration, inline edit/delete, and
alternate greetings.

## Macros, slash commands and formatting

Reference: `public/scripts/macros/definitions/{core,chat,time,state,env}-macros.js`,
`public/scripts/slash-commands.js` and the `slash-commands/` registry.

Phoebe implements the common character/user/persona/time/date/original/active-window
macros, comments, trim/newline, random choice and dice. The checked reference supports
double-colon arguments; a failing fixture exposed `{{roll::1d1}}` in Claude's code and
that case is now fixed.

Variable macros follow `public/scripts/variables.js` and
`macros/definitions/variable-macros.js` (`macro_vars.py`): local variables in
`chat_metadata.variables` (so they round-trip through JSONL export/import) and global
variables, with `setvar`/`getvar`/`addvar`/`incvar`/`decvar`/`hasvar` (`varexists`)/
`deletevar` (`flushvar`), keyed `setvarkey`/`getvarkey` (`*index` aliases) and the
`*globalvar` forms. `get` returns numbers for numeric values, `add` appends to JSON
arrays, adds numbers or concatenates text, and `inc`/`dec` return the new value.
`{{pick}}` is deterministic per chat and position. Macros evaluate strictly left to
right with arguments expanded first (`{{setvar::a::{{user}}}}{{getvar::a}}`), covered by
`tests/test_macro_vars.py`. Still open: the full registry (chat/group state macros,
instruct-mode macros and the reference's exact evaluation-timing edge cases).

Slash commands `/walk`, `/emote`, `/roll`, `/check-screen` and `/clear` (plus Phoebe's `/agent` and `/task`) are
implemented in `app.py` as an explicit command list; text never reaches a shell. Original guidance: never
route arbitrary text to a shell. `/emote` and `/roll` are local actions; `/clear` should
start a new conversation while preserving history; `/walk` calls the renderer/physics
adapter. `/check-screen` goes through the permission broker. ST script expressions and
HTML are not evaluated: card/message text is rendered as React text nodes.

## Themes (SillyTavern JSON & CSS runtime)

Reference: `public/scripts/power-user.js` (`main_text_color` / `applyThemeColor` / `applyTheme` /
`getThemeObject` around lines 140–178, 960–1320, 2450–2595), `public/style.css` (`:root`
`--SmartTheme*` custom properties near lines 70–140), and `default/content/themes/*.json`
at commit `82b64a45c34facbc98ff4b9f33c067d3ccab6a17`.

Implemented independently in `sidecar/phoebe_sidecar/themes.py`, SQLite `themes` table (`store.py`),
`sidecar/phoebe_sidecar/app.py` (`theme.import`, `theme.save`, `theme.apply`, `theme.delete`,
`theme.export`, `theme.reset`), `apps/desktop/src/lib/themeRuntime.ts`, and `ThemePanel.tsx`:

- **Appearance editor.** Rechecked the **UI Theme** controls in `public/index.html` and the
  theme save/apply routines at reference commit `82b64a45c34facbc98ff4b9f33c067d3ccab6a17`
  on 2026-12-08. Studio follows the preset, Flat/Bubbles/Document, avatar shape, color,
  slider, and effects conventions. Choosing a preset applies it immediately. Draft controls
  update a local sample conversation until the user saves or discards them. The sliders use
  the reference ranges and accommodate existing presets with wider values.

- **JSON Theme Schema:** Imports, customizes, persists, and exports standard SillyTavern `.json`
  themes with all 10 `--SmartTheme*` color variables (`--SmartThemeBodyColor`,
  `--SmartThemeEmColor`, `--SmartThemeUnderlineColor`, `--SmartThemeQuoteColor`,
  `--SmartThemeBlurTintColor`, `--SmartThemeChatTintColor`, `--SmartThemeUserMesBlurTintColor`,
  `--SmartThemeBotMesBlurTintColor`, `--SmartThemeShadowColor`, `--SmartThemeBorderColor`),
  layout fields (`font_scale`, `blur_strength`, `shadow_width`, `chat_width`, `chat_display`
  `0=Default` / `1=Bubbles` / `2=Document`, `avatar_style` `0=Round` / `1=Rectangular` /
  `2=Square` / `3=Rounded`, `fast_ui_mode`, `noShadows`, `waifuMode`), and unknown ST fields
  preserved on export round-trip.
- **Whole-UI Token Mapping:** The Studio stylesheet reads only semantic design tokens (`--text`,
  `--text-muted`, `--bg`, `--surface`, `--border`, `--accent`, `--user-bubble`, `--bot-bubble`, …).
  An active ST theme maps its ten `--SmartTheme*` colors onto those tokens, so every panel, form,
  card, bubble and button follows the theme. Muted text, hovers and subtle borders are derived
  with `color-mix` from the theme's own colors. The Quote color doubles as the UI accent, which
  matches how ST highlights with it.
- **Opaque Backstop for Translucent Tints:** ST composites `chat_tint_color` /
  `blur_tint_color` over its wallpaper (inspected `default/content/themes/Azure.json` at commit
  `82b64a4`: `chat_tint_color: rgba(23, 23, 23, 0)`). SillyCompanion has no wallpaper, so
  `themeRuntime.ts` paints tints over an opaque base. The base is dark when the theme's main text
  is light and light otherwise, and black/white foregrounds are chosen by WCAG contrast for the
  accent button and user bubble. All five bundled ST sample themes plus the built-in Default and
  Light themes measured ≥ 4.5:1 for body, muted, meta and button text.
- **Selector Compatibility Hooks (Studio-only):** `StudioWindow` exposes `#sheld`, `#chat`,
  `.mes` (`is_user="true|false"`), `.mesAvatarWrapper`, `.avatar`, `.mes_block`, `.ch_name`,
  `.name_text`, `.mes_text`, `#send_form`, and `#send_textarea`, plus matching `body` classes
  (`bubblechat`, `documentstyle`, `big-avatars`, `square-avatars`, `rounded-avatars`, `noShadows`,
  `no-blur`). `PetWindow` (`[data-window="pet"]`) is intentionally excluded so desktop click-through
  and transparent rendering stay intact.
- **Custom CSS Sanitization & Safety Toggle:** Theme `custom_css` is applied via `textContent`
  only when `theme_custom_css_enabled` is true. Both backend (`sanitize_custom_css`) and client
  (`sanitizeClientCustomCss`) strip `@import`/`@charset`, `</style`, `expression(...)`,
  `javascript:`, `vbscript:`, `-moz-binding`, `behavior:`, `data:image/svg+xml`, and remote
  `http(s)://` `url(...)` references (loopback and raster `data:image/*;base64,...` stay allowed).
  Unsupported ST-specific shell widgets (such as MovingUI drag layouts or custom background media
  overlays) remain out of scope without affecting Studio stability.

## Desktop and agent work beyond SillyTavern

| Area | Next implementation | Acceptance boundary |
|---|---|---|
| Character editor | Implemented in M2 (`character.get`, `character.update`, `CharacterEditor.tsx`) | Preserves unknown top-level, `data.*`, and `extensions.*` fields round-trip |
| Renderer packs | Implemented in M3 (`avatars.py`, `AvatarPacksPanel.tsx`, `LayeredRenderer.tsx`, `SpriteRenderer.tsx`, lazy `Live2DRenderer.tsx`, lazy WebGL2 `VrmRenderer.tsx`) | Renderers never import providers or desktop IPC; Live2D full mesh deformation requires optional Cubism Core SDK |
| Physics/perching | Implemented in M3 (`perching.rs`, `clickthrough.rs`, `pet_perch`, `pet_reduced_motion`) | Mixed DPI & multi-monitor geometry tested; anonymous bounds only, no active-window title capture |
| MCP | Implemented in M4 (`agent/mcp_client.py`, `AgentPanel.tsx`); model-driven calls via native function calling (`agent/tools.py`) | Pure stdio JSON-RPC 2.0, redacted env, timeouts, 16k output cap; every model call is approval-gated; untrusted tool output cannot grant permissions |
| Approval broker | Implemented in M4 (`agent/permissions.py`, `AgentApprovalToast`) | Immutable `call_id`, `args_hash`, `task_id`, expiry, one-time grant; deny/timeout executes nothing |
| Task log | Implemented in M4 (`agent_tasks` / `agent_events` in `store.py`) | Distinguishes `proposal`, `approval_requested`, `approval_decided`, `tool_executed`, `tool_denied` |
| Heartbeat | Implemented in M4 (`agent/heartbeat.py`) | OFF by default; quiet hours, cooldowns, deduplication, blindfold suppression; no focus stealing. `app_change` triggers fire from opt-in active-window titles; `chat` triggers speak first via a hidden system cue |
| Vision | Implemented in M4 (`agent/vision.py`) | Opt-in task-scoped JPEG capture only; blocked by Blindfold; revoked immediately after capture |
| Episodic memory | SQLite canonical records, lazy LanceDB index and deletion provenance | Deleting a memory also removes retrieval vectors |
| Voice | Separate STT/TTS adapters, bounded audio queues and viseme timestamps | Text chat works when voice deps/models are absent |
| Distribution | Native per-platform sidecar build, installer smoke tests, signing | Installed app needs no system Python/Node/SillyTavern |

These are implementation requirements, not registered M1 tools. The legacy root
application's screen/audio/PC-control code is not automatically loaded into Studio.
