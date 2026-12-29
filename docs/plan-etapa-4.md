# Etapa 4: la prueba de fallas (plan de implementación)

> **Para agentes:** usar superpowers:executing-plans (ejecución nativa, como en las etapas 1 a 3) tarea por tarea. Los
> pasos usan casillas (`- [ ]`) para seguir el avance.

**Objetivo:** una tabla honesta que diga, con la misma venta y las mismas fallas, qué pierde, repite o deja mal cada
conector: el directo, el directo con reintentos y el hub.

**Arquitectura:** `run_exam.py` arma, de cero en cada corrida, un circuito aparte por conector, y corre el mismo día de
ventas en los tres a la vez.
Un intermediario (el **cable**) va entre la tienda, el conector y Odoo, y es el que pierde respuestas y repite avisos. Al
final se cuenta mirando la tienda y Odoo, sin preguntarle nada al conector.

**Stack:** lo que ya está. Ninguna librería ni imagen nueva. US$ 0.

**Spec:** `docs/diseno.md`, sección "La prueba de fallas".

## Medido antes del plan (28/12, en un circuito de prueba que ya se borró)
- **Comprar tarda de 0,6 a 1 s.** De a tres a la vez entran dos por segundo: 200 compras en 8 minutos sobran.
- **Cada compra manda dos avisos casi pegados,** "creado" y "actualizado". Si el simple no mirara antes de crear,
  duplicaría todo sin que nada falle.
- **Un borrador del directo, sin fallas, cerró bien:** 40 compras, 5 ventas de mostrador, 3 cancelaciones y 4 despachos,
  y los 60 productos iguales de los dos lados.
- **La tienda tiene su propia fila.** Manda los avisos de a uno, y con Odoo apagado cada intento tarda 4 s en fallar.
  Mientras tanto, los demás esperan. En un corte de 45 s el directo perdió 3 de unas 25 compras, menos de lo que
  creíamos. Un corte más largo hace que la tienda apague los avisos, y ahí se pierden todas las que siguen.
- **El reintento de n8n** (versión 3.7.6, mirado en su código) repite el paso que falló: 3 veces, con 1 s en el medio.
- **Memoria:** un circuito usa unos 800 MB mientras vende. Tres juntos entran en los 7,7 GB de Docker. Armar uno tarda 3
  minutos.

## Decisiones de esta etapa
**Los dos simples, lo mejor hechos que se pueda sin cuaderno ni clave única.** Si pierden, que no sea por descuido:
- Controlan la firma, usan el pedido que viene en el aviso y contestan cuando terminaron. Si algo falla, contestan 500,
  que es lo que hace cualquier programa que se rompe.
- Antes de crear miran si el pedido está (`WEB-<número>`). Si quedó a medio hacer, lo confirman. Si en la tienda está
  cancelado, lo cancelan.
- Cada 15 s copian a la tienda el stock y el precio de Odoo, y completan lo despachado. El stock va como número, que es lo
  común. Usan `ShopClient` y `OdooClient`, los mismos del hub.
- **El segundo repite el paso que falló,** 3 veces con 1 s en el medio, como el botón de n8n. Hay otra forma: repetir el
  trabajo entero, mirando de nuevo. Duplicaría menos. Se corre una vez en la práctica, y el README cuenta cuánto da.

**El día de ventas** sale de un número (la semilla) y es igual para los tres:

| Qué | Cuánto |
|---|---|
| Compras | 200 en 8 minutos, de 1 a 3 productos, pagando al recibir. Si algo se agotó, el cliente se lleva el resto |
| Mostrador | 25 ventas en Odoo |
| Cancelaciones | El 8 %, entre 20 s y 2 min después de comprar |
| Despachos | El 30 %, desde 1 min después de comprar, apenas el pedido está en Odoo. Nunca uno que se va a cancelar |

**Sin transferencias:** los simples devuelven a la venta la unidad de quien todavía no pagó, aunque nada falle. Dejarlas
afuera los favorece, y así se dice.

**Las fallas,** todas en la misma corrida. Los momentos se corren unos segundos según la semilla:

| Falla | Cuándo |
|---|---|
| El conector se corta | A los 30 s y a los 4 min 30 s: al crearse un pedido en Odoo se lo mata, y vuelve a los 10 s |
| Odoo apagado | Del minuto 1 al 4 |
| Avisos apagados | A los 5 min 30 s |
| Respuesta perdida | 1 de cada 20 veces que Odoo guarda algo |
| Avisos repetidos | 1 de cada 10 llega otra vez, hasta 3 s después |
| Avisos demorados | 1 de cada 20, hasta 40 s |

- **El operario** prende los avisos 3 minutos después de que se apagaron, por la falla o porque la tienda se cansó.
- El cable tira los dados por orden: la quinta vez que se crea un pedido corre la misma suerte en los tres.
- El hub va con sus tiempos de fábrica: ningún ajuste para el examen.

**Cómo se cuenta.** Cada pedido cae en un solo renglón, el primero que le toque:

| Se cuenta | Qué es |
|---|---|
| Perdido | Pagado en la tienda y sin ningún pedido vivo en Odoo |
| Duplicado | Más de uno vivo en Odoo |
| Total mal | Difiere en más de un centavo |
| Estado mal | Sin confirmar; cancelado en un solo lado; despachado sin completar; completado sin despachar |
| Stock distinto (productos) | La tienda no muestra lo que había al empezar menos todo lo vendido |
| Vendido de más (unidades) | Lo vendido, por la web y el mostrador, que supera lo que había |

- **Al día:** segundos desde la última compra hasta que no queda nada mal. El tope es de 7 minutos para los tres, porque
  el repaso del hub es cada 5. En total, 15 minutos por corrida.
- **Sin fallas,** los tres tienen que dar cero en los cinco primeros. "Vendido de más" se informa y no se exige: el
  diseño ya dice que dos ventas de la última unidad en el mismo segundo no se pueden evitar.
- **Lo que la tabla no dice:** cuánto perdería una tienda real. Son 8 minutos con todas las fallas juntas.

## Restricciones globales
- Las de las etapas 1 a 3. Cada circuito se llama `shop-erp-sync-exam-<conector>` y tiene sus puertos. **El de Lucas no se
  toca.** Se borran solo los que empiezan con ese nombre.
- El cable y el simple tienen `max_body_size`, y atienden solo adentro de Docker. El control del cable, en `127.0.0.1`.
- Los tests rápidos, sin internet ni Docker. El examen se corre a pedido y no va en GitHub: son más de 15 minutos por
  corrida.
- Otros hilos usan Docker en esta compu: antes de cada ronda se mira que no estén grabando ni midiendo.

## Lo que más puede fallar sin que lo note una tarea (Review Focus)
1. **El cable falla sin querer, y se lo cobramos al conector:** la corrida no vale (tarea 4,
   `test_the_wire_only_fails_on_purpose`).
2. **La compu se traba y el día no es el mismo para los tres:** si una compra sale más de 20 s tarde, la corrida no vale
   (tarea 5, `test_a_late_day_is_not_valid`).
3. **Una corrida cortada deja medio resultado:** no se guarda nada, y se repite entera (tarea 5,
   `test_a_cut_run_leaves_no_result`).
4. **Un nombre mal puesto borra el circuito de Lucas:** el programa se niega (tarea 5,
   `test_only_deletes_exam_circuits`).
5. **Alguien ajusta algo después de ver el resultado final:** `final` pide que todo esté guardado en git, anota en qué
   versión se corrió y no pisa uno que ya está (tarea 5, `test_the_final_is_taken_once`).

## Tareas

### Tarea 1: el día de ventas (`exam/day.py`)
**Produce:** `Setup`, con todos los números de arriba. `Purchase(number, at, buyer: Buyer, items: dict[str, int],
cancel_at: float | None, ship_at: float | None)`, `CounterSale(at, code, count)`, `Fault(kind: Literal["kill",
"warehouse_off", "notices_off"], at, lasts)`, y `make_day(seed: int, setup: Setup, catalog: list[dict], calm: bool =
False) -> Day`. Sin reloj ni red.

- [ ] Tests que fallan: `test_same_seed_same_day`; `test_another_seed_another_day`; `test_a_calm_day_sells_the_same`
  (las mismas compras, y ninguna falla); `test_nothing_cancelled_is_shipped`;
  `test_faults_do_not_step_on_each_other` (en 100 semillas, Odoo volvió antes del segundo corte del conector, y los
  avisos se apagan después de los dos).
- [ ] Implementar, en verde y commit.

### Tarea 2: contar (`exam/count.py`)
**Produce:** `Ending(orders: list[Placed], sales: list[Sale], start: dict[str, int], shown: dict[str, int], web:
Counter[str], counter: Counter[str])`; `count(ending: Ending) -> Count(lost, repeated, wrong_total, wrong_state:
tuple[int, ...], stock: tuple[str, ...], oversold: int)`, con los números de cada pedido y no solo la cantidad; y
`Count.clean -> bool`. Aparte, `look(shop: ShopClient, odoo: OdooClient, start: dict[str, int]) -> Ending`.

- [ ] Tests que fallan: uno por renglón de la tabla, y otro por cada forma de "estado mal";
  `test_an_order_counts_once`; `test_a_cancelled_copy_is_not_a_repeat`; `test_cancelled_before_loading_is_fine`;
  `test_a_lost_order_shows_in_the_stock` (Odoo y la tienda coinciden, y los dos están mal);
  `test_oversold_counts_both_ways_of_selling`.
- [ ] Implementar, en verde y commit.

### Tarea 3: los dos simples (`exam/simple.py`)
**Produce:** `load(order: ShopOrder, odoo) -> None`; `copy_back(shop, odoo) -> None`, lo de cada 15 s;
`Stubborn(client, tries: int, wait: float)`, que repite cada llamada que falla; y `create_app(shop, odoo, secret: str,
whole_job: bool = False) -> FastAPI`, con `POST /shop/notices`. `whole_job` es la variante que repite el trabajo entero.
La cabecera del archivo dice qué es, y que no representa a ningún producto.

- [ ] Tests que fallan, con la tienda y el Odoo de mentira que ya están: `test_a_purchase_is_loaded_and_confirmed` (con
  cliente, dirección, renglones, envío y total); `test_two_notices_one_order`; `test_a_half_made_order_is_finished`;
  `test_a_cancelled_order_is_cancelled`; `test_a_failure_answers_500`; `test_a_false_notice_is_refused`;
  `test_the_stock_and_the_shipments_come_back`; `test_direct_does_not_try_again`;
  `test_a_lost_answer_repeats_the_order_when_the_step_is_retried` y
  `test_a_lost_answer_does_not_when_the_whole_job_is`.
- [ ] Implementar, en verde y commit.

### Tarea 4: el cable (`exam/wire.py`)
**Produce:** `Dice(seed: int, setup: Setup)`, que contesta por orden y por tipo, y `create_app(warehouse_url: str,
connector_url: str, dice: Dice) -> FastAPI`:
- **`/json/2/...`**, del conector a Odoo. Pasa todo igual. En `create`, `action_confirm` y `action_cancel`, si Odoo guardó
  y toca, corta la conexión sin contestar. Si Odoo no contesta, tampoco el cable.
- **`/shop/notices`**, de la tienda al conector. Le devuelve a la tienda lo que dijo el conector. Uno repetido sale otra
  vez por su cuenta; uno demorado se contesta 200 y se entrega después.
- **`/control`:** `arm` (en el próximo pedido creado, no contestar hasta que maten al conector) y `log` (todo lo que hizo,
  y lo que falló sin querer).

- [ ] Tests que fallan: `test_it_passes_everything_as_is` (cuerpo, firma y código); `test_a_lost_answer_was_saved`;
  `test_reading_never_loses_an_answer`; `test_the_same_dice_for_everyone`; `test_a_repeated_notice_arrives_twice`;
  `test_a_delayed_notice_arrives_later`; `test_armed_it_waits_for_the_kill`; `test_the_wire_only_fails_on_purpose`.
- [ ] Implementar, en verde y commit.

### Tarea 5: correrlo (`run_exam.py`, `exam/compose.yaml`, y cambios chicos en lo que ya está)
- `exam/compose.yaml` se suma al de siempre: `wire`, que en la red se llama `hub` porque la tienda solo le avisa a ese
  nombre; `simple`; y `receiver` y `carrier`, el hub de siempre con Odoo del otro lado del cable.
- `run_hub.py` lee `WAREHOUSE_URL`, que por defecto es la de hoy. `start.py` separa armar la tienda y Odoo de prender el
  hub: `build(run: Run) -> None`. `local.as_admin` entra a Odoo una sola vez: hoy una venta de mostrador tarda 4,7 s.
  `buy` suma `skip_sold_out: bool = False`, para llevarse el resto del carrito.
- `run_exam.py practice --seed 1 [--calm] [--only direct] [--whole-job]`, `final`, y `table`, que imprime la tabla para el
  README. Los tres circuitos se arman y corren a la vez, cada uno en su propio proceso.
- Cada corrida guarda un JSON: la cuenta, cuánto tardó, y de cada pedido mal, a qué hora se compró y qué falla había. Las
  prácticas quedan fuera de git; el final, en `exam/results/final.json`.

- [ ] Tests que fallan, sin Docker: `test_only_deletes_exam_circuits`; `test_a_cut_run_leaves_no_result`;
  `test_a_late_day_is_not_valid`; `test_the_final_is_taken_once` (con cambios sin guardar, no corre; con un final hecho,
  tampoco); `test_practice_refuses_the_final_seeds`; `test_the_operator_waits_three_minutes`;
  `test_the_run_stops_when_all_is_clean`; `test_every_failure_has_a_column`; los de `start.py` y `run_hub.py`, con lo
  nuevo.
- [ ] Implementar, en verde. Una corrida corta de verdad (20 compras, 1 minuto) con cada conector. Commit.

### Tarea 6: practicar (semillas 1 y 2)
- [ ] Sin fallas, los tres: cero en los cinco primeros renglones. Si el simple no llega, se arregla el simple.
- [ ] Con fallas, los tres, y una vez la variante que repite el trabajo entero. Mirar pedido por pedido por qué quedó mal
  cada uno: tiene que explicarse por una falla, y no por un error del examen.
- [ ] Comprobar que el examen nota las cosas: romper a propósito el hub, primero sin la clave que Odoo no deja repetir y
  después sin el repaso. Tiene que aparecer un duplicado y un perdido.
- [ ] Si una corrida pasa de 15 minutos, o tres juntas se molestan, achicar la cantidad o correr de a una. Es el último
  momento para tocar números. Commit.

### Tarea 7: cerrar y rendir
- [ ] Guardar en git el examen con las semillas 101, 102 y 103, y pasarle el agente `revisor` **antes** de rendir: un error
  en la cuenta encontrado después obliga a empezar de nuevo.
- [ ] `run_exam.py final`: una ronda sin fallas y tres con fallas, unos 80 minutos de máquina.
- [ ] **Freno:** si el hub pierde o duplica aunque sea uno, es un error. Se arregla con su test, el README cuenta que lo
  encontró la prueba, y se rinde de nuevo con las semillas 201, 202 y 203.
- [ ] Commit con el resultado, sea cual sea.

### Tarea 8: cerrar la etapa
- [ ] README en inglés y resumen en castellano: la tabla, cómo están hechos los simples, qué favorece a cada uno, y qué no
  dice la prueba.
- [ ] Todos los tests del taller, `ruff` y el agente `revisor` sobre lo que falte; arreglar lo que encuentre.
- [ ] Borrar los circuitos del examen. Exportar y PR 4 en `shop-erp-sync` (privado). ROADMAP, PROGRESO y push. El merge,
  con el OK de Lucas.

## Lo que Lucas va a ver al final
Una tabla con tres renglones, uno por conector, y cuántos pedidos perdió, duplicó o dejó mal cada uno, sumando las tres
corridas con fallas. Y `run_exam.py practice`, para verlo correr.
