# Etapa 5: la página y la demo grabada de un corte (plan de implementación)

> **Para agentes:** usar superpowers:executing-plans (ejecución nativa, como en las etapas anteriores) tarea por tarea,
> con tests primero. Los pasos usan casillas (`- [ ]`) para seguir el avance.

**Estado:** Lucas eligió la maqueta A y aprobó el plan el 29/12. Las seis tareas están hechas; falta el OK de Lucas para mezclar.

**Objetivo:** ver en una pantalla, en castellano o en inglés, qué pasa con cada compra entre la tienda y el depósito, y
resolver ahí lo que necesita una persona. La misma página, con un corte real grabado, queda lista para publicar como demo.

**Arquitectura:** la página (`web/`) es un programa aparte, en TypeScript, que dibuja lo que contesta `GET /api/board` y
no decide nada. La entrega el mismo hub, en `http://127.0.0.1:8090`. En la demo, en lugar del hub contesta un archivo con
las respuestas que dio el hub durante un corte de verdad, cada una con su segundo.

**Stack:** React 19.3.1, Vite 8.4.4, TypeScript 7.1.2 y Vitest 5.1.2, las del diseño y las mismas del Proyecto 7. Ninguna
librería de Python nueva. US$ 0.

**Spec:** `docs/diseno.md`, secciones "Cómo funciona" (La página), "Etapas" y "Dirección visual".

## Medido antes del plan (29/12, en un circuito aparte que ya se borró)
- **Un corte entero entra en 5 minutos:** 18 compras, 3 minutos con Odoo apagado y 14 pedidos esperando. Al volver, el
  hub los atendió en 6,5 segundos, en orden. Contando en los dos sistemas: 17 en Odoo, 1 cancelada, 0 perdidas, 0
  repetidas y el stock igual en todos los productos.
- **Sin corte, una compra llega a Odoo en 1 a 5 segundos.** El hub anota el corte unos 14 segundos después de que pasa.
- **El tablero cambia 44 veces en esos 5 minutos.** Guardado entero pesa 120 KB, y solo con los cambios, unos 4 KB.
- **Una trampa:** el producto que existe solo en la tienda abre su aviso con la primera comparación. Si se crea antes de
  grabar, la historia arranca con una alarma.
- **Al tablero le falta información para la página:** muestra los últimos 12 pedidos y no dice qué se compró.

## Las maquetas
Las dos andan con los datos de ese corte, en compu, en celular y en los dos idiomas.

- **A, el pase (la que recomiendo):** tres zonas, Tienda, El que conecta y Depósito. Cada compra es una ficha con el
  dibujo de su producto, que pasa de una zona a la otra. Las que no pueden pasar se juntan en el medio, y el depósito se
  oscurece mientras está apagado.
- **B, el diagrama:** cada compra es una línea que baja de la tienda al depósito, y el corte entero se ve en un dibujo.

**Por qué A:** se entiende sin leer nada, y sirve igual en un día tranquilo. B necesita un corte para tener algo que
mostrar, así que en el hub de verdad sería casi siempre un dibujo vacío.

## Decisiones de esta etapa
- **Una página y dos fuentes.** La que mira el hub y la demo son la misma pantalla. Cambia quién contesta, y la demo suma
  la línea de tiempo.
- **Las frases las arma el hub, en los dos idiomas.** El diseño decía que las armara la página. Así quedan en un solo
  lugar y las usan la página, los mails y la terminal: no pueden decir cosas distintas. La página solo tiene sus rótulos.
- **Lo que anda mal también lo decide el hub.** Hoy `board.py` sabe avisar que nadie está trabajando o que hace rato que
  no se compara el stock. Eso pasa a `hub/alerts.py`, y lo usan la terminal y la página.
- **Los mails, en el idioma que se elija** con `HUB_LANG` en `.env`: `es`, como hoy, o `en`. Los comandos de la terminal
  siguen en castellano.
- **El rojo quiere decir una sola cosa:** esto necesita una persona. Un sistema apagado se ve oscuro, no rojo.
- **La demo es grabada, y lo dice.** "Probar de nuevo" salta al momento en que alguien lo apretó. "Ya lo resolví a mano"
  no está grabado, y la página lo avisa. Nada se simula.
- **El resultado final de la demo no lo dice el hub:** sale de contar en la tienda y en Odoo, como en la prueba de fallas.
- **Mismo estilo que el portfolio:** la letra Archivo, los mismos azules noche y un color de fondo propio, amarillo
  (`#f4cb46`), que ningún otro proyecto usa. La barra común de las demos es una etapa del portfolio y se suma ahí.

## Restricciones globales
- Todo en `shop-erp-sync/`. `exam/` y sus resultados no se tocan: el examen ya se rindió.
- **La tienda y Odoo de Lucas no se tocan para grabar ni para probar.** Cada cosa usa su propio circuito y sus puertos.
- Atiende solo en `127.0.0.1`. La página carga solo archivos propios (CSP) y no tiene usuarios ni contraseñas.
- Lo que se escribe en la tienda se ve como texto y nunca se ejecuta.
- Se usa en 390 de ancho, con teclado y con `prefers-reduced-motion`. Contraste de 4,5 a 1 en los textos.
- Tests de Python sin internet y sin Docker; los de la página, con Vitest, sin navegador.
- Publicar (repo público, GitHub Pages, GIF y post) es la etapa 6, y pide el OK de Lucas.

## Lo que más puede fallar sin que lo note una tarea (Review Focus)
1. **El hub se apaga con la página abierta:** lo dice arriba, con la hora de lo último que supo, y no deja apretar nada.
   No puede parecer que está todo bien (tarea 4, `test: says when the hub stops answering`).
2. **Dos personas miran lo mismo:** si otra ya lo cerró, "Probar de nuevo" no lo vuelve a cargar y la página dice cómo
   quedó (tarea 4, `test: tells that somebody else already closed it`).
3. **Hay cientos de pedidos esperando** después de un corte largo: se dibujan los primeros 40 y se dice cuántos más hay
   (tarea 3, `test: draws forty and counts the rest`).
4. **Un pedido con un producto que la página no conoce,** o ya borrado de la tienda: tiene un dibujo neutro y sigue
   (tarea 3, `test: an unknown product gets the plain drawing`).
5. **La demo contesta distinto que el hub:** se graba con el hub, y un test compara la forma de las dos respuestas
   (tarea 5, `test_the_recording_has_the_shape_of_the_board`).

## Tareas

### Tarea 1: las frases en los dos idiomas (`hub/words.py`, `words_es.py`, `words_en.py`, `mail.py`, `compose.yaml`)
**Produce:** `tell(reason, facts, lang="es")`, `tell_product(code, reason, facts, lang="es")`,
`tell_event(what, facts, lang="es")`, `state(name, sale=None, lang="es")`, `how_long(seconds, lang="es")`,
`many(how_many, thing, lang="es")` y `letter(kind, facts, zone, lang="es")`. Las frases pasan a los dos archivos, con los
mismos nombres (`SENTENCES`, `PRODUCT_SENTENCES`, `DETAILS`, `STATES`, `EVENTS`, `LETTERS`). `words.py` queda con la lógica.
- [x] Tests que fallan (`test_p08_words.py`): `test_both_languages_have_the_same_phrases` (las mismas claves);
  `test_both_languages_use_the_same_facts` (los mismos huecos en cada frase); `test_every_reason_reads_well_in_english`
  (ninguna deja un hueco, y no quedan palabras en castellano como "pedido", "tienda" o "depósito");
  `test_plurals_in_english` ("1 order", "2 orders", "3 days"). En `test_p08_mail.py`,
  `test_the_mail_goes_in_the_chosen_language` y `test_an_unknown_language_stops_at_the_start`.
- [x] Los tests de hoy pasan sin cambiarlos: el castellano dice lo mismo que antes. Implementar. Commit.

### Tarea 2: lo que le falta al tablero (`hub/notebook.py`, `hub/alerts.py`, `hub/app.py`, `board.py`)
**Produce:** `alerts.find(board: dict) -> list[dict]`, cada uno con `what` y `facts`. `Notebook.board()` suma:
- `orders[].product`, el código del primer producto del pedido. Es una columna nueva, `first_code`. Al abrir un cuaderno
  de una etapa anterior se agrega sola y queda vacía en los pedidos viejos.
- Los últimos 60 pedidos y renglones del historial, en lugar de 12. La terminal sigue mostrando 12.
- `cases[].text`, `recent[].text` y `alerts[].text`, cada uno `{"es": ..., "en": ...}`.
- [x] Tests que fallan: `test_the_board_says_what_was_bought`; `test_the_board_brings_sixty`;
  `test_the_terminal_still_shows_twelve`; `test_every_line_comes_in_both_languages`;
  `test_the_alerts_are_the_ones_of_the_terminal` (los casos que hoy prueba `test_p08_board.py`);
  `test_a_stage_4_notebook_keeps_everything` (con Postgres, como el de la etapa 2). Implementar. Commit.

### Tarea 3: la página, sin hub (`web/src/`)
**Consume:** la respuesta de la tarea 2. **Produce:** `types.ts` (`Board`), `zones.ts` con
`zones(board) -> {shop, middle, warehouse, more}` y `headline(board, lang) -> string`; `Pass.tsx` (las tres zonas),
`Case.tsx`, `Log.tsx`, `words.es.ts`, `words.en.ts` y `styles.css`. Los dibujos son los de la tienda
(`circuit/shop/pictures`), sin copiarlos.
- El título dice una sola cosa, la más urgente: el hub no contesta, nadie trabaja, un sistema no anda, se está poniendo al
  día, algo necesita una persona, todo al día.
- [x] Tests que fallan (Vitest): cada título con su tablero, en los dos idiomas; un pedido está en una sola zona;
  `draws forty and counts the rest`; `an unknown product gets the plain drawing`; `the shop can be the one that is off`;
  `a customer cannot write HTML`; `both languages have the same labels`. Implementar. Commit.

### Tarea 4: conectada al hub (`web/src/live.ts`, `App.tsx`, `hub/app.py`, `Dockerfile`, `start.py`)
- `/` entrega la página y `/assets/` sus archivos, con una CSP de solo archivos propios. La API sigue con la suya. Sin la
  página armada, `/` contesta 404 y lo demás anda igual.
- La página pregunta cada 2 segundos, y espera si la pestaña no se ve. "Probar de nuevo" y "Ya lo resolví a mano", que pide
  contar qué se hizo, usan los pedidos que ya tiene la API.
- La imagen de Docker arma la página en una caja con Node, que después se tira. `start.py` termina mostrando el link.
- [x] Tests que fallan (Python): `test_the_page_loads_only_its_own_files`; `test_without_the_page_the_api_still_works`;
  `test_a_file_outside_the_page_is_not_served`. Vitest: `says when the hub stops answering`;
  `tells that somebody else already closed it`; `closing needs a reason`; `a double click asks once`. Implementar. Commit.
- [x] `try_circuit.py` suma un control, 33 en total: la página abre y el tablero trae lo que se acaba de comprar.

### Tarea 5: la demo grabada (`record_demo.py`, `web/src/recorded.ts`, `web/src/Timeline.tsx`, `web/src/demo.json`)
**Produce:** `record_demo.py`, que arma su circuito (`shop-erp-sync-demo`, con sus puertos), graba, cuenta, guarda y lo
borra; `at(recording, second) -> Board` y `waiting(recording) -> [segundo, cuántos][]`.
- **La historia, 5 minutos:** cuatro compras que pasan, una venta de mostrador y un despacho; se apaga Odoo; 14 compras
  más, una con un producto que el depósito no conoce y otra que el cliente cancela; vuelve Odoo y entran en orden; una
  persona carga el producto que faltaba y aprieta "Probar de nuevo".
- Se guarda la respuesta del hub cada vez que cambia, cada una solo con lo que cambió. El producto que solo está en la
  tienda se crea después de la primera comparación.
- Si la cuenta final no da cero perdidas y cero repetidas, no se guarda y se busca el error.
- La línea de tiempo muestra cuántas esperan en cada momento. Se adelanta, se vuelve y se pausa, también con el teclado.
  Con `prefers-reduced-motion` arranca quieta, en pleno corte.
- [x] Tests que fallan: `test_the_recorder_only_touches_its_own_circuit`; `test_it_does_not_save_a_bad_count`;
  `test_the_recording_has_the_shape_of_the_board`; `test_the_recording_has_no_secrets` (ni claves, ni mails, ni rutas de
  esta compu, y menos de 150 KB). Vitest: `going back gives the same board`; `the button jumps to when it was pressed`;
  `closing says that it was not recorded`; `the end tells the count of both systems`. Implementar. Grabar. Commit.

### Tarea 6: probar todo y cerrar
- [x] Mirar la página y la demo en 1280, 720 y 390 de ancho, en los dos idiomas, con teclado y sin animaciones.
- [x] En un circuito aparte, comprar a mano en la tienda, apagar Odoo, comprar de nuevo y prenderlo, mirando la página.
- [x] `tests.yml` suma los tests de la página y arma las dos versiones. `circuit.yml` se corre también si cambia `web/`.
- [x] README: la página, una captura y cómo abrir la demo en esta compu. "What is missing" queda con la etapa 6.
- [x] Todos los tests, `ruff`, y `try_circuit.py` 33 de 33. Revisión del agente `revisor` y sus arreglos.
- [ ] PR en `shop-erp-sync` y, con el OK de Lucas, merge ahí y en el taller. Actualizar el hub de Lucas sin tocar sus
  pedidos, `PROGRESO.md` y `ROADMAP.md`.

## Lo que se decidió al construirla
Lo que el plan no decía, o decía distinto:
- El hub también toma del aviso de la tienda el código del primer producto, solo para el dibujo: con Odoo apagado no lee
  los pedidos, y la ficha que espera quedaba sin dibujo. Al leer el pedido se corrige.
- Los avisos y las frases van en `hub/screen.py`, aparte del cuaderno, que no sabe de idiomas.
- El tablero suma cuándo se anotó cada pedido, su estado, cuántas veces falló y si se puede probar de nuevo, para que la
  página no copie reglas del hub.
- Un pedido que falla y espera su próxima prueba es un aviso del hub, así también lo dice la terminal.
- En el depósito se dibujan los últimos 20 y el resto se cuenta. En el medio, hasta 40.
- Dice "no anda" y no "apagado": el hub sabe que no contesta, no por qué.
- Los mails llevan el link a la página en vez del comando de la terminal.
- Una compra nueva sale siempre desde la tienda, aunque ya haya llegado: el hub tarda menos que la página en preguntar.
- Si lo último que se supo tiene más de 10 segundos, alcanza una pregunta sin respuesta para decir que el hub no contesta.
- Los tests de la página dibujan sin navegador, para no sumar dependencias. Los clics, el foco y el teclado se probaron en
  uno de verdad.
- La grabación guarda solo lo que la página dibuja, y el corte cuenta desde que el hub lo nota.
- En pantallas angostas la línea de tiempo queda pegada abajo.

Lo que quedó como está: la fecha al pie de la demo es la de UTC, y dos partes de la página pueden no coincidir hasta la
pregunta siguiente, dos segundos después.

## Lo que Lucas va a ver al final
1. `http://127.0.0.1:8090` con su tienda de verdad: compra algo y ve la ficha pasar al depósito en segundos.
2. La demo del corte en su compu, con la línea de tiempo, en castellano y en inglés.
