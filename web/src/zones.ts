// Dónde va cada pedido y qué dice el título. Todo sale del tablero: acá no se guarda nada.

import type { Board, Lang, Order, State } from "./types";
import { WORDS, between, howLong, sentence } from "./words";

const LATE = 15; // segundos: lo que se compró recién no es estar atrasado
const SHOWN = { shop: 6, middle: 40, warehouse: 20 }; // cuántas fichas se dibujan; el resto se cuenta

export type Place = "shop" | "middle" | "warehouse";

export interface Ticket {
  order: number;
  state: State;
  item: string | null;
  sale: string | null;
  person: boolean; // espera a una persona
  called_off: boolean; // el cliente lo canceló
  failed: boolean; // falló, y el hub lo va a probar de nuevo
}

export interface Zone {
  tickets: Ticket[];
  more: number; // cuántos hay además de los que se dibujan
}

const PLACE: Record<State, Place> = {
  new: "middle",
  loaded: "warehouse",
  shipped: "warehouse",
  // Estos no van a pasar, o ya no hace falta.
  waiting_payment: "shop",
  cancelled: "shop",
  nothing: "shop",
  by_hand: "shop",
};

const inTheMiddle = (one: { state: State | null }) => one.state === "new";

export function zones(board: Board): Record<Place, Zone> & { last: Order | null } {
  const known = new Map(board.orders.map((order) => [order.order, order]));
  const people = new Set(board.cases.flatMap((one) => (one.order === null ? [] : [one.order])));
  const queue = board.waiting.filter(inTheMiddle);
  const failed = new Set(queue.flatMap((one) => (one.tries ? [one.order] : [])));

  // El tablero trae los últimos pedidos. Los que esperan y los que necesitan una persona vienen todos,
  // aunque sean más viejos.
  const all = new Map<number, Ticket>();
  for (const one of [...board.orders, ...queue, ...board.cases]) {
    const { order, state } = one;
    if (order === null || state === null || all.has(order)) continue;
    all.set(order, {
      order,
      state,
      item: one.item,
      sale: known.get(order)?.sale ?? null,
      person: people.has(order),
      called_off: known.get(order)?.shop_status === "cancelled",
      failed: failed.has(order),
    });
  }

  const place = (name: Place) =>
    [...all.values()].filter((one) => PLACE[one.state] === name).sort((a, b) => a.order - b.order);
  const turn = new Map(queue.map((one, index) => [one.order, index]));
  const middle = place("middle").sort(
    (a, b) =>
      Number(b.person) - Number(a.person) ||
      (turn.get(a.order) ?? Infinity) - (turn.get(b.order) ?? Infinity) ||
      a.order - b.order,
  );
  /** Los últimos, y antes que nada los que necesitan una persona. */
  const newest = (name: "shop" | "warehouse"): Zone => {
    const byNeed = place(name).sort((a, b) => Number(a.person) - Number(b.person) || a.order - b.order);
    const tickets = byNeed.slice(-SHOWN[name]).sort((a, b) => a.order - b.order);
    return { tickets, more: Math.max(0, countOf(board, name) - tickets.length) };
  };
  return {
    last: board.orders[0] ?? null,
    shop: newest("shop"),
    middle: {
      tickets: middle.slice(0, SHOWN.middle),
      more: Math.max(0, middle.length - SHOWN.middle),
    },
    warehouse: newest("warehouse"),
  };
}

/** Cuántos pedidos hay en una zona, contando los que el tablero no trae. */
const countOf = ({ counts }: Board, place: Place) =>
  (Object.keys(PLACE) as State[]).reduce(
    (sum, state) => sum + (PLACE[state] === place ? (counts[state] ?? 0) : 0),
    0,
  );
export const loaded = (board: Board) => countOf(board, "warehouse");
export const bought = ({ counts }: Board) =>
  Object.values(counts).reduce((sum, count) => sum + count, 0);
export const waiting = (board: Pick<Board, "waiting">) => board.waiting.filter(inTheMiddle).length;

const STOPPED = ["never_worked", "nobody_works"];
/** Si no hay nadie trabajando los pedidos. */
export const stopped = (board: Board) => board.alerts.find(({ what }) => STOPPED.includes(what));

export interface Headline {
  kind: string; // cambia cuando pasa otra cosa, y no cada segundo
  text: string;
  rest: string[]; // lo demás que no anda
}

/** Lo más urgente, y una sola cosa. `silent` son los segundos que hace que el hub no contesta. */
export function headline(board: Board, lang: Lang, silent?: number): Headline {
  const words = WORDS[lang].title;
  const { shop, warehouse } = board.down;
  const nobody = stopped(board);
  const say = (kind: string, text: string, told: string[] = []): Headline => ({
    kind,
    text,
    rest: board.alerts
      .filter(({ what }) => !told.includes(what))
      .map((alert) => sentence(alert.text[lang])),
  });
  const since = (cut: { since: string }) => between(cut.since, board.now);

  if (silent !== undefined) return say("silent", words.silent(howLong(silent, lang)));
  if (nobody) return say(nobody.what, sentence(nobody.text[lang]), [nobody.what]);
  if (shop && warehouse) {
    const time = howLong(Math.max(since(shop), since(warehouse)), lang);
    return say("both", words.both(time), ["system_down"]);
  }
  if (warehouse) {
    const time = howLong(since(warehouse), lang);
    return say("warehouse", words.warehouse(time, waiting(board)), ["system_down"]);
  }
  if (shop) return say("shop", words.shop(howLong(since(shop), lang)), ["system_down"]);
  // Los que fallaron no están por entrar: esperan su próxima prueba, y eso lo cuenta un aviso.
  const queue = board.waiting.filter((one) => inTheMiddle(one) && !one.tries);
  const late = queue.some((one) => between(one.since, board.now) > LATE);
  if (late) return say("behind", words.behind(queue.length));
  const [alert] = board.alerts;
  if (alert) return say(alert.what, sentence(alert.text[lang]), [alert.what]);
  const products = board.cases.filter((one) => one.order === null).length;
  if (board.cases.length) return say("person", words.person(board.cases.length - products, products));
  return bought(board) ? say("good", words.good) : say("empty", words.empty);
}
