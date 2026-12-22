"""Typed shapes for normalized StockCrypto data.

The runtime continues to use dictionaries for backwards compatibility; these
TypedDicts document the stable fields exchanged between layers.
"""

from __future__ import annotations

from typing import NotRequired, TypedDict


class AssetSpec(TypedDict):
    kind: str
    id: str
    name: str
    symbol: str


class NewsItem(TypedDict):
    title: str
    publisher: NotRequired[str]
    date: NotRequired[str]
    url: NotRequired[str]


class PortfolioHolding(TypedDict):
    qty: float
    avg_cost: float
    name: str
    symbol: str


class PortfolioSnapshot(TypedDict):
    value: float
    cost: float
