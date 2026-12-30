# Etapa 6: publicarlo (plan de implementación)

> **Para agentes:** ejecución nativa, como en las etapas anteriores, tarea por tarea y con tests primero. Los pasos
> usan casillas (`- [ ]`) para seguir el avance.

**Objetivo:** dejar el proyecto listo para que lo mire alguien de afuera: el repo, la demo en internet y un video corto
del corte. Hacerlo público, **solo con el OK de Lucas**.

**Arquitectura:** nada corre en ningún servidor. La demo es la página de la etapa 5 con su grabación, y GitHub Pages la
arma y la publica en cada cambio de `main`. El video se graba con la tienda, el hub y Odoo de verdad, en un circuito
aparte que después se borra.

**Spec:** `docs/diseno.md`, secciones "Etapas" y "La demo online".

## Decisiones técnicas
- **El video muestra los tres programas y no solo la página:** la compra en la tienda, la ficha que pasa, el pedido en
  Odoo, el corte y la vuelta. Eso es lo que la demo no puede mostrar.
- **El número del final sale de contar en la tienda y en Odoo,** con la misma cuenta del examen, y no de lo que dice el hub.
- **Se filma en fotos:** una por paso, con su duración. Las esperas quedan afuera, y el rótulo lo dice.
- **La demo dice de quién es y lleva al código.** Publicada, lo hace la barra del portfolio; si la barra no está, un link.
- **El hub y el examen no se tocan.** Si algo aparece al filmar, se arregla con su test y se cuenta.

## Lo que más puede fallar sin que lo note una tarea (Review Focus)
1. **La demo anda acá y no en Pages,** que la sirve desde una carpeta (`/shop-erp-sync/`) y no desde la raíz (tarea 1).
2. **La barra del portfolio tapa algo:** la línea de tiempo queda pegada abajo en un teléfono, y la barra, arriba (tarea 1).
3. **Algo privado en el video:** una clave, una pestaña o una ruta de la compu (tarea 2).
4. **Un número distinto** entre el README, el examen, la demo y el video (tarea 3).
5. **Algo que no va, en el historial o en los pull requests:** al abrir el repo se ve todo (tarea 4).

## Tareas

### Tarea 1: la demo, lista para Pages (`web/`, `.github/workflows/page.yml`)
- [x] Tests que fallan (Vitest): la demo carga la barra del portfolio antes que nada, y la página del hub no; con la barra
  puesta no se repite lo que ella ya tiene; la barra cambia el idioma; la tarjeta que se ve al compartir el link.
- [x] El flujo de GitHub que la publica. Mientras el repo sea privado, no publica nada.
- [x] Probarla servida desde una carpeta, con la barra y sin ella, en 1280 y en 390, en los dos idiomas, abriéndola de cero
  varias veces.

### Tarea 2: el video (`docs/media/circuit.gif`)
- [x] Armar un circuito aparte, filmar una compra, el corte y la vuelta, y contar en los dos sistemas. Todo en inglés.
- [x] Revisar cuadro por cuadro que no se vea nada privado.

### Tarea 3: README y documentos
- [x] README final: qué es y qué dio en los primeros renglones, sin "en construcción", con resumen en castellano.
- [x] `docs/` sin notas de cómo se organizó el trabajo en la compu.

### Tarea 4: revisar el repo como si ya fuera público
- [x] Claves, rutas y mails en todos los commits; textos de los pull requests; dependencias contra fallas conocidas.
- [x] Revisión del agente `revisor`, arreglos y todos los tests. PR `etapa-6` en `shop-erp-sync`.

### Tarea 5: publicar, con el OK de Lucas
- [x] Merge, repo público, y alertas y bloqueo de claves. Borrar las ramas mergeadas.
- [x] Prender Pages y correr `page` a mano: hacer público el repo no lo dispara. Probar la demo desde afuera.
- [x] Sumarlo al portfolio, con su video en los dos idiomas.
