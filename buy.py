"""Compra en la tienda como lo haría un cliente: arma el carrito, pone su dirección y paga al recibir.

Usa la API pública de la tienda, la misma que usa su página, así que valen las mismas reglas: no deja
comprar más de lo que hay. No tiene programa propio: lo usan `cross_order.py --new` y las pruebas.
"""

from dataclasses import dataclass

import httpx

from hub.errors import ask, send


@dataclass(frozen=True)
class Buyer:
    first_name: str
    last_name: str
    email: str
    street: str
    city: str
    state: str
    zip: str
    phone: str
    note: str = ""  # lo que escribe en "Add a note to your order"


SAMPLE_BUYER = Buyer(
    first_name="Íñigo",
    last_name="Núñez D'Angelo",
    email="inigo.nunez@correo.test",
    street="Av. San Martín 1200, Piso 3",
    city="Córdoba",
    state="X",
    zip="5000",
    phone="351 555 0101",
    note="El timbre no anda. Llamar al llegar",
)


def buy(shop_url: str, items: dict[str, int], how: str, buyer: Buyer, http: httpx.Client) -> int:
    """El número del pedido. `items` es código y cantidad; `how`, `"cod"` (paga al recibir) o `"bacs"`
    (transferencia)."""
    store = f"{shop_url.rstrip('/')}/wp-json/wc/store/v1"
    # El carrito se reconoce por este pase, que la tienda da con la primera respuesta.
    pass_ = {"Cart-Token": send("shop", http, "GET", f"{store}/cart").headers["Cart-Token"]}
    for sku, quantity in items.items():
        found = ask("shop", http, "GET", f"{store}/products", params={"sku": sku})
        if not found:
            raise LookupError(f"La tienda no tiene {sku}")
        item = {"id": found[0]["id"], "quantity": quantity}
        send("shop", http, "POST", f"{store}/cart/add-item", headers=pass_, json=item)
    address = {
        "first_name": buyer.first_name,
        "last_name": buyer.last_name,
        "address_1": buyer.street,
        "city": buyer.city,
        "state": buyer.state,
        "postcode": buyer.zip,
        "country": "AR",
        "phone": buyer.phone,
    }
    order = {
        "billing_address": address | {"email": buyer.email},
        "shipping_address": address,
        "payment_method": how,
        "customer_note": buyer.note,
    }
    return ask("shop", http, "POST", f"{store}/checkout", headers=pass_, json=order)["order_id"]
