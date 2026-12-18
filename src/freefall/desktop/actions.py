"""Structured MCP actions compile to the same validated, gated command path."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from ..commands import quote


class DesktopAction(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    op: Literal["press", "type", "click", "double", "move", "drag", "scroll", "wait"]
    text: str | None = Field(default=None, max_length=2000, description="For type: exact text, without surrounding command quotes")
    keys: str | None = Field(default=None, pattern=r"^[A-Za-z0-9+_-]+$", description="For press: e.g. ctrl+l or enter")
    x: float | None = None
    y: float | None = None
    x2: float | None = None
    y2: float | None = None
    dx: float | None = None
    dy: float | None = None
    button: Literal["left", "right", "middle"] = "left"
    ms: int | None = Field(default=None, ge=0, le=5000)

    def _need(self, *names):
        values = [getattr(self, name) for name in names]
        if any(value is None for value in values):
            raise ValueError(f"{self.op} requires {', '.join(names)}")
        return " ".join(str(value) for value in values)

    def line(self):
        match self.op:
            case "type":
                if self.text is None:
                    raise ValueError("type requires text")
                return "type " + quote(self.text)
            case "press":
                return "press " + self._need("keys")
            case "click":
                return "click " + self._need("x", "y") + " " + self.button
            case "double" | "move":
                return self.op + " " + self._need("x", "y")
            case "drag":
                return "drag " + self._need("x", "y", "x2", "y2")
            case "scroll":
                return "scroll " + self._need("x", "y", "dx", "dy")
            case "wait":
                return "wait " + self._need("ms")
