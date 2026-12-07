"""One-time local migration. Private persona files are never bundled in installers."""
from __future__ import annotations
import json
import os
import shutil
from pathlib import Path
from .store import Store

def migrate_legacy(store: Store, data_dir: Path) -> None:
    if os.environ.get("PHOEBE_IMPORT_LEGACY") != "1" or store.get_settings({}).get("legacy_migrated"):
        return
    patch: dict[str, object] = {"legacy_migrated": True}
    old_settings = Path(os.environ.get("APPDATA") or Path.home() / ".config") / "PhoebeChubby" / "settings.json"
    try:
        old = json.loads(old_settings.read_text(encoding="utf-8"))
        if isinstance(old, dict):
            for old_key, new_key in [("gemini_api_key", "gemini_api_key"), ("live_model", "live_model"), ("live_voice", "live_voice")]:
                if isinstance(old.get(old_key), str) and old[old_key]:
                    patch[new_key] = old[old_key]
    except (OSError, ValueError):
        pass
    source = os.environ.get("PHOEBE_LEGACY_ROOT")
    if source:
        oc_tok_file = Path(source) / ".openclaw_token"
        try:
            if oc_tok_file.is_file() and not store.get_settings({}).get("openclaw_token"):
                tok = oc_tok_file.read_text(encoding="utf-8").strip()
                if tok:
                    patch["openclaw_token"] = tok
        except OSError:
            pass
        brain = (Path(source) / "brain").resolve()
        if brain.is_dir():
            for original in brain.rglob("*.md"):
                if original.is_symlink() or not original.resolve().is_relative_to(brain):
                    continue
                target = data_dir / "brain" / original.relative_to(brain)
                if not target.exists():
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(original, target)
    store.update_settings(patch)
