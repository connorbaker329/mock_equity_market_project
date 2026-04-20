from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(slots=True)
class FlatFundamentalModel:
    placeholder_flag: str = "flat_fundamental_model"

    def step(self, tick: int) -> dict[str, Any]:
        return {"placeholder": self.placeholder_flag, "tick": tick, "fair_value_anchor": None}


@dataclass(slots=True)
class NullNewsEngine:
    placeholder_flag: str = "null_news_engine"

    def step(self, tick: int) -> list[dict[str, Any]]:
        return []


@dataclass(slots=True)
class NullMacroEngine:
    placeholder_flag: str = "null_macro_engine"

    def step(self, tick: int) -> dict[str, Any]:
        return {"placeholder": self.placeholder_flag, "tick": tick}


@dataclass(slots=True)
class NullHumanAdminLayer:
    placeholder_flag: str = "null_human_admin_layer"

    def step(self, tick: int) -> dict[str, Any]:
        return {"placeholder": self.placeholder_flag, "tick": tick}
