# shop-erp-sync

**A company sells online with one program and runs its warehouse with another. This keeps the two in agreement, even
when one of them is down. Everything runs on one computer, at no cost and with no accounts.**

By **Lucas Arce** · [LinkedIn](https://www.linkedin.com/in/arce-lucas) · [Resumen en español](#resumen-en-español)

> **Work in progress: stage 3 of 6.** Today every order of the shop reaches the warehouse by itself, once, and the stock,
> the prices and the shipments come back. After an outage it catches up alone. [What is missing](#what-is-missing) is at
> the end.

![The shop, with a backpack, a folding chair and a folding knife in the first row, and a green notice saying that it is a demo of a made-up company](docs/media/shop.png)

*The shop. Cerro Tacuara is a made-up company, and so are its 60 products and 30 customers.*

![The same order in Odoo: the number it has in the shop, the customer, three lines with the tax inside the price, the total, and a delivery waiting](docs/media/odoo.png)

*An order from the shop, seconds later, in the warehouse program.*

Python, FastAPI, SQLAlchemy and httpx · WooCommerce (webhooks, REST and Store APIs) · Odoo 20 Community (JSON-2 API) ·
PostgreSQL and MariaDB · Docker Compose · GitHub Actions.

## What happens to an order

```mermaid
flowchart LR
    buyer([A customer]) -->|buys| shop[WooCommerce]
    shop -->|signed notice: order 61 changed| receive[Receiver]
    receive -->|writes it down| notebook[(Notebook, in PostgreSQL)]
    notebook -->|one order at a time| work[Worker]
    work -->|reads the order| shop
    work -->|customer, address, order| erp[Odoo]
    erp -->|stock, prices, shipments| work
    work -->|stock, prices, completed orders| shop
    work -->|does not add up: an email| person([A person])
```

The shop's notice says which order changed, and nothing else in it is used. The receiver checks its signature, writes
the number down and answers. The worker takes it from there, always with the order as it is in the shop at that moment.
So a notice that arrives twice, late or out of order does no harm.

1. **It is translated.** The hub reads the order and works out the price of each unit in decimals, never in floating
   point. Something it cannot translate exactly, like a coupon or a refund, goes to a person instead.
2. **It looks before it creates.** The products by code, the customer by email, the address, the order. If a code does
   not exist in the warehouse, it stops there and leaves nothing behind.
3. **It compares.** The address, the lines and the total in Odoo have to be the ones in the shop, with one cent of
   tolerance in the total. If they are not, or if somebody changed the order in the shop later, a person looks at it.
4. **It is confirmed, and Odoo reserves the stock.** If the counter sold the last one first, the order goes in anyway
   and the hub says which product is short: the customer already paid.

If the order is waiting for a bank transfer, it waits. If it is cancelled in the shop, it is cancelled in Odoo and the
stock is free again, unless something was already shipped: then a person decides.

### And the way back

Each fact has one owner. **The shop decides what was sold, and the warehouse decides everything else.**

| Changes in Odoo | In the shop, in less than 30 seconds |
|---|---|
| The free stock: a sale at the counter, a purchase, a count | Shows what is left to sell, minus what the shop sold and Odoo has not set aside |
| The price | The same price. An offer made in the shop is removed |
| An order is shipped completely | It is marked as completed |
| An order is shipped in parts | It waits for the rest |
| A part is shipped and the rest is given up, or the order or its delivery is cancelled | Nothing: the customer paid for it, so a person decides |

**The shop is told the difference, never the number.** People buy while the hub is looking. If it read 40, worked out 39
and wrote 39, it would erase a sale made in between. It says "one less" instead, and the shop subtracts from whatever it
has. Measured with nine purchases during a change of stock: writing the number left six units too many on sale, and the
difference left none.

**Every night at three it compares both sides completely**, in case something slipped by: the orders of the last 30 days
and every product. What does not match goes through the same steps as any other order.

**A person hears about it by email**, and not too often: when a system has been down for five minutes and when it is
back, when something needs a decision, when the stock cannot be compared even though both systems are up, when the key for
Odoo is about to expire, and once a day with the result of the night. What appears within a minute goes in one email, and
twenty orders with the same unknown product are one line. The emails stay in a test mailbox on this computer.

### What happens if each piece goes down

| What is off | What happens | When it comes back |
|---|---|---|
| **Odoo**, or only its database | The shop keeps selling. Orders wait in the notebook, and the outage counts against none of them | They go in, in the order they were bought |
| **The shop** | There is nothing to buy or read. What was waiting keeps waiting | The worker goes through the latest orders right away |
| **The receiver** | Notices are lost. After several failures in a row, WooCommerce stops sending them for good | Every five minutes the worker asks the shop what changed, finds those orders, and turns the notices on again |
| **The worker**, even killed halfway | Notices keep being written down | PostgreSQL gave its order back when it died. It is taken again, and what was already in Odoo is found, not repeated |
| **The notebook's database** | The receiver answers that it could not write, so nobody believes it did. After five minutes, an email | Both carry on by themselves, starting with what changed in the shop |
| **The mailbox** | Everything else carries on. The emails wait in the notebook | They go out, once each |

An error that belongs to one order is another matter. If the system says no to it, a person is told. Any other failure is
tried again after 10 seconds, then 1 minute, 5, 20, and so on for about a day, and then a person is told. To tell one from
the other, after every failure the hub asks the same system something simple: if that fails too, it is the system and not
the order.

### Why it is never loaded twice

Odoo warns about two orders with the same reference, and saves both. Looking first is not enough either: two programs
can look at the same time, and both see nothing. So a [small Odoo add-on](odoo_addon/shop_link) adds one column with
the key that each thing has in the shop, and **the database refuses to repeat it**. Whoever arrives second gets a no,
looks again, and carries on with what the first one created.

This is also what makes it safe to start over. If Odoo saved the order and the answer got lost on the way, the next
attempt finds it.

### What was tested for real

[`try_circuit.py`](try_circuit.py) builds a second shop, warehouse and hub, buys, breaks things, and looks at what is
left on each side. All 32 pass. In these ten something happens in the warehouse, and the shop has to find out:

| What happens | What is left |
|---|---|
| The counter sells two units | The shop stops offering them in less than 30 seconds |
| A price changes in Odoo, while the shop has that product on offer | The shop has the new price, and the offer is gone |
| Somebody presses "Validate" on a delivery | The order is completed in the shop, and the stock does not move: it was already taken away |
| One unit of three goes out, and later the other two | The order waits, and is completed with the second delivery |
| Two units go out and the third is given up | The order is not completed, and a person is told which product is missing |
| An order is cancelled in Odoo, and in another one only its delivery is | A person is told, because both customers already paid. Odoo gives those units back, and the shop does not offer them until that person decides |
| Odoo is off while six orders come in; it returns, and nine more people buy while the counter sells six units | The shop is read several times per second, and it never offers more than there is. At the end the count is right for all 60 products |
| With no notice at all: a second order is typed in by hand, another is deleted for good, and a product exists only in Odoo | The check of the night finds those three, and nothing else |
| Odoo is off for a while, and then three orders ask for a product that it does not know | Two emails for the outage and one for the three orders |

In these twelve the way is from the shop to the warehouse, and the hub works alone:

| What happens | What is left |
|---|---|
| Somebody buys | The order is in Odoo in seconds, confirmed, and the free stock goes down |
| Odoo is off, six people buy and one of them cancels | Five orders, in the order they were bought. No try was spent, and nobody was bothered |
| Both databases go off at the same time | Everything goes in when they come back |
| Only Odoo's database is missing, and Odoo answers "not found" to everything | The hub understands that it is Odoo, not the orders |
| While the hub is off two people buy, another order goes to the trash, and the notices are lost | When it comes back it finds all three |
| Ten people buy, and the worker is killed four times halfway | Ten orders and ten deliveries |
| Two orders are cancelled, one of them already shipped | The first gives its stock back. The second is untouched, and a person is told |
| Somebody pays by bank transfer | It waits, and goes in when the shop marks it as paid |
| A product exists only in the shop | That order waits for a person and the next ones go on. The person closes it, changes their mind, and is told again. The product is created, and it goes in |
| The shop turned its notices off | The hub turns them on again |
| An order goes to the trash, and comes back | A person is told, and the warning closes by itself |
| Somebody sends a false notice | It is refused, and nothing is written down |

In the other ten the hub is paused and each order is carried by hand, to look closely at that step:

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

To check that the tests notice, five things were broken on purpose, one at a time:

| Broken on purpose | What the tests saw |
|---|---|
| No unique key in Odoo | Six programs at once created the same customer twice |
| No lock on the notebook | Three of its four tests failed |
| The hub believes Odoo's "fully delivered" | An order with a missing unit was completed, and nobody was told |
| The hub forgets the orders that Odoo does not have yet | The shop showed 19 units when there were 14 at most |
| The hub writes the number, not the difference | A purchase made in that very moment was erased |

The live run did not notice the last one: the hub reads and writes within milliseconds, and no purchase fell in between.
The quick tests did, because they put a purchase exactly there.

## Run it

It needs Docker with 1.5 GB of free memory, and Python 3.13. The first time it downloads more than 1 GB. From this folder:

```bash
pip install -r requirements.txt
python make_keys.py     # random passwords, in a file that never leaves your computer
python start.py         # builds everything, in about two and a half minutes
```

If it is cut halfway, run `start.py` again: it carries on from where it was. A database cut in its very first start
does not recover: `docker compose down -v` deletes everything and lets you begin again. Then buy something in the
[shop](http://localhost:8080), paying on delivery, and look for it in Odoo. The board says what happened to each order,
in Spanish for now:

```bash
python board.py --watch          # what is waiting, what went in, what needs a person
python board.py buy 3            # let it buy three sample orders
python board.py outage           # turn Odoo off, buy five, turn it on, and watch it catch up
python board.py way-back         # ship and sell in Odoo, and watch the shop find out
python board.py check            # do the check of the night now
python board.py again 61         # the missing product exists now: try order 61 again
python board.py close 61 "..."   # it was solved by hand, and how: the hub leaves it alone
```

If you built it with the version of an earlier stage, run `make_keys.py` and `start.py` again: they add what is missing
and keep the orders.

| | Where | Who |
|---|---|---|
| The shop | [localhost:8080](http://localhost:8080) | nobody: it is open. `/wp-admin` is `admin`, with `SHOP_ADMIN_PASSWORD` from `.env` |
| The warehouse, in Odoo | [localhost:8069](http://localhost:8069) | `admin`, with `WAREHOUSE_ADMIN_PASSWORD` from `.env` |
| The emails | [localhost:8025](http://localhost:8025) | nobody: it is open, and nothing leaves from there |

Everything listens on this computer only, and neither the board nor the mailbox has a password: whoever uses the computer
can see them. `docker compose down` turns it off and keeps the data; with `-v` it also deletes it.

The tests need no Docker, and take about two minutes. The ones with the real programs take about seventeen:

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
- **A shop with no visitors sends no notices.** WordPress does its chores when somebody opens a page. A small
  [clock](circuit/shop/clock.sh) wakes it up every five seconds.
- **WordPress refuses to write to a private address or an unusual port**, so that nobody uses it to spy on the network
  behind it. The shop has a [permission](circuit/shop/hub-notices.php) for the hub, and only for the hub.
- **"Not found" can mean "I am broken".** With its database off, Odoo answers 404 to everything. A hub that believed it
  would send every order to a person.
- **"Fully delivered" does not mean that everything left.** Two units of three went out, the third was given up, and Odoo
  says `full`. The hub compares the quantities of each line.
- **WooCommerce says that a group of changes went well even when one failed.** The error is inside the answer, next to the
  ones that worked. And a price that it does not understand is deleted, not refused.
- **Odoo says yes when asked to cancel a shipped order**, and the goods are gone all the same. The hub looks at the
  deliveries before and after asking.
- **WooCommerce does not take a password over plain HTTP.** Each request has to be signed (OAuth 1.0a) with the address
  that the shop believes it has, not the one used to reach it.
- **On Windows, `localhost` cost two seconds per connection.** It tries IPv6 first, and Docker does not answer there. One
  order took 28 seconds; through `127.0.0.1` it takes 2.

## What is missing

The next stages:

4. An exam: the same failures for this hub and for two simple connectors, counting what each one loses or repeats.
5. A page to see it working, and a recorded demo of an outage, in English and Spanish.
6. Publishing it.

An order changed in the shop after it was loaded goes to a person: the hub does not edit it in Odoo. If only the
customer's note or email changes after loading, nobody is told. The billing address is left out when it is not the
delivery one. Goods that come back do not change an order that was already completed.

Between a sale at the counter and the next look there are up to 15 seconds in which the shop can still sell that unit. The
order goes in anyway, with a warning about what is short. Products with variants, like sizes, are left alone. And if the
whole computer is off, nobody is there to send the email.

It is not a product: it has no users or passwords of its own, and it moves no money.

## Credits

[WooCommerce](https://woocommerce.com) and [WordPress](https://wordpress.org) (GPL) ·
[Odoo Community](https://github.com/odoo/odoo) (LGPL 3) · [Mailpit](https://mailpit.axllent.org) (MIT). The drawings are from this project, and the code is
[MIT](LICENSE). Not affiliated with any of them. Built with [Claude Code](https://claude.com/claude-code): I direct,
review the results and decide; Claude writes the code. The [design](docs/diseno.md) and the
plans of [stage 1](docs/plan-etapa-1.md), [stage 2](docs/plan-etapa-2.md) and [stage 3](docs/plan-etapa-3.md) are in
Spanish.

## Resumen en español

Una empresa vende por internet con un programa (WooCommerce) y maneja el depósito con otro (Odoo). Este proyecto los
mantiene de acuerdo, aunque uno se caiga. Corre todo en una sola compu, con programas libres, sin pagar y sin cuentas.
La empresa, Cerro Tacuara, es inventada.

- **Hoy (etapa 3 de 6):** cada compra llega sola al depósito en segundos, con el cliente, la dirección y el stock
  reservado. Si se cancela en la tienda, se cancela en Odoo. Y a la vuelta, en menos de 30 segundos la tienda muestra el
  stock y el precio de Odoo, y da por completado lo que se despachó.
- **Quién manda:** la tienda dice qué se vendió, y el depósito, todo lo demás. A la tienda se le manda la diferencia
  ("uno menos") y nunca el número, porque si alguien compra justo en el medio, el número pisaría esa venta.
- **De noche se compara todo:** los pedidos de los últimos 30 días y todos los productos. Lo que no coincide se revisa.
- **Los mails son pocos:** un corte de más de cinco minutos y su vuelta, lo que necesita una persona, la clave de Odoo por
  vencer y el resultado de cada noche. Llegan a una casilla de prueba, en la misma compu.
- **Si se corta algo, no se pierde nada:** el hub anota cada aviso en un cuaderno en PostgreSQL antes de contestar. Con
  Odoo apagado los pedidos esperan, y al volver entran solos, en orden. Si el que se apagó fue el hub, le pregunta a la
  tienda qué cambió mientras no estaba.
- **Por qué no se duplica:** mirar antes de crear no alcanza, porque dos programas pueden mirar al mismo tiempo. La base
  de datos de Odoo tiene una columna con la clave del pedido en la tienda y no deja repetirla.
- **Lo que no cierra va a una persona:** un código que no existe en el depósito, un cupón, un total que no da igual, o un
  pedido cancelado que ya se había despachado. Los demás pedidos siguen.
- **Se probó de verdad:** `try_circuit.py` compra en una tienda real, apaga Odoo, su base y el hub, mata al programa que
  trabaja a la mitad, y mira qué quedó en cada lado.
- **Lo que falta:** un examen contra dos conectores simples, y una página con una
  demo online en los dos idiomas.
