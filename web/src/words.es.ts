// Lo que dice la página, en castellano. Lo que le pasó a cada pedido lo escribe el hub (hub/words_es.py).

import type { Words } from "./words.en";

const many = (count: number, one: string, more: string) => `${count} ${count === 1 ? one : more}`;

export const ES: Words = {
  locale: "es-AR",
  project: "Conectar la tienda con el depósito",
  other: "English",
  code: "Código",
  tab: "La tienda y el depósito, de acuerdo",
  shop: {
    name: "Tienda",
    count: (count) => many(count, "compra", "compras"),
    last: (order) => `Compra ${order}`,
    ago: (time) => `hace ${time}`,
    none: "Todavía no compró nadie.",
  },
  middle: {
    name: "El que conecta",
    count: (count) => (count ? `${count === 1 ? "Espera" : "Esperan"} ${count}, en orden` : "No espera nadie"),
    none: "Lo que se compra pasa por acá y sigue en unos segundos.",
    off: "Parado",
  },
  warehouse: {
    name: "Depósito",
    count: (count) => many(count, "pedido cargado", "pedidos cargados"),
    none: "Todavía no llegó nada al depósito.",
  },
  off: (time) => `No anda hace ${time}`,
  more: (count) => `y ${count} más`,
  ticket: {
    failed: "falló",
    person: "a una persona",
    shipped: "despachado",
    cancelled: "cancelado",
    unpaid: "sin pagar",
    by_hand: "resuelto a mano",
  },
  order: (order) => `Pedido ${order}`,
  title: {
    never: "El hub no contesta. Se prende con start.py.",
    silent: (time) => `El hub no contesta hace ${time}. Esto es lo último que se supo.`,
    warehouse: (time, waiting) => {
      const wait = waiting === 1 ? "Una compra espera, anotada." : `${waiting} compras esperan, anotadas.`;
      return `El depósito no anda hace ${time}. ${waiting ? wait : "La tienda sigue vendiendo."}`;
    },
    shop: (time) => `La tienda no anda hace ${time}. Cuando vuelva, se sigue desde donde quedó.`,
    both: (time) =>
      `No andan ni la tienda ni el depósito, hace ${time}. Cuando vuelvan, se sigue desde donde quedó.`,
    behind: (count) =>
      `Se está poniendo al día, en orden: ${count === 1 ? "falta una compra" : `faltan ${count} compras`}.`,
    person: (orders, products) => {
      const count = orders + products;
      if (count === 1)
        return `Al día. Un ${orders ? "pedido" : "producto"} necesita que lo mire una persona.`;
      if (orders && products) return `Al día. ${count} cosas necesitan que las mire una persona.`;
      return `Al día. ${count} ${orders ? "pedidos" : "productos"} necesitan que los mire una persona.`;
    },
    good: "Todo al día. Cada compra llega sola al depósito.",
    empty: "Todo listo. Comprá algo en la tienda y miralo llegar.",
  },
  case: {
    order: (order) => `El pedido ${order}`,
    product: (code) => `El producto ${code}`,
    needs: (name) => `${name} necesita una persona`,
    none: "No hay nada para una persona",
    noneMore: "Si algo no se puede resolver solo, aparece acá en rojo y los demás siguen.",
    again: "Probar de nuevo",
    close: "Ya lo resolví a mano",
    how: "¿Cómo lo resolviste?",
    done: "Cerrar el caso",
    back: "Volver",
    note: {
      asked: "Lo está probando. Tarda unos segundos, o hasta que vuelva lo que no anda.",
      same: "Se probó y sigue igual.",
      failed: "No se pudo mandar. Apretalo de nuevo.",
      reason: "Contá qué hiciste, aunque sea en dos palabras. Queda en el historial.",
      not_recorded: "Esto es una grabación, y ahí nadie apretó este botón.",
    },
    said: {
      solved: (name) => `${name} quedó resuelto.`,
      closed: (name) => `${name} quedó cerrado.`,
      gone: (name) => `${name} ya estaba resuelto.`,
    },
  },
  log: {
    name: "Qué fue pasando",
    none: "Todavía nada. Acá queda anotado cada paso de cada pedido.",
    more: "Ver más",
    less: "Ver menos",
  },
  recording: {
    play: "Reproducir",
    pause: "Pausar",
    speed: (times) => `Velocidad: ×${times}`,
    where: "Momento de la grabación",
    value: (now, end, waiting) => `${now} de ${end}, ${waiting} esperando`,
    band: "Depósito apagado",
    start: (orders, minutes) => `Esto es una grabación: ${orders} compras y un corte de ${minutes} minutos.`,
    end: (orders, loaded, cancelled) =>
      `${orders} compras: ${loaded} en el depósito y ${cancelled} cancelada. Ninguna perdida ni repetida.`,
    foot: (date) =>
      `De Lucas Arce. Grabación de un corte de verdad, hecho en mi compu el ${date} con WooCommerce y Odoo. La empresa y los clientes son inventados.`,
  },
  check: (time) => `Último control, ${time}.`,
  time: { day: ["día", "días"], hour: "h", minute: "min" },
};
