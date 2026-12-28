"""Los datos de la empresa. Corre adentro de Odoo (`odoo shell`), antes de instalar ventas.

Va antes porque, al instalar ventas, Odoo mira el país y trae el plan de cuentas y el IVA que tocan.
"""

company = env.company
argentina, pesos = env.ref("base.ar"), env.ref("base.ARS")
if company.country_id != argentina or company.currency_id != pesos:
    pesos.active = True
    company.write(
        {
            "name": "Cerro Tacuara",  # inventada: no existe ningún comercio con ese nombre
            "street": "Av. de los Pioneros 1500",
            "city": "San Carlos de Bariloche",
            "zip": "8400",
            "state_id": env.ref("base.state_ar_r").id,
            "country_id": argentina.id,
            "currency_id": pesos.id,
            "email": "warehouse@cerrotacuara.test",
        }
    )
    env.cr.commit()
