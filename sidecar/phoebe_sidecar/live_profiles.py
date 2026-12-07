"""Saved model choices for native voice transports."""
from __future__ import annotations

from ipaddress import ip_address
from typing import Literal
from urllib.parse import urlencode, urlsplit, urlunsplit

from pydantic import BaseModel, ConfigDict, Field, model_validator

LiveProtocol = Literal["gemini", "openai", "grok"]
DEFAULT_ENDPOINTS = {"openai": "wss://api.openai.com/v1/realtime", "grok": "wss://api.x.ai/v1/realtime"}
CHAT_VOICE_PROFILE = "chat"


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

    @model_validator(mode="after")
    def validate_endpoint(self) -> LiveProfileSave:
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
    url = urlsplit(endpoint or DEFAULT_ENDPOINTS[protocol])
    return urlunsplit(url._replace(query=urlencode({"model": model})))
