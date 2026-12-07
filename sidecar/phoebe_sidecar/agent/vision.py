"""Opt-in, task-scoped bounded screen capture."""

from __future__ import annotations

import base64
import io
from typing import Any

from .permissions import PermissionBroker

MAX_VISION_BYTES = 512 * 1024


def capture_scoped_screenshot(
    task_id: str,
    broker: PermissionBroker,
    blindfolded: bool,
    max_width: int = 768,
) -> dict[str, Any]:
    """Capture one bounded JPEG frame strictly under an active task vision grant."""
    if blindfolded:
        broker.revoke_task_vision(task_id)
        broker.store.add_agent_event(task_id, "vision_denied", tool="screen.capture", payload={"reason": "blindfolded"})
        raise PermissionError("Blindfold is enabled; screen vision is blocked.")

    if not broker.consume_task_vision(task_id):
        broker.store.add_agent_event(task_id, "vision_denied", tool="screen.capture", payload={"reason": "no_grant"})
        raise PermissionError("Screen vision requires an active task permission.")

    import mss
    from PIL import Image

    with mss.mss() as sct:
        mon = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
        raw = sct.grab(mon)
        img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")

    w, h = img.size
    if w > max_width:
        new_h = max(1, int(round(h * (max_width / float(w)))))
        img = img.resize((max_width, new_h), Image.Resampling.LANCZOS)

    data = b""
    for quality in (70, 55, 40):
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=quality, optimize=True)
        data = buf.getvalue()
        if len(data) <= MAX_VISION_BYTES:
            break

    broker.store.add_agent_event(
        task_id,
        "vision_captured",
        tool="screen.capture",
        payload={"width": img.size[0], "height": img.size[1], "bytes": len(data)},
    )
    return {
        "task_id": task_id,
        "width": img.size[0],
        "height": img.size[1],
        "bytes": len(data),
        "mime": "image/jpeg",
        "data_base64": base64.b64encode(data).decode("ascii"),
    }
