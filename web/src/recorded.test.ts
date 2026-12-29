import { expect, test } from "vitest";
import { type Recording, at, demo, onset, waitingOver } from "./recorded";
import { board, order, stuck, waits } from "./sample";
import { range } from "./words";
import { headline } from "./zones";

const { now: _, ...first } = board({ orders: [], counts: {} });
const small: Recording = {
  began: "2026-12-29T12:00:00Z",
  length: 40,
  moments: { off: 10, on: 20, again: 25, done: 30 },
  count: { orders: 2, loaded: 1, cancelled: 1 },
  board: first,
  changes: [
    [5, { orders: [order(1, "new")], waiting: [waits(1, 0)], counts: { new: 1 } }],
    [8, { orders: [order(2, "new")], waiting: [waits(1, 0), waits(2, 0)], counts: { new: 2 } }],
    [30, { orders: [order(1, "loaded")], waiting: [], cases: [stuck(2)], counts: { loaded: 1, new: 1 } }],
  ],
};

test("en cada segundo se ve lo que se veía", () => {
  expect(at(small, 0)).toMatchObject({ now: "2026-12-29T12:00:00.000Z", orders: [] });
  expect(at(small, 7.9)).toMatchObject({ now: "2026-12-29T12:00:07.900Z", counts: { new: 1 } });
  expect(at(small, 8).orders.map((one) => [one.order, one.state])).toEqual([[2, "new"], [1, "new"]]);
  expect(at(small, 99).orders.map((one) => [one.order, one.state])).toEqual([
    [2, "new"],
    [1, "loaded"],
  ]);
});

test("muestra lo mismo que el hub: los últimos sesenta", () => {
  const text = { es: "", en: "" };
  const orders = range(70).map((number) => order(number, "loaded"));
  const recent = range(70).map((id) => ({ id, moment: small.began, order: id, what: "loaded", text }));
  const long: Recording = { ...small, changes: [[1, { orders, recent }]] };
  expect(at(long, 2).orders).toHaveLength(60);
  expect(at(long, 2).recent).toHaveLength(60);
});

test("going back gives the same board", () => {
  for (const recording of [small, demo]) {
    const seconds = [0, 7, 9, 12.5, 29.9, 30, recording.length];
    const forward = seconds.map((second) => JSON.stringify(at(recording, second)));
    const back = seconds.toReversed().map((second) => JSON.stringify(at(recording, second)));
    expect(back.toReversed()).toEqual(forward);
  }
});

test("la línea dice cuántas esperan en cada momento", () => {
  expect(waitingOver(small)).toEqual([[0, 0], [5, 1], [8, 2], [30, 0]]);
  const most = Math.max(...waitingOver(demo).map(([, count]) => count));
  expect(most).toBeGreaterThanOrEqual(10);
  expect(waitingOver(demo).at(-1)![1]).toBe(0);
});

test("quien pidió menos movimiento la encuentra quieta, en pleno corte", () => {
  expect(onset(demo, false)).toEqual({ second: 0, playing: true });
  const { second, playing } = onset(demo, true);
  expect(playing).toBe(false);
  expect(at(demo, second).down.warehouse).toBeDefined();
  expect(at(demo, second).waiting.length).toBeGreaterThan(5);
});

test("la grabación cuenta la historia entera, en los dos idiomas", () => {
  const { off, on, again } = demo.moments;
  const say = (second: number) => headline(at(demo, second), "es").kind;
  expect(say(0)).toBe("empty");
  expect(say(off - 1)).toBe("good");
  expect(say((off + on) / 2)).toBe("warehouse");
  expect(say(again)).toBe("person");
  expect(say(demo.length)).toBe("good");
  for (const { text } of at(demo, demo.length).recent) {
    expect(text.es).not.toBe("");
    expect(text.en).not.toBe(text.es);
  }
});
