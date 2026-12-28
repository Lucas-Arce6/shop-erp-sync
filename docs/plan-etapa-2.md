# Etapa 2: que no se pierda ni se repita (plan de implementación)

> **Para agentes:** usar superpowers:executing-plans (ejecución nativa, como en la etapa 1) tarea por tarea. Los pasos
> usan casillas (`- [ ]`) para seguir el avance.

**Objetivo:** cada compra de la tienda llega sola a Odoo en unos 10 segundos. Si Odoo, la tienda o el hub se apagan, al
volver todo se pone al día sin perder ni repetir pedidos, y lo que no se arregla solo queda anotado para una persona.

**Arquitectura:** el hub son dos programas chicos con la misma imagen. `hub` recibe los avisos: controla la firma, anota y
contesta. `worker` trabaja: toma un pedido del cuaderno, lo lee de la tienda y deja Odoo como corresponde. El cuaderno
(`hub/notebook.py`) está en Postgres. Un reloj (`clock`) hace que la tienda mande sus avisos.

**Stack:** lo de la etapa 1 más FastAPI 0.166.0, uvicorn 0.56.0, SQLAlchemy 2.1.10 y psycopg 3.3.11, que ya estaban en el
diseño. Ninguna imagen nueva para bajar, salvo `python:3.13-slim`, que ya está.

**Spec:** `docs/diseno.md`, secciones "Cómo funciona" y "Etapas".

## Medido antes del plan (28/12, en un circuito de prueba que ya se borró)
**Los avisos de la tienda**
- Con un permiso que vale solo para `hub:8090`, salen y la firma da bien. De fábrica, WordPress rechaza esa dirección.
- Cada vuelta del reloj tarda 1,1 s. Con una cada 5 s, un aviso tarda como mucho 6 y se gasta cerca del 10 % de un
  núcleo (calculado).
- **Al dar de alta un aviso, la tienda manda una prueba sin firma** (`webhook_id=1`). Hay que contestarle bien.
- **Se apagan a la séptima falla seguida.** Se prenden con un `PUT`, pero la cuenta no vuelve a cero: si la primera de
  después falla, se apagan de nuevo.
- Calle, estado y devolución avisan y cambian la fecha del pedido. Una nota interna no hace ninguna de las dos cosas.
- Mandar un pedido a la papelera avisa solo con el número, y el pedido se lee como `trash`. Borrarlo del todo no avisa, y
  leerlo da 404. Las listas no traen los de la papelera.
- Pedir "los cambiados desde las 15:32:30" no trae los de ese mismo segundo.

**Odoo**
- **Con su base apagada contesta 404**, igual que cuando algo no existe. Sin cuidado, un corte de la base mandaría todos
  los pedidos a una persona. Con la clave vencida da 401 a todos.
- **Deja cancelar un pedido ya despachado, sin avisar:** queda cancelado y la mercadería, afuera. Hay que mirar antes.
- Cancelar uno sin despachar devuelve el stock, y repetirlo no molesta. También sirve para uno en borrador.
- Llevar un pedido tarda 0,5 s y revisar uno ya cargado, 0,2 s: alcanza con un solo trabajador.
- Prendido de nuevo, atiende a los 3 s.

**Postgres:** con el pedido trabado por quien lo trabaja, un aviso nuevo de ese mismo pedido se anota en 4 milésimas. Otro
trabajador toma el siguiente. Si al primero lo matan, el pedido queda libre en el acto.

## Decisiones de esta etapa
- **Un pedido se trabaja con su renglón trabado en Postgres** (`FOR NO KEY UPDATE SKIP LOCKED`) hasta terminar, y lo que
  pasó se guarda en esa misma transacción. No hay "tomado hasta las 15:40" que pueda vencer mal.
- **Toda falla se comprueba contra una consulta simple al mismo sistema.** Si tampoco anda, el problema es del sistema: se
  pausa y no se gasta un intento. Si anda, es del pedido. Vale también para los "no" (404, 401).
- **Las equivalencias** del diseño son dos columnas de `orders` (número y nombre en Odoo), no una tabla aparte.
- **`cross_order.py` se va:** con el hub prendido, cruzar a mano sería un segundo camino que no queda anotado. En su lugar
  está `board.py`, que muestra el cuaderno y compra pedidos de muestra.
- **Cerrar un caso** quiere decir "lo resolví a mano". Si no estaba cargado, el hub ya no lo carga. Si después cambia en la
  tienda, vuelve a preguntar.
- **Los clientes** ya quedaron resueltos en la etapa 1 (uno por mail, sin pisar datos): acá no cambian.
- Queda para la 3: descontar del stock publicado lo que espera la transferencia, y los mails. Hasta ahí, lo que necesita
  una persona se ve en `board.py`.

**Qué hace el hub según lo que dice la tienda:**

| En la tienda | No está en Odoo | Está en Odoo |
|---|---|---|
| `processing`, `completed` | Lo carga y confirma | Compara. Si cambió, a una persona |
| `on-hold` | Lo anota y espera | A una persona: `unpaid_after_loading` |
| `pending`, `failed`, `checkout-draft` | Nada | A una persona: `unpaid_after_loading` |
| `cancelled` | Nada | Lo cancela. Si algo ya salió, a una persona: `already_shipped` |
| `refunded` | Nada | A una persona: `refunded` |
| `trash`, o 404 | Nada | A una persona: `gone_from_shop` |

Si en Odoo ya está cancelado y en la tienda no está pagado, no hay nada que decidir. "Está en Odoo" se le pregunta siempre a
Odoo, no al cuaderno: una respuesta perdida puede haber dejado un pedido que el hub no conoce.

## Restricciones globales
- Las de la etapa 1. Todo atiende en `127.0.0.1`; el hub, en el 8090. US$ 0 y sin cuentas.
- Los avisos se guardan sin su contenido: solo tema, número de pedido y cuándo llegó. Tope de 1 MB por pedido.
- Los motivos viajan como un código con sus datos. La frase se arma en `hub/words.py` (en castellano; la página, en la
  etapa 5, en los dos idiomas).
- Los tests rápidos usan SQLite. Los de dos a la vez usan Postgres: corren si está `P08_TEST_DB`, y en GitHub siempre.
- El circuito que Lucas ya tiene se actualiza con `start.py`, sin perder pedidos.

## Lo que más puede fallar sin que lo note una tarea (Review Focus)
1. **La base de Odoo se cae o la clave vence:** ningún pedido va a una persona por eso; se pausa y sigue solo (tarea 3,
   `test_a_no_from_a_broken_system_is_not_the_orders_fault`).
2. **El pedido cambia justo mientras se lo trabaja:** se vuelve a mirar después (tarea 1,
   `test_notice_during_the_work_is_not_lost`).
3. **Lo despachan mientras se cancela:** alguien se entera (tarea 2, `test_shipped_while_cancelling_goes_to_a_person`).
4. **Una persona lo cargó a mano y cerró el caso:** un aviso posterior no lo carga de nuevo (tarea 3,
   `test_closed_by_hand_is_not_loaded_again`).
5. **El que trabaja se murió y el tablero dice que está todo bien:** lo dice (tarea 5,
   `test_board_says_when_nobody_is_working`).

## Tareas

### Tarea 1: el cuaderno (`hub/notebook.py`)
**Archivos:** test `tests/test_p08_notebook.py` y `tests/test_p08_two_at_once.py`; `conftest.py` suma la base vacía, como en
el P7; `requirements-docker.txt`, que `requirements.txt` incluye.

**Tablas:** `notices` (llegada, tema, pedido); `orders` (número de la tienda como clave, `state`, estado y fecha en la
tienda, cuándo se leyó, `mark`, intentos, número y nombre en Odoo); `pending` (pedido, desde cuándo, por qué); `cases`
(pedido, motivo, datos, `mark`, abierto, cerrado, por quién, nota; un solo caso abierto por pedido, exigido por la base);
`systems` (nombre, desde cuándo está caído, detalle, última señal); `sweeps` (hora de la tienda, encontrados, avisos
prendidos); y `history`, que la base no deja cambiar ni borrar.

**Produce:**
- Estados: `"new"`, `"waiting_payment"`, `"loaded"`, `"cancelled"`, `"nothing"` y `"by_hand"`.
- `Notebook(url: str)` con `.notice(order_id: int, topic: str) -> None`; `.ask(order_id: int, why: str, due: datetime |
  None = None) -> None`; `.take(now: datetime) -> ContextManager[Job | None]`; `.again(order_id: int) -> bool`;
  `.close(order_id: int, note: str) -> bool`; `.down(system: str, detail: str) -> None`; `.up(system: str) -> None`;
  `.systems_down() -> dict[str, datetime]`; `.beat() -> None`; `.swept(...)`, `.last_sweep() -> datetime | None`; y
  `.board(now: datetime) -> dict`.
- `Job` con `.order_id`, `.state`, `.mark`, `.tries`, `.last_closed: tuple[str, str | None] | None` (motivo y marca del
  último caso que cerró una persona) y, para anotar cómo terminó, `.done(visit: Visit)` y `.later(due: datetime, error:
  str)`. Si se sale sin llamar a ninguna, o con un error, no cambia nada.
- `Visit(state: str, shop_status: str, modified: datetime | None, mark: str, sale: tuple[int, str] | None = None, reason:
  str | None = None, facts: dict = {})`.

- [x] Tests que fallan:
  - `test_three_notices_are_one_visit`; `test_the_oldest_goes_first`; `test_later_waits_its_turn` (no se toma antes de
    `due`, y un aviso nuevo lo adelanta).
  - `test_notice_during_the_work_is_not_lost`: un aviso que llega entre `take` y `done` queda pendiente.
  - `test_leaving_with_an_error_changes_nothing`.
  - `test_same_problem_is_one_case`; `test_another_problem_replaces_it`; `test_a_good_visit_closes_the_case` (cerrado por
    `"hub"`); `test_closing_needs_a_note`; `test_closing_a_loaded_order_leaves_it_loaded` y, si no, pasa a `"by_hand"`.
  - `test_history_only_grows`.
  - En Postgres: `test_two_workers_never_share_an_order`; `test_a_notice_does_not_wait_for_the_work` (menos de 1 s con el
    pedido tomado); `test_a_killed_worker_frees_its_order` (un proceso aparte, matado con el pedido tomado).
- [x] Implementar, en verde (también con `P08_TEST_DB`, en un Postgres descartable) y commit.

### Tarea 2: cancelar en Odoo (`hub/orders.py`)
**Produce:**
- `look_for_sale(order_id: int, odoo) -> dict | None` (hoy recibe el pedido entero) y `shipped(sale_id: int, odoo) -> bool`:
  si hay algún `stock.move` en `done` hacia el cliente.
- `cancel(order_id: int, odoo) -> str | None`: el nombre del pedido cancelado, o `None` si nunca se cargó. Mira si salió
  algo, cancela, y mira de nuevo. Si salió, `NeedsPerson("already_shipped", order=<nombre>)`.

- [x] Sumar a `FakeOdoo` `action_cancel` (deja cancelar aunque esté despachado, como el de verdad) y los despachos.
- [x] Tests que fallan: `test_cancelling_frees_the_stock`; `test_cancelling_twice_is_the_same`;
  `test_never_loaded_has_nothing_to_cancel`; `test_a_draft_is_cancelled`; `test_shipped_is_not_touched` (no llama a
  `action_cancel`); `test_partly_shipped_is_not_touched`; `test_shipped_while_cancelling_goes_to_a_person`;
  `test_cancel_can_be_cut_at_any_step`.
- [x] Implementar, en verde y commit.

### Tarea 3: el que trabaja (`hub/worker.py`, `hub/words.py`)
**Produce:**
- `Config(probe=15, sweep=300, margin=600, first_days=30, idle=1, waits=(10, 60, 300, 1200, 3600, 10800, 25200, 43200))`, en
  segundos salvo `first_days`: ocho reintentos en 23 horas y media.
- `mark(order: ShopOrder) -> str`: una huella de lo que importa (pagado o no, total, renglones, dirección).
  `processing` y `completed` dan la misma.
- `visit(job: Job, shop: ShopClient, odoo: OdooClient) -> Visit`: la tabla de arriba. `short` deja el pedido en `"loaded"`
  con el motivo `short_of_stock`.
- `Worker(notebook, shop, odoo, config, now)` con `.step() -> bool`: una vuelta; dice si hizo algo. En orden: probar los
  sistemas caídos si ya toca, repasar (siempre en la primera vuelta) y trabajar un pedido si ninguno está caído.
- `ShopClient.alive()` y `OdooClient.alive()`, que tiran `Trouble` si no andan; `OdooClient` recibe `key: Callable[[], str]`,
  para usar la clave nueva sin reiniciar.
- `tell(reason: str, facts: dict) -> str` en `hub/words.py`, con las frases que hoy tiene `cross_order.py` y las nuevas.

**Cómo termina cada pedido:**

| Pasó | Se hace |
|---|---|
| Salió bien | `done`; si había un caso abierto, se cierra solo |
| `NeedsPerson` | `done` con el motivo. Mismo motivo y misma marca que el último cerrado a mano: no se reabre |
| `Trouble`, y `alive()` del mismo sistema tampoco anda | Sistema caído; el pedido queda como estaba |
| `Refused` con `alive()` bien | A una persona (`refused`). El 404 de la tienda es la fila `trash` de la tabla |
| `NoAnswer`, `Failed` o un error nuestro, con `alive()` bien | `later`; después del octavo reintento, a una persona (`gave_up`) |

- [x] Tests que fallan, con `FakeOdoo` y una tienda de mentira:
  - Uno por cada casilla de la tabla de estados; `test_unknown_status_goes_to_a_person`.
  - `test_a_no_from_a_broken_system_is_not_the_orders_fault` (404 con la base caída y 401 con la clave vencida).
  - `test_outage_spends_no_tries_and_keeps_the_order`: 5 pedidos, Odoo caído un día, vuelve, entran en orden.
  - `test_one_broken_order_does_not_stop_the_line`; `test_waits_grow_and_then_a_person`;
    `test_our_own_bug_does_not_stop_the_line` (un `KeyError`).
  - `test_lost_answer_is_loaded_once`, para cada llamada a Odoo que se pueda perder.
  - `test_cancelled_before_loading_is_never_loaded`; `test_short_of_stock_is_loaded_and_told`.
  - `test_closed_by_hand_is_not_loaded_again`; `test_closed_by_hand_and_then_cancelled_asks_again`
    (`changed_after_closing`).
  - `test_the_first_step_always_sweeps`; `test_every_reason_has_a_sentence`.
- [x] Implementar, en verde y commit.

### Tarea 4: enterarse (`hub/app.py`, `hub/sweep.py`)
**Produce:**
- `create_app(notebook: Notebook, secret: str) -> FastAPI`, con `Host` y `Origin` controlados como en el P7:
  - `POST /shop/notices`: firma buena, anota y 200. Sin firma y con `webhook_id=<número>`, 200 y no anota. Sin firma o con
    una mala, 401. Firmado pero sin número de pedido, 400. Sin base, 503.
  - `GET /api/board`; `POST /api/orders/{id}/again`; `POST /api/orders/{id}/close` con `{"note": str}`; `GET /healthz`.
- `ShopClient.changed_since(since: datetime) -> Changes(orders: list[tuple[int, datetime]], now: datetime)`: todas las páginas,
  ordenadas por número. `now` es la hora de la tienda (encabezado `Date`), para que no importe si los relojes difieren.
- `ShopClient.turn_on_notices() -> tuple[str, ...]`: prende los avisos apagados que van al hub y dice cuáles.
- `sweep(notebook, shop, config, now) -> int`: pide desde el último repaso menos `margin` (la primera vez, `first_days`) y
  anota los que el cuaderno no vio. Uno cuenta como visto si tiene la misma fecha y se leyó al menos 2 s después de ella.

- [x] Tests que fallan: `test_a_signed_notice_is_written_down`; `test_a_false_notice_leaves_nothing`;
  `test_the_test_message_gets_a_yes`; `test_too_big_is_refused`; `test_other_sites_cannot_use_it`;
  `test_without_the_notebook_it_says_so` (503); `test_sweep_finds_what_no_notice_told`;
  `test_sweep_does_not_repeat_what_it_knows`; `test_second_change_in_the_same_second_is_seen`;
  `test_a_cut_sweep_starts_again_from_the_same_place`; `test_sweep_reads_every_page`;
  `test_notices_turned_off_are_turned_on_and_told`.
- [x] Implementar, en verde y commit.

### Tarea 5: prenderlo y mirarlo (`compose.yaml`, `Dockerfile`, `run_hub.py`, `board.py`, `local.py`)
- `run_hub.py receive|work`. `compose.yaml` suma `hub`, `worker` y `clock`; los dos primeros, sin permisos de más y sin
  poder escribir en su disco. `HUB_PORT` y `SWEEP_SECONDS` cambian el circuito sin tocar archivos.
- `circuit/shop/hub-notices.php`: el permiso de WordPress, solo para `hub` y el 8090; lo leen `shop` y `clock`.
  `circuit/shop/clock.sh`: cada 5 s, los avisos; cada minuto, las tareas propias de WordPress. `setup.php` da de alta tres
  avisos (pedido nuevo, cambiado y borrado), una sola vez.
- `make_keys.py`: si `.env` ya existe, le agrega solo lo que falte (`SHOP_HOOK_SECRET`). La clave de Odoo pasa a
  `keys/<circuito>/odoo.json`, para que el hub vea solo la suya.
- `start.py`: `prepare_hub(run: Run) -> None`, después de los otros dos.
- `local.py`: las direcciones y los clientes que hoy están en `cross_order.py`, que se borra.
- `board.py`: sin nada, muestra el cuaderno; `--watch`, cada 2 s; `buy [cuántos]`; `again <pedido>`; `close <pedido>
  "<motivo>"`; y `outage`, que apaga Odoo, compra 5, muestra cómo esperan, lo prende y muestra cómo se pone al día.
  `outage` prende Odoo de nuevo aunque se corte con Ctrl+C.

- [x] Tests que fallan: `test_old_keys_stay_and_missing_ones_are_added`; `test_start_after_a_cut_only_does_what_is_missing`,
  ahora con el hub; `test_ports_only_on_this_computer`; `test_every_variable_is_in_the_example`;
  `test_board_shows_waiting_and_cases`; `test_board_says_when_nobody_is_working` (sin señal hace más de 2 minutos);
  `test_board_without_the_hub_says_how_to_start_it`; `test_outage_turns_it_on_again_after_a_cut`.
- [x] Implementar. Actualizar un circuito armado con la versión de la etapa 1, con pedidos adentro, y comprobar que no se
  pierde ni se repite ninguno. Commit.

### Tarea 6: romperlo de verdad (`try_circuit.py`)
Las diez pruebas de la etapa 1 siguen, con el hub en pausa. Se suman, con el repaso cada 20 s:
1. **`by_itself`:** una compra llega sola en menos de 20 s, una sola vez.
2. **`outage`:** Odoo apagado, 6 compras y una cancelada. Al volver: 5 pedidos, en orden y sin intentos gastados.
3. **`database_off`:** la base apagada. Ningún pedido va a una persona, y al volver entran todos.
4. **`hub_off`:** compras con el hub apagado: las encuentra el repaso.
5. **`killed_while_working`:** 10 compras, y se mata al que trabaja a la mitad. Quedan 10 pedidos y 10 despachos.
6. **`cancelled`:** cancelar devuelve el stock; si ya se despachó, va a una persona y Odoo queda igual.
7. **`bank_transfer`:** espera la transferencia; al pagarse, entra.
8. **`needs_a_person`:** un código que Odoo no conoce no frena a los demás. Se crea el producto, `again`, y el caso se cierra.
9. **`notices_off`:** el hub contesta mal hasta que la tienda apaga los avisos: el repaso los prende.
10. **`false_notice`:** un aviso sin firma no deja nada.

- [x] Correrlas y dejar el resultado en el PR. Sacar a propósito la traba de Postgres y la clave única de Odoo, una por vez,
  y ver que alguna prueba lo nota. Commit.

### Tarea 7: cerrar la etapa
- [x] Comprar a mano en el navegador, con el circuito recién armado: llega solo, y el tablero lo muestra.
- [x] README en inglés y resumen en castellano: qué pasa si se cae cada pieza, la tabla de lo probado y lo que falta.
- [x] `tests.yml` con Postgres; `circuit.yml` con los archivos nuevos. Botones de VS Code: "Sistemas: comprar un pedido",
  "Sistemas: ver el tablero" y "Sistemas: el corte".
- [x] Todos los tests del taller, `ruff` y revisión del agente `revisor`; arreglar lo que encuentre.
- [x] Exportar y PR 2 en `shop-erp-sync` (privado). ROADMAP, PROGRESO y push. El merge, con el OK de Lucas.

## Lo que Lucas va a ver al final
Compra en la tienda y, sin tocar nada, a los 10 segundos el pedido está en Odoo. Aprieta "Sistemas: el corte" y ve cómo se
apaga Odoo, cinco pedidos quedan esperando y, al volver, entran todos, una sola vez cada uno.
