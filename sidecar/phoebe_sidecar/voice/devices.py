"""Audio input/output device enumeration and PortAudio resolution."""

from __future__ import annotations

import re
from typing import Any, Literal

_OCC_RE = re.compile(r"^(.*?)#(\d+)$")


def _default_pair(default_val: Any) -> tuple[int | None, int | None]:
    if isinstance(default_val, (list, tuple)) and len(default_val) >= 2:
        d_in, d_out = default_val[0], default_val[1]
    else:
        d_in = d_out = default_val
    return (
        int(d_in) if isinstance(d_in, int) and d_in >= 0 else None,
        int(d_out) if isinstance(d_out, int) and d_out >= 0 else None,
    )


def _device_rank(
    idx: int,
    api_idx: int,
    api_name: str,
    default_dev: int | None,
    default_hostapi: int | None,
) -> tuple[int, int]:
    """Single ranking rule shared by dropdown listing and runtime resolution."""
    if idx == default_dev:
        tier = -1
    elif api_idx == default_hostapi:
        tier = 0
    elif "wasapi" in api_name.lower():
        tier = 1
    else:
        tier = 2 + api_idx
    return (tier, idx)


def format_device_spec(
    name: str,
    hostapi: str = "",
    occurrence: int = 0,
    total_in_api: int = 1,
) -> str:
    """Encode ``hostapi::name`` (plus ``#N`` if duplicated inside one host API)."""
    base = f"{hostapi}::{name}" if hostapi else name
    if total_in_api > 1:
        return f"{base}#{occurrence + 1}"
    return base


def parse_device_spec(spec: str) -> tuple[str, str, int | None]:
    """Decode ``hostapi::name#N`` into ``(hostapi, name, zero_based_occurrence)``."""
    clean = (spec or "").strip()
    if "::" in clean:
        hostapi, raw_name = clean.split("::", 1)
    else:
        hostapi, raw_name = "", clean
    occ: int | None = None
    m = _OCC_RE.match(raw_name.strip())
    if m and int(m.group(2)) >= 1:
        raw_name = m.group(1).strip()
        occ = int(m.group(2)) - 1
    return hostapi.strip(), raw_name.strip(), occ


def _collect_candidates(sd: Any, kind: Literal["input", "output"]) -> list[dict[str, Any]]:
    devices = list(sd.query_devices())
    try:
        hostapis = list(sd.query_hostapis())
    except Exception:
        hostapis = []
    default_in, default_out = _default_pair(getattr(sd.default, "device", None))
    default_dev = default_in if kind == "input" else default_out
    default_hostapi = getattr(sd.default, "hostapi", 0)
    ch_key = "max_input_channels" if kind == "input" else "max_output_channels"

    out: list[dict[str, Any]] = []
    for idx, dev in enumerate(devices):
        if int(dev.get(ch_key, 0) or 0) <= 0:
            continue
        name = str(dev.get("name") or f"Device {idx}").strip()
        api_idx = int(dev.get("hostapi", 0) or 0)
        api_name = str(hostapis[api_idx].get("name", "")).strip() if 0 <= api_idx < len(hostapis) else ""
        out.append(
            {
                "idx": idx,
                "name": name,
                "api_idx": api_idx,
                "api_name": api_name,
                "is_default": idx == default_dev,
                "rank": _device_rank(idx, api_idx, api_name, default_dev, default_hostapi),
            }
        )
    return out


def resolve_audio_device(sd: Any, spec: str, kind: Literal["input", "output"]) -> int | None:
    """Resolve a persisted device spec, index, or name using the same preference as the dropdown."""
    clean = (spec or "").strip()
    if not clean or clean.lower() == "default":
        return None
    try:
        candidates = _collect_candidates(sd, kind)
    except Exception:
        return None
    if not candidates:
        return None

    if clean.isdigit():
        idx = int(clean)
        if any(c["idx"] == idx for c in candidates):
            return idx
        return None

    wanted_api, wanted_name, wanted_occ = parse_device_spec(clean)
    if not wanted_name:
        return None
    name_low = wanted_name.lower()
    api_low = wanted_api.lower()

    # 1. Exact hostapi + exact name match (honoring optional #N occurrence for identical twins)
    if api_low:
        api_exact = [c for c in candidates if c["api_name"].lower() == api_low and c["name"].lower() == name_low]
        if api_exact:
            if wanted_occ is not None and wanted_occ < len(api_exact):
                return int(api_exact[wanted_occ]["idx"])
            return int(min(api_exact, key=lambda c: c["rank"])["idx"])

    # 2. Exact name match across host APIs using the shared preference rank
    exact = [c for c in candidates if c["name"].lower() == name_low]
    if exact:
        return int(min(exact, key=lambda c: c["rank"])["idx"])

    # 3. Substring name match (preferring wanted_api when supplied)
    if api_low:
        api_sub = [c for c in candidates if c["api_name"].lower() == api_low and name_low in c["name"].lower()]
        if api_sub:
            return int(min(api_sub, key=lambda c: c["rank"])["idx"])

    sub = [c for c in candidates if name_low in c["name"].lower()]
    if sub:
        return int(min(sub, key=lambda c: c["rank"])["idx"])

    return None


def _build_kind_list(candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_name_api: dict[tuple[str, int], list[dict[str, Any]]] = {}
    for c in candidates:
        by_name_api.setdefault((c["name"].lower(), c["api_idx"]), []).append(c)

    best_api_for_name: dict[str, tuple[tuple[int, int], int]] = {}
    for (name_low, api_idx), group in by_name_api.items():
        group_best_rank = min(c["rank"] for c in group)
        prev = best_api_for_name.get(name_low)
        if prev is None or group_best_rank < prev[0]:
            best_api_for_name[name_low] = (group_best_rank, api_idx)

    entries: list[dict[str, Any]] = []
    for name_low, (_best_rank, winning_api_idx) in best_api_for_name.items():
        group = by_name_api[(name_low, winning_api_idx)]
        total_in_api = len(group)
        for occ, c in enumerate(group):
            display_name = f"{c['name']} (#{occ + 1})" if total_in_api > 1 else c["name"]
            entries.append(
                {
                    "id": str(c["idx"]),
                    "spec": format_device_spec(c["name"], c["api_name"], occ, total_in_api),
                    "name": display_name,
                    "hostapi": c["api_name"],
                    "is_default": c["is_default"],
                }
            )

    entries.sort(key=lambda d: (not d["is_default"], d["name"].lower(), d["spec"]))
    return entries


def list_audio_devices() -> dict[str, Any]:
    """List available microphone inputs and speaker/headphone outputs via sounddevice."""
    try:
        import sounddevice as sd

        inputs = _build_kind_list(_collect_candidates(sd, "input"))
        outputs = _build_kind_list(_collect_candidates(sd, "output"))
        return {"inputs": inputs, "outputs": outputs, "error": None}
    except Exception as exc:
        return {"inputs": [], "outputs": [], "error": str(exc)}


__all__ = ["format_device_spec", "list_audio_devices", "parse_device_spec", "resolve_audio_device"]
