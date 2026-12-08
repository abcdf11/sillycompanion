"""Saved model choices for native voice transports."""
from __future__ import annotations

from ipaddress import ip_address
import re
from typing import Literal
from urllib.parse import urlencode, urlsplit, urlunsplit

from pydantic import BaseModel, ConfigDict, Field, model_validator

LiveProtocol = Literal["gemini", "openai", "grok", "haru", "speech_cpp", "moshi"]
FULL_DUPLEX_PROTOCOLS: tuple[str, ...] = ("haru", "speech_cpp", "moshi")
DEFAULT_ENDPOINTS = {
    "openai": "wss://api.openai.com/v1/realtime",
    "grok": "wss://api.x.ai/v1/realtime",
    "haru": "ws://127.0.0.1:8998/api/chat",
    "speech_cpp": "ws://127.0.0.1:8080/v1/dialogue",
    "moshi": "ws://127.0.0.1:8998/api/chat",
}
CHAT_VOICE_PROFILE = "chat"
_UNSAFE_CMD_RE = re.compile(r"[&|;><`$\r\n\x00]")


class LiveProfileRef(BaseModel):
    id: str = Field(min_length=1, max_length=64)


class LiveProfileSave(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    id: str | None = Field(default=None, min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=100)
    protocol: LiveProtocol
    model: str = Field(min_length=1, max_length=250)
    voice: str = Field(min_length=1, max_length=250)
    endpoint: str = Field(default="", max_length=1000)
    api_key: str | None = Field(default=None, max_length=4000, repr=False)
    model_path: str = Field(default="", max_length=1000)
    server_command: str = Field(default="", max_length=1000)
    ref_audio_path: str = Field(default="", max_length=1000)
    sample_rate: int = Field(default=24000, ge=8000, le=48000)
    frame_ms: int = Field(default=133, ge=20, le=500)
    full_duplex: bool = True

    @model_validator(mode="after")
    def validate_endpoint(self) -> LiveProfileSave:
        if self.server_command and _UNSAFE_CMD_RE.search(self.server_command):
            raise ValueError("Server launch command contains disallowed shell characters.")
        if not self.endpoint:
            return self
        if self.protocol == "gemini":
            raise ValueError("Gemini Live profiles use the Google Live API endpoint.")
        endpoint = urlsplit(self.endpoint)
        host = endpoint.hostname
        if endpoint.port == 0 or not host or endpoint.username is not None or endpoint.query or endpoint.fragment:
            raise ValueError("Enter a WebSocket endpoint without credentials, query parameters, or a fragment.")
        if any(char.isspace() or ord(char) < 32 for char in self.endpoint):
            raise ValueError("The WebSocket endpoint contains invalid characters.")
        if endpoint.scheme == "wss":
            return self
        try:
            loopback = ip_address(host).is_loopback
        except ValueError:
            loopback = host == "localhost"
        if endpoint.scheme != "ws" or not loopback:
            raise ValueError("Use wss:// for remote endpoints or ws:// for a loopback endpoint.")
        return self


def realtime_url(protocol: str, endpoint: str, model: str) -> str:
    raw = endpoint or DEFAULT_ENDPOINTS[protocol]
    if protocol in FULL_DUPLEX_PROTOCOLS:
        return raw
    url = urlsplit(raw)
    return urlunsplit(url._replace(query=urlencode({"model": model})))
