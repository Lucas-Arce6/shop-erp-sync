// La grabación (ver record_demo.py): el primer tablero, y después lo que cambió en cada segundo.

import raw from "./demo.json";
import type { Board } from "./types";
import { between } from "./words";
import { waiting } from "./zones";

type Stored = Omit<Board, "now">;

export interface Recording {
  began: string;
  length: number; // segundos
  moments: { off: number; on: number; again: number; done: number };
  count: { orders: number; loaded: number; cancelled: number }; // leído de las dos partes, al final
  board: Stored;
  changes: [second: number, changed: Partial<Stored>][];
}

export const demo = raw as unknown as Recording;

const SHOWN = 60; // cuántos pedidos y renglones del historial trae el hub (RECENT, en hub/notebook.py)
const unpacked = new WeakMap<Recording, [number, Stored][]>();

/** Todos los tableros, enteros. Se arman una sola vez. */
function boards(recording: Recording): [number, Stored][] {
  const ready = unpacked.get(recording);
  if (ready) return ready;
  let board = recording.board;
  const all: [number, Stored][] = [[0, board]];
  for (const [second, changed] of recording.changes) {
    // De los pedidos y del historial vienen solo los renglones nuevos o que cambiaron.
    const orders = new Map(board.orders.map((one) => [one.order, one]));
    for (const one of changed.orders ?? []) orders.set(one.order, one);
    board = {
      ...board,
      ...changed,
      orders: [...orders.values()].sort((a, b) => b.order - a.order).slice(0, SHOWN),
      recent: [...(changed.recent ?? []), ...board.recent].slice(0, SHOWN),
    };
    all.push([second, board]);
  }
  unpacked.set(recording, all);
  return all;
}

/** Lo que contestó el hub en ese segundo. */
export function at(recording: Recording, second: number): Board {
  const [, board] = boards(recording).findLast(([when]) => when <= second)!;
  return { ...board, now: new Date(Date.parse(recording.began) + second * 1000).toISOString() };
}

/** Cuántas compras esperan, y desde qué segundo. */
export function waitingOver(recording: Recording): [second: number, count: number][] {
  return boards(recording)
    .map(([second, board]): [number, number] => [second, waiting(board)])
    .filter(([, count], place, all) => place === 0 || count !== all[place - 1]![1]);
}

/** El segundo de la grabación en que pasó algo. */
export const secondOf = (recording: Recording, moment: string) => between(recording.began, moment);

/** Cómo arranca. Quien pidió menos movimiento la encuentra quieta, en lo peor del corte. */
export function onset({ moments: { off, on } }: Recording, quiet: boolean) {
  return quiet ? { second: Math.round(off + (on - off) * 0.7), playing: false } : { second: 0, playing: true };
}
