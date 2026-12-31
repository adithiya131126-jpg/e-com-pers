"""Idempotent, local-safe normalized shop synchronization demo."""

import os
from pathlib import Path

from app.shop_sync import ProviderSnapshot, ShopSyncClient


ROOT = Path(__file__).resolve().parents[2]
BASE_URL = os.environ.get("SHOP_API_URL", "http://127.0.0.1:8001").rstrip("/")


def configured_key() -> str:
    if os.environ.get("SHOP_API_KEY"):
        return os.environ["SHOP_API_KEY"]
    env_path = ROOT / ".env"
    if env_path.exists():
        for line in env_path.read_text(encoding="utf-8").splitlines():
            key, separator, value = line.partition("=")
            if separator and key.strip() == "SHOP_API_KEY":
                return value.strip().strip("\"'")
    raise RuntimeError("SHOP_API_KEY is not configured in the environment or project .env.")


class SampleExternalShop:
    """Mock provider adapter; no external shop is contacted by this demo."""

    def fetch_snapshot(self) -> ProviderSnapshot:
        return ProviderSnapshot(
            customers=[{
                "customer_id": "shop-demo-customer",
                "email": "shop-demo-customer@example.test",
                "name": "Shop Demo Customer",
                "city": "Pune",
                "interests": ["Sneakers", "Streetwear"],
            }],
            products=[
                {"product_id": "p001", "name": "Demo Street Sneaker", "category": "Shoes", "price": 2499, "stock": 12, "tags": ["sneaker"]},
                {"product_id": "p002", "name": "Demo Everyday Tee", "category": "T-shirts", "price": 899, "stock": 18, "tags": ["streetwear"]},
            ],
            events=[
                {"event_id": "shop-demo-view-p001-v1", "customer_id": "shop-demo-customer", "event_type": "view", "product_id": "p001"},
                {"event_id": "shop-demo-order-001-p002", "customer_id": "shop-demo-customer", "event_type": "purchase", "product_id": "p002", "order_id": "shop-demo-order-001", "quantity": 1, "currency": "INR"},
            ],
        )


def main() -> None:
    result = ShopSyncClient(BASE_URL, configured_key()).sync(SampleExternalShop())
    print(
        "STREETLANE accepted normalized demo data: "
        f"{result['customers']} customers, {result['products']} products, "
        f"{result['events']} events ({result['duplicates']} duplicate event responses)."
    )
    print("The provider is a local mock; no external shop was contacted.")


if __name__ == "__main__":
    main()
