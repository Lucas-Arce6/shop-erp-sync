"""Los productos, el stock, los clientes y el usuario del hub. Corre adentro de Odoo (`odoo shell`).

Todo va en una sola transacción: si se corta, no queda nada a medias. Y se puede repetir: lo que ya está
no se toca, así que correrlo de nuevo no devuelve el stock al número inicial. Al final imprime la clave del
hub, que dura 90 días, lo máximo que Odoo permite a un usuario común.
"""

import json
import os
from datetime import datetime, timedelta
from pathlib import Path

CIRCUIT = Path("/circuit")
READY = "shop_link.ready"
DAYS = 90
# Cargar ventas, ver todas, y crear contactos. No puede cambiar precios, ni stock, ni la configuración.
HUB_GROUPS = (
    "base.group_user",
    "sales_team.group_sale_salesman_all_leads",
    "base.group_partner_manager",
)


def read(name: str) -> list[dict]:
    return json.loads((CIRCUIT / name).read_text("utf-8"))


def set_up_company():
    """Lo que se hace una sola vez. Si después alguien lo cambia a mano, queda como lo dejó."""
    settings = env["ir.config_parameter"].sudo()
    if settings.get_bool(READY):
        return
    if not env.company.chart_template:  # Odoo lo carga al final: si se cortó ahí, falta
        env["account.chart.template"].try_loading(None, env.company)
    tax = env.company.account_sale_tax_id
    assert tax.amount == 21, f"esperaba el IVA del 21 % y Odoo trajo {tax.name}"
    tax.price_include_override = "tax_included"  # los precios ya llevan el IVA, como en la tienda
    admin = env.ref("base.user_admin")
    admin.password = os.environ["WAREHOUSE_ADMIN_PASSWORD"]
    admin.tour_enabled = False  # sin la gotita que explica cada botón
    # Un aviso diario a los servidores de Odoo, con datos de la instalación: acá no hace falta.
    if news := env.ref("mail.ir_cron_module_update_notification", raise_if_not_found=False):
        news.active = False
    settings.set_bool(READY, True)


def add_products():
    Product, tax = env["product.product"], env.company.account_sale_tax_id
    catalog = read("catalog.json")
    known = set(Product.with_context(active_test=False).search([]).mapped("default_code"))
    if "SHIPPING" not in known:
        Product.create(
            {"default_code": "SHIPPING", "name": "Shipping", "type": "service", "list_price": 0}
        )
    names = sorted({item["category"] for item in catalog})
    Category = env["product.category"]
    categories = {
        name: Category.search([("name", "=", name.capitalize())], limit=1)
        or Category.create({"name": name.capitalize()})
        for name in names
    }
    fresh = [item for item in catalog if item["sku"] not in known]
    products = Product.create(
        [
            {
                "default_code": item["sku"],
                "name": item["name"],
                "categ_id": categories[item["category"]].id,
                "type": "consu",
                "is_storable": True,  # que lleve la cuenta del stock
                "list_price": float(item["price"]),
                "taxes_id": [(6, 0, tax.ids)],
            }
            for item in fresh
        ]
    )
    shelf = env["stock.warehouse"].search([], limit=1).lot_stock_id
    env["stock.quant"].with_context(inventory_mode=True).create(
        [
            {
                "product_id": product.id,
                "location_id": shelf.id,
                "inventory_quantity": item["stock"],
            }
            for product, item in zip(products, fresh, strict=True)
        ]
    ).action_apply_inventory()


def add_customers():
    Partner, argentina = env["res.partner"], env.ref("base.ar")
    states = {state.code: state.id for state in argentina.state_ids}
    known = set(Partner.with_context(active_test=False).search([]).mapped("email_normalized"))
    Partner.create(
        [
            {
                **{field: customer[field] for field in ("name", "email", "street", "city", "zip")},
                "state_id": states[customer["state"]],
                "country_id": argentina.id,
            }
            for customer in read("customers.json")
            if customer["email"] not in known
        ]
    )


def hub_key() -> dict[str, str]:
    """El usuario del hub, sin contraseña: solo entra con su clave. Cada clave nueva anula la anterior."""
    Users = env["res.users"].with_context(no_reset_password=True)
    hub = Users.search([("login", "=", "hub")]) or Users.create(
        {
            "login": "hub",
            "name": "Online shop",
            "email": "hub@cerrotacuara.test",
            "group_ids": [(6, 0, [env.ref(group).id for group in HUB_GROUPS])],
        }
    )
    env["res.users.apikeys"].search([("user_id", "=", hub.id)]).unlink()
    until = datetime.now() + timedelta(days=DAYS)
    key = env["res.users.apikeys"].with_user(hub)._generate("rpc", "hub", until)
    return {"key": key, "expires": until.date().isoformat()}


def no_text_messages():
    """Los SMS al cliente son pagos. Sin esto, el primer despacho pregunta si se quieren mandar."""
    if not env.company.has_received_warning_stock_sms:  # si alguien ya contestó, queda lo que dijo
        env.company.write(
            {"has_received_warning_stock_sms": True, "stock_text_confirmation": False}
        )


set_up_company()
no_text_messages()
add_products()
add_customers()
key = hub_key()
env.cr.commit()
print("HUB_KEY " + json.dumps(key), flush=True)
