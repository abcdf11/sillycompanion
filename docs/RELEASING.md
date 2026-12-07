# Building, Signing & Releasing SillyCompanion

## 1. Local Dependencies Setup

After updating `package.json` or `pyproject.toml`, install new frontend and optional Python packages once from `c:\Users\truon\Downloads\companion`:

```powershell
# Frontend packages (adds three, @pixiv/three-vrm, pixi.js, pixi-live2d-display)
npm --prefix studio install

# Python dev + LanceDB episodic memory
.\studio\sidecar\.venv\Scripts\python.exe -m pip install -e "./studio/sidecar[dev,memory]"
```

### Live2D Cubism Core Notice (Proprietary SDK)
Live2D Cubism Core (`live2dcubismcore.min.js`) has its own proprietary Live2D license terms and is **not redistributed** in the repository.
- Without it, Live2D packs render cleanly using their texture/card fallback.
- To enable full interactive Live2D mesh deformation locally, download the Cubism SDK for Web from Live2D and copy `live2dcubismcore.min.js` to:
  `studio/apps/desktop/public/cubism/live2dcubismcore.min.js`

---

## 2. Testing Tool Calling Against Real Models (Item 2)

Verify MCP filesystem tool selection end-to-end against your local model (e.g. LM Studio Gemma) and optionally a cloud model:

```powershell
.\studio\sidecar\.venv\Scripts\python.exe studio\tools\test_tool_calling_live.py `
  --local-model "lm_studio/google/gemma-4-e4b" `
  --local-api-base "http://127.0.0.1:1234/v1"
```

Include `--cloud-model "gemini/gemini-2.5-flash" --cloud-api-key "<KEY>"` to compare cloud reliability side-by-side.

---

## 3. Standalone Installer Builds

### Windows (NSIS)
```powershell
.\studio\sidecar\.venv\Scripts\python.exe studio\sidecar\tools\build_sidecar.py
npm --prefix studio run build -- --bundles nsis
```
Outputs:
- `studio/apps/desktop/src-tauri/target/release/sillycompanion.exe`
- `studio/apps/desktop/src-tauri/target/release/bundle/nsis/SillyCompanion_0.3.0_x64-setup.exe`

### Code Signing & Multi-Platform CI
`.github/workflows/release.yml` defines cross-platform builds for **Windows (`nsis`)**, **macOS (`dmg`, `app`)**, and **Linux (`deb`, `appimage`)**.

Configure repository secrets to enable automated signing & SmartScreen/Gatekeeper trust:
- **Windows Authenticode:** `WINDOWS_CERT_PFX_BASE64`, `WINDOWS_CERT_PASSWORD` (used with `signtool` + RFC 3161 SHA-256 timestamping).
- **macOS Developer ID & Notarization:** `APPLE_CERTIFICATE`, `APPLE_CERTIFICATE_PASSWORD`, `APPLE_SIGNING_IDENTITY`, `APPLE_ID`, `APPLE_PASSWORD`, `APPLE_TEAM_ID`.

---

## 4. Windows Hardware & Clean-Account Release Gate

Run on a clean Windows test user account using test credentials before promoting a release tag:

1. **Install & Upgrade:** Install the previous release (`v0.3.0`), save test settings, install the new NSIS bundle (`SillyCompanion_0.3.1_x64-setup.exe`) over it, and confirm the bundled sidecar launches with existing SQLite state intact.
2. **Real Audio Endpoints (USB + Built-in):** Open **Desktop companion**, click **Refresh audio devices**, verify built-in and USB endpoints show distinct host-API identifiers, switch **Microphone (Input)** and **Speaker / Headphones (Output)** between built-in and USB devices, and confirm Whisper STT push-to-talk and TTS playback route to the selected hardware.
3. **Mic-Only Live Call:** Save a test Gemini API key, click **Start mic-only Live call**, confirm voice round-trip on the chosen USB/built-in devices, and confirm **Screen** and **PC audio** remain `off`.
4. **Full Live Call + Pet Approval Flow:** Click **Start Live + Screen + Audio + OpenClaw**, confirm screen + PC audio activate, ask the Live companion to run a harmless local OpenClaw gateway goal (e.g. `report the current working directory` or `list files in the scratch folder`), approve the one-time prompt inline on the Pet overlay (**Allow once**), and verify the pet stays responsive (`roam` / `pat` / `quick reply`) and speaks the `[Task result]`.
