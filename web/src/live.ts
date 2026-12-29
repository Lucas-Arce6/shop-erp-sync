// La página conectada al hub: le pregunta cómo viene todo, y le manda lo que decide una persona.

import { type Desk, type Note, type What, keyOf } from "./Case";
import { type Hub, Refused } from "./hub";
import { Store } from "./store";
import type { Board, Case } from "./types";

const EVERY = 2000; // milisegundos entre una pregunta y la otra
const MISSES = 2; // preguntas seguidas sin respuesta para decir que el hub no contesta
const OLD = 10_000; // o una sola, si lo que se ve ya es viejo
const TOLD = 20_000; // cuánto queda a la vista cómo terminó algo

export interface Shown extends Omit<Desk, "again" | "close"> {
  board: Board | null; // lo último que se supo
  silent: number | undefined; // hace cuántos segundos que el hub no contesta
}

export class Live extends Store<Shown> {
  // Lo que se pidió probar de nuevo y todavía no se sabe cómo salió, con la última pregunta hecha antes.
  private tried = new Map<string, number>();
  private asked = 0;
  private answered = 0; // de qué pregunta es lo que se ve
  private misses = 0;
  private heard: number; // cuándo contestó por última vez
  private toldAt = 0;

  constructor(
    private hub: Hub,
    private now = () => performance.now(),
  ) {
    super({ board: null, silent: undefined, busy: null, notes: {}, said: null });
    this.heard = now();
  }

  /** Pregunta cómo viene todo. */
  async look(): Promise<void> {
    const turn = ++this.asked;
    let board: Board;
    try {
      board = await this.hub.board();
    } catch {
      this.misses++;
      const quiet = this.now() - this.heard;
      if (this.misses >= MISSES || quiet >= OLD || !this.shown.board) this.show({ silent: quiet / 1000 });
      return;
    }
    this.misses = 0;
    this.heard = this.now();
    if (turn < this.answered) return; // ya se vio una más nueva
    this.answered = turn;
    this.show({ board, silent: undefined, ...this.settle(board, turn) });
  }

  /** Cómo salió lo que se pidió probar de nuevo, y qué se resolvió, según el tablero que acaba de llegar. */
  private settle(board: Board, turn: number): Partial<Shown> {
    const open = new Set(board.cases.map(keyOf));
    const queue = new Set(board.waiting.map((one) => `order ${one.order}`));
    const notes: Desk["notes"] = {};
    for (const [key, note] of Object.entries(this.shown.notes)) if (open.has(key)) notes[key] = note;
    for (const [key, asked] of this.tried) {
      if (turn <= asked) continue; // se pidió antes de que el hub lo anotara: de esto no sabe nada
      const trying = open.has(key) && queue.has(key);
      if (!trying) this.tried.delete(key);
      if (open.has(key)) notes[key] = trying ? "asked" : "same";
    }
    // Un caso que ya no está se resolvió, lo haya pedido esta página o no. Si lo cerró ella, ya está dicho.
    const { said } = this.shown;
    const gone = this.shown.board?.cases.find(
      (one) => !open.has(keyOf(one)) && !(said && keyOf(said.one) === keyOf(one)),
    );
    if (gone) return { notes, said: this.tell("solved", gone) };
    return { notes, said: this.now() - this.toldAt > TOLD ? null : said };
  }

  private tell(what: What, one: Case) {
    this.toldAt = this.now();
    return { what, one };
  }

  again = (one: Case) =>
    this.send(one, async () => {
      await this.hub.again(one.order!);
      this.tried.set(keyOf(one), this.asked);
    });

  close = async (one: Case, note: string) => {
    const reason = note.trim();
    if (!reason) return this.note(one, "reason");
    await this.send(one, async () => {
      await this.hub.close(one, reason);
      this.show({ said: this.tell("closed", one) });
    });
  };

  private note(one: Case, note: Note) {
    this.show({ notes: { ...this.shown.notes, [keyOf(one)]: note } });
  }

  /** Manda algo, de a una cosa por vez: apretar dos veces no lo pide dos veces. */
  private async send(one: Case, work: () => Promise<void>): Promise<void> {
    if (this.shown.busy) return;
    const { [keyOf(one)]: _, ...notes } = this.shown.notes;
    this.show({ busy: keyOf(one), notes, said: null });
    try {
      await work();
    } catch (error) {
      const gone = error instanceof Refused && (error.status === 404 || error.status === 409);
      if (gone) this.show({ said: this.tell("gone", one) });
      else if (error instanceof Refused && error.status === 422) this.note(one, "reason");
      else this.note(one, "failed");
    }
    this.show({ busy: null });
    await this.look();
  }
}

/** Pregunta cada tanto, y espera si la pestaña no se ve. Devuelve cómo pararlo. */
export function follow(live: Live, page: Document = document): () => void {
  let timer: ReturnType<typeof setTimeout> | undefined;
  let over = false;
  const turn = async () => {
    clearTimeout(timer);
    if (over || page.hidden) return;
    await live.look();
    clearTimeout(timer); // mientras contestaba pudo empezar otra vuelta: que siga una sola
    if (!over && !page.hidden) timer = setTimeout(turn, EVERY);
  };
  page.addEventListener("visibilitychange", turn);
  void turn();
  return () => {
    over = true;
    clearTimeout(timer);
    page.removeEventListener("visibilitychange", turn);
  };
}
