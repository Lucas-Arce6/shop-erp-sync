# Etapa 3: la vuelta (plan de implementación)

> **Para agentes:** usar superpowers:executing-plans (ejecución nativa, como en las etapas 1 y 2) tarea por tarea. Los
> pasos usan casillas (`- [ ]`) para seguir el avance.

**Objetivo:** lo que pasa en Odoo se ve en la tienda en menos de 30 segundos: el stock, el precio y los pedidos
despachados. Cada noche se comparan los dos lados, y lo que necesita una persona llega por mail.

**Arquitectura:** el que trabaja (`worker`) suma tres tareas a su vuelta. Cada 15 segundos mira los dos lados, publica
lo que cambió y pide revisar los pedidos que se movieron en Odoo. A las 3 de la mañana hace el control. Y manda los
mails que el cuaderno tenga anotados. Lo que se hace con un pedido se sigue decidiendo en un solo lugar: `visit`.

**Stack:** lo de la etapa 2. Ninguna librería nueva: los mails van con `smtplib`, que ya trae Python. Se suma un
servicio, Mailpit v1.35.1 (la casilla de prueba, 8 MB de memoria), que ya está bajado.

**Spec:** `docs/diseno.md`, secciones "Cómo funciona" y "Etapas".

## Medido antes del plan (28/12, en un circuito de prueba que ya se borró)
**Publicar el stock**
- **Escribir el número pisa ventas; escribir la diferencia, no.** Con 9 compras entrando mientras el depósito cambiaba
  el stock: mandando el número final (0,2 s después de leer), la tienda quedó con 6 unidades de más. Mandando "sumale 1"
  o "restale 1" (`inventory_delta`), dio justo.
- Mirar los dos lados tarda unos 0,7 s: 60 productos de la tienda (0,3 a 0,5), sus pedidos abiertos (0,1 cada vez) y
  Odoo (0,1). Publicar un producto, 0,15 s; los 60 juntos, 3 s.
- En una tanda, uno que falla no frena a los demás, pero **la tienda contesta que salió bien** y el error viene
  adentro.
- **Un precio que no entiende lo borra** y contesta que salió bien: el producto queda sin precio.
- Pasar un pedido a completado no cambia el stock.

**Los envíos en Odoo**
- **"Entregado del todo" no quiere decir que salió todo.** Salieron 2 unidades de 3, la otra se dio de baja
  ("sin entrega pendiente") y Odoo dice `full`. Hay que comparar las cantidades de cada renglón.
- Despachado en partes dice `partial` y, al salir el resto, `full`. Cancelado desde Odoo, `cancel`.
- La primera vez que alguien despacha aparece un cartel que ofrece mandar SMS, que son pagos.
- El hub ya tiene permiso para leer todo esto, y sigue sin poder cambiar stock ni precios en Odoo.

**El mail:** mandar uno a Mailpit tarda 0,06 s.

## Decisiones de esta etapa
- **Lo que se publica de cada producto:** lo libre en Odoo, o lo que hay menos todo lo comprometido si eso da menos; y
  a eso se le restan los pedidos abiertos de la tienda que Odoo todavía no confirmó. Nunca menos de cero.
- **Los pedidos de la tienda se leen dos veces, antes y después de leer su stock.** Si uno entró o se canceló justo en
  el medio, sus productos quedan para la vuelta siguiente: si no, esa unidad se contaría dos veces. Queda una ventana
  de milésimas, que la vuelta siguiente corrige.
- **Una diferencia no se reintenta.** Si la respuesta se pierde, no se sabe si se aplicó: la vuelta siguiente lee de
  nuevo y calcula otra vez.
- **El precio lo manda Odoo:** si alguien pone una oferta en la tienda, el hub la saca. Un producto sin precio en Odoo
  (cero o menos) no se publica: va a una persona.
- **Un pedido despachado incompleto** va a una persona: el cliente pagó algo que no salió.
- **Solo se pide revisar un pedido cuando Odoo cambió** respecto de lo último que se vio (`orders.there`). Si no, uno
  que falla se revisaría cada 15 segundos.
- **Casos de productos:** un código que está en un solo lado se avisa en el control nocturno, y se cierra solo apenas
  aparece en el otro. Los que impiden publicar (repetido, sin precio, rechazado por la tienda) se avisan en el
  momento.
- **Un mail junta todo lo del último minuto,** y no se manda otro por el mismo código mientras siga sin resolverse.
- **Los mails van en castellano,** con las frases de `hub/words.py`. En inglés, junto con la página (etapa 5).

**Qué suma `visit` a la tabla de la etapa 2:**

| En la tienda | En Odoo | El hub hace |
|---|---|---|
| `processing` | Salió todo | Lo pasa a `completed`; queda `"shipped"` |
| `processing` | Salió una parte y el resto sigue pendiente | Espera |
| Pagado | Salió una parte y el resto se dio de baja | A una persona: `shipped_short` |
| Pagado | Cancelado | A una persona: `cancelled_in_warehouse` (ya existe; ahora se entera solo) |
| Pagado | Hay otro vivo con la misma referencia `WEB-` | A una persona: `repeated`, y no carga nada |

## Restricciones globales
- Las de las etapas 1 y 2. Todo atiende en `127.0.0.1`; Mailpit, en el 8025. US$ 0 y sin cuentas.
- **El circuito de Lucas se actualiza con `start.py`, sin perder pedidos.** Su cuaderno ya tiene tablas: las columnas
  nuevas se agregan con `ADD COLUMN IF NOT EXISTS`, sin tocar lo que hay.
- Solo productos simples, uno por código. Las variantes (talle, color) no están en el catálogo: se dice en el README.
- Los tests rápidos, sin internet ni Docker y en menos de un minuto.

## Lo que más puede fallar sin que lo note una tarea (Review Focus)
1. **Alguien cierra un caso y el pedido sigue igual:** no se avisa todos los días lo mismo (tarea 4,
   `test_what_a_person_closed_is_not_told_every_night`).
2. **Un pedido trabado por un código raro trae también una carpa:** la carpa sigue descontada (tarea 2,
   `test_a_stuck_order_still_holds_its_units`).
3. **Odoo contesta una lista vacía de productos:** no se pone nada en cero (tarea 2,
   `test_an_empty_warehouse_changes_nothing`).
4. **El mail no anda:** los pedidos siguen, y el mail sale cuando vuelve (tarea 5,
   `test_a_broken_mailbox_stops_nothing`).
5. **El stock dejó de actualizarse y el tablero no lo dice** (tarea 6,
   `test_board_says_when_the_stock_is_not_moving`).

## Tareas

### Tarea 0: los tests de todo el taller juntos (hecha el 28/12, ofrecida al cerrar la etapa 2)
Varios proyectos tienen archivos que se llaman igual (`serve.py`, `get_data.py`, `autos/`), y Python le daba a uno el
del otro. El `conftest.py` de la raíz guarda lo de cada proyecto aparte. No cambia ningún repo público.
- [x] `herramientas/tests/test_h_tests_juntos.py`: dos proyectos de juguete con los mismos nombres. Falla sin el
  arreglo.

### Tarea 1: el cuaderno aprende productos (`hub/notebook.py`)
**Tablas:** `cases` suma `product` (texto) y `told` (cuándo se avisó), y `order_id` pasa a ser opcional: un caso es de
un pedido o de un producto, exigido por la base, con un solo caso abierto por cada uno. `orders` suma `there`. Nuevas:
`mails` (clave única, tipo, datos, para cuándo, intentos, enviado) y `checks` (cuándo, pedidos, productos, a revisar,
corregidos).

**Produce:**
- El estado `"shipped"`, que se suma a `IN_THE_WAREHOUSE`.
- `.moved(there: dict[int, str]) -> int`: anota cómo está cada pedido en Odoo y pide revisar solo los que cambiaron,
  todo junto. Los valores son `"cancel"` y `"full"`.
- `.product_problems(found: dict[str, tuple[str, dict]], night: bool) -> None`: abre, cambia y cierra los casos. Los
  de `NIGHT_ONLY = {"missing_in_shop", "missing_in_warehouse"}` se abren solo con `night`.
- `.close_product(code: str, note: str) -> bool`; `.resolved(order_ids) -> set[int]`: los que cerró una persona y no
  tienen otro caso abierto; `.unloaded() -> set[int]`: los que la tienda da por `completed` y no están en Odoo.
- `.changed_product(code: str, what: str, before: str, after: str) -> None`, al historial; `.looked() -> None`, la
  señal de que se miró; `.checked(...) -> None` y `.last_check() -> datetime | None`.

- [x] Tests que fallan: `test_a_move_in_the_warehouse_asks_once`; `test_an_order_waiting_its_retry_is_not_hurried`;
  `test_a_product_has_one_open_case`; `test_a_product_case_closes_by_itself`; `test_missing_ones_open_only_at_night`;
  `test_a_product_closed_by_hand_is_not_told_again`; `test_a_case_is_of_an_order_or_of_a_product`. En Postgres:
  `test_a_stage_2_notebook_keeps_everything`, con las tablas viejas y un pedido, un caso abierto e historial adentro;
  abrirlo dos veces a la vez no falla.
- [x] Implementar, en verde (también con `P08_TEST_DB`) y commit.

### Tarea 2: el stock y los precios (`hub/shelf.py`, `hub/shop.py`, `hub/mirror.py`)
**Produce:**
- En `ShopClient`: `.products() -> list[OnSale]`; `.open_orders(also: Iterable[int] = ()) -> list[OpenOrder]`
  (`on-hold` y `processing`, más los de `also`); y `.publish(changes: list[Change]) -> dict[str, str]`, de a 50, que
  devuelve qué dijo la tienda de cada código que falló.
- En `hub/shelf.py`, sin hablar con nadie: `OnSale(id, code, stock: int | None, price: Decimal | None, offer: bool)`;
  `Kept(code, free: float, on_hand: float, promised: float, price: Decimal, counted: bool)`; `Change(product, add: int
  | None, stock: int | None, price: Decimal | None)`; y `compare(shop: list[OnSale], warehouse: list[Kept], sold:
  Counter[str]) -> tuple[list[Change], dict[str, tuple[str, dict]]]`: qué publicar, y qué productos tienen un
  problema.
- `mirror(notebook, shop, odoo, night: bool = False) -> int` en `hub/mirror.py`: la mirada completa (pedidos, stock,
  pedidos otra vez, Odoo, publicar). Devuelve cuántos productos cambió.

**Problemas de un producto:** `missing_in_warehouse`, `missing_in_shop`, `repeated_code`, `no_price` y `shop_said_no`.

- [x] Tests que fallan, de `compare`: `test_same_on_both_sides_changes_nothing`;
  `test_a_counter_sale_takes_units_off`; `test_unloaded_web_orders_are_taken_off`;
  `test_promised_goods_are_not_published` (libre 2, hay 4, comprometidas 5: publica 0); `test_never_below_zero`;
  `test_half_units_round_down`; `test_price_and_offer_follow_the_warehouse`;
  `test_a_product_without_price_is_not_published`; `test_what_the_warehouse_does_not_count_keeps_its_stock`;
  `test_a_shop_product_without_stock_control_gets_it`; `test_an_empty_warehouse_changes_nothing`.
- [x] Tests que fallan, de `mirror`, con una tienda y un Odoo de mentira:
  `test_a_purchase_in_the_middle_never_shows_more` y `test_a_cancellation_in_the_middle_never_shows_more`, metidas en
  cada hueco entre dos preguntas; `test_a_lost_answer_is_not_applied_twice`;
  `test_a_refused_product_does_not_stop_the_rest`; `test_a_stuck_order_still_holds_its_units`, y deja de descontar
  cuando alguien cierra el caso; `test_a_bank_transfer_holds_its_units`;
  `test_loading_an_order_does_not_move_the_stock`.
- [x] Implementar, en verde y commit.

### Tarea 3: los envíos (`hub/orders.py`, `hub/worker.py`)
**Produce:**
- `Crossed` suma `sent: str`: `"no"`, `"part"`, `"all"` o `"short"`. Sale de `delivery_status` y, si es `full`, de
  comparar las cantidades de los renglones con mercadería (el envío no cuenta).
- `look_for_sale` busca por la clave de la tienda y también por la referencia `WEB-`; con más de uno sin cancelar, o
  uno sin la clave, `NeedsPerson("repeated", orders=[...])`.
- `ShopClient.complete(order_id: int) -> None`.
- `Worker.step()` suma la mirada, cada `Config.look = 15` segundos, después del repaso y antes de trabajar un pedido.
  Si falla, no frena a los pedidos.

- [x] Tests que fallan: uno por fila de la tabla de arriba; `test_completing_twice_is_the_same`;
  `test_a_lost_answer_when_completing` (el segundo intento ve que ya está); `test_the_shops_echo_changes_nothing` (el
  aviso de nuestro propio cambio); `test_returned_goods_after_shipping_stay_shipped`;
  `test_the_look_runs_with_a_long_line` (100 pedidos esperando no la demoran); `test_no_look_with_a_system_down`;
  `test_a_broken_look_does_not_stop_the_orders`.
- [x] Implementar, en verde y commit.

### Tarea 4: el control nocturno (`hub/check.py`)
**Produce:** `due(now: datetime, last: datetime | None, hour: int, zone: ZoneInfo) -> bool`: si pasó una hora de
control desde el último. Sirve para las 3 de la mañana y para el hub que estuvo apagado. Y `check(notebook, shop,
odoo, days: int = 30) -> Checked(orders: int, products: int, again: list[int], fixed: int)`. `Config` suma
`check_hour=3` y `zone="America/Argentina/Buenos_Aires"`.

**Compara de a muchos y no decide:** si algo no coincide, pide revisar ese pedido, y `visit` hace lo de siempre. Mira:
pagado y no está en Odoo; más de uno con la misma referencia; total distinto; cancelado en un solo lado; despachado y
sin completar; y cargado en Odoo pero borrado de la tienda.

- [x] Tests que fallan: uno por cada diferencia de esa lista; `test_everything_equal_asks_nothing`;
  `test_due_at_three_and_after_being_off`; `test_a_cut_check_is_done_again`;
  `test_what_a_person_closed_is_not_told_every_night`; `test_an_order_older_than_30_days_is_left_alone`;
  `test_check_reads_every_page`.
- [x] Implementar, en verde y commit.

### Tarea 5: los mails (`hub/mail.py`, `hub/words.py`, `run_hub.py`)
**Produce:** `Mailer(notebook: Notebook, send: Callable[[EmailMessage], None], config: Config)` con `.step() -> None`:
anota los que correspondan y manda los pendientes. Cada mail tiene una clave que la base no deja repetir. Si no sale,
se prueba de nuevo a los 1, 5 y 20 minutos, y después cada hora.

| Mail | Cuándo |
|---|---|
| Un sistema no anda | Lleva más de 5 minutos caído (`tell_after=300`) |
| Volvió | Solo si se avisó que no andaba: cuánto duró y cuántos pedidos esperan |
| Algo necesita una persona | Un minuto después de abrirse (`gather=60`), si sigue abierto. Uno con todos |
| La clave de Odoo vence | Faltan 10 días o menos. Una vez por clave |
| El control de la noche | Al terminar: cuánto se comparó, qué se corrigió y qué sigue esperando a una persona |

La base del hub es un caso aparte: sin ella no se puede anotar nada. Si falta más de 5 minutos, `keep_working` manda
un solo mail directo. Si se apaga el hub entero, no avisa nadie: se dice en el README.

- [x] Tests que fallan: `test_a_short_cut_sends_nothing`; `test_down_and_back_are_one_mail_each`;
  `test_twenty_orders_with_the_same_code_are_one_mail`; `test_another_order_with_that_code_sends_nothing`;
  `test_two_customers_out_of_stock_are_both_told`; `test_a_case_solved_in_a_minute_sends_nothing`;
  `test_key_about_to_expire_is_told_once`; `test_a_broken_mailbox_stops_nothing`;
  `test_a_name_with_a_line_break_does_not_break_the_mail`; `test_without_the_notebook_one_mail_goes_out`;
  `test_every_mail_has_a_sentence`.
- [x] Implementar, en verde y commit.

### Tarea 6: prenderlo y mirarlo (`compose.yaml`, `start.py`, `circuit/odoo/setup.py`, `board.py`, `local.py`)
- `compose.yaml` suma `mail` (`127.0.0.1:${MAIL_PORT:-8025}`, con su volumen, sin buscar versiones nuevas y atendiendo
  solo a `localhost`). `TELL_AFTER_SECONDS` lo achica para las pruebas.
- `setup.py` saca el cartel de los SMS y los deja apagados. La clave guarda con qué versión del armado se hizo
  (`"setup": 3`): si es vieja, `start.py` lo corre otra vez. Repetirlo no toca productos ni stock (ya probado en la
  etapa 1).
- `hub/app.py`: `POST /api/products/{code}/close`, y el tablero con los productos que cambiaron, los casos y el último
  control.
- `local.py`: `as_admin(...)`, que hoy está en `try_circuit.py`: entrar a Odoo como quien trabaja en el depósito.
- `board.py`: el último control y los casos de productos; `close` acepta un pedido o un código; y `way-back`, que
  compra un pedido, lo despacha en Odoo, vende otra unidad por mostrador, y muestra cómo se entera la tienda.
- Botones de VS Code: "Sistemas: la vuelta" y "Sistemas: ver los mails".

- [x] Tests que fallan: `test_an_old_setup_runs_again_and_keeps_the_stock`;
  `test_board_says_when_the_stock_is_not_moving` (sin mirar hace más de 2 minutos, con los dos sistemas andando);
  `test_board_says_when_there_was_no_check` (más de 26 horas); `test_closing_a_product`; los de puertos y variables,
  con lo nuevo.
- [x] Implementar. Actualizar un circuito armado con la versión de la etapa 2, con pedidos adentro, y comprobar que no
  se pierde ni se repite ninguno. Commit.

### Tarea 7: romperlo de verdad (`try_circuit.py`)
Las 22 de antes siguen. Se suman:
1. **`counter_sale`:** el mostrador vende; la tienda lo muestra en menos de 30 s.
2. **`new_price`:** cambia en Odoo, cambia en la tienda. Una oferta puesta en la tienda se va.
3. **`shipped`:** despachar completa el pedido, y su stock no se mueve.
4. **`in_two_parts`:** con una parte afuera espera; con el resto, se completa.
5. **`never_sent`:** sale una parte y el resto se da de baja: va a una persona, y no se completa.
6. **`cancelled_there`:** lo cancelan en Odoo: va a una persona.
7. **`never_more_than_there_is`:** Odoo apagado, compras y transferencias; al volver, ventas de mostrador y compras a
   la vez. Se mira la tienda todo el tiempo, y al final los 60 productos coinciden.
8. **`the_night`:** se corre el control con un pedido repetido a mano, uno borrado del todo y un producto en un solo
   lado: los encuentra a los tres, y nada más.
9. **`letters`:** un corte largo da dos mails (cayó y volvió). Tres pedidos con el mismo código raro, uno.

- [x] Correrlas y dejar el resultado en el PR. Romper a propósito tres cosas, una por vez, y ver que alguna prueba lo
  nota: publicar el número en vez de la diferencia, no restar los pedidos sin cargar, y creerle a `full`. Commit.

### Tarea 8: cerrar la etapa
- [x] A mano, en el navegador: despachar y cambiar un precio en Odoo, y mirar la tienda y la casilla.
- [x] README en inglés y resumen en castellano: quién manda en cada dato, por qué se manda la diferencia, lo probado y
  lo que falta.
- [ ] Todos los tests del taller juntos, `ruff` y revisión del agente `revisor`; arreglar lo que encuentre.
- [ ] Exportar y PR 3 en `shop-erp-sync` (privado). ROADMAP, PROGRESO y push. El merge, con el OK de Lucas.

## Lo que Lucas va a ver al final
Aprieta "Validar" en un despacho de Odoo y, antes de 30 segundos, el pedido figura completado en la tienda. Cambia un
precio en Odoo y cambia en la tienda. A la mañana tiene un mail que dice cuánto se comparó de noche y si hay algo para
mirar.
