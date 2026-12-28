"""La clave que cada cosa tiene en la tienda, y que la base no deja repetir.

Es lo que impide cargar dos veces el mismo pedido. Odoo de fábrica avisa si dos pedidos traen la misma
referencia, pero los guarda igual.
"""

from odoo import fields, models


class SaleOrder(models.Model):
    _inherit = "sale.order"

    # Sin copiar: si alguien duplica el pedido a mano, el nuevo no vino de la tienda.
    shop_key = fields.Char("Web order", copy=False, readonly=True)

    _shop_key_unique = models.Constraint(
        "UNIQUE(shop_key)", "This web order is already in the warehouse."
    )


class ResPartner(models.Model):
    _inherit = "res.partner"

    shop_key = fields.Char("Web customer", copy=False, readonly=True)

    _shop_key_unique = models.Constraint(
        "UNIQUE(shop_key)", "This web customer or address is already in the warehouse."
    )
