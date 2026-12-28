# shop-erp-sync

**A company sells online with one program and runs its warehouse with another. This keeps the two in agreement, even
when one of them is down. Everything runs on one computer, at no cost and with no accounts.**

By **Lucas Arce** · [LinkedIn](https://www.linkedin.com/in/arce-lucas) · [Resumen en español](#resumen-en-español)

> **Work in progress: stage 1 of 5.** Today one command takes an order from the shop to the warehouse, once, no matter
> how many times it runs. [What is missing](#what-is-missing) is at the end.

![The shop, with a backpack, a folding chair and a folding knife in the first row, and a green notice saying that it is a demo of a made-up company](docs/media/shop.png)

*The shop. Cerro Tacuara is a made-up company, and so are its 60 products and 30 customers.*

![The same order in Odoo: the number it has in the shop, the customer, three lines with the tax inside the price, the total, and a delivery waiting](docs/media/odoo.png)

*An order from the shop, two seconds later, in the warehouse program.*

Python and httpx · WooCommerce (REST and Store APIs) · Odoo 20 Community (JSON-2 API) · PostgreSQL and MariaDB ·
Docker Compose · GitHub Actions.

## What happens to an order

```mermaid
flowchart LR
    buyer([A customer]) -->|buys| shop[WooCommerce]
    shop -->|the order, signed request| hub[The hub: plain Python]
    hub -->|customer, address, order| erp[Odoo]
    erp -->|reserves the stock| erp
    hub -->|does not add up| person([A person])
```

1. **It is translated.** The hub reads the order and works out the price of each unit in decimals, never in floating
   point. Something it cannot translate exactly, like a coupon or a refund, goes to a person instead.
2. **It looks before it creates.** The products by code, the customer by email, the address, the order. If a code does
   not exist in the warehouse, it stops there and leaves nothing behind.
3. **It compares.** The address, the lines and the total in Odoo have to be the ones in the shop, with one cent of
   tolerance in the total. If they are not, or if somebody changed the order in the shop later, a person looks at it.
4. **It is confirmed, and Odoo reserves the stock.** If the counter sold the last one first, the order goes in anyway
   and the hub says which product is short: the customer already paid.

### Why it is never loaded twice

Odoo warns about two orders with the same reference, and saves both. Looking first is not enough either: two programs
can look at the same time, and both see nothing. So a [small Odoo add-on](odoo_addon/shop_link) adds one column with
the key that each thing has in the shop, and **the database refuses to repeat it**. Whoever arrives second gets a no,
looks again, and carries on with what the first one created.

This is also what makes it safe to start over. If Odoo saved the order and the answer got lost on the way, the next
attempt finds it.

### What was tested for real

[`try_circuit.py`](try_circuit.py) builds a second shop and a second warehouse, buys, and looks at what is left on
each side. All ten pass:

| What happens | What is left |
|---|---|
| Somebody called Íñigo Núñez D'Angelo buys two products with cents in the price, and leaves a note | Same lines, address, note and total, and the free stock goes down by what was sold |
| The same order is carried again, and then six times at once | One order, one customer, one delivery |
| The street is corrected in the shop after the order was loaded | The hub does not say that all is well: a person has to look at it |
| Somebody has just bought something | The thank-you page and the page with their orders open |
| The same customer writes the email in capitals | The same customer. One who was already in Odoo keeps their data untouched |
| A product exists only in the shop | A person has to look at it, and nothing is created in Odoo |
| The counter sells the last units first | The web order is confirmed, with a warning about what is short |
| Odoo is off | The hub says so. Odoo comes back, and the same order goes in |
| `start.py` runs again after some sales | No product is repeated, and the stock does not go back to the first number |
| The hub's key tries to change a price or the stock | Odoo refuses. The factory password for `admin` does not work either |

To check that the test notices, the column's rule was removed from the database on purpose: the second row failed.

## Run it

It needs Docker with 1 GB of free memory, and Python 3.13. The first time it downloads more than 1 GB. From this folder:

```bash
pip install -r requirements.txt
python make_keys.py     # random passwords, in a file that never leaves your computer
python start.py         # builds the shop and the warehouse, in about two minutes
```

If it is cut halfway, run `start.py` again: it carries on from where it was. A database cut in its very first start
does not recover: `docker compose down -v` deletes everything and lets you begin again. Then buy something in the
[shop](http://localhost:8080), paying on delivery, and carry it with the number of the order:

```bash
python cross_order.py 80
python cross_order.py --new        # or let it buy something by itself
```

| | Where | Who |
|---|---|---|
| The shop | [localhost:8080](http://localhost:8080) | nobody: it is open. `/wp-admin` is `admin`, with `SHOP_ADMIN_PASSWORD` from `.env` |
| The warehouse, in Odoo | [localhost:8069](http://localhost:8069) | `admin`, with `WAREHOUSE_ADMIN_PASSWORD` from `.env` |

Everything listens on this computer only. `docker compose down` turns it off and keeps the data; with `-v` it also
deletes it.

The tests need no Docker, and take a second. The one with the real programs takes about three minutes:

```bash
python -m pytest -q
python try_circuit.py
```

## Found along the way

- **Odoo's new JSON-2 API works in the free edition.** The documentation says that external access is for the paid
  plans. The Community code brings it and it answers, with keys that last 90 days at most. `start.py` makes a new one
  if there are less than ten left.
- **A program can say that it is installed before it is.** WordPress does it before creating its administrator, and Odoo
  before loading the taxes. A cut right then leaves them broken, so `start.py` looks for the last thing that they do.
- **WooCommerce does not take a password over plain HTTP.** Each request has to be signed (OAuth 1.0a) with the address
  that the shop believes it has, not the one used to reach it.
- **On Windows, `localhost` cost two seconds per connection.** It tries IPv6 first, and Docker does not answer there. One
  order took 28 seconds; through `127.0.0.1` it takes 2.

## What is missing

Today a person says which order to carry. The next stages:

2. A hub that finds out by itself, keeps a notebook of what is pending in PostgreSQL, and tries again.
3. The way back: stock, prices and shipped orders go from the warehouse to the shop.
4. An exam: the same failures for this hub and for a simple connector, counting what each one loses or repeats.
5. A page to see it working, and a demo online in English and Spanish.

Cancelled orders do not reach Odoo yet, and the billing address is left out when it is not the delivery one.

It is not a product: it has no users or passwords of its own, and it moves no money.

## Credits

[WooCommerce](https://woocommerce.com) and [WordPress](https://wordpress.org) (GPL) ·
[Odoo Community](https://github.com/odoo/odoo) (LGPL 3). The drawings are from this project, and the code is
[MIT](LICENSE). Not affiliated with any of them. Built with [Claude Code](https://claude.com/claude-code): I direct,
review the results and decide; Claude writes the code. The [design](docs/diseno.md) and the
[plan of this stage](docs/plan-etapa-1.md) are in Spanish.

## Resumen en español

Una empresa vende por internet con un programa (WooCommerce) y maneja el depósito con otro (Odoo). Este proyecto los
mantiene de acuerdo, aunque uno se caiga. Corre todo en una sola compu, con programas libres, sin pagar y sin cuentas.
La empresa, Cerro Tacuara, es inventada.

- **Hoy (etapa 1 de 5):** un comando lleva un pedido de la tienda al depósito, con el cliente, la dirección y el stock
  reservado. Si se corre dos veces, o seis a la vez, el pedido queda cargado una sola vez.
- **Por qué no se duplica:** mirar antes de crear no alcanza, porque dos programas pueden mirar al mismo tiempo. La base
  de datos de Odoo tiene una columna con la clave del pedido en la tienda y no deja repetirla.
- **Lo que no cierra va a una persona:** un código que no existe en el depósito, un cupón, un total que no da igual, o un
  pedido que cambiaron en la tienda después de cargado.
- **Se probó de verdad:** `try_circuit.py` compra en una tienda real, apaga Odoo y mira qué quedó en cada lado.
- **Lo que falta:** que se entere solo y reintente, la vuelta (stock, precios y envíos), un examen contra un conector
  simple, y una página con demo online en los dos idiomas.
