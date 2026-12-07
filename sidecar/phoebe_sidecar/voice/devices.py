"""Audio input/output device enumeration and PortAudio resolution."""

from __future__ import annotations

from typing import Any, Literal


def resolve_audio_device(sd: Any, spec: str, kind: Literal["input", "output"]) -> int | None:
    """Resolve a saved device index or name to a valid PortAudio device index (None = default)."""
    clean = (spec or "").strip()
    if not clean or clean.lower() == "default":
        return None
    try:
        devices = list(sd.query_devices())
    except Exception:
        return None
    ch_key = "max_input_channels" if kind == "input" else "max_output_channels"
    if clean.isdigit():
        idx = int(clean)
        if 0 <= idx < len(devices) and int(devices[idx].get(ch_key, 0) or 0) > 0:
            return idx
    low = clean.lower()
    for idx, dev in enumerate(devices):
        if int(dev.get(ch_key, 0) or 0) > 0 and str(dev.get("name", "")).strip().lower() == low:
            return idx
    for idx, dev in enumerate(devices):
        if int(dev.get(ch_key, 0) or 0) > 0 and low in str(dev.get("name", "")).lower():
            return idx
    return None


def _default_pair(default_val: Any) -> tuple[int | None, int | None]:
    if isinstance(default_val, (list, tuple)) and len(default_val) >= 2:
        d_in, d_out = default_val[0], default_val[1]
    else:
        d_in = d_out = default_val
    return (
        int(d_in) if isinstance(d_in, int) and d_in >= 0 else None,
        int(d_out) if isinstance(d_out, int) and d_out >= 0 else None,
    )


def list_audio_devices() -> dict[str, Any]:
    """List available microphone inputs and speaker/headphone outputs via sounddevice."""
    try:
        import sounddevice as sd

        raw_devs = list(sd.query_devices())
        hostapis = list(sd.query_hostapis())
        default_in, default_out = _default_pair(getattr(sd.default, "device", None))
        default_hostapi = getattr(sd.default, "hostapi", 0)

        seen: dict[tuple[str, str], tuple[int, dict[str, Any]]] = {}
        for idx, dev in enumerate(raw_devs):
            name = str(dev.get("name") or f"Device {idx}").strip()
            api_idx = int(dev.get("hostapi", 0) or 0)
            api_name = str(hostapis[api_idx].get("name", "")) if 0 <= api_idx < len(hostapis) else ""
            # Rank: default hostapi (0) or WASAPI (1) wins when deduplicating by device name
            rank = 0 if api_idx == default_hostapi else (1 if "wasapi" in api_name.lower() else 2 + api_idx)

            for kind, ch_key, def_idx in (
                ("input", "max_input_channels", default_in),
                ("output", "max_output_channels", default_out),
            ):
                if int(dev.get(ch_key, 0) or 0) <= 0:
                    continue
                is_default = idx == def_idx
                key = (kind, name.lower())
                entry = {
                    "id": str(idx),
                    "name": name,
                    "hostapi": api_name,
                    "is_default": is_default,
                }
                prev = seen.get(key)
                eff_rank = -1 if is_default else rank
                if prev is None or eff_rank < prev[0]:
                    seen[key] = (eff_rank, entry)

        inputs = sorted(
            [item for (k, _), (_, item) in seen.items() if k == "input"],
            key=lambda d: (not d["is_default"], d["name"].lower()),
        )
        outputs = sorted(
            [item for (k, _), (_, item) in seen.items() if k == "output"],
            key=lambda d: (not d["is_default"], d["name"].lower()),
        )
        return {"inputs": inputs, "outputs": outputs, "error": None}
    except Exception as exc:
        return {"inputs": [], "outputs": [], "error": str(exc)}


__all__ = ["list_audio_devices", "resolve_audio_device"]
