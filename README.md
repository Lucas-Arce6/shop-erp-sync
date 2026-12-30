# shop-erp-sync

**A company sells online with one program and runs its warehouse with another. This keeps the two in agreement, even
when one of them is down. Everything runs on one computer, at no cost and with no accounts.**

By **Lucas Arce** · [LinkedIn](https://www.linkedin.com/in/arce-lucas) ·
[Try the page](https://lucas-arce6.github.io/shop-erp-sync/) · [Resumen en español](#resumen-en-español)

- **Three days of sales full of failures: 594 orders, none lost and none loaded twice.** Two simple connectors, with the
  same failures, lost 411 and 301. That was [the exam](#the-exam), and its rules were written before.
- **It was not perfect.** On one of the three days a product ended up showing one unit less than there was. On the other
  two, catching up took more than six minutes. And five units were sold that were not there.
- **An outage needs nobody.** With the warehouse program off, the shop keeps selling and each purchase waits, written down.
  When it comes back they go in by themselves, in order, once each.
- **Tested against the real programs.** [33 checks](#what-was-tested-for-real) buy in a real WooCommerce, turn a real Odoo
  off, kill the connector halfway, and look at what is left on each side.

![Someone buys a backpack in the shop, and seconds later the order is in Odoo with the same customer and total. Odoo goes down, seven more people buy, and their purchases wait in the middle of the page. Odoo comes back and they go in, in order. At the end Odoo lists eight orders, the same eight that the shop has](docs/media/circuit.gif)

*The real shop, the connector's page and the real Odoo, without the waits. Cerro Tacuara is a made-up company, and so are
its 60 products and 30 customers.*

**[▶ Try the page in your browser](https://lucas-arce6.github.io/shop-erp-sync/)**: a three-minute outage with eighteen
purchases and a timeline to go back and forth, in English or
[in Spanish](https://lucas-arce6.github.io/shop-erp-sync/?lang=es). It is a recording, so nothing is bought and there is
no server to wait for.

Python, FastAPI, SQLAlchemy and httpx · React, TypeScript and Vite · WooCommerce (webhooks, REST and Store APIs) ·
Odoo 20 Community (JSON-2 API) · PostgreSQL and MariaDB · Docker Compose · GitHub Actions.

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

This project is the part in the middle, and from here on it is called the hub: a receiver, a notebook and a worker.

The shop's notice says which order changed. The receiver checks its signature, writes the number down and answers. It
also keeps the code of the first product, only to draw it on the page. The worker takes it from there, always with the
order as it is in the shop at that moment. So a notice that arrives twice, late or out of order does no harm.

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

## Watch it

The hub has a page, in English and Spanish, that asks it how things are every two seconds. Each purchase is a ticket that
goes from the shop to the warehouse. The headline says the most important thing in one sentence, and red means one thing
only: a person is needed.

![The page in the middle of an outage: the shop on the left, the warehouse dark and down on the right, and between them the purchases that wait, each with its picture and number. Below, a timeline of the recording](docs/media/page.png)

*The demo, in the middle of the outage. Each picture between the two is a purchase that waits.*

- **What needs a person** has a card with two buttons. "Try again" sends the order back to the queue, for example after
  adding the missing product in Odoo. "I solved it by hand" asks how, writes it in the history, and leaves the order alone.
- **If the hub itself stops answering**, the page says so and for how long, keeps the last thing it knew, and lets you press
  nothing. A page that kept saying "all good" would be worse than none.
- **What a customer writes is shown as text, never run.** The page loads only its own files and talks only to the hub.

**[The demo](https://lucas-arce6.github.io/shop-erp-sync/) is the same page playing a recording**, with no server behind. [`record_demo.py`](record_demo.py) builds a shop,
an Odoo and a hub of its own, buys, turns Odoo off for three minutes while fourteen more people buy, turns it on, and saves
what the hub answered each time something changed. Then it compares the shop with Odoo, the way
[the exam](#the-exam) does. If a single order were lost or repeated, it would not save the recording. A timeline lets you
go back and forth.

To open it on your computer you need Node 26, and nothing else has to be running:

```bash
cd web
npm ci
npm run demo
```

### What was tested for real

[`try_circuit.py`](try_circuit.py) builds a second shop, warehouse and hub, buys, breaks things, and looks at what is
left on each side. All 33 pass. In these ten something happens in the warehouse, and the shop has to find out:

| What happens | What is left |
|---|---|
| The counter sells two units | The shop stops offering them in less than 30 seconds |
| A price changes in Odoo, while the shop has that product on offer | The shop has the new price, and the offer is gone |
| Somebody presses "Validate" on a delivery | The order is completed in the shop, and the stock does not move: it was already taken away |
| One unit of three goes out, and later the other two | The order waits, and is completed with the second delivery |
| Two units go out and the third is given up | The order is not completed, and a person is told which product is missing |
| An order is cancelled in Odoo, and in another one only its delivery is | A person is told, because both customers already paid. Odoo gives those units back, and the shop does not offer them until that person decides |
| Odoo is off while six orders come in; it returns, and nine more people buy while the counter sells six units | The shop is read again and again, about twice per second, and it never offers more than there is. At the end the count is right for all 60 products |
| With no notice at all: a second order is typed in by hand, another is deleted for good, and a product exists only in Odoo | The check of the night finds those three, and nothing else |
| Odoo is off for a while, and then three orders ask for a product that it does not know | Two emails for the outage and one for the three orders |

<details>
<summary>Thirteen more, from the shop to the warehouse, with the hub working alone</summary>

| What happens | What is left |
|---|---|
| Somebody opens the page, and somebody else buys | The page opens with all its files, and the board says what was bought |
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

</details>

<details>
<summary>The other ten: the hub is paused and each order is carried by hand, to look closely at that step</summary>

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

</details>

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

## The exam

Is all this worth it? The usual way to connect two programs is much shorter: the shop sends a notice, and a small program
loads the order. So the hub was measured against two of those, with the same days of sales and the same failures.

- **Direct** loads the order while the shop waits. If something fails, it answers that it failed.
- **Direct with retries** tries each step that fails three times, one second apart. That is the "Retry on fail" of the
  visual automation tools.

They were written for this exam, as well as possible without the three things that make the hub longer: a notebook, a key
that Odoo refuses to repeat, and a round of the shop every five minutes to find what nobody told it. They translate the
orders with the same code as the hub, look before they create, finish an order that was left halfway, and copy the stock,
the prices and the shipments every 15 seconds.

Each day has 200 purchases in eight minutes, 25 sales at the counter, cancellations and shipments. Meanwhile:

- the connector is killed twice, right after Odoo saves an order and before the connector knows;
- Odoo is off for three minutes;
- the shop's notices are off for three minutes, until a person sees it;
- one answer in twenty gets lost after Odoo saved something, and some notices arrive twice or late.

Each connector has its own shop and its own Odoo, built from zero, and the three run at the same time. When the sales end
they have seven more minutes to catch up. Then the shop and Odoo are compared completely, and nobody asks the connector.

**Three days with failures, added up:**

| Connector | Orders | Lost | Duplicated | Wrong total | Wrong status | Products with wrong stock | Units oversold | Back in agreement after |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Direct | 599 | 411 | 1 | 0 | 17 | 163 | 30 | never in 3 of 3 |
| Direct with retries | 597 | 301 | 13 | 0 | 16 | 152 | 29 | never in 3 of 3 |
| **This hub** | 594 | 0 | 0 | 0 | 0 | 1 | 5 | never in 1 of 3 |

**Recovering takes the hub a while.** On the two days that it reached agreement, it needed 6 minutes and 11 seconds, and 6
minutes and 26 seconds, after the last purchase. It only heard of the orders bought without notices in its next round of the
shop, and their shipments came after that.

**On a day without failures the three do the same**: 200 orders each, all of them right, and in agreement nine seconds
after the last purchase. The simple ones are not badly made, and that day each sold only one unit that was not there. What
they cannot do is recover. The orders are not exactly 200 per
day because some buyers found everything sold out and left.

### Why the simple ones lose orders

- **Of the 712 lost orders, 599 were bought while the shop was not sending notices.** In 359 of them, because the exam had
  turned the notices off. The other 240 are from before that: when Odoo is off the simple ones answer that they failed, and
  after more than five failures in a row WooCommerce stops telling them anything. The hub answers "written down" even with
  Odoo off. When it is the hub that is dead, WooCommerce gives up on it too. That happened on two of the days, and it turned
  the notices on again as it started, five seconds later.
- **Another 84 were bought while Odoo was off**, or a few seconds before. Three tries in a few seconds do not outlast three
  minutes.
- **The other 29** came when the connector had just been killed or the notices were being turned off, and one lost two
  answers in a row.
- **Trying again is what duplicates.** In the 13 repeated orders of the second connector, Odoo had saved the order and the
  answer got lost. The step was tried again, and Odoo saved it again. In the hub the same thing happens, and the database
  says no.

### What the hub got wrong

**One product, on one of the three days.** The shop showed 2 units and there were 3. The hub shows what Odoo says is free,
and the likely cause is in Odoo: if it confirms an order while another delivery of the same product goes out, one unit can
stay set aside for nobody. Reproduced apart, there were 26 units in the warehouse, no order was waiting for any, and Odoo
said that 25 were free. Odoo cleans this up once a day, and the hub showed the right number less than 20 seconds later. It
is not proven for that day, because its circuit was already deleted when I went to look.

**And five units were sold that were not there.** Two people can buy the last one before each side hears about the other,
and no connector can avoid that. The simple ones sold 30 and 29: Odoo never heard of the orders they lost, so the shop kept
offering what it had already sold.

### What the exam does not say

- **It is not how many orders a company would lose.** These are the failures of months packed into eight minutes. It says
  what is left after each of them, not how often they come.
- **It is not a comparison with a product.** Somebody could add to the simple ones a notebook, a round of the shop and a
  key. That is a hub.
- **Three minutes is a kind person.** If nobody sees that the notices are off, the simple ones lose everything until
  somebody does. The hub turns them on in its round, but in the exam it never had to: on the three days the person came
  first.
- Trying the whole job again, and not each step, looks again before creating. In a practice day it duplicated nothing, and
  still lost 65 orders of 200.
- A customer who was created twice is not counted, and it happens to the simple ones.

The rules were fixed before: which days, what is counted, and that the result stays whatever it is. The practice days
were others. The first attempt stopped by itself after the day without failures, because of a mistake in the check that the
code had not changed. Nobody looked at its numbers, and it started again from the beginning. No run was discarded. To see if
the exam notices a bad hub, two were broken on purpose: without its round of the shop it lost 149 orders of 200, and without
looking or key it duplicated 9 of 20.

Every order that ended up wrong, with what was broken at that moment, is in
[`exam/results/final.json`](exam/results/final.json).

## Run it

It needs Docker with 1.5 GB of free memory, and Python 3.13. The first time it downloads more than 1 GB. From this folder:

```bash
pip install -r requirements.txt
python make_keys.py     # random passwords, in a file that never leaves your computer
python start.py         # builds everything, in about two and a half minutes
```

If it is cut halfway, run `start.py` again: it carries on from where it was. A database cut in its very first start
does not recover: `docker compose down -v` deletes everything and lets you begin again. Then buy something in the
[shop](http://localhost:8080), paying on delivery, and watch it arrive on [the page](http://localhost:8090).

There is a board for the terminal too, in Spanish. It can also make things happen:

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
| The page | [localhost:8090](http://localhost:8090) | nobody: it is open |
| The shop | [localhost:8080](http://localhost:8080) | nobody: it is open. `/wp-admin` is `admin`, with `SHOP_ADMIN_PASSWORD` from `.env` |
| The warehouse, in Odoo | [localhost:8069](http://localhost:8069) | `admin`, with `WAREHOUSE_ADMIN_PASSWORD` from `.env` |
| The emails | [localhost:8025](http://localhost:8025) | nobody: it is open, and nothing leaves from there |

The emails are in Spanish. With `HUB_LANG=en` in `.env`, they are in English.

Everything listens on this computer only, and neither the page nor the mailbox has a password: whoever uses the computer
can see them. `docker compose down` turns it off and keeps the data; with `-v` it also deletes it.

The tests need no Docker, and take about two minutes. The ones with the real programs take about seventeen:

```bash
python -m pytest -q
python try_circuit.py
npm test --prefix web             # the page, after npm ci
```

To see the exam, with circuits of its own that are deleted at the end:

```bash
python run_exam.py table                          # the result, without running anything
python run_exam.py practice --short --only hub    # 20 purchases, about five minutes
python run_exam.py practice --seed 1              # a whole day with the three: 20 minutes, and three times the memory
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
- **WooCommerce can turn a notice back on by accident.** When a delivery ends, it saves the whole notice again, with the
  status that it had when the delivery began. If somebody turned it off in between, that is lost.
- **Odoo can set aside a unit for nobody**, when it confirms and ships the same product at the same time. It is the
  product that [the exam](#what-the-hub-got-wrong) found.
- **On Windows, `localhost` cost two seconds per connection.** It tries IPv6 first, and Docker does not answer there. One
  order took 28 seconds; through `127.0.0.1` it takes 2.

## What it does not do

An order changed in the shop after it was loaded goes to a person: the hub does not edit it in Odoo. If only the
customer's note or email changes after loading, nobody is told. The billing address is left out when it is not the
delivery one. Goods that come back do not change an order that was already completed.

Between a sale at the counter and the next look there are up to 15 seconds in which the shop can still sell that unit. The
order goes in anyway, with a warning about what is short. Products with variants, like sizes, are left alone. And if the
whole computer is off, nobody is there to send the email.

It is not a product: it has no users or passwords of its own, and it moves no money.

## Credits

[WooCommerce](https://woocommerce.com) and [WordPress](https://wordpress.org) (GPL) ·
[Odoo Community](https://github.com/odoo/odoo) (LGPL 3) · [Mailpit](https://mailpit.axllent.org) (MIT) ·
[React](https://react.dev) (MIT) · [Archivo](https://github.com/Omnibus-Type/Archivo), the typeface (OFL 1.1). The drawings are from this project, and the code is
[MIT](LICENSE). Not affiliated with any of them. Built with [Claude Code](https://claude.com/claude-code): I direct,
review the results and decide; Claude writes the code. The [design](docs/diseno.md) and the
plans of [stage 1](docs/plan-etapa-1.md), [stage 2](docs/plan-etapa-2.md), [stage 3](docs/plan-etapa-3.md),
[stage 4](docs/plan-etapa-4.md), [stage 5](docs/plan-etapa-5.md) and [stage 6](docs/plan-etapa-6.md) are in Spanish.

## Resumen en español

Una empresa vende por internet con un programa (WooCommerce) y maneja el depósito con otro (Odoo). Este proyecto los
mantiene de acuerdo, aunque uno se caiga. Corre todo en una sola compu, con programas libres, sin pagar y sin cuentas.
La empresa, Cerro Tacuara, es inventada.

**[▶ Probá la página](https://lucas-arce6.github.io/shop-erp-sync/?lang=es)**: un corte de tres minutos, grabado, con
una línea de tiempo para ir y volver.

- **Qué hace:** cada compra llega sola al depósito en segundos, con el cliente, la dirección y el stock reservado. Si se
  cancela en la tienda, se cancela en Odoo. Y a la vuelta, en menos de 30 segundos la tienda muestra el stock y el precio
  de Odoo, y da por completado lo que se despachó.
- **Quién manda:** la tienda dice qué se vendió, y el depósito, todo lo demás. A la tienda se le manda la diferencia
  ("uno menos") y nunca el número, porque si alguien compra justo en el medio, el número pisaría esa venta.
- **De noche se compara todo:** los pedidos de los últimos 30 días y todos los productos. Lo que no coincide se revisa.
- **Los mails son pocos:** un corte de más de cinco minutos y su vuelta, lo que necesita una persona, la clave de Odoo por
  vencer y el resultado de cada noche. Llegan a una casilla de prueba, en la misma compu.
- **Si se corta algo, no se pierde nada:** el programa del medio, el hub, anota cada aviso en un cuaderno en PostgreSQL antes de contestar. Con
  Odoo apagado los pedidos esperan, y al volver entran solos, en orden. Si el que se apagó fue el hub, le pregunta a la
  tienda qué cambió mientras no estaba.
- **Por qué no se duplica:** mirar antes de crear no alcanza, porque dos programas pueden mirar al mismo tiempo. La base
  de datos de Odoo tiene una columna con la clave del pedido en la tienda y no deja repetirla.
- **Lo que no cierra va a una persona:** un código que no existe en el depósito, un cupón, un total que no da igual, o un
  pedido cancelado que ya se había despachado. Los demás pedidos siguen.
- **Se probó de verdad:** `try_circuit.py` compra en una tienda real, apaga Odoo, su base y el hub, mata al programa que
  trabaja a la mitad, y mira qué quedó en cada lado.
- **El examen:** tres días de ventas con las mismas fallas para el hub y para dos conectores simples, de los que hacen el
  trabajo apenas llega el aviso. El directo perdió 411 pedidos de 599. El que reintenta perdió 301 de 597 y duplicó 13.
  El hub, de 594, no perdió ni duplicó ninguno. En un día sin fallas los tres terminan igual de bien.
- **Lo que el hub no hizo bien:** un producto, en uno de los tres días, mostró una unidad de menos. Lo más probable es que
  Odoo la haya dejado apartada para nadie, un descuido suyo que corrige una vez por día. Se vendieron cinco unidades que no
  había, contra 30 y 29 de los otros. Y para ponerse al día tardó más de seis minutos.
- **Lo que el examen no dice:** cuántos pedidos perdería una empresa. Son las fallas de meses metidas en ocho minutos. Y los
  conectores simples se escribieron para esta prueba: no son un producto de nadie.
- **Se ve en una página**, en castellano y en inglés: cada compra es una ficha que pasa de la tienda al depósito, y lo rojo
  es solo lo que necesita una persona. La demo es la misma página con la grabación de un corte de verdad: no hay ningún
  servidor atrás.
