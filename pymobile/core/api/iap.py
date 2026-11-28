"""In-App Purchases (Google Play Billing / StoreKit abstraction)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any

from ..bridge import Bridge, get_bridge

__all__ = ["IapProduct", "IapPurchase", "InAppPurchases", "ProductType"]


class ProductType(str, Enum):
    """Billing item classification."""

    INAPP = "inapp"
    SUBSCRIPTION = "subs"


@dataclass(frozen=True, slots=True)
class IapProduct:
    """Storefront product listing returned by :meth:`InAppPurchases.query_products`."""

    product_id: str
    title: str
    description: str = ""
    price: str = ""
    currency: str = ""
    product_type: ProductType = ProductType.INAPP

    @classmethod
    def from_payload(cls, raw: dict[str, Any]) -> IapProduct:
        kind_raw = str(raw.get("product_type") or "inapp").lower()
        kind = ProductType.SUBSCRIPTION if kind_raw == "subs" else ProductType.INAPP
        return cls(
            product_id=str(raw["product_id"]),
            title=str(raw.get("title") or raw["product_id"]),
            description=str(raw.get("description") or ""),
            price=str(raw.get("price") or ""),
            currency=str(raw.get("currency") or ""),
            product_type=kind,
        )


@dataclass(frozen=True, slots=True)
class IapPurchase:
    """Completed or restored store purchase receipt."""

    product_id: str
    purchase_token: str
    order_id: str = ""
    acknowledged: bool = False
    state: str = "purchased"

    @classmethod
    def from_payload(cls, raw: dict[str, Any]) -> IapPurchase:
        return cls(
            product_id=str(raw["product_id"]),
            purchase_token=str(raw.get("purchase_token") or ""),
            order_id=str(raw.get("order_id") or ""),
            acknowledged=bool(raw.get("acknowledged", False)),
            state=str(raw.get("state") or "purchased"),
        )


class InAppPurchases:
    """Query store products, launch purchases, acknowledge, and restore receipts."""

    def __init__(self, bridge: Bridge | None = None) -> None:
        self._bridge = bridge or get_bridge()

    def is_available(self) -> bool:
        """Whether the platform billing client is available."""
        return bool(self._bridge.iap_available())

    def query_products(
        self,
        product_ids: list[str] | tuple[str, ...],
        *,
        product_type: str | ProductType = ProductType.INAPP,
    ) -> list[IapProduct]:
        """Fetch product metadata and localized prices from the store."""
        ids = [str(pid).strip() for pid in product_ids if str(pid).strip()]
        if not ids:
            raise ValueError("product_ids must not be empty")
        kind = (
            product_type.value
            if isinstance(product_type, ProductType)
            else ProductType(str(product_type)).value
        )
        raw = self._bridge.iap_query_products(ids, product_type=kind)
        return [IapProduct.from_payload(item) for item in raw]

    def purchase(
        self,
        product_id: str,
        *,
        product_type: str | ProductType = ProductType.INAPP,
    ) -> IapPurchase | None:
        """Initiate a billing flow for ``product_id``; returns ``None`` if canceled."""
        clean_id = product_id.strip()
        if not clean_id:
            raise ValueError("product_id must not be empty")
        kind = (
            product_type.value
            if isinstance(product_type, ProductType)
            else ProductType(str(product_type)).value
        )
        raw = self._bridge.iap_purchase(clean_id, product_type=kind)
        return IapPurchase.from_payload(raw) if raw else None

    def acknowledge(self, purchase_token: str) -> bool:
        """Acknowledge a non-consumable purchase or subscription."""
        if not purchase_token.strip():
            raise ValueError("purchase_token must not be empty")
        return bool(self._bridge.iap_acknowledge(purchase_token))

    def consume(self, purchase_token: str) -> bool:
        """Consume a consumable item so it can be purchased again."""
        if not purchase_token.strip():
            raise ValueError("purchase_token must not be empty")
        return bool(self._bridge.iap_consume(purchase_token))

    def restore_purchases(self) -> list[IapPurchase]:
        """Return active owned items and subscriptions from the store."""
        raw = self._bridge.iap_restore_purchases()
        return [IapPurchase.from_payload(item) for item in raw]
