"""Los productos y los clientes de la empresa inventada: los leen los dos sistemas, así que van bien."""

import json
import re
from collections import Counter
from decimal import Decimal
from pathlib import Path

CIRCUIT = Path(__file__).parent.parent / "circuit"
PRODUCTS = json.loads((CIRCUIT / "catalog.json").read_text("utf-8"))
CUSTOMERS = json.loads((CIRCUIT / "customers.json").read_text("utf-8"))
CATEGORIES = {
    "tents",
    "sleeping",
    "backpacks",
    "cooking",
    "lighting",
    "tools",
    "furniture",
    "clothing",
}
# Las 24 provincias con la letra de la norma ISO 3166-2, que usan tanto WooCommerce como Odoo.
STATES = set("ABCDEFGHJKLMNPQRSTUVWXYZ")


def test_sixty_products_with_their_own_code():
    codes = [product["sku"] for product in PRODUCTS]
    assert len(codes) == len(set(codes)) == 60
    assert all(re.fullmatch(r"[A-Z]{3}-\d{3}", code) for code in codes)


def test_every_product_is_complete():
    for product in PRODUCTS:
        assert set(product) == {"sku", "name", "name_es", "category", "price", "stock"}
        assert product["name"].strip() and product["name_es"].strip(), product["sku"]
        assert re.fullmatch(r"\d+\.\d\d", product["price"]), product["sku"]
        assert Decimal(product["price"]) > 0
        assert type(product["stock"]) is int and product["stock"] > 0
    for language in ("name", "name_es"):
        assert len({product[language] for product in PRODUCTS}) == 60


def test_eight_categories_with_several_products_each():
    count = Counter(product["category"] for product in PRODUCTS)
    assert set(count) == CATEGORIES
    assert min(count.values()) >= 5


def test_stock_is_tight_enough_to_matter():
    assert sum(product["stock"] <= 5 for product in PRODUCTS) >= 15


def test_thirty_customers_from_argentina():
    mails = [customer["email"] for customer in CUSTOMERS]
    assert len(mails) == len(set(mails)) == 30
    assert all(re.fullmatch(r"[a-z.]+@[a-z.]+\.test", mail) for mail in mails)
    for customer in CUSTOMERS:
        assert set(customer) == {"name", "email", "street", "city", "state", "zip"}
        assert all(value.strip() for value in customer.values())
        assert customer["state"] in STATES
        assert re.fullmatch(r"\d{4}", customer["zip"])
    assert len(STATES) == 24


def test_every_category_has_its_own_picture():
    pictures = {path.stem: path.read_bytes() for path in (CIRCUIT / "shop/pictures").glob("*.png")}
    assert set(pictures) == CATEGORIES
    assert len(set(pictures.values())) == len(CATEGORIES)
    for name, data in pictures.items():
        assert data.startswith(b"\x89PNG"), name
        assert len(data) < 50_000, name  # se cargan 60 en una página
