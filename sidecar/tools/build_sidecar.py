"""Build the native-host Python runtime for Tauri's single-installer resource bundle.

An onedir bundle avoids extracting Python/dependencies to a temporary directory on
every launch. Build on each target OS/architecture; this is not a cross compiler.
"""
from __future__ import annotations

import importlib.util
import subprocess
import sys
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    output = ROOT / "dist"
    args = [
        sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onedir",
        "--name", "phoebe-sidecar", "--distpath", str(output), "--workpath", str(ROOT / "build"),
        "--specpath", str(ROOT / "build"), "--paths", str(ROOT),
        "--collect-all", "litellm", "--collect-all", "tiktoken",
        "--collect-all", "tiktoken_ext", "--hidden-import", "tiktoken_ext.openai_public",
        "--collect-data", "phoebe_sidecar", "--collect-submodules", "phoebe_sidecar", "--hidden-import", "uvicorn.logging",
        "--hidden-import", "sounddevice", "--collect-all", "_sounddevice_data",
        "--collect-all", "ctranslate2", "--collect-all", "onnxruntime",
        "--collect-data", "faster_whisper", "--exclude-module", "pytest", "--exclude-module", "_pytest",
        "--hidden-import", "uvicorn.loops.asyncio", "--hidden-import", "uvicorn.protocols.http.h11_impl",
        "--hidden-import", "uvicorn.protocols.websockets.websockets_impl",
        "--hidden-import", "uvicorn.lifespan.on",
    ]
    for opt_pkg in ("lancedb", "pyarrow", "kokoro_onnx"):
        if importlib.util.find_spec(opt_pkg) is not None:
            args.extend(["--collect-all", opt_pkg])
    args.append(str(ROOT / "tools" / "sidecar_entry.py"))
    subprocess.run(args, cwd=ROOT, check=True, env={**os.environ, "LITELLM_LOCAL_MODEL_COST_MAP": "True"})
    if sys.platform == "win32":
        stray_ucrt = output / "phoebe-sidecar" / "_internal" / "ucrtbase.dll"
        if stray_ucrt.exists():
            stray_ucrt.unlink()
    print(f"Sidecar runtime ready: {output / 'phoebe-sidecar'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
