from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


VALID_NODE_TYPES = ("market", "sector", "industry", "asset")
EXPECTED_PARENT_TYPES = {
    "market": None,
    "sector": "market",
    "industry": "sector",
    "asset": "industry",
}


def make_node_state(initial_value: float | None = None) -> dict[str, Any]:
    base_value = None if initial_value is None else float(initial_value)
    return {
        "current_value": base_value,
        "previous_value": base_value,
        "index_proxy": base_value,
        "current_return": 0.0,
        "previous_return": 0.0,
        "lagged_return": 0.0,
        "aggregated_child_return": 0.0,
        "active_modifier_summary": {},
        "rolling_stats": {},
    }


@dataclass(slots=True)
class HierarchyNodeConfig:
    id: str
    name: str
    type: str
    parent_id: str | None = None
    weight: float = 1.0
    initial_value: float | None = None
    event_sensitivity: dict[str, Any] = field(default_factory=dict)
    distribution_modifiers: dict[str, Any] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)

    def validate(self) -> None:
        if not self.id:
            raise ValueError("hierarchy node id is required")
        if not self.name:
            raise ValueError(f"hierarchy node {self.id!r} must have a name")
        if self.type not in VALID_NODE_TYPES:
            raise ValueError(f"hierarchy node {self.id!r} has invalid type {self.type!r}")
        if self.weight <= 0:
            raise ValueError(f"hierarchy node {self.id!r} weight must be positive")
        if self.initial_value is not None and self.initial_value <= 0:
            raise ValueError(f"hierarchy node {self.id!r} initial_value must be positive when provided")

    def to_dict(
        self,
        child_ids: list[str] | None = None,
        *,
        include_child_ids: bool = False,
        include_aliases: bool = False,
    ) -> dict[str, Any]:
        payload = {
            "id": self.id,
            "name": self.name,
            "type": self.type,
            "parent_id": self.parent_id,
            "weight": self.weight,
            "initial_value": self.initial_value,
            "event_sensitivity": dict(self.event_sensitivity),
            "distribution_modifiers": dict(self.distribution_modifiers),
            "metadata": dict(self.metadata),
        }
        if include_child_ids:
            resolved_child_ids = [] if child_ids is None else list(child_ids)
            payload["child_ids"] = resolved_child_ids
        if include_aliases:
            payload["parentId"] = self.parent_id
            payload["aggregation_weight"] = self.weight
            if include_child_ids:
                payload["childIds"] = payload["child_ids"]
        return payload

    @classmethod
    def from_dict(cls, raw: dict[str, Any] | "HierarchyNodeConfig") -> "HierarchyNodeConfig":
        if isinstance(raw, HierarchyNodeConfig):
            return raw

        payload = {} if raw is None else dict(raw)
        metadata = dict(payload.get("metadata", {}))
        for key in ("asset_id", "display_name", "asset_class", "symbol"):
            if key in payload and key not in metadata:
                metadata[key] = payload[key]

        parent_id = payload.get("parent_id", payload.get("parentId"))
        initial_value = payload.get("initial_value", payload.get("initialValue"))
        weight = payload.get("weight", payload.get("aggregation_weight", payload.get("aggregationWeight", 1.0)))
        node = cls(
            id=str(payload["id"]),
            name=str(payload.get("name", payload["id"])),
            type=str(payload["type"]).strip().lower(),
            parent_id=None if parent_id in (None, "") else str(parent_id),
            weight=float(weight),
            initial_value=None if initial_value is None else float(initial_value),
            event_sensitivity=dict(payload.get("event_sensitivity", payload.get("eventSensitivity", {}))),
            distribution_modifiers=dict(payload.get("distribution_modifiers", payload.get("distributionModifiers", {}))),
            metadata=metadata,
        )
        node.validate()
        return node


@dataclass(slots=True)
class MarketHierarchyConfig:
    primary_asset_id: str
    nodes: list[HierarchyNodeConfig]

    @classmethod
    def default_single_asset(cls, starting_price: float = 100.0) -> "MarketHierarchyConfig":
        root_value = float(starting_price)
        return cls(
            primary_asset_id="asset.mock",
            nodes=[
                HierarchyNodeConfig(
                    id="market.default",
                    name="Default Market",
                    type="market",
                    initial_value=root_value,
                ),
                HierarchyNodeConfig(
                    id="sector.default",
                    name="Default Sector",
                    type="sector",
                    parent_id="market.default",
                    initial_value=root_value,
                ),
                HierarchyNodeConfig(
                    id="industry.default",
                    name="Default Industry",
                    type="industry",
                    parent_id="sector.default",
                    initial_value=root_value,
                ),
                HierarchyNodeConfig(
                    id="asset.mock",
                    name="Mock Equity",
                    type="asset",
                    parent_id="industry.default",
                    initial_value=root_value,
                    metadata={
                        "asset_id": "MOCK",
                        "display_name": "Mock Equity",
                        "asset_class": "equity",
                    },
                ),
            ],
        )

    def synchronize_primary_asset(self, starting_price: float) -> None:
        base_value = float(starting_price)
        primary = self.node_by_id().get(self.primary_asset_id)
        if primary is None:
            return
        primary.initial_value = base_value
        for ancestor in MarketHierarchy(self).get_ancestors(self.primary_asset_id):
            if ancestor.initial_value is None:
                ancestor.initial_value = base_value

    def node_by_id(self) -> dict[str, HierarchyNodeConfig]:
        return {node.id: node for node in self.nodes}

    def to_dict(self) -> dict[str, Any]:
        hierarchy = MarketHierarchy(self)
        return {
            "primary_asset_id": self.primary_asset_id,
            "nodes": [node.to_dict() for node in self.nodes],
        }

    def validate(self) -> None:
        MarketHierarchy(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any] | "MarketHierarchyConfig" | None) -> "MarketHierarchyConfig":
        if isinstance(raw, MarketHierarchyConfig):
            return raw
        if raw is None:
            config = cls.default_single_asset()
            config.validate()
            return config

        payload = dict(raw)
        nodes = [HierarchyNodeConfig.from_dict(item) for item in payload.get("nodes", [])]
        if not nodes:
            config = cls.default_single_asset()
            config.validate()
            return config

        primary_asset_id = payload.get("primary_asset_id", payload.get("primaryAssetId"))
        if primary_asset_id is None:
            asset_nodes = [node for node in nodes if node.type == "asset"]
            if not asset_nodes:
                raise ValueError("hierarchy config must include at least one asset node")
            primary_asset_id = asset_nodes[0].id

        config = cls(primary_asset_id=str(primary_asset_id), nodes=nodes)
        config.validate()
        return config


class MarketHierarchy:
    def __init__(self, config: MarketHierarchyConfig):
        if not config.nodes:
            raise ValueError("hierarchy config must include at least one node")

        self.config = config
        self.nodes_by_id: dict[str, HierarchyNodeConfig] = {}
        self.children_by_parent: dict[str | None, list[str]] = {}
        for node in config.nodes:
            node.validate()
            if node.id in self.nodes_by_id:
                raise ValueError(f"duplicate hierarchy node id {node.id!r}")
            self.nodes_by_id[node.id] = node
            self.children_by_parent.setdefault(node.id, [])
            self.children_by_parent.setdefault(node.parent_id, [])

        for node in config.nodes:
            expected_parent_type = EXPECTED_PARENT_TYPES[node.type]
            if expected_parent_type is None:
                if node.parent_id is not None:
                    raise ValueError(f"market node {node.id!r} cannot have a parent")
                self.children_by_parent[None].append(node.id)
            else:
                if node.parent_id is None:
                    raise ValueError(f"{node.type} node {node.id!r} must have a parent")
                parent = self.nodes_by_id.get(node.parent_id)
                if parent is None:
                    raise ValueError(f"hierarchy node {node.id!r} references missing parent {node.parent_id!r}")
                if parent.type != expected_parent_type:
                    raise ValueError(
                        f"{node.type} node {node.id!r} must have a {expected_parent_type} parent, got {parent.type!r}"
                    )
                self.children_by_parent[node.parent_id].append(node.id)

        self.root_ids = list(self.children_by_parent.get(None, []))
        if not self.root_ids:
            raise ValueError("hierarchy config must include at least one market root")

        self.primary_asset_id = config.primary_asset_id
        primary_asset = self.nodes_by_id.get(self.primary_asset_id)
        if primary_asset is None:
            raise ValueError(f"primary_asset_id {self.primary_asset_id!r} is not present in hierarchy nodes")
        if primary_asset.type != "asset":
            raise ValueError(f"primary_asset_id {self.primary_asset_id!r} must reference an asset node")

        self.asset_ids = [node.id for node in config.nodes if node.type == "asset"]
        if not self.asset_ids:
            raise ValueError("hierarchy config must include at least one asset node")

        self._validate_acyclic()
        self.asset_membership = {asset_id: self._resolve_asset_membership(asset_id) for asset_id in self.asset_ids}

    def _validate_acyclic(self) -> None:
        for node_id in self.nodes_by_id:
            seen: set[str] = set()
            current = node_id
            while current is not None:
                if current in seen:
                    raise ValueError(f"cycle detected in hierarchy at node {current!r}")
                seen.add(current)
                parent = self.get_parent(current)
                current = None if parent is None else parent.id

    def _resolve_asset_membership(self, asset_id: str) -> dict[str, str]:
        node = self.nodes_by_id[asset_id]
        if node.type != "asset":
            raise ValueError(f"asset membership can only be resolved for asset nodes, got {node.type!r}")

        membership: dict[str, str] = {"asset_id": asset_id}
        for ancestor in self.get_ancestors(asset_id):
            membership[f"{ancestor.type}_id"] = ancestor.id

        required = ("market_id", "sector_id", "industry_id", "asset_id")
        missing = [key for key in required if key not in membership]
        if missing:
            raise ValueError(f"asset node {asset_id!r} is missing required hierarchy membership {missing}")
        return membership

    def child_ids(self, node_id: str) -> list[str]:
        self._assert_node_exists(node_id)
        return list(self.children_by_parent.get(node_id, []))

    def get_node(self, node_id: str) -> HierarchyNodeConfig:
        self._assert_node_exists(node_id)
        return self.nodes_by_id[node_id]

    def get_parent(self, node_id: str) -> HierarchyNodeConfig | None:
        node = self.get_node(node_id)
        if node.parent_id is None:
            return None
        return self.nodes_by_id[node.parent_id]

    def get_children(self, node_id: str) -> list[HierarchyNodeConfig]:
        return [self.nodes_by_id[child_id] for child_id in self.child_ids(node_id)]

    def get_ancestors(self, node_id: str) -> list[HierarchyNodeConfig]:
        ancestors: list[HierarchyNodeConfig] = []
        current = self.get_parent(node_id)
        while current is not None:
            ancestors.append(current)
            current = self.get_parent(current.id)
        return ancestors

    def get_descendants(self, node_id: str) -> list[HierarchyNodeConfig]:
        descendants: list[HierarchyNodeConfig] = []
        stack = list(reversed(self.child_ids(node_id)))
        while stack:
            current_id = stack.pop()
            descendants.append(self.nodes_by_id[current_id])
            stack.extend(reversed(self.child_ids(current_id)))
        return descendants

    def get_assets_under_node(self, node_id: str) -> list[HierarchyNodeConfig]:
        node = self.get_node(node_id)
        if node.type == "asset":
            return [node]
        return [descendant for descendant in self.get_descendants(node_id) if descendant.type == "asset"]

    def getParent(self, node_id: str) -> HierarchyNodeConfig | None:
        return self.get_parent(node_id)

    def getChildren(self, node_id: str) -> list[HierarchyNodeConfig]:
        return self.get_children(node_id)

    def getAncestors(self, node_id: str) -> list[HierarchyNodeConfig]:
        return self.get_ancestors(node_id)

    def getDescendants(self, node_id: str) -> list[HierarchyNodeConfig]:
        return self.get_descendants(node_id)

    def getAssetsUnderNode(self, node_id: str) -> list[HierarchyNodeConfig]:
        return self.get_assets_under_node(node_id)

    def _assert_node_exists(self, node_id: str) -> None:
        if node_id not in self.nodes_by_id:
            raise KeyError(f"unknown hierarchy node {node_id!r}")
