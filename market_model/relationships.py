from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

import numpy as np

from .hierarchy import MarketHierarchy


DEFAULT_REGIME_PROFILES: dict[str, dict[str, float]] = {
    "normal": {
        "market_beta_multiplier": 1.0,
        "sector_beta_multiplier": 1.0,
        "industry_beta_multiplier": 1.0,
        "peer_multiplier": 1.0,
        "decoupling_half_life_multiplier": 1.0,
    },
    "stress": {
        "market_beta_multiplier": 1.35,
        "sector_beta_multiplier": 1.2,
        "industry_beta_multiplier": 1.12,
        "peer_multiplier": 1.3,
        "decoupling_half_life_multiplier": 1.15,
    },
    "dispersion": {
        "market_beta_multiplier": 0.68,
        "sector_beta_multiplier": 0.76,
        "industry_beta_multiplier": 0.86,
        "peer_multiplier": 0.72,
        "decoupling_half_life_multiplier": 0.9,
    },
}

DEFAULT_EVENT_SPILLOVER_PROFILES: dict[str, dict[str, Any]] = {
    "default": {
        "fraction": 1.0,
        "sign": 1.0,
    },
    "transient_shock": {
        "fraction": 1.0,
        "sign": 1.0,
    },
    "scheduled_release": {
        "fraction": 0.8,
        "sign": 1.0,
    },
}


def _copy_nested_mapping(payload: dict[str, Any] | None) -> dict[str, Any]:
    copied: dict[str, Any] = {}
    for key, value in dict(payload or {}).items():
        if isinstance(value, dict):
            copied[str(key)] = _copy_nested_mapping(value)
        else:
            copied[str(key)] = value
    return copied


@dataclass(slots=True)
class RelationshipModelConfig:
    enabled: bool = True
    market_beta_base: float = 0.45
    sector_beta_base: float = 0.7
    industry_beta_base: float = 0.95
    peer_spillover_strength: float = 9.0
    peer_max_connections: int = 4
    peer_same_industry_weight: float = 1.0
    peer_same_sector_weight: float = 0.35
    peer_prominence_asymmetry_exponent: float = 0.65
    peer_min_weight: float = 0.04
    event_decoupling_strength: float = 0.65
    event_decoupling_half_life: float = 10.0
    event_readthrough_fraction: float = 0.18
    stress_regime_threshold: float = 0.38
    stress_volatility_threshold: float = 0.018
    dispersion_regime_threshold: float = 0.028
    regime_profiles: dict[str, dict[str, float]] = field(
        default_factory=lambda: _copy_nested_mapping(DEFAULT_REGIME_PROFILES)
    )
    event_spillover_profiles: dict[str, dict[str, Any]] = field(
        default_factory=lambda: _copy_nested_mapping(DEFAULT_EVENT_SPILLOVER_PROFILES)
    )

    def validate(self) -> None:
        for field_name in (
            "market_beta_base",
            "sector_beta_base",
            "industry_beta_base",
            "peer_spillover_strength",
            "peer_same_industry_weight",
            "peer_same_sector_weight",
            "peer_prominence_asymmetry_exponent",
            "peer_min_weight",
            "event_decoupling_strength",
            "event_decoupling_half_life",
            "event_readthrough_fraction",
            "stress_regime_threshold",
            "stress_volatility_threshold",
            "dispersion_regime_threshold",
        ):
            if getattr(self, field_name) < 0:
                raise ValueError(f"relationships {field_name} must be non-negative")
        if self.peer_max_connections < 0:
            raise ValueError("relationships peer_max_connections must be non-negative")
        if not isinstance(self.regime_profiles, dict):
            raise ValueError("relationships regime_profiles must be a dict")
        if not isinstance(self.event_spillover_profiles, dict):
            raise ValueError("relationships event_spillover_profiles must be a dict")
        for regime_id in ("normal", "stress", "dispersion"):
            if regime_id not in self.regime_profiles:
                raise ValueError(f"relationships regime_profiles must include {regime_id!r}")

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["regime_profiles"] = _copy_nested_mapping(self.regime_profiles)
        payload["event_spillover_profiles"] = _copy_nested_mapping(self.event_spillover_profiles)
        return payload

    @classmethod
    def from_dict(cls, raw: dict[str, Any] | "RelationshipModelConfig" | None) -> "RelationshipModelConfig":
        if isinstance(raw, RelationshipModelConfig):
            config = raw
        else:
            payload = {} if raw is None else dict(raw)
            if "regime_profiles" in payload:
                payload["regime_profiles"] = _copy_nested_mapping(payload["regime_profiles"])
            if "event_spillover_profiles" in payload:
                payload["event_spillover_profiles"] = _copy_nested_mapping(payload["event_spillover_profiles"])
            config = cls(**payload)
        config.validate()
        return config


class CrossAssetRelationshipEngine:
    def __init__(
        self,
        config: RelationshipModelConfig,
        hierarchy: MarketHierarchy,
        initial_values: dict[str, float],
    ) -> None:
        self.config = config
        self.hierarchy = hierarchy
        self.initial_values = {asset_id: float(initial_values.get(asset_id, 0.0) or 0.0) for asset_id in hierarchy.asset_ids}
        self.asset_ids = list(hierarchy.asset_ids)
        self.asset_membership = {
            asset_id: dict(hierarchy.asset_membership.get(asset_id, {}))
            for asset_id in self.asset_ids
        }
        self.prominence_by_asset = {
            asset_id: self._resolve_prominence(asset_id)
            for asset_id in self.asset_ids
        }
        self._incoming_peer_weights, self._outgoing_peer_weights = self._build_peer_weights()

    def _resolve_prominence(self, asset_id: str) -> float:
        node = self.hierarchy.get_node(asset_id)
        metadata = dict(node.metadata or {})
        explicit = metadata.get("prominence", metadata.get("importance"))
        if explicit is not None:
            return max(float(explicit), 1e-6)
        value_anchor = float(self.initial_values.get(asset_id, node.initial_value or 1.0) or 1.0)
        attention = float(metadata.get("attention", metadata.get("coverage", 1.0)) or 1.0)
        return max(value_anchor * max(float(node.weight), 1e-6) * max(attention, 1e-6), 1e-6)

    def _explicit_peer_links(self, source_asset_id: str) -> dict[str, float]:
        node = self.hierarchy.get_node(source_asset_id)
        metadata = dict(node.metadata or {})
        raw_links = metadata.get("peer_links", metadata.get("peerLinks", [])) or []
        links: dict[str, float] = {}
        for row in raw_links:
            if isinstance(row, str):
                target_id = row
                weight = 1.0
            elif isinstance(row, dict):
                target_id = (
                    row.get("target_id")
                    or row.get("targetId")
                    or row.get("peer_id")
                    or row.get("peerId")
                    or row.get("id")
                )
                weight = float(row.get("weight", row.get("strength", 1.0)) or 0.0)
            else:
                continue
            if not target_id or target_id == source_asset_id or weight <= 0.0:
                continue
            if target_id not in self.asset_membership:
                continue
            links[str(target_id)] = max(float(weight), links.get(str(target_id), 0.0))
        return links

    def _build_peer_weights(self) -> tuple[dict[str, list[dict[str, Any]]], dict[str, list[dict[str, Any]]]]:
        incoming_candidates: dict[str, list[dict[str, Any]]] = {asset_id: [] for asset_id in self.asset_ids}

        for source_id in self.asset_ids:
            source_membership = self.asset_membership[source_id]
            source_prominence = self.prominence_by_asset[source_id]
            explicit_links = self._explicit_peer_links(source_id)
            for target_id in self.asset_ids:
                if target_id == source_id:
                    continue
                target_membership = self.asset_membership[target_id]
                raw_weight = 0.0
                channels: list[str] = []

                explicit_weight = float(explicit_links.get(target_id, 0.0) or 0.0)
                if explicit_weight > 0.0:
                    raw_weight += explicit_weight
                    channels.append("explicit")

                if source_membership.get("industry_id") == target_membership.get("industry_id"):
                    raw_weight += float(self.config.peer_same_industry_weight)
                    channels.append("same_industry")
                elif source_membership.get("sector_id") == target_membership.get("sector_id"):
                    raw_weight += float(self.config.peer_same_sector_weight)
                    channels.append("same_sector")

                if raw_weight <= 0.0:
                    continue

                target_prominence = self.prominence_by_asset[target_id]
                asymmetry = 1.0
                if self.config.peer_prominence_asymmetry_exponent > 0.0:
                    asymmetry = (source_prominence / max(target_prominence, 1e-6)) ** float(
                        self.config.peer_prominence_asymmetry_exponent
                    )
                asymmetry = max(0.35, min(2.5, float(asymmetry)))
                directed_score = raw_weight * asymmetry
                if directed_score < float(self.config.peer_min_weight):
                    continue

                incoming_candidates[target_id].append(
                    {
                        "source_id": source_id,
                        "target_id": target_id,
                        "raw_weight": float(raw_weight),
                        "asymmetry": float(asymmetry),
                        "directed_score": float(directed_score),
                        "channels": channels,
                    }
                )

        incoming: dict[str, list[dict[str, Any]]] = {}
        outgoing: dict[str, list[dict[str, Any]]] = {asset_id: [] for asset_id in self.asset_ids}
        max_connections = max(0, int(self.config.peer_max_connections))

        for target_id, rows in incoming_candidates.items():
            rows.sort(key=lambda item: item["directed_score"], reverse=True)
            if max_connections > 0:
                rows = rows[:max_connections]
            total_score = float(sum(float(row["directed_score"]) for row in rows))
            normalized_rows: list[dict[str, Any]] = []
            for row in rows:
                normalized = dict(row)
                normalized["weight"] = 0.0 if total_score <= 0.0 else float(row["directed_score"]) / total_score
                normalized_rows.append(normalized)
                outgoing[row["source_id"]].append(normalized)
            incoming[target_id] = normalized_rows

        for source_rows in outgoing.values():
            source_rows.sort(key=lambda item: item["weight"], reverse=True)

        return incoming, outgoing

    def incoming_peers(self, asset_id: str) -> list[dict[str, Any]]:
        return [dict(row) for row in self._incoming_peer_weights.get(asset_id, [])]

    def outgoing_peers(self, asset_id: str) -> list[dict[str, Any]]:
        return [dict(row) for row in self._outgoing_peer_weights.get(asset_id, [])]

    def regime_profile(self, regime_id: str) -> dict[str, float]:
        base = dict(DEFAULT_REGIME_PROFILES["normal"])
        override = dict(self.config.regime_profiles.get(regime_id, {}) or {})
        for key, value in override.items():
            base[str(key)] = float(value)
        return base

    def regime_snapshot(
        self,
        *,
        node_states: dict[str, dict[str, Any]],
        asset_runtimes: dict[str, Any],
    ) -> dict[str, Any]:
        asset_returns = [float(node_states.get(asset_id, {}).get("current_return", 0.0) or 0.0) for asset_id in self.asset_ids]
        dispersion_score = float(np.std(asset_returns)) if asset_returns else 0.0

        stress_rows: list[float] = []
        volatility_rows: list[float] = []
        for asset_id in self.asset_ids:
            runtime = asset_runtimes.get(asset_id)
            micro = getattr(runtime, "microstructure_state", None)
            if micro is None:
                continue
            stress_rows.append(
                max(
                    float(getattr(micro, "short_stress", 0.0) or 0.0),
                    float(getattr(micro, "long_stress", 0.0) or 0.0),
                    0.5 * float(getattr(micro, "liquidity_fragility", 0.0) or 0.0),
                )
            )
            volatility_rows.append(float(getattr(micro, "recent_volatility", 0.0) or 0.0))

        market_volatility_rows = [
            float((node_states.get(node_id, {}).get("rolling_stats", {}) or {}).get("realized_volatility", 0.0) or 0.0)
            for node_id in self.hierarchy.root_ids
        ]
        stress_score = float(np.mean(stress_rows)) if stress_rows else 0.0
        market_volatility_score = max(
            float(np.mean(volatility_rows)) if volatility_rows else 0.0,
            float(np.mean(market_volatility_rows)) if market_volatility_rows else 0.0,
        )
        volatility_score = max(market_volatility_score, dispersion_score)

        if (
            stress_score >= float(self.config.stress_regime_threshold)
            or market_volatility_score >= float(self.config.stress_volatility_threshold)
        ):
            regime_id = "stress"
        elif dispersion_score >= float(self.config.dispersion_regime_threshold):
            regime_id = "dispersion"
        else:
            regime_id = "normal"

        return {
            "regime_id": regime_id,
            "stress_score": float(stress_score),
            "dispersion_score": float(dispersion_score),
            "volatility_score": float(volatility_score),
            "profile": self.regime_profile(regime_id),
            "peer_edge_count": int(sum(len(rows) for rows in self._incoming_peer_weights.values())),
        }
