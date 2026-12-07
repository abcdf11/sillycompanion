"""Small per-instance callback signals used by the migrated worker services."""
from __future__ import annotations
import threading
from collections.abc import Callable
from typing import Any

class QObject:
    def __init__(self, parent: Any = None) -> None:
        self.parent = parent

class BoundSignal:
    def __init__(self) -> None:
        self._callbacks: list[Callable[..., Any]] = []
        self._lock = threading.Lock()
    def connect(self, callback: Callable[..., Any]) -> None:
        with self._lock:
            self._callbacks.append(callback)
    def emit(self, *args: Any) -> None:
        with self._lock:
            callbacks = list(self._callbacks)
        for callback in callbacks:
            callback(*args)

class Signal:
    def __init__(self, *_types: Any) -> None:
        self.name = ""
    def __set_name__(self, owner: type, name: str) -> None:
        self.name = f"_signal_{name}"
    def __get__(self, instance: Any, owner: type | None = None) -> Any:
        if instance is None:
            return self
        if self.name not in instance.__dict__:
            instance.__dict__[self.name] = BoundSignal()
        return instance.__dict__[self.name]

pyqtSignal = Signal
