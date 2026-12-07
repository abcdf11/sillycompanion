"""Reproduce the original-service migration; original root files remain untouched."""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[3]
DEST = Path(__file__).resolve().parents[1] / "phoebe_sidecar" / "legacy"
MODULES = ("voice_engine", "live_brain", "pc_control", "pc_audio", "screen_analyst", "screen_stream", "context_watcher", "brain_workspace", "brain_bridge")

for name in MODULES:
    source = (ROOT / f"{name}.py").read_text(encoding="utf-8")
    source = re.sub(r"try:\n    from PyQt6.QtCore import QObject, pyqtSignal\nexcept ImportError[^\n]*\n.*?        return _DummySignal\(\)\n", "from .signals import QObject, pyqtSignal\n", source, flags=re.S)
    for dependency in MODULES:
        source = re.sub(rf"\bfrom {dependency} import ", f"from .{dependency} import ", source)
    if name == "live_brain":
        source = source.replace('"system_instruction": LIVE_PERSONA,', '"system_instruction": getattr(self, "persona", LIVE_PERSONA),')
    if name == "voice_engine":
        # Cache warming becomes demand-driven; no unsolicited network requests.
        source = source.replace("        self._sfx_thread.start()", "        # Reactions synthesize on demand through the coordinator.")
        # Model installation is a user action; enabling the mic never downloads weights.
        source = source.replace('self._whisper_model = WhisperModel("tiny.en", device="cpu", compute_type="int8")', 'raise RuntimeError("Whisper tiny.en is not cached. Download it from Companion settings first.")')
    if name == "pc_control":
        source = source.replace('logger.info("PC tool %s(%s) -> %s", name, args, result)', 'logger.info("PC tool %s completed", name)')
    if name == "brain_bridge":
        source = source.replace("import os\n", "import os\nimport sys\n")
        source = source.replace("user_data_dir=str(self.profile_dir),", 'user_data_dir=str(self.profile_dir),\n                channel=os.environ.get("PHOEBE_BROWSER_CHANNEL", "msedge" if sys.platform == "win32" else "chrome"),')
    (DEST / f"{name}.py").write_text(source, encoding="utf-8")
print(f"Adapted {len(MODULES)} original Phoebe modules into {DEST}")
