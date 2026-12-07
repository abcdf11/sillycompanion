# SillyCompanion Documentation

Welcome to the official documentation hub for **SillyCompanion** (`v0.3.1`), a standalone, local-first desktop AI companion built with **Tauri v2 (Rust)**, **React / strict TypeScript**, and a bundled **Python FastAPI sidecar (`phoebe_sidecar`)**.

## Guides & References

| Document | Audience | Contents |
|---|---|---|
| [User Guide](USER_GUIDE.md) | End users & creators | Dual-window pet + studio setup, model backends, presets, cards, lorebooks, themes, Live2D/VRM avatars, voice/Live calls, episodic memory, and troubleshooting |
| [Agent, Fast PC, MCP & Security Guide](AGENT_AND_MCP.md) | Power users & builders | Tier 1 Fast Local PC actions, Tier 2 OpenClaw gateway, local model tool-calling setup, stdio MCP servers, Heartbeat triggers, scoped vision, and approval/privacy guarantees |
| [Architecture & Wire Contracts](ARCHITECTURE.md) | Developers | Three-layer Tauri/React/Python architecture, WebSocket v1 envelopes, REST routes, SQLite schema, and native IPC |
| [SillyTavern Compatibility Audit](SILLYTAVERN_COMPATIBILITY.md) | Contributors & ST users | Verified reference commit (`82b64a45c34facbc98ff4b9f33c067d3ccab6a17`), cards V1/V2/V3, prompts, lorebooks, variables, slash commands, and `.json` themes |
| [Building, Signing & Releasing](RELEASING.md) | Release engineers | Local builds, PyInstaller sidecar bundling, Authenticode/Apple signing secrets, and Windows clean-account verification |
| [Product Brief](PRODUCT_BRIEF.md) | Contributors | Core product scope, milestones, and privacy/performance invariants |
| [Legacy Merge Notes](LEGACY_MERGE.md) | Maintainers | How `main.py --legacy` PyQt services map into `phoebe_sidecar/legacy/` |

---

## Repository Overview

- Root launcher & legacy PyQt companion: `../README.md` (`python main.py` launches SillyCompanion; `python main.py --legacy` keeps the legacy PyQt app).
- Standalone Studio & Sidecar repository (`studio/`): [../README.md](../README.md)
