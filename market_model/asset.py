from __future__ import annotations

from dataclasses import dataclass


@dataclass(slots=True)
class SyntheticEquityAsset:
    asset_id: str = "MOCK"
    display_name: str = "Mock Equity"
    price_floor: float = 1.0
    min_tick: float = 0.05
    enabled_trading: bool = True
    node_id: str = "asset.mock"
    market_id: str | None = "market.default"
    sector_id: str | None = "sector.default"
    industry_id: str | None = "industry.default"
    asset_class: str = "equity"

    def public_snapshot(self) -> dict[str, object]:
        return {
            "asset_id": self.asset_id,
            "display_name": self.display_name,
            "price_floor": self.price_floor,
            "min_tick": self.min_tick,
            "enabled_trading": self.enabled_trading,
            "asset_class": self.asset_class,
            "is_mock_asset": True,
            "node_id": self.node_id,
            "market_id": self.market_id,
            "sector_id": self.sector_id,
            "industry_id": self.industry_id,
        }
