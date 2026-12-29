// Los pedidos al hub. La página no decide nada: pregunta, muestra y manda lo que decidió una persona.

import type { Board, Case } from "./types";

const PATIENCE = 8000; // milisegundos

/** El hub contestó que no. `reason` es una palabra fija (ver hub/app.py). */
export class Refused extends Error {
  constructor(
    readonly status: number,
    readonly reason: string,
  ) {
    super(reason);
  }
}

export interface Hub {
  board(): Promise<Board>;
  again(order: number): Promise<void>;
  close(one: Case, note: string): Promise<void>;
}

async function call(path: string, body?: object): Promise<Response> {
  const sent = body && {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  };
  const response = await fetch(path, { ...sent, signal: AbortSignal.timeout(PATIENCE) });
  if (response.ok) return response;
  const { detail } = await response.json().catch(() => ({ detail: "error" }));
  throw new Refused(response.status, String(detail));
}

const pathOf = (one: Case) =>
  one.order === null
    ? `/api/products/${encodeURIComponent(one.product ?? "")}`
    : `/api/orders/${one.order}`;

export const http: Hub = {
  board: async () => (await (await call("/api/board")).json()) as Board,
  again: async (order) => void (await call(`/api/orders/${order}/again`, {})),
  close: async (one, note) => void (await call(`${pathOf(one)}/close`, { note })),
};
