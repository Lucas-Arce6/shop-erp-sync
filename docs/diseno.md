# Proyecto 8: conectar la tienda con el depósito (diseño)

**Aprobado por Lucas el 28/12/2026.** Plan de cada etapa: `docs/plan-etapa-N.md`, que se
escribe al empezarla.

Lo que eligió Lucas (28/12): **conectar los sistemas de una empresa** con Python, APIs y SQL, usando
**WooCommerce y Odoo**. También pidió, para todos los proyectos, que no cuesten plata y que la demo online esté en
castellano y en inglés. Lo demás son propuestas de Claude, que Lucas aprueba o cambia con este documento.

## Para qué
Una empresa vende por la web con un programa y lleva el depósito con otro. Si nadie los une, alguien copia los
pedidos a mano y la tienda vende cosas que ya no hay. Este proyecto los une: los pedidos entran solos, el stock y los
precios se actualizan solos, y si algo se cae no se pierde ni se repite nada.

Muestra lo que los proyectos anteriores no: **mantener dos sistemas de acuerdo todo el tiempo, en las dos
direcciones y aunque fallen**. El Proyecto 7 llevaba un papel de una punta a la otra, una vez. Acá no hay IA ni n8n: es
Python, APIs y SQL.

**La idea central, en criollo.** Es un encargado con un cuaderno entre el local y el depósito. Cada novedad la anota
antes de moverse. Si el depósito no atiende, no se la olvida: insiste más tarde. Si le avisan dos veces lo mismo, mira
el cuaderno y no lo hace de nuevo. Y a la noche recorre los dos lados y compara.

**La foto del proyecto: el corte.** Se apaga Odoo en plena venta, siguen entrando pedidos, se prende y todo se pone al
día.

```
 SHOP (WooCommerce)              THE HUB                          WAREHOUSE (Odoo)
 Online                          12 waiting                       Down for 3 min
 ----------------------------------------------------------------------------------
 21:04:10  Order 1042   shop -> warehouse   waiting: warehouse is down
 21:03:55  Order 1041   shop -> warehouse   waiting: warehouse is down
 21:01:12  Tent 2p      warehouse -> shop   stock 7 -> 6        done
 21:01:09  Order 1040   shop -> warehouse   order S00118        done
 ----------------------------------------------------------------------------------
 NEEDS A PERSON (1)
 Order 1031   the product code LAMP-X does not exist in the warehouse   [Try again] [Close]
 ----------------------------------------------------------------------------------
 LAST NIGHT'S CHECK   214 orders and 60 products compared, 1 difference, fixed    [EN | ES]
```
(Ejemplo ilustrativo.)

## Objetivos, no-objetivos y lo que sería un fracaso
**Objetivos**
- El circuito completo andando en la compu: comprás en la tienda y el pedido aparece en Odoo; despachás en Odoo y el
  pedido queda completado en la tienda.
- Una tabla honesta: con las mismas fallas, cuántos pedidos se pierden, se duplican o quedan mal con un conector
  simple y con el nuestro.
- Que se pueda explicar qué pasa si se cae cada pieza, si un aviso llega dos veces o si llega desordenado.
- Todo con US$ 0, sin crear cuentas y levantado con dos comandos.
- Al publicar, con el OK de Lucas: repo, demo online en castellano e inglés, y GIF del corte.

**No es**
- Un conector para vender ni para usar en una empresa real: la página no tiene usuarios ni contraseñas.
- Un sistema de cobros: la tienda usa "transferencia" y "pago al recibir", que no mueven plata.
- Facturación: eso es del Proyecto 7.
- Un cargador de catálogo: los productos se dan de alta en los dos lados con el programa de carga. Si después falta
  uno en la tienda, el control nocturno lo avisa y no lo crea.

**Sería un fracaso aunque ande**
- Que un pedido pagado se pierda sin que nadie se entere, o que se cargue dos veces.
- Que la tienda muestre stock de pedidos que ya se vendieron y todavía no llegaron a Odoo.
- Que el conector simple de la comparación sea un muñeco de paja, hecho para perder.
- Cambiar las fallas o la forma de contar después de ver los resultados.
- Que la empresa inventada parezca una de verdad.

## Lo que ya averigüé (28/12)
Mirado en el código de las versiones que vamos a usar, salvo donde se dice otra cosa.

- **Odoo 20 Community** es libre (LGPL 3) y trae ventas, stock y una
  [API nueva, JSON-2](https://www.odoo.com/documentation/20.0/developer/reference/external_api.html). La documentación
  dice que la API es solo de los planes pagos. Lo entiendo como una regla de su servicio en la nube, porque el código
  libre la trae; se confirma en la etapa 1. Las claves de un usuario común duran 90 días como mucho.
- **Odoo no impide pedidos repetidos.** Si dos traen la misma referencia, lo avisa en pantalla y los guarda igual.
- **Los avisos automáticos de Odoo** esperan un segundo, no reintentan y solo dejan una línea en el registro.
- **WooCommerce 11.4.1** (libre) firma sus avisos, pero
  [manda cada uno una sola vez, puede repetirlos y no asegura el orden](https://hookdeck.com/webhooks/woocommerce/guide-duplicates-ordering-retries-timeouts)
  (según una guía de terceros que siguió el código 11.2.1). Después de unas cinco fallas seguidas,
  [se apagan](https://developer.woocommerce.com/docs/apis/rest-api/v3/webhooks/).
- **WordPress no le manda avisos a una dirección privada**, como las de Docker, salvo que se lo permita un agregado
  propio. Sin esto, el circuito local no anda y no queda claro por qué.
- **La API de WooCommerce sin HTTPS** no acepta usuario y clave: hay que firmar cada pedido (OAuth 1.0a).
- **La tienda baja su stock** cuando el pedido está pagado y también cuando espera la transferencia.
- **Sin medir:** cuánta memoria usa todo prendido (calculo 1,5 a 2 GB de los 7,7 GB de Docker) y cuánto tarda cada
  corrida de la prueba.

## Restricciones
- Python 3.13, Windows 11 y Docker. **No usa la placa de video.**
- **Ninguna librería nueva de Python:** alcanza con FastAPI, SQLAlchemy, psycopg, httpx y uvicorn, que ya están. Para
  la página: React, Vite, TypeScript y Vitest, como en los Proyectos 6 y 7.
- **Imágenes de Docker:** Odoo (818 MB), WordPress (281 MB) y Mailpit (15 MB, una casilla de correo de prueba con
  pantalla). Postgres y MariaDB ya están bajadas. WooCommerce se baja de wordpress.org. Todo con versión fija.
- **US$ 0:** ninguna pieza pide tarjeta ni cuenta, ni es una prueba con vencimiento.
- Puertos distintos de los del Proyecto 7, para que puedan estar prendidos los dos.
- Carpeta autocontenida `shop-erp-sync/`, con tests `test_p08_<tema>.py` sin internet, sin Docker y en menos
  de un minuto. Los que usan la tienda y Odoo de verdad se corren a pedido.
- Lo que ve quien visita el repo, en inglés; la página, en castellano y en inglés con un botón; comentarios y
  documentos del taller, en castellano.
- Un PR por etapa en el repo `shop-erp-sync` (privado hasta la última etapa), revisión del agente `revisor` y merge con
  el OK de Lucas.

## Enfoques considerados
**1. Con qué sistemas** (eligió Lucas)

| Enfoque | A favor | En contra |
|---|---|---|
| **WooCommerce + Odoo** (elegido) | Reales, gratis, en la compu, y se pueden apagar a propósito | Ninguno de los dos es un servicio en la nube |
| Lo mismo, más HubSpot | Suma un servicio en la nube | Pide una cuenta, que vence sin uso |
| Tiendanube + Odoo | Más conocida acá | Pide ser socio y una dirección pública; no se puede apagar |

**2. Cómo se unen** (Claude lo propuso junto con la opción A)

| Enfoque | A favor | En contra |
|---|---|---|
| **Un programa en el medio, con cuaderno en SQL** (elegido) | Aguanta cortes, se puede probar y se ve qué pasó | Es una pieza más para mantener |
| Cada aviso de la tienda escribe directo en Odoo | Muy poco código | Si Odoo está caído, el pedido se pierde |
| Un agregado adentro de Odoo o de WordPress | Una pieza menos | Si se cae ese sistema, se cae también el que tenía que recordar |

**3. Dónde vive la cola de pendientes** (decisión de Claude)

| Enfoque | A favor | En contra |
|---|---|---|
| **En la misma base Postgres** (elegido) | El pedido y su pendiente se guardan juntos, o no se guarda ninguno; se mira con SQL | No es para miles por segundo |
| RabbitMQ o Redis | Es lo común con mucho volumen | Otra pieza, y dos lugares que pueden no coincidir |

**4. Cómo nos enteramos de los cambios de Odoo** (decisión de Claude)

| Enfoque | A favor | En contra |
|---|---|---|
| **Preguntarle cada 15 segundos** (elegido) | No se puede perder un cambio: si falla una vez, la próxima lo ve | Con decenas de miles de productos habría que pedir solo lo que cambió |
| Que Odoo avise | Llega al instante | Sin reintentos: igual habría que preguntar |

## Cómo funciona (decidido)
```
             aviso firmado                              API JSON-2
 WooCommerce -------------> hub: anota --> cola en  --> hub: trabaja ------> Odoo
     ^                      y contesta     Postgres         |                 |
     |                                                      |  cada 15 s      |
     +------ stock, precio, "completado" -------------------+<----------------+

        cada 5 min: ¿me perdí algún pedido?      cada noche: comparar los dos lados
```

**Quién manda en cada dato.** Es la regla que evita las peleas entre sistemas.

| Dato | Manda | Cuándo viaja |
|---|---|---|
| Pedido web y lo que pagó el cliente | La tienda | Al entrar |
| Cliente nuevo | La tienda lo presenta; después manda Odoo | Con su primer pedido |
| Stock y precio | Odoo | Al cambiar |
| Envío | Odoo | Al despacharse todo |

- **El aviso no trae la verdad: dice dónde mirar.** El hub controla la firma, anota "mirar el pedido 1042" y contesta
  enseguida. Después le pide el pedido a la tienda y trabaja con lo que diga en ese momento. Así un aviso repetido,
  viejo o desordenado no hace daño.
- **Los pasos de un pedido:** cliente, pedido con sus renglones, confirmación. Cada uno se fija primero si ya está
  hecho, así que se puede cortar en cualquier punto y retomar. Un mismo pedido nunca lo trabajan dos a la vez.
- **El que impide el duplicado es Odoo, no la memoria del hub.** El caso traicionero es este: Odoo guarda el pedido
  pero la respuesta se pierde, y el hub cree que falló. Un agregado nuestro de pocas líneas (`odoo_addon/`) suma a los
  pedidos y a los clientes de Odoo una clave de la tienda (el número de pedido, el mail) que la base no deja repetir. El
  segundo intento choca, el hub busca el que ya está y sigue.
- **Los estados de un pedido:**

| Pasa esto | El hub hace |
|---|---|
| Espera la transferencia | Lo anota y descuenta sus unidades de lo que publica; todavía no va a Odoo |
| Pagado, o paga al recibir | Lo carga y lo confirma; Odoo reserva el stock |
| Cancelado antes de despachar | Lo cancela en Odoo; si todavía no estaba cargado, no lo carga |
| Odoo despachó todo | Lo pasa a completado en la tienda. Si despachó una parte, espera |
| Cancelado después de despachar, o cancelado desde Odoo (el pedido o su despacho) | Va a una persona: hay plata o mercadería que devolver |
| Cambió después de cargado, trae cupón o devolución, o un código que Odoo no conoce | Va a una persona |
| No alcanza el stock al llegar | Lo carga igual, porque el cliente ya compró, y avisa a una persona |

- **Clientes:** se buscan por mail, sin distinguir mayúsculas ni espacios. Si está, se usa sin pisarle los datos. Si no
  está, se crea. Si en Odoo hay dos con el mismo mail, decide una persona. La dirección de envío va con cada pedido.
- **Importes:** los precios llevan el IVA adentro en los dos lados. Cada renglón va con lo que pagó el cliente, no con
  el precio de hoy, y el envío es un renglón más. Antes de confirmar se compara el total de Odoo con el de la tienda: si
  difieren en más de un centavo, no se confirma y va a una persona. En nuestra base, números exactos.
- **El stock que se publica** es lo libre en Odoo **menos lo ya vendido en la web que Odoo no tiene apartado**, sea porque
  todavía no lo confirmó o porque ahí lo cancelaron y nadie decidió qué hacer. Sin esa resta, al volver de un corte la
  tienda mostraría unidades que ya tienen dueño. Lee
  los pedidos dos veces, antes y después del stock: si uno entró o se canceló en el medio, sus productos quedan para la
  mirada siguiente, 15 segundos más tarde.
- **Lo que no se puede evitar:** si el mostrador y la web venden la última unidad en los mismos segundos, se vende dos
  veces. El hub no lo esconde: lo detecta y avisa. La prueba cuenta cuántas veces pasa.
- **Sin vueltas en círculo:** cuando el hub cambia algo en la tienda, la tienda le avisa de su propio cambio. Como
  siempre compara antes de escribir, ve que ya está igual y no hace nada.
- **Si algo falla:**
  - *Sistema caído* (tampoco contesta una consulta simple): se pausa la cola de ese sistema, se prueba cada 15 segundos
    y al volver se sigue en orden. Un corte largo no gasta intentos.
  - *Falla de un solo pedido:* los demás siguen, así uno roto no traba la fila. Se reintenta cada vez más espaciado, hasta 8 veces en unas 24 horas, y después va a una
    persona.
  - *Error que no se arregla solo* (un código que no existe): va a una persona de una.
  - *El hub apagado:* al prenderse, y cada 5 minutos, le pide a la tienda los pedidos cambiados desde la última vez, con
    un margen que se superpone. Si los avisos de la tienda se apagaron, los vuelve a prender y lo cuenta.
- **El control nocturno** (3 de la mañana, o al prender si se salteó uno) compara los pedidos de los últimos 30 días
  y todos los productos. Lo que tiene arreglo claro (falta un pedido, quedó viejo un precio o un stock) vuelve a la cola.
  Lo demás (un duplicado, un total distinto, un producto que falta) va a una persona. Manda un resumen por mail.
- **Avisos por mail** a la casilla de prueba: un sistema lleva más de 5 minutos caído, volvió, algo necesita una
  persona, los dos sistemas andan pero hace más de 5 minutos que no se pueden comparar, y a la clave de Odoo le quedan
  menos de 10 días. Un mail por problema, no uno por pedido.
- **La base del hub** (Postgres): avisos recibidos, pedidos, equivalencias (este pedido de la tienda es aquel de Odoo),
  pendientes, casos para una persona, controles nocturnos y un **historial** al que solo se agrega. Odoo usa el mismo
  Postgres, en una base y con un usuario aparte: el hub nunca lee su base, siempre pasa por la API.
- **La página** (`web/`): el estado de los dos sistemas, lo que viaja, lo que espera, lo que necesita una persona y el
  último control. Dos acciones: "probar de nuevo" y "cerrar", que pide un motivo y quiere decir "lo resolví a
  mano" (desde ahí, ese pedido ya no descuenta stock). Con un botón EN/ES: los motivos se guardan como un código con sus datos, y la página arma la frase en cada idioma.
- **Se arma solo:** un comando crea las claves, y otro levanta y configura los dos sistemas, con productos, stock, el
  usuario de la integración y los avisos ya dados de alta. Nadie hace clics de instalación.
- **Seguridad:** todo atiende solo en esta compu. El usuario de Odoo del hub puede cargar ventas y contactos y mirar
  el stock; no es administrador. El permiso de WordPress para direcciones privadas vale solo para la del hub. Claves en un
  archivo fuera de git, con un ejemplo vacío en el repo, y `max_body_size` en la API.

## La empresa inventada
Una distribuidora de artículos de campamento que vende por la web y por mostrador. Tiene unos 60 productos, varios con
pocas unidades para que el stock importe, y 30 clientes que ya estaban en Odoo. El nombre se elige en la etapa 1,
controlando que no sea el de una empresa real. Los mails usan dominios `.test`, que no existen. Las fotos de los
productos son dibujos propios.

## La prueba de fallas
Tres conectores reciben la misma venta con las mismas fallas:

1. **Directo:** cada aviso carga el pedido en Odoo. Controla la firma. Si falla, falla.
2. **Directo con reintentos:** igual, pero prueba tres veces.
3. **El hub.**

Los dos primeros llevan también el stock y los envíos, con el mismo código que habla con cada API. Son el punto de
partida razonable de quien une dos sistemas; **no representan a ningún conector comercial**, y así se dice en el repo. No
usan la clave que Odoo no deja repetir, porque es parte de nuestra solución.
Lo que esperamos ver, y puede no darse: el primero pierde pedidos, el segundo los duplica y el tercero ninguna de las dos.

**Cada corrida:** 200 compras hechas como un cliente (carrito y compra por la API pública de la tienda, que controla el
stock), con ventas de mostrador, cancelaciones y despachos en Odoo al mismo tiempo. Arranca siempre de los dos sistemas recién cargados.

| Falla | Cómo se provoca |
|---|---|
| Odoo apagado | Se detiene unos minutos en plena venta |
| El conector se corta | Se mata en la mitad de un trabajo y se vuelve a prender |
| Respuesta perdida | 1 de cada 20 veces Odoo guarda, pero la respuesta no llega |
| Avisos repetidos y desordenados | 1 de cada 10 llega dos veces y algunos se demoran |
| Avisos apagados | La tienda deja de avisar. A los 3 minutos los prende un operario simulado, igual para los tres |

- **Qué se cuenta al final,** mirando los dos sistemas y no lo que dice el conector: pedidos perdidos, duplicados, con el
  total mal o con el estado mal; productos con el stock distinto; unidades vendidas de más; y cuánto tarda en ponerse al
  día. Se espera a que cada conector termine, con un tope igual para los tres.
- **Primero, sin fallas:** los tres tienen que dar bien. Si el simple falla ahí, está mal hecho y se arregla antes de
  comparar.
- **Se cierra antes:** las fallas, los números al azar y la forma de contar quedan guardados en git antes de la corrida
  final. Se practica con unas semillas y se rinde con otras tres. Si una corrida tarda más de 15 minutos, se achica la
  cantidad en la práctica, nunca después.
- **Freno:** el hub tiene que terminar con cero perdidos y cero duplicados en las tres. Si no, es un error: se arregla, se
  cuenta en el README que la prueba lo encontró y se rinde de nuevo con semillas nuevas.

## Etapas
1. **Los dos sistemas y el primer pedido:** tienda y Odoo configurados solos, con productos y clientes; los programas que
   hablan con cada API; y un pedido que cruza con un comando.
2. **Que no se pierda ni se repita:** los avisos firmados, el cuaderno en SQL, los reintentos, los clientes, las
   cancelaciones y la recuperación después de un corte.
3. **La vuelta:** stock, precios y envíos de Odoo a la tienda; el control nocturno y los avisos por mail.
4. **La prueba de fallas:** los tres conectores y la tabla.
5. **La página:** maquetas para que elija Lucas, la pantalla en los dos idiomas y la demo del corte.
6. **Publicarlo:** repo público, README en inglés con resumen en castellano, GIF y demo. Nada sin el OK de Lucas.

**La demo online** es una página fija en GitHub Pages, gratis y que no se duerme: muestra **un corte real grabado**, con una
línea de tiempo para adelantar y volver. Dice que es una grabación. Los dos sistemas no entran en un servidor gratis.

## Dirección visual (decisión de Claude; Lucas ve maquetas antes de la etapa 5)
Un tablero de operaciones: los dos sistemas a los costados, lo que viaja en el medio y un solo color para lo que necesita
una persona. Sin degradés, robots ni chispitas. Se diseña con frontend-design y se revisa con capturas, en compu y en
celular.

## Lo que queda para quien construye
- Las columnas de las tablas, la forma de los pedidos de la API, los puertos y los textos de los avisos.
- Los nombres de los módulos y cómo se reparte el hub entre el que recibe y el que trabaja.
- Cómo se dispara la cola de avisos de WordPress sin visitas (lo natural es un reloj dentro de Docker).
- Con qué errores contesta Odoo en cada caso: se prueba en la etapa 1 y de ahí sale qué se reintenta y qué no.
- Confirmar en la etapa 1 que Odoo reserva el stock al confirmar, que es como viene de fábrica.
- Dónde se provoca la "respuesta perdida" (lo natural es un intermediario chico entre el conector y Odoo).
- Los tests rápidos usan SQLite; los de dos trabajando a la vez, Postgres, a pedido y en GitHub.
