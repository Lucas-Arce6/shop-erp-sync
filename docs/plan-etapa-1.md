# Etapa 1: los dos sistemas y el primer pedido (plan de implementación)

> **Para agentes:** usar superpowers:executing-plans (ejecución nativa, como en los proyectos anteriores) tarea por
> tarea. Los pasos usan casillas (`- [ ]`) para seguir el avance.

**Objetivo:** que con dos comandos queden prendidos una tienda WooCommerce y un Odoo ya configurados, y que un pedido
hecho en la tienda pase a Odoo con un comando, sin duplicarse aunque se corte en el medio.

**Arquitectura:** paquete `hub/` con piezas chicas. `shop` habla con la tienda, `odoo` con Odoo, `orders` lleva un pedido
de un lado al otro y `errors` nombra las tres formas de fallar. `odoo_addon/shop_link` es el agregado que no deja repetir.
`circuit/` tiene lo que configura cada sistema y `start.py` lo corre en orden. Los avisos, la cola y los reintentos son de
la etapa 2: acá el pedido lo cruza una persona con `cross_order.py`.

**Stack:** Python 3.13, httpx 0.29.0, pytest 9.2.0, ruff 0.17.6. Docker: `odoo:20.0-20261223`,
`wordpress:7.1.5-php8.5-apache` con WooCommerce 11.4.1, `wordpress:cli-php8.5`, `postgres:18.7-alpine`,
`mariadb:11.8.10`.

**Spec:** `docs/diseno.md`

## Medido antes del plan (28/12, en una instalación descartable que ya se borró)
**Odoo**
- **La API anda en la versión libre.** Un usuario común crea clientes, direcciones y pedidos y los confirma; no puede
  tocar precios, stock ni borrar productos (403). Alcanza con `base.group_user`, `sales_team.group_sale_salesman_all_leads` y
  `base.group_partner_manager`.
- **El agregado impide el duplicado:** de seis altas iguales a la vez, entró una y las otras cinco dieron 422.
- **Con qué contesta:** 422 si no acepta el dato o el pedido ya está confirmado, 401 clave mala, 403 sin permiso, 404
  método que no existe. **Un nombre de campo mal escrito da 500**, igual que una falla de verdad.
- **Confirmar reserva el stock** (de 10 libres a 8 al vender 2) y cancelar lo devuelve. Si no alcanza, confirma igual y deja
  los renglones en `partially_available` o `confirmed` en `stock.move`. El `stock.picking` dice `assigned` aunque falte:
  no sirve para saberlo.
- **Los totales coinciden** con precios que ya llevan el 21 %: 120 pedidos al azar, de 1 a 6 renglones, ninguno distinto.
- **Con el país en Argentina antes de instalar ventas**, trae solo el plan de cuentas y el "VAT 21%". El precio de ese
  impuesto viene sin incluir: hay que cambiarlo.
- **El usuario `admin` nace con la clave `admin`:** el armado se la cambia.
- **Tiempos:** 23 s la base, 61 s ventas, stock y el agregado; 0,1 s crear un pedido y 0,3 s confirmarlo.

**La tienda**
- **La firma usa la dirección pública de la tienda**, no la que se usa para conectarse. Firmado con `127.0.0.1` cuando la
  tienda se llama `localhost` da 401. Desde Docker, el hub se conecta a `http://shop` y firma como `http://localhost:8080`.
- **Se compra por la API pública** (`/wc/store/v1`), con el `Cart-Token` que devuelve el carrito. Pago al recibir queda en
  `processing`; transferencia, en `on-hold`. Pedir más de lo que hay da 400.
- **`wp` necesita 512 MB** para cargar WooCommerce: con los 128 de fábrica se corta.
- **Para la etapa 2:** los avisos no salen solos en Docker (WordPress se busca a sí mismo en el puerto de afuera). Con
  `wp action-scheduler run --hooks=woocommerce_deliver_webhook_async --force` salieron al instante y con la firma bien.
  Cada compra manda dos: `order.created` y `order.updated`.

**La compu:** todo junto usó unos 600 MB de memoria, menos de lo calculado. Las imágenes ocupan unos 5 GB de disco.

## Restricciones globales
- Todo en `shop-erp-sync/`; nada importa de otros proyectos. Ninguna librería nueva.
- **US$ 0**, sin cuentas. Todo atiende en `127.0.0.1`. Puertos: tienda 8080, Odoo 8069, hub 8090 (etapa 2), correo 8025
  (etapa 3).
- Importes con `Decimal`. Pasan a `float` solo al armar el JSON para Odoo, y vuelven con dos decimales.
- Tests `tests/test_p08_<tema>.py` sin internet, sin Docker y en menos de un minuto. Lo que usa los sistemas de verdad
  va en `try_circuit.py`.
- Código, nombres de productos y README en inglés; comentarios, documentos y mensajes de los programas, en castellano.
- La empresa inventada se llama **Cerro Tacuara** (28/12: una búsqueda no encontró ningún comercio con ese nombre). La
  tienda dice que es una demostración. Mails solo con dominio `.test`.
- Las claves nunca se imprimen ni van en la línea de un comando. Sin rutas de la compu, mails reales ni notas internas.

## Lo que más puede fallar sin que lo note una tarea (Review Focus)
1. **Odoo guarda y la respuesta se pierde.** Al probar de nuevo tiene que quedar un solo pedido, un cliente y una
   dirección, se corte en el paso que se corte (tarea 2, `test_can_be_cut_at_any_step`).
2. **Se corta la luz mientras se arma todo.** Correr `start.py` otra vez termina lo que faltaba, sin duplicar productos ni
   devolver el stock al número inicial (tarea 4, `test_start_after_a_cut_only_does_what_is_missing`).
3. **El mismo cliente escribe el mail con mayúsculas o espacios:** es uno solo (tarea 2,
   `test_same_mail_written_differently_is_one_customer`).
4. **Nombres con ñ, acentos y apóstrofos** llegan enteros, y una búsqueda que los lleva se firma bien (tarea 1,
   `test_signature_with_accents_and_spaces`; tarea 5, en vivo).
5. **El mismo código en dos productos de Odoo:** no se elige uno al azar; decide una persona (tarea 2,
   `test_repeated_code_goes_to_a_person`).

## Tareas

### Tarea 1: hablar con la tienda (`hub/errors.py`, `hub/shop.py`)
**Archivos:** crear también `hub/__init__.py`, `conftest.py` y `pyproject.toml` (como en el P7), `requirements.txt`, `LICENSE`
(MIT, Lucas Arce), `.gitignore`, `.gitattributes`; test `tests/test_p08_shop.py`.

**Produce:**
- `Trouble(Exception)` con `.system` (`"shop"` o `"warehouse"`) y `.message`. Hijas: `NoAnswer` (no conecta, tarda de más,
  502, 503 o 504), `Failed` (500 y 429: puede andar más tarde) y `Refused` con `.status` (los demás 4xx: insistir no
  sirve). `check(system: str, response: httpx.Response) -> httpx.Response` elige cuál tirar.
- `sign(method, url, params: dict[str, str], key, secret, nonce, timestamp) -> dict[str, str]`: los parámetros con la firma
  OAuth 1.0a, HMAC-SHA256.
- `Line(sku: str, quantity: int, unit: Decimal)`; `Address(name, street, city, state, postcode, country, phone)`, todo `str`;
  `ShopOrder(id: int, status: str, total: Decimal, shipping: Decimal, email: str, customer: str, address: Address,
  lines: tuple[Line, ...], modified: datetime, odd: tuple[str, ...])`, con `modified` en UTC y `email` normalizado.
- `parse_order(data: dict) -> ShopOrder`; `ShopClient(base_url, public_url, key, secret, http: httpx.Client)` con
  `.order(order_id: int) -> ShopOrder`.

- [x] Tests que fallan, con `httpx.MockTransport` y un pedido con la forma que devolvió la tienda de prueba:
  - `test_signature_matches_a_known_one`: un caso calculado aparte con `openssl`, con la cuenta en un comentario.
  - `test_signature_with_accents_and_spaces`: `{"search": "Bolsa ñandú 2"}` se codifica dos veces, según la norma.
  - `test_signs_with_the_public_address`: con `base_url="http://shop"` y `public_url="http://localhost:8080"`.
  - `test_order_as_the_shop_sends_it`: total `2920.55`, envío `500.55`, un renglón `("SPK-1", 2, 1210.00)`, mail
    `"Ana@Mail.test "` pasado a `"ana@mail.test"` y fecha con zona UTC.
  - `test_address_falls_back_to_billing`: sin dirección de envío usa la de facturación.
  - `test_what_is_not_simple_is_named`: `odd` trae `"coupon"`, `"refund"`, `"fee"`, `"no_code"` (renglón sin código),
    `"uneven_price"` (el renglón no se divide en centavos exactos) o `"currency"` (no es ARS).
  - `test_each_failure_has_its_kind`, una vuelta por: sin conexión, tarda, 503, 500, 429, 401 y 404.
- [x] Implementar. Tiempo de espera de 10 s para conectar y 30 s para contestar.
- [x] `python -m pytest -q` en verde, `ruff` limpio y commit.

### Tarea 2: llevar un pedido a Odoo (`hub/odoo.py`, `hub/orders.py`)
**Archivos:** test `tests/test_p08_orders.py`, `tests/test_p08_odoo.py` y `tests/fake_odoo.py`.

**Produce:**
- `OdooClient(base_url, database, key, http)` con `.call(model: str, method: str, ids: Sequence[int] = (), **params) -> Any`
  (`POST /json/2/<model>/<method>`, `Authorization: bearer`, `X-Odoo-Database`).
- `NeedsPerson(Exception)` con `.reason: str` y `.facts: dict`; razones: `"not_simple"`, `"no_email"`, `"unknown_code"`,
  `"repeated_code"`, `"two_customers"`, `"total_differs"`, `"cancelled_in_warehouse"`.
- `Crossed(order_id: int, name: str, short: tuple[str, ...])`; `short` son los códigos a los que no les alcanzó el stock.
- `ready(order: ShopOrder) -> bool`: solo `processing` y `completed`.
- `carry(order: ShopOrder, odoo: OdooClient) -> Crossed`.

**Los pasos de `carry`, en este orden:**
1. Si el pedido tiene algo en `odd` o le falta el mail, `NeedsPerson`.
2. Buscar todos los códigos, más `SHIPPING` si hay envío. Si falta o se repite uno, `NeedsPerson` **sin haber creado nada**.
3. Cliente: por `email_normalized` y sin `parent_id`. Uno: se usa sin tocarlo. Dos o más: `NeedsPerson`. Ninguno: se crea con
   `shop_key` igual al mail.
4. Dirección de envío: contacto hijo de tipo `delivery`, con `shop_key` igual a `order:<id>`.
5. Pedido: `sale.order` con `shop_key` igual al número y `client_order_ref` `WEB-<id>`, todos los renglones en la misma
   llamada. Si ya está cancelado en Odoo, `NeedsPerson`.
6. Comparar `amount_total` con el total de la tienda: si difieren en más de un centavo, `NeedsPerson` y queda en borrador.
7. Confirmar, solo si está en `draft` o `sent`. Después, mirar los `stock.move` para llenar `short`.

Para crear con `shop_key`: buscar; si no está, crear; si Odoo contesta 422, buscar otra vez y, si ahora está, usar ese. Si
sigue sin estar, el error era otro y se deja pasar.

- [x] `FakeOdoo`: guarda en memoria, respeta el `shop_key` único y sabe perder la respuesta número N después de guardar.
- [x] Tests que fallan:
  - `test_paid_order_becomes_a_confirmed_sale`: renglones con lo que pagó el cliente, no con el precio de Odoo, y el envío.
  - `test_carrying_twice_changes_nothing`; `test_can_be_cut_at_any_step` (para cada N, cortar en la llamada N y volver a
    llevarlo da lo mismo que sin corte).
  - `test_lost_race_uses_the_winner`: no estaba al buscar, y al crear da 422.
  - `test_other_refusals_are_not_hidden`: un 422 por otro motivo se ve.
  - `test_known_customer_is_not_changed`; `test_same_mail_written_differently_is_one_customer`;
    `test_two_contacts_with_the_same_mail_go_to_a_person`.
  - `test_unknown_code_creates_nothing`; `test_repeated_code_goes_to_a_person`; `test_not_simple_goes_to_a_person`.
  - `test_different_total_is_not_confirmed`: con 0,01 de diferencia pasa y con 0,02 no.
  - `test_cancelled_in_the_warehouse_goes_to_a_person`; `test_short_stock_is_confirmed_and_told`.
  - `test_only_paid_orders_are_ready`.
- [x] Implementar, en verde y commit.

### Tarea 3: la empresa inventada (`circuit/catalog.json`, `circuit/customers.json`)
**Produce:** 60 productos `{sku, name, name_es, category, price, stock}` en ocho rubros (carpas, bolsas, mochilas, cocina,
luz, herramientas, muebles y abrigo) y 30 clientes `{name, email, street, city, state, zip}` de Argentina. Los dos sistemas
leen el mismo `catalog.json`. El nombre en castellano queda para la demo en dos idiomas.

- [x] Tests que fallan (`tests/test_p08_catalog.py`): 60 códigos distintos, con forma `AAA-000` y ninguno `SHIPPING`; precio
  como texto con dos decimales y mayor que cero; al menos 15 productos con 5 unidades o menos y ninguno en cero; los dos
  nombres completos; 30 mails distintos, en minúscula y con `.test`; provincias con los códigos de una letra: los 24 de
  WooCommerce son los mismos de Odoo.
- [x] Escribir los datos, sin marcas reales. Commit.

### Tarea 4: los dos sistemas se arman solos (`compose.yaml`, `make_keys.py`, `start.py`)
**Archivos:** crear también `.env.example`, `odoo_addon/shop_link/` (`__manifest__.py` con autor, `models/links.py`,
`views/sale_order.xml`), `circuit/postgres/databases.sh`, `circuit/odoo/{company,setup}.py`,
`circuit/shop/{Dockerfile,setup.php}`; test `tests/test_p08_start.py`.

**Produce:**
- `shop_link`: `shop_key` en `sale.order` y en `res.partner`, sin copiar, de solo lectura en pantalla y con
  `models.Constraint("UNIQUE(shop_key)", ...)`. El pedido lo muestra debajo del cliente.
- Postgres con dos bases y dos usuarios desde el primer día: `odoo` y `hub` (la usa la etapa 2).
- `start.py`: `Run = Callable[..., str]` (corre `docker compose ...`, devuelve lo que imprimió, tira `StartProblem`);
  `prepare_warehouse(run: Run, keys: Path, today: date) -> None`; `prepare_shop(run: Run) -> None`;
  `warehouse_key(keys: Path) -> str`. Los dos armados van a la vez.
- `keys/odoo.json` (`{"key", "expires"}`), fuera de git. Si falta o le quedan menos de 10 días, `start.py` saca otra.
- Variables que cambian el circuito sin tocar archivos: `COMPOSE_PROJECT_NAME`, `SHOP_PORT` y `WAREHOUSE_PORT`.

**Cómo se arma Odoo:** instalar `base`; correr `company.py` (país, pesos, nombre); instalar `sale_management`, `stock` y
`shop_link`; correr `setup.py`: el 21 % incluido en el precio, `SHIPPING`, productos, stock, clientes, clave de `admin`, usuario
`hub` y su clave por 90 días. Cada archivo se fija primero qué ya está. Los pasos se saltean según el estado de los módulos en
`ir_module_module`.

**Cómo se arma la tienda:** la imagen trae WooCommerce adentro, bajado con su huella
(`6070f03b539574e8f74e1fecbe46f310f8319bdc5b75e67f2c080c1f0834b478`). `setup.php` corre con `php -d memory_limit=512M` y
pone: direcciones con nombre, pesos, sin cálculo de impuestos (el precio ya los trae), sin cupones, envío fijo, pago al
recibir y transferencia, tienda abierta, cartel de demostración, productos y la clave de la API. WordPress no sale a
internet (`WP_HTTP_BLOCK_EXTERNAL`, con `hub` permitido para la etapa 2) y no usa su reloj propio (`DISABLE_WP_CRON`).

- [x] Tests que fallan, con un `run` de mentira que anota los comandos:
  - `test_first_start_does_everything_in_order`; `test_second_start_installs_nothing`.
  - `test_start_after_a_cut_only_does_what_is_missing`, cortando después de cada paso.
  - `test_key_about_to_expire_is_renewed` (quedan 9 días sí, 11 no).
  - `test_key_is_never_shown`: ni en los mensajes ni en los errores, aunque el comando falle después de imprimirla.
  - `test_clear_message_without_docker_or_keys`: Docker apagado, falta `.env`, puerto ocupado.
- [x] Implementar. `make_keys.py` como en el P7; los secretos de WooCommerce entran hasta 43 letras.
- [x] Correrlo de cero y anotar cuánto tarda; correrlo otra vez; cortarlo a propósito dos veces (en Odoo y en la tienda) y
  volver a correrlo. Tiene que terminar con 60 productos y el mismo stock en los dos lados. Mirar las dos pantallas con
  capturas. Commit.

### Tarea 5: comprar y cruzar (`buy.py`, `cross_order.py`, `try_circuit.py`)
**Produce:** `buy(shop_url: str, items: dict[str, int], how: str, buyer: Buyer, http) -> int` (`how` es `"cod"` o `"bacs"`), que
compra como un cliente por la API pública y se vuelve a usar en la etapa 4; `cross_order.py <número>` o
`cross_order.py --new`, que compra uno de muestra y lo cruza.

- [x] Tests que fallan (`tests/test_p08_commands.py`): lo que imprime `cross_order.py` cuando cruza, cuando no alcanza el
  stock, cuando todavía no está pagado, para cada razón de `NeedsPerson` y para cada `Trouble`. Sale con 0 si cruzó, 2 si
  necesita una persona y 1 si algo falló.
- [x] `try_circuit.py`: arma un circuito aparte (`shop-erp-sync-try`, puertos 18080 y 18069) para no ensuciar el de Lucas,
  comprueba y lo borra al final. Pruebas:
  1. Una compra con ñ, acentos y apóstrofo llega con el mismo total, los mismos renglones y la dirección; el stock libre
     baja lo vendido.
  2. Cruzarla otra vez no agrega nada, y seis veces a la vez deja un solo pedido.
  3. El mismo mail con mayúsculas usa el mismo cliente, y uno de los 30 que ya estaban no cambia.
  4. Un producto que solo está en la tienda va a una persona y no deja nada en Odoo.
  5. El mostrador vende todo antes: el pedido web se confirma y se avisa que falta stock.
  6. Con Odoo apagado da `NoAnswer`; se prende y el pedido cruza.
  7. El usuario del hub no puede cambiar precios ni stock, y `admin` con clave `admin` no entra.
- [x] Correrlo y dejar el resultado en el PR. Commit.

### Tarea 6: que se pueda mostrar y cerrar la etapa
- [x] Ocho dibujos propios, uno por rubro (`circuit/shop/pictures/*.png`), hechos con un programa del taller en
  `herramientas/`. `setup.php` los carga una sola vez cada uno. Captura de la tienda.
- [x] `README.md` en inglés con resumen en castellano: qué hace hoy, cómo prenderlo y qué falta. Dice que la empresa es
  inventada.
- [x] `.github/workflows/tests.yml` (tests y formato) y `circuit.yml` (`try_circuit.py`, a mano o si un PR toca el circuito).
- [x] Botones en `.vscode/launch.json`: "Sistemas: prender la tienda y Odoo" y "Sistemas: comprar y cruzar un pedido".
- [x] Sumar `"p08_sistemas": "shop-erp-sync"` a `REPOS` de `herramientas/exportar.py`, con su test.
- [x] Todos los tests del taller, `ruff` y revisión del agente `revisor`; arreglar lo que encuentre.
- [x] Exportar, PR 1 en `shop-erp-sync` y esperar que GitHub dé verde. ROADMAP, PROGRESO y push. El merge, con el OK de Lucas.

## Lo que Lucas va a ver al final
La tienda de Cerro Tacuara en el navegador, con sus productos. Compra algo, aprieta un botón en VS Code y el pedido
aparece en Odoo, con el cliente, el envío y el stock reservado. Lo aprieta de nuevo y no se duplica.
