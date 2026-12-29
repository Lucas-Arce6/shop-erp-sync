import type { ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { expect, test } from "vitest";
import { idle } from "./Case";
import { Page, type PageProps } from "./Page";
import { pickLang } from "./lang";
import { pictureOf } from "./pictures";
import { ago, board, down, order, stuck, waits } from "./sample";
import type { Lang } from "./types";
import { WORDS } from "./words";

const drawn = (what: ReactNode) => renderToStaticMarkup(what);
const page = (more: Partial<PageProps> = {}, lang: Lang = "es") =>
  drawn(<Page board={board()} lang={lang} choose={() => {}} {...more} />);
/** Lo que hay adentro de una zona. */
const zone = (html: string, name: string) =>
  new RegExp(`<section class="zone ${name}.*?</section>`, "s").exec(html)![0];

test("cada zona dice qué tiene", () => {
  const orders = [order(4, "new"), order(3, "loaded"), order(2, "shipped"), order(1, "nothing")];
  const html = page({ board: board({ orders, waiting: [waits(4, 2)] }) });
  expect(zone(html, "shop")).toContain("4 compras");
  expect(zone(html, "shop")).toContain("Compra 4");
  expect(zone(html, "shop")).toContain("hace 1:00");
  expect(zone(html, "middle")).toContain("Espera 1");
  expect(zone(html, "warehouse")).toContain("2 pedidos cargados");
  expect(zone(html, "warehouse")).toMatch(/S3.*|S2.*despachado/s);
});

test("lo que no anda está oscuro, y nada más que eso", () => {
  const dark = (html: string) => [...html.matchAll(/class="zone (\w+) off"/g)].map((found) => found[1]);
  expect(dark(page())).toEqual([]);
  expect(dark(page({ board: board({ down: { warehouse: down(160) } }) }))).toEqual(["warehouse"]);
  expect(dark(page({ board: board({ down: { shop: down(20) } }) }))).toEqual(["shop"]);
  const alerts = [{ what: "nobody_works", text: { es: "nadie.", en: "nobody." } }];
  expect(dark(page({ board: board({ alerts }) }))).toEqual(["middle"]);
  expect(dark(page({ silent: 9 }))).toEqual(["middle"]);
});

test("cuenta los que no dibuja", () => {
  const waiting = Array.from({ length: 50 }, (_, place) => waits(place + 1, 99));
  const html = zone(page({ board: board({ orders: [], waiting }) }), "middle");
  expect(html.match(/<li/g)).toHaveLength(40);
  expect(html).toContain("y 10 más");
  const orders = Array.from({ length: 10 }, (_, place) => order(place + 1, "waiting_payment"));
  const shop = zone(page({ board: board({ orders }) }), "shop");
  expect(shop.match(/<li/g)).toHaveLength(6);
  expect(shop).toContain("y 4 más");
});

test("el que falló y se va a probar de nuevo lo dice en su ficha", () => {
  const waiting = [waits(42, 9000, { tries: 3 }), waits(43, 5)];
  const html = zone(page({ board: board({ orders: [], waiting }) }), "middle");
  expect(html.match(/<small>falló/g)).toHaveLength(1);
  expect(html).not.toContain("person");
});

test("an unknown product gets the plain drawing", () => {
  const plain = pictureOf(null);
  expect(pictureOf("TNT-101")).toContain("tents");
  for (const odd of ["LAMP-X", "", "tnt", "constructor", "__proto__-1"]) expect(pictureOf(odd)).toBe(plain);
  expect(page({ board: board({ orders: [order(1, "loaded", { item: null })] }) })).toContain(plain);
});

test("a customer cannot write HTML", () => {
  const bad = '<img src=x onerror="alert(1)">';
  const text = { es: bad, en: bad };
  const html = page({
    board: board({
      orders: [order(1, "loaded", { sale: bad, item: bad })],
      cases: [stuck(1, { text }), stuck(0, { order: null, product: bad, text })],
      recent: [{ id: 1, moment: ago(5), order: 1, what: "needs_person", text }],
      alerts: [{ what: "key_expired", text }],
    }),
  });
  expect(html).not.toContain("<img src=x");
  expect(html).toContain("&lt;img src=x");
});

test("lo que necesita una persona se cuenta entero, con lo que se puede hacer", () => {
  const cases = [
    stuck(8),
    stuck(7, { again: false }),
    stuck(0, { order: null, product: "TNT-101", again: false }),
  ];
  const html = page({ board: board({ cases }) });
  expect(html).toContain("El pedido 8 necesita una persona");
  expect(html).toContain("El producto TNT-101 necesita una persona");
  expect(html).toContain("Trae códigos que el depósito no conoce: X.");
  expect(html.match(/Probar de nuevo/g)).toHaveLength(1);
  expect(html.match(/Ya lo resolví a mano/g)).toHaveLength(3);
  expect(page()).toContain("No hay nada para una persona");
});

test("si el hub no contesta, no se puede apretar nada", () => {
  const one = { board: board({ cases: [stuck(8)] }) };
  expect(page(one)).not.toContain("disabled");
  expect(page({ ...one, silent: 5 }).match(/<button[^>]*aria-disabled="true"/g)).toHaveLength(2);
});

test("de cada caso se dice en qué quedó lo que se pidió", () => {
  const cases = [stuck(8), stuck(9)];
  const show = (more: object) => page({ board: board({ cases }), desk: { ...idle, ...more } });
  // Se manda de a uno: los botones del otro tampoco responden, y tiene que verse.
  expect(show({ busy: "order 8" }).match(/<button[^>]*aria-disabled="true"/g)).toHaveLength(4);
  expect(show({ notes: { "order 8": "asked" } })).toContain("Lo está probando");
  expect(show({ notes: { "order 8": "same" } })).toContain("Se probó y sigue igual");
  expect(show({ notes: { "order 8": "failed" } })).toContain("No se pudo");
  const said = page({ desk: { ...idle, said: { what: "gone", one: stuck(8) } } });
  expect(said).toContain("El pedido 8 ya estaba resuelto.");
  const product = stuck(0, { order: null, product: "TNT-101" });
  const closed = page({ desk: { ...idle, said: { what: "closed", one: product } } });
  expect(closed).toContain("El producto TNT-101 quedó cerrado.");
});

test("el historial, con la hora y el pedido", () => {
  const recent = [
    { id: 2, moment: ago(5), order: 41, what: "loaded", text: { es: "está en el depósito.", en: "is in." } },
    { id: 1, moment: ago(9), order: null, what: "system_up", text: { es: "volvió.", en: "is back." } },
  ];
  const html = page({ board: board({ recent }), when: () => "11:59" });
  expect(html).toMatch(/<time[^>]*>11:59<\/time><span><b>41<\/b> está en el depósito\.<\/span>/);
  expect(html).toContain("<span>Volvió.</span>");
});

test("el último control se cuenta al pie", () => {
  expect(page({ when: () => "11:00" })).toContain("Último control, 11:00. Comparó 40 pedidos y 60 productos.");
  expect(page({ board: board({ last_check: null }) })).not.toContain("Último control");
});

test("both languages have the same labels", () => {
  const shape = (words: object): unknown =>
    Object.fromEntries(
      Object.entries(words).map(([name, value]) => [
        name,
        value && typeof value === "object" ? shape(value) : typeof value,
      ]),
    );
  expect(shape(WORDS.es)).toEqual(shape(WORDS.en));
  const html = page({}, "en");
  for (const word of ["compra", "depósito", "tienda", "persona"]) expect(html).not.toContain(word);
});

test("el idioma: el de la dirección, el que se eligió o el del navegador", () => {
  expect(pickLang("?lang=es", "en", "en-US")).toBe("es");
  expect(pickLang("", "en", "es-AR")).toBe("en");
  expect(pickLang("", null, "es-AR")).toBe("es");
  expect(pickLang("?lang=fr", null, "es-AR")).toBe("en");
});
