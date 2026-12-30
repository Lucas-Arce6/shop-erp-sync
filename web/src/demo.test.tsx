import { renderToStaticMarkup } from "react-dom/server";
import { expect, test } from "vitest";
import { Player } from "./player";
import { DemoPage } from "./Demo";
import { at, demo } from "./recorded";
import type { Lang } from "./types";

const { again, off, on } = demo.moments;
const odd = at(demo, again).cases[0]!;

function player(second: number, playing = false) {
  const made = new Player(demo, false);
  made.jump(second);
  if (playing) made.toggle();
  return made;
}
const page = (made: Player, lang: Lang = "es") =>
  renderToStaticMarkup(<DemoPage player={made} lang={lang} choose={() => {}} />);

test("the button jumps to when it was pressed", () => {
  const made = player(off + 100);
  made.jump(on + 12);
  made.again(odd);
  expect(made.read()).toMatchObject({ second: again, playing: true });
});

test("closing says that it was not recorded", () => {
  const made = player(again - 1);
  made.close(odd, "Ya está");
  expect(made.read().notes).toEqual({ [`order ${odd.order}`]: "not_recorded" });
  expect(page(made)).toContain("Esto es una grabación");
  made.jump(again - 2);
  expect(made.read().notes).toEqual({}); // al moverse, el aviso ya no viene al caso
});

test("the end tells the count of both systems", () => {
  const { orders, loaded, cancelled } = demo.count;
  const end = page(player(demo.length));
  expect(end).toContain(`${orders} compras`);
  expect(end).toContain(`${loaded} en el depósito`);
  expect(end).toContain("Ninguna perdida ni repetida");
  expect(cancelled).toBe(1);
  expect(page(player(demo.length), "en")).toContain("None lost, none duplicated");
  expect(page(player(demo.length - 5))).not.toContain("Ninguna perdida");
});

test("al principio dice que es una grabación, y no invita a comprar", () => {
  expect(page(player(0))).toContain("Esto es una grabación: 18 compras y un corte de 3 minutos.");
  expect(page(player(0), "en")).toContain("This is a recording: 18 purchases and a 3-minute outage.");
  expect(page(player(20))).not.toContain("Esto es una grabación: 18");
});

test("avanza a la velocidad elegida, y para sola al final", () => {
  const made = player(0, true);
  expect(made.read()).toMatchObject({ playing: true, speed: 8 });
  made.tick(0.5);
  expect(made.read().second).toBe(4);
  made.faster();
  expect(made.read().speed).toBe(20);
  made.tick(1000);
  expect(made.read()).toMatchObject({ second: demo.length, playing: false });
  made.toggle(); // desde el final, arranca de nuevo
  expect(made.read()).toMatchObject({ second: 0, playing: true });
  expect([1, 2, 3].map(() => (made.faster(), made.read().speed))).toEqual([1, 4, 8]);
});

test("mover la línea la pausa, y no se sale de la grabación", () => {
  const made = player(10, true);
  made.jump(50);
  expect(made.read()).toMatchObject({ second: 50, playing: false });
  made.jump(-3);
  expect(made.read().second).toBe(0);
  made.jump(9999);
  expect(made.read().second).toBe(demo.length);
});

test("la línea de tiempo se entiende sin verla", () => {
  const drawn = page(player(off + 60));
  expect(drawn).toMatch(/<input[^>]*type="range"[^>]*aria-label="Momento de la grabación"/);
  expect(drawn).toMatch(/aria-valuetext="\d:\d\d de \d:\d\d, \d+ esperando"/);
  expect(drawn).toContain('aria-label="Reproducir"');
  expect(page(player(5, true), "en")).toContain('aria-label="Pause"');
  expect(drawn).toContain("Grabación de un corte de verdad");
});

test("quien llega por un link sabe de quién es y dónde está el código", () => {
  const drawn = page(player(0), "en");
  expect(drawn).toContain("By Lucas Arce");
  expect(drawn).toMatch(/<a class="link" href="https:\/\/github.com\/Lucas-Arce6\/shop-erp-sync">Code<\/a>/);
  expect(page(player(0))).toContain(">Código</a>");
});
