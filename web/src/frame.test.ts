// La demo publicada lleva la barra del portfolio. (tsc no lo mira: vite.config.ts usa Node, y acá no están sus tipos.)

import { expect, test } from "vitest";
import html from "../index.html?raw";
import config from "../vite.config";
import styles from "./styles.css?raw";

const plugin = (mode: string, name: string) =>
  config({ mode, command: "build" }).plugins.find((one) => one.name === name);

test("la demo carga la barra del portfolio, antes que nada", () => {
  expect(plugin("demo", "portfolio-frame")?.transformIndexHtml()).toEqual([
    { tag: "script", attrs: { src: "/frame.js", "data-project": "shop-erp-sync" }, injectTo: "body-prepend" },
  ]);
});

test("la página del hub no pide nada de afuera", () => {
  expect(config({ mode: "production", command: "build" }).plugins).toEqual([]);
});

test("con la barra arriba, lo que ella ya tiene no se repite", () => {
  expect(styles).toContain("[data-framed] .bar .links { display: none; }");
});

test("al compartir el link se ve de qué es, con una foto", () => {
  const card = Object.fromEntries(
    plugin("demo", "share-card")!
      .transformIndexHtml(html)
      .map(({ attrs }) => [attrs.property ?? attrs.name, attrs.content]),
  );
  expect(card["og:url"]).toBe("https://lucas-arce6.github.io/shop-erp-sync/");
  expect(card["og:image"]).toBe("https://lucas-arce6.github.io/shop-erp-sync/preview.png");
  expect(card["og:title"]).toBe("Shop and warehouse in agreement");
  expect(card["og:description"]).toMatch(/^Every paid order/);
  expect(card["twitter:card"]).toBe("summary_large_image");
});
