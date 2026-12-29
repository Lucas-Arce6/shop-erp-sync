import { expect, test } from "vitest";
import { ago, board, down, order, stuck, waits } from "./sample";
import type { Board, Lang } from "./types";
import { howLong, range } from "./words";
import { headline, zones } from "./zones";

const names = (tickets: { order: number }[]) => tickets.map((ticket) => ticket.order);
const title = (what: Partial<Board>, lang: Lang = "es", silent?: number) =>
  headline(board(what), lang, silent).text;

test("cada pedido está en una sola zona, según por dónde va", () => {
  const orders = [
    order(9, "new"),
    order(8, "new"),
    order(7, "loaded"),
    order(6, "loaded"),
    order(5, "shipped"),
    order(4, "cancelled"),
    order(3, "nothing"),
    order(2, "waiting_payment"),
    order(1, "by_hand"),
  ];
  const shown = zones(
    board({
      orders,
      waiting: [waits(9, 1), waits(7, 1, { state: "loaded" })],
      cases: [stuck(8), stuck(6, { state: "loaded" })],
    }),
  );
  expect(names(shown.middle.tickets)).toEqual([8, 9]); // primero lo que espera a una persona
  expect(names(shown.warehouse.tickets)).toEqual([5, 6, 7]);
  expect(names(shown.shop.tickets)).toEqual([1, 2, 3, 4]);
  const red = [shown.shop, shown.middle, shown.warehouse].flatMap((zone) => zone.tickets.filter((one) => one.person));
  expect(names(red)).toEqual([8, 6]);
});

test("los que esperan van en el orden en que van a entrar", () => {
  const waiting = [waits(5, 50), waits(3, 40), waits(8, 30)];
  const shown = zones(board({ orders: [], waiting }));
  expect(names(shown.middle.tickets)).toEqual([5, 3, 8]);
});

test("draws forty and counts the rest", () => {
  const waiting = range(300).map((place) => waits(place + 1, 300 - place));
  const orders = range(60).map((place) => order(400 - place, "loaded"));
  const shown = zones({ ...board({ orders, waiting }), counts: { loaded: 1000, shipped: 200, new: 300 } });
  expect(shown.middle.tickets).toHaveLength(40);
  expect(shown.middle.more).toBe(260);
  expect(shown.warehouse.more + shown.warehouse.tickets.length).toBe(1200);
  expect(names(shown.warehouse.tickets).at(-1)).toBe(400); // se ven los últimos
});

test("lo que necesita a una persona se ve aunque haya cientos esperando", () => {
  const waiting = range(300).map((place) => waits(place + 1, 300 - place));
  const shown = zones(board({ orders: [], waiting, cases: [stuck(999)] }));
  expect(shown.middle.tickets[0]).toMatchObject({ order: 999, person: true });
});

test("un caso de un producto no es la ficha de un pedido", () => {
  const cases = [stuck(0, { order: null, product: "TNT-101", state: null, again: false })];
  expect(zones(board({ orders: [], cases })).middle.tickets).toEqual([]);
});

test("lo último que se compró es el pedido más nuevo, vaya por donde vaya", () => {
  expect(zones(board()).last?.order).toBe(3);
  expect(zones(board({ orders: [] })).last).toBeNull();
});

test("el título dice lo más urgente, y una sola cosa", () => {
  const alert = {
    what: "stock_stopped",
    text: { es: "hace 3 min que no se puede llevar el stock.", en: "no stock for 3 min." },
  };
  const nobody = {
    what: "nobody_works",
    text: { es: "nadie está trabajando los pedidos.", en: "nobody is working." },
  };
  const all: Partial<Board> = {
    orders: [order(2, "new"), order(1, "loaded")],
    alerts: [nobody, alert],
    down: { warehouse: down(160) },
    waiting: [waits(2, 100)],
    cases: [stuck(1)],
  };
  expect(title(all, "es", 65)).toBe("El hub no contesta hace 1:05. Esto es lo último que se supo.");
  expect(title(all)).toBe("Nadie está trabajando los pedidos.");
  all.alerts = [alert];
  expect(title(all)).toBe("El depósito no anda hace 2:40. Una compra espera, anotada.");
  all.down = {};
  expect(title(all)).toBe("Se está poniendo al día, en orden: falta una compra.");
  all.waiting = [];
  expect(title(all)).toBe("Hace 3 min que no se puede llevar el stock.");
  all.alerts = [];
  expect(title(all)).toBe("Al día. Un pedido necesita que lo mire una persona.");
  all.cases = [];
  expect(title(all)).toBe("Todo al día. Cada compra llega sola al depósito.");
  all.orders = [];
  expect(title(all)).toBe("Todo listo. Comprá algo en la tienda y miralo llegar.");
});

test("el título, en inglés", () => {
  const down2 = { down: { warehouse: down(160) } };
  expect(title({}, "en", 65)).toBe("The hub has not answered for 1:05. This is the last thing it said.");
  expect(title({ ...down2, waiting: [waits(1, 9), waits(2, 9)] }, "en")).toBe(
    "The warehouse has been down for 2:40. 2 purchases are written down, waiting.",
  );
  expect(title(down2, "en")).toBe("The warehouse has been down for 2:40. The shop keeps selling.");
  expect(title({ waiting: [waits(1, 99), waits(2, 99)] }, "en")).toBe(
    "Catching up, in order: 2 purchases to go.",
  );
  expect(title({ cases: [stuck(1), stuck(2)] }, "en")).toBe("Up to date. 2 orders need a person.");
  expect(title({}, "en")).toBe("All good. Every purchase reaches the warehouse on its own.");
});

test("the shop can be the one that is off", () => {
  expect(title({ down: { shop: down(20) } })).toBe(
    "La tienda no anda hace 0:20. Cuando vuelva, se sigue desde donde quedó.",
  );
  expect(title({ down: { shop: down(20), warehouse: down(90) } })).toBe(
    "No andan ni la tienda ni el depósito, hace 1:30. Cuando vuelvan, se sigue desde donde quedó.",
  );
});

test("una compra recién hecha no es estar atrasado, y volver a mirar un pedido cargado tampoco", () => {
  const good = "Todo al día. Cada compra llega sola al depósito.";
  expect(title({ waiting: [waits(4, 3)] })).toBe(good);
  expect(title({ waiting: [waits(3, 500, { state: "loaded" })] })).toBe(good);
});

test("uno que falla y espera su próxima prueba no es ponerse al día", () => {
  const alerts = [{ what: "failing", text: { es: "algo falló con 1 pedido.", en: "something failed." } }];
  const old = waits(42, 9000, { tries: 3 });
  expect(headline(board({ alerts, waiting: [old] }), "es").text).toBe("Algo falló con 1 pedido.");
  const both = headline(board({ alerts, waiting: [old, waits(43, 60)] }), "es");
  expect(both.text).toBe("Se está poniendo al día, en orden: falta una compra.");
  expect(both.rest).toEqual(["Algo falló con 1 pedido."]);
});

test("lo que necesita una persona se dibuja aunque sea más viejo que lo que entra", () => {
  const orders = Array.from({ length: 30 }, (_, place) => order(100 + place, "loaded"));
  const { warehouse } = zones(board({ orders, cases: [stuck(7, { state: "loaded" })] }));
  expect(warehouse.tickets).toHaveLength(20);
  expect(warehouse.tickets[0]).toMatchObject({ order: 7, person: true });
});

test("un producto que espera a una persona también cuenta", () => {
  const product = stuck(0, { order: null, product: "TNT-101" });
  expect(title({ cases: [product] })).toBe("Al día. Un producto necesita que lo mire una persona.");
  expect(title({ cases: [product, stuck(1)] })).toBe("Al día. 2 cosas necesitan que las mire una persona.");
});

test("lo que no entró en el título queda para decirlo abajo", () => {
  const alerts = ["nobody_works", "system_down", "key_expired"].map((what) => ({
    what,
    text: { es: `${what}.`, en: `${what}.` },
  }));
  const said = headline(board({ alerts, down: { warehouse: down(160) } }), "es");
  expect(said).toMatchObject({ text: "Nobody_works.", rest: ["System_down.", "Key_expired."] });
  const less = headline(board({ alerts: alerts.slice(1), down: { warehouse: down(160) } }), "es");
  expect(less.rest).toEqual(["Key_expired."]);
});

test("cuánto pasó, corto", () => {
  const all = [0, 9.9, 160, 3599, 3600, 12_000, 86_400 * 2.5].map((seconds) => howLong(seconds, "es"));
  expect(all).toEqual(["0:00", "0:09", "2:40", "59:59", "1 h", "3 h 20 min", "2 días"]);
  expect(howLong(86_400, "en")).toBe("1 day");
  expect(howLong(-5, "en")).toBe("0:00");
  expect(ago(0)).toBe("2026-12-29T12:00:00.000Z");
});
