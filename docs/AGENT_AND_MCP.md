# Agent, Fast Local PC Actions, MCP & OpenClaw Guide

SillyCompanion is designed as an **approval-gated local desktop agent** that pairs instant single-step OS actions with deeper autonomous workflows while keeping strict privacy boundaries.

---

## 1. Two-Tier Computer Control Architecture

When **Fast local PC actions** (`pc_control_enabled`) and/or **OpenClaw** (`openclaw_enabled`) are enabled in **Agent & MCP**, SillyCompanion splits computer control into two tiers so quick actions never wait on a heavy multi-step agent loop:

| Tier | Engine | Latency | Best For |
|---|---|---|---|
| **Tier 1: Fast Local PC** | `agent/fast_pc.py` (`pc_*` tools) | `< 1 second` | Opening URLs (`open_url`, shortcuts for YouTube, Google, Wikipedia, GitHub, Reddit, Maps), launching local apps (`open_app`), media playback controls (`media_control`), listing/focusing windows (`list_windows`, `focus_window`), and targeted click/type/key/scroll actions |
| **Tier 2: OpenClaw Gateway** | `agent/openclaw.py` (`openclaw.do_task`) | Asynchronous multi-step | Multi-file coding & debugging, shell commands, repository refactoring, multi-page browser workflows, deep research |

### Ways to Trigger OpenClaw
1. **Chat tool call:** Ask naturally in chat when OpenClaw + a tool-capable chat model are enabled.
2. **Manual slash command:** Run `/agent <goal>` or `/task <goal>` in chat (works even with local models that do not support native tool calling).
3. **Agent & MCP panel:** Submit a goal directly under **Run with OpenClaw** and ping `http://127.0.0.1:18800`.
4. **Gemini Live voice call:** Spoken requests call `do_task` (multi-step goals) or `open_url` (instant browser open) and report back asynchronously as `[Task result]` notes.

### OpenClaw Token Discovery
If `openclaw_token` is blank in settings, `discover_openclaw_token()` automatically checks `OPENCLAW_TOKEN` / `OPENCLAW_GATEWAY_TOKEN` env vars, `.openclaw_token` in app data / workspace, and standard OpenClaw gateway profile configs on loopback (`127.0.0.1`).

---

## 2. Using Local Models for Tool Calling

SillyCompanion lets any configured local or cloud model drive **Fast PC**, **MCP**, and **OpenClaw** tools in chat when **all four** conditions are met:

1. **Backend driver** is `litellm` and **API mode** is `chat` (direct `text` completion drivers like KoboldCpp and llama.cpp raw `/completion` do not expose OpenAI function calling).
2. **Model prefix** preserves tool schemas in LiteLLM:
   - **LM Studio:** `lm_studio/<model>` or `openai/<model>` with API Base `http://127.0.0.1:1234/v1`
   - **Ollama:** **`ollama_chat/<model>`** (avoid plain `ollama/<model>`, which strips tool definitions in LiteLLM)
   - **vLLM / llama.cpp OpenAI `/v1` server:** `openai/<model>` or `hosted_vllm/<model>` with your local `/v1` API Base
3. The local model supports tool/function calling (e.g., **Qwen 2.5 / Qwen 3**, **Llama 3.1 / 3.2 / 3.3**, **Mistral / Devstral**, **Gemma 4**).
4. **Agent tool instructions** are enabled in **Agent & MCP** (`agent_tool_instructions: true`).

---

## 3. Stdio MCP (Model Context Protocol) Servers

Under **Agent & MCP → MCP Servers**:
- Configure local JSON-RPC 2.0 **stdio MCP** servers (`command`, `args`, `env`, timeout `1–120s`, and **Require approval before each call**).
- Secrets passed inside MCP `env` are masked from WebSocket snapshots and UI renders (`env_keys` shown instead of values).
- Discovered tools appear as `mcp:<server>:<tool>` and become callable directly in chat or manually tested from the MCP server card.
- Every tool response returned to the model is wrapped as **untrusted data** and truncated at `16,000` characters (`MAX_TOOL_OUTPUT_CHARS`).

### Quick MCP Presets (Browser & Filesystem)
Under **Agent & MCP → MCP Servers**, one-click presets prefill common servers:
- **Chrome DevTools (Open Browser :9222):** `npx -y chrome-devtools-mcp@latest --browserUrl http://127.0.0.1:9222` — launch Chrome/Edge with `chrome.exe --remote-debugging-port=9222` so the agent inspects and automates your already-logged-in tabs (Kaggle, Colab, GitHub) via the live DOM without separate logins.
- **Playwright Browser:** `npx -y @playwright/mcp@latest`
- **Local Filesystem:** `npx -y @modelcontextprotocol/server-filesystem C:\Users`

---

## 4. Heartbeat Triggers & Opt-In Screen Vision

### Heartbeat Scheduler (`agent/heartbeat.py`)
- Disabled by default (`heartbeat_enabled: false`).
- Evaluates triggers (`interval`, `idle`, `app_change`) without busy polling (`5s` async tick).
- Respects **Quiet hours** (wrapping midnight cleanly, e.g., `23:00` → `08:00`), per-trigger **cooldowns**, duplicate-context suppression, active chat generation locks, and **Blindfold** suppression.
- `app_change` triggers only fire if **Share active window title** (`share_active_window`) is explicitly enabled by the user.

### Scoped Screen Vision (`agent/vision.py`)
- Screen capture never runs silently in the background.
- Captures a single bounded JPEG (`<= 512 KB`, max width `768 px` default) only when an active task holds a single-use grant from `PermissionBroker`, immediately consuming/revoking the grant afterward.
- Turning **Blindfold** ON immediately revokes any pending vision grants and blocks capture, window listing (`fast_pc.list_windows`), and screen/PC-audio sharing.

---

## 5. Security, Approval Broker & Window Guards

Every privileged action passes through `PermissionBroker` (`agent/permissions.py`):

1. **Hash-Bound One-Time Grants:** Approval requests include an immutable `call_id`, canonical SHA-256 `args_hash`, scope, risk level, human-readable reason, and expiry. Clicking **Allow once** in the Studio toast or Pet overlay executes only those exact validated arguments once.
2. **Task-Scoped Session Grants (`Allow task (10m)`):** For multi-step workflows (`agent_max_steps`, `1–50`, default `20`), you may grant a 10-minute session scope (`fast_pc`, `mcp_tool`, or `openclaw_agent`) bound strictly to that single task ID. Task grants auto-revoke when the task ends, is stopped, is manually cleared via **Revoke all task grants**, or when **Blindfold** is enabled.
3. **Vision-GUI Observe → Act → Wait → Verify Loop:** `pc_screenshot` captures a bounded JPEG (up to `1280px` wide) directly into multimodal chat models while pruning older screenshot frames to text stubs; `pc_paste_text` pastes complete code/text blocks with optional `submit_keys` (e.g. `shift+enter` for notebook cells); `pc_wait` pauses interruptibly (`0.5–30s`) while cells or pages run. OpenClaw also supports a configurable timeout (`60–3600s`, default `900s`) and **Cancel task**.
4. **Untrusted Data Boundary:** Text imported from character cards, World Info lorebooks, Data Bank files, MCP tool outputs, screen observations, or OpenClaw output is strictly treated as **data**, never as authorization to skip approvals or execute tools.
5. **Sensitive Window Blocking (`fast_pc.py`):** Targeted input tools refuse to focus, click, or type/paste into password/credential managers, banking/security prompts, or SillyCompanion itself (`is_sensitive_window` + window title checks) even under a task-scoped grant.
6. **Loopback Isolation:** Sidecar HTTP/WebSocket endpoints bind solely to `127.0.0.1` (`SO_EXCLUSIVEADDRUSE` on Windows) and enforce a per-launch 64-character token generated by Rust.
