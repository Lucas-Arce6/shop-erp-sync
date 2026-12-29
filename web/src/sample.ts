// Un tablero inventado, para los tests.

import type { Board, Case, Order, State, Waiting } from "./types";

export const NOW = "2026-12-29T12:00:00Z";
export const ago = (seconds: number) => new Date(Date.parse(NOW) - seconds * 1000).toISOString();

export const order = (number: number, state: State, more: Partial<Order> = {}): Order => ({
  order: number,
  state,
  item: "TNT-101",
  sale: state === "loaded" || state === "shipped" ? `S${number}` : null,
  shop_status: "processing",
  noted: ago(60),
  ...more,
});

export const waits = (number: number, seconds: number, more: Partial<Waiting> = {}): Waiting => ({
  order: number,
  state: "new",
  item: "TNT-101",
  since: ago(seconds),
  tries: 0,
  ...more,
});

export const stuck = (number: number, more: Partial<Case> = {}): Case => ({
  order: number,
  product: null,
  state: "new",
  item: "COK-410",
  reason: "unknown_code",
  again: true,
  text: { es: "trae códigos que el depósito no conoce: X.", en: "has unknown codes: X." },
  ...more,
});

export function board(more: Partial<Board> = {}): Board {
  const orders = more.orders ?? [order(3, "loaded"), order(2, "loaded"), order(1, "shipped")];
  const counts: Board["counts"] = {};
  for (const { state } of orders) counts[state] = (counts[state] ?? 0) + 1;
  return {
    now: NOW,
    down: {},
    last_check: {
      made: ago(3600),
      text: { es: "Comparó 40 pedidos y 60 productos.", en: "It compared 40 orders and 60 products." },
    },
    counts,
    waiting: [],
    cases: [],
    recent: [],
    alerts: [],
    ...more,
    orders,
  };
}

export const down = (seconds: number) => ({ since: ago(seconds) });
