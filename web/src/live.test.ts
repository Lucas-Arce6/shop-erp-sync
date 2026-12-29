import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { type Hub, Refused, http } from "./hub";
import { Live, follow } from "./live";
import { board, stuck, waits } from "./sample";
import type { Board } from "./types";

const one = stuck(42);
const KEY = "order 42";

/** Un hub de mentira, que contesta lo que se le diga. */
function fake(first: Partial<Board> = { cases: [one] }) {
  const hub = {
    now: board(first),
    down: false,
    board: vi.fn(async () => {
      if (hub.down) throw new TypeError("Failed to fetch");
      return hub.now;
    }),
    again: vi.fn(async (_: number) => {}),
    close: vi.fn(async (..._: unknown[]) => {}),
  };
  let time = 0;
  const live = new Live(hub as Hub, () => time);
  return { hub, live, forward: (seconds: number) => (time += seconds * 1000) };
}

test("says when the hub stops answering", async () => {
  const { hub, live, forward } = fake();
  await live.look();
  expect(live.read()).toMatchObject({ board: hub.now, silent: undefined });
  hub.down = true;
  forward(2);
  await live.look();
  expect(live.read().silent).toBeUndefined(); // una sola vez puede ser cualquier cosa
  forward(3);
  await live.look();
  expect(live.read()).toMatchObject({ board: hub.now, silent: 5 }); // y se sigue viendo lo último
  hub.down = false;
  await live.look();
  expect(live.read().silent).toBeUndefined();
});

test("si nunca contestó, se dice enseguida", async () => {
  const { hub, live } = fake();
  hub.down = true;
  await live.look();
  expect(live.read()).toMatchObject({ board: null, silent: 0 });
});

test("al volver a la pestaña, lo de hace una hora no parece de ahora", async () => {
  const { hub, live, forward } = fake();
  await live.look();
  hub.down = true;
  forward(3600);
  await live.look();
  expect(live.read().silent).toBe(3600); // no espera a que falle dos veces
});

test("una respuesta vieja que llega tarde no pisa a la nueva", async () => {
  const { hub, live } = fake();
  let late = (_: Board) => {};
  hub.board.mockImplementationOnce(() => new Promise((resolve) => (late = resolve)));
  const slow = live.look();
  await live.look();
  late(board({ cases: [] }));
  await slow;
  expect(live.read().board).toBe(hub.now);
});

test("a double click asks once", async () => {
  const { hub, live } = fake();
  await live.look();
  const both = [live.again(one), live.again(one), live.close(one, "Ya está")];
  expect(live.read().busy).toBe(KEY);
  await Promise.all(both);
  expect(hub.again).toHaveBeenCalledExactlyOnceWith(42);
  expect(hub.close).not.toHaveBeenCalled();
  expect(live.read().busy).toBeNull();
});

test("se ve que lo está probando, y si sigue igual", async () => {
  const { hub, live } = fake();
  await live.look();
  hub.now = board({ cases: [one], waiting: [waits(42, 0)] });
  await live.again(one);
  expect(live.read().notes).toEqual({ [KEY]: "asked" });
  hub.now = board({ cases: [one] });
  await live.look();
  expect(live.read().notes).toEqual({ [KEY]: "same" });
  await live.look();
  expect(live.read().notes).toEqual({ [KEY]: "same" }); // no se borra solo
});

test("se ve que se resolvió", async () => {
  const { hub, live } = fake();
  await live.look();
  hub.now = board({ cases: [] });
  await live.again(one);
  expect(live.read()).toMatchObject({ notes: {}, said: { what: "solved", one } });
});

test("un tablero pedido antes de apretar no contesta por lo que se apretó", async () => {
  const { hub, live } = fake();
  await live.look();
  let late = (_: Board) => {};
  hub.board.mockImplementationOnce(() => new Promise((resolve) => (late = resolve)));
  const slow = live.look(); // sale antes del botón, y llega después de que el hub lo anotó
  hub.again.mockImplementationOnce(async () => {
    hub.now = board({ cases: [one], waiting: [waits(42, 0)] });
    setTimeout(() => late(board({ cases: [one] })));
  });
  hub.board.mockImplementationOnce(async () => (await slow, hub.now));
  await Promise.all([live.again(one), vi.advanceTimersByTimeAsync(1)]);
  expect(live.read().notes).toEqual({ [KEY]: "asked" });
  hub.now = board({ cases: [] });
  await live.look();
  expect(live.read().said).toMatchObject({ what: "solved", one });
});

test("un caso no desaparece sin que se diga por qué", async () => {
  const { hub, live } = fake();
  await live.look();
  hub.now = board({ cases: [], waiting: [waits(42, 0)] }); // lo resolvió el hub, u otra persona
  await live.look();
  expect(live.read().said).toMatchObject({ what: "solved", one });
});

test("si el hub no entiende lo que se escribió, no pide apretar de nuevo", async () => {
  const { hub, live } = fake();
  await live.look();
  hub.close.mockRejectedValueOnce(new Refused(422, ""));
  await live.close(one, "\u200d");
  expect(live.read().notes).toEqual({ [KEY]: "reason" });
});

test("closing needs a reason", async () => {
  const { hub, live } = fake();
  await live.look();
  await live.close(one, "   ");
  expect(hub.close).not.toHaveBeenCalled();
  expect(live.read().notes).toEqual({ [KEY]: "reason" });
  hub.now = board({ cases: [] });
  await live.close(one, "  Lo cargué a mano ");
  expect(hub.close).toHaveBeenCalledExactlyOnceWith(one, "Lo cargué a mano");
  expect(live.read()).toMatchObject({ notes: {}, said: { what: "closed", one } });
});

test("tells that somebody else already closed it", async () => {
  for (const [name, refused] of [
    ["close", new Refused(404, "nothing_open")],
    ["again", new Refused(409, "by_hand")],
  ] as const) {
    const { hub, live } = fake();
    await live.look();
    hub[name].mockRejectedValueOnce(refused);
    hub.now = board({ cases: [] });
    await (name === "close" ? live.close(one, "Ya está") : live.again(one));
    expect(live.read()).toMatchObject({ busy: null, notes: {}, said: { what: "gone", one } });
  }
});

test("si no se pudo mandar, se dice, y se puede volver a apretar", async () => {
  const { hub, live } = fake();
  await live.look();
  hub.again.mockRejectedValueOnce(new TypeError("Failed to fetch"));
  await live.again(one);
  expect(live.read()).toMatchObject({ busy: null, said: null, notes: { [KEY]: "failed" } });
  await live.again(one);
  expect(hub.again).toHaveBeenCalledTimes(2);
  expect(live.read().notes).toEqual({ [KEY]: "same" });
});

test("cómo terminó se ve un rato, y no para siempre", async () => {
  const { live, forward } = fake();
  await live.look();
  await live.close(one, "Ya está");
  forward(10);
  await live.look();
  expect(live.read().said).not.toBeNull();
  forward(11);
  await live.look();
  expect(live.read().said).toBeNull();
});

test("avisa a la página cada vez que cambia algo", async () => {
  const { live } = fake();
  const told = vi.fn();
  const leave = live.subscribe(told);
  await live.look();
  expect(told).toHaveBeenCalled();
  leave();
  told.mockClear();
  await live.look();
  expect(told).not.toHaveBeenCalled();
});

// --- Cada cuánto se pregunta -------------------------------------------------------------------

/** Una pestaña que se esconde y se vuelve a ver. */
class Tab extends EventTarget {
  hidden = false;
  show(visible: boolean) {
    this.hidden = !visible;
    this.dispatchEvent(new Event("visibilitychange"));
  }
}

beforeEach(() => void vi.useFakeTimers());
afterEach(() => void vi.useRealTimers());

test("pregunta cada dos segundos, y espera si la pestaña no se ve", async () => {
  const { hub, live } = fake();
  const tab = new Tab();
  const stop = follow(live, tab as unknown as Document);
  await vi.advanceTimersByTimeAsync(6100);
  expect(hub.board).toHaveBeenCalledTimes(4);
  tab.show(false);
  await vi.advanceTimersByTimeAsync(60_000);
  expect(hub.board).toHaveBeenCalledTimes(4);
  tab.show(true);
  await vi.advanceTimersByTimeAsync(0);
  expect(hub.board).toHaveBeenCalledTimes(5); // al volver, enseguida
  stop();
  tab.show(true);
  await vi.advanceTimersByTimeAsync(60_000);
  expect(hub.board).toHaveBeenCalledTimes(5);
});

test("ir y volver de la pestaña no la hace preguntar el doble", async () => {
  const { hub, live } = fake();
  const tab = new Tab();
  const stop = follow(live, tab as unknown as Document);
  for (let turn = 0; turn < 5; turn++) {
    tab.show(false);
    tab.show(true);
  }
  await vi.advanceTimersByTimeAsync(0);
  hub.board.mockClear();
  await vi.advanceTimersByTimeAsync(10_000);
  expect(hub.board).toHaveBeenCalledTimes(5);
  stop();
});

// --- Los pedidos al hub ------------------------------------------------------------------------

test("cada cosa se le pide a su dirección", async () => {
  const sent = vi.fn(async (..._: unknown[]) => new Response("{}"));
  vi.stubGlobal("fetch", sent);
  await http.board();
  await http.again(42);
  await http.close(one, "Ya está");
  await http.close(stuck(0, { order: null, product: "A/B 1?" }), "Ya está");
  expect(sent.mock.calls.map(([path]) => path)).toEqual([
    "/api/board",
    "/api/orders/42/again",
    "/api/orders/42/close",
    "/api/products/A%2FB%201%3F/close",
  ]);
  expect((sent.mock.calls[2]![1] as RequestInit).body).toBe('{"note":"Ya está"}');
  sent.mockResolvedValueOnce(new Response('{"detail":"nothing_open"}', { status: 404 }));
  await expect(http.again(42)).rejects.toMatchObject({ status: 404, reason: "nothing_open" });
  sent.mockResolvedValueOnce(new Response("<h1>Bad gateway", { status: 502 }));
  await expect(http.board()).rejects.toMatchObject({ status: 502 });
  vi.unstubAllGlobals();
});
