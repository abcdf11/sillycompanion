# Original Phoebe + Studio integration (0.2)

The original application's features now have one desktop shell. `python main.py`
launches Studio and its pet; it no longer initializes PyQt, a microphone, a browser
or screen capture first. `python main.py --legacy` retains the original implementation
for recovery. The installer remains the normal end-user entry point.

## What was merged

| Original feature | Integrated implementation |
|---|---|
| Layered chibi rig | Existing PNG layers, with breathing, natural blink timing, cursor-following head/eyes, spring follow-through, emotion brows/mouth, optional blindfold and audio-driven mouth shapes |
| Desktop roam | Rust moves the real transparent window in bounded hops within the monitor work area; pauses for hover/drag; tray reset brings her home |
| Poke/grab banter | Local reactions and optional original Edge TTS; no LLM call for every poke |
| Hover controls | Pet controls for roam, spoken replies, blindfold and hold-to-talk; quick reply and Studio toggle |
| Edge TTS | Original voice, pitch/rate and playback service, lazily initialized after enabling spoken replies |
| Local Whisper | Explicit push-to-talk with CPU/int8 tiny.en, opt-in model download, actual microphone stream closure on release |
| Gemini Live | Original audio session, microphone, interruption handling, live subtitles and voice amplitude; transcript messages persist in shared chat |
| Gemini website fallback | Original persistent Playwright bridge adapted to callbacks and an installed Edge/Chrome browser; user completes login manually |
| Screen analysis/live frames | Original analyst/streamer behind one-shot or 60-second sharing controls; no startup screen watcher |
| PC audio awareness | Original loopback listener, enabled for a 60-second sharing session during a call; no startup listening |
| Windows mouse/keyboard tools | Original controller behind one-action approvals; validates arguments, restores and verifies the original target window, refuses sensitive windows and Phoebe itself |
| Write code into an editor | Original screen-code generation with full proposed code/target preview, one-time approval, grant recheck, then click/paste; does not press Run/Submit |
| Personality and Markdown memory | One-time local migration into app data; persona injection into prompts/live call; recall and approved remember tools in Live |
| Typed chat | Unified SQLite chat and card support; LiteLLM by default, Live or website routing only when activated |
| Convenience commands | `/walk`, `/emote HAPPY`, `/roll 2d6+1`, `/check-screen`, `/clear`; clearing preserves the old conversation |

`sidecar/phoebe_sidecar/legacy/` contains adapted copies of the original project services,
not another running application. `tools/sync_legacy.py` reproduces the import/signal
adaptation from root source. The original root files remain available. Qt signals
are replaced with per-instance thread-safe callbacks; callbacks enter FastAPI's event
loop before touching chat state, SQLite or WebSockets. No Qt event loop is embedded.

## Local migration and packaging

The desktop supervisor enables a one-time migration. In a source checkout it supplies
the original project path; the unified root launcher also supplies it for local builds.
Only Markdown brain files and existing Gemini key/model/voice settings are migrated.
Private brain files, API keys, browser profiles and `.openclaw_token` are **not** built
into the installer. Original PC/audio flags do not enable capture or control in Studio.
New installations get the bundled character and can configure their own services.

The Python runtime bundles the migrated service dependencies, including audio and
Whisper libraries. Whisper model weights download only from its explicit UI action.
The website fallback uses an optional installed Edge/Chrome; it is not required for
the default LiteLLM route or for the pet. No SillyTavern or OpenClaw server is required.

The original OpenClaw delegation bridge is retained in the `--legacy` application.
It is not automatically connected to Studio: an external agent could execute actions
outside Studio's per-call approval broker. MCP and a built-in background task executor
remain separate milestones in the accepted product brief.

## Permissions and lifecycle

- App startup starts no microphone, system-audio listener or screen capture service.
- A Live call explicitly shares microphone audio with Gemini until ended. Local
  push-to-talk transcribes on-device, then sends the resulting text through the
  selected chat route.
- Screen and PC-audio sharing are explicit 60-second sessions. The blindfold stops
  screen sharing. Ending a call stops both sharing services and rejects its approvals.
- In-flight frame/audio callbacks recheck the sharing session before forwarding data.
- Computer calls use immutable copied arguments, a random call ID, a 60-second expiry
  and a single-use decision. A stop/revoke/expired decision executes no action.
- A code proposal includes the entire replacement text and target editor coordinates.
  Approval covers that insertion only; it does not authorize running the code.
- Recall is read-only; model-requested memory writes need approval. Old persona files
  cannot enable a tool or grant screen/audio permissions.
- The Rust supervisor owns the sidecar. A parent-pipe watchdog also shuts Python down
  if the desktop parent disappears. A single-instance guard prevents duplicate pets.

## New event and IPC surface

| Request/event | Payload |
|---|---|
| `companion.control` | `{action, text?}`; enum validated in `protocol.py` |
| `companion.state` | status, subtitle, live/web/voice/mic/speaking/screen/PC-audio flags, pending approvals, recent local activity |
| `approval.decide` | `{call_id, allow}`; a decision applies once |
| `avatar.viseme` | `{amplitude: 0..1}`; only emitted during speech / final reset, routed to the renderer without React state churn |
| snapshot `companion` | Same shape as `companion.state`, for reconnect consistency |
| `configure_pet` (IPC) | `{roam, alwaysOnTop}`; pet-only native command |
| `reset_pet` (IPC) | Bring the pet into the primary monitor work area |
| `pet://motion` (native event) | `{x,y,walking}`; normalized cursor look and roam state |

Durable companion settings include roam, idle motion, always-on-top, blindfold,
spoken replies, computer-action proposals, imported persona, and Live model/voice/key.
Both API keys are redacted to booleans in public settings.

## Verification boundary

Backend tests cover callback isolation, default-off services, migration, one-shot /
revoked approvals, local commands, card interchange, chat synchronization and cancellation.
UI integration uses a local model fixture through real LiteLLM and exercises both
windows, settings, cards and prompt inspection. Native builds are checked separately.
Live microphone devices, paid/cloud API calls, Gemini website selectors, actual computer
input and each supported OS need real environment QA; none is silently exercised by
the test suite. Live2D/VRM, titlebar perching, full lorebook activation, arbitrary MCP
tools, autonomous heartbeat and conversation branches remain pending.
