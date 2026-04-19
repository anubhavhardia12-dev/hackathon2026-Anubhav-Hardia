import json
from copy import deepcopy
from datetime import date
from pathlib import Path
from typing import Any


class Store:
    def __init__(self, data_dir: Path) -> None:
        self._data_dir = data_dir
        self._orders: dict[str, dict[str, Any]] = {}
        self._customers_by_id: dict[str, dict[str, Any]] = {}
        self._customers_by_email: dict[str, dict[str, Any]] = {}
        self._products: dict[str, dict[str, Any]] = {}
        self._kb = ""
        self._load()

    def _load(self) -> None:
        d = self._data_dir
        orders = json.loads((d / "orders.json").read_text(encoding="utf-8"))
        customers = json.loads((d / "customers.json").read_text(encoding="utf-8"))
        products = json.loads((d / "products.json").read_text(encoding="utf-8"))
        self._kb = (d / "knowledge-base.md").read_text(encoding="utf-8")
        for o in orders:
            self._orders[o["order_id"]] = deepcopy(o)
        for c in customers:
            self._customers_by_id[c["customer_id"]] = deepcopy(c)
            self._customers_by_email[c["email"].lower()] = deepcopy(c)
        for p in products:
            self._products[p["product_id"]] = deepcopy(p)

    def kb_text(self) -> str:
        return self._kb

    def customer_by_email(self, email: str) -> dict[str, Any] | None:
        return self._customers_by_email.get(email.strip().lower())

    def customer_by_id(self, customer_id: str) -> dict[str, Any] | None:
        c = self._customers_by_id.get(customer_id)
        return deepcopy(c) if c else None

    def order(self, order_id: str) -> dict[str, Any] | None:
        o = self._orders.get(order_id.strip().upper())
        return deepcopy(o) if o else None

    def product(self, product_id: str) -> dict[str, Any] | None:
        p = self._products.get(product_id.strip().upper())
        return deepcopy(p) if p else None

    def orders_for_customer_id(self, customer_id: str) -> list[dict[str, Any]]:
        out = [deepcopy(o) for o in self._orders.values() if o["customer_id"] == customer_id]
        out.sort(key=lambda x: x.get("order_date") or "", reverse=True)
        return out

    def mutate_order(self, order_id: str, patch: dict[str, Any]) -> None:
        oid = order_id.strip().upper()
        if oid not in self._orders:
            raise KeyError(order_id)
        self._orders[oid].update(patch)

    @staticmethod
    def parse_iso_date(s: str | None) -> date | None:
        if not s:
            return None
        return date.fromisoformat(s[:10])
