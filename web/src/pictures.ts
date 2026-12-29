// El dibujo de cada producto, el mismo que tiene en la tienda. Sale de las letras con que empieza su código.

import plain from "./box.svg";

const FAMILIES = new Map([
  ["TNT", "tents"],
  ["SLP", "sleeping"],
  ["BAG", "backpacks"],
  ["COK", "cooking"],
  ["LGT", "lighting"],
  ["TOL", "tools"],
  ["FUR", "furniture"],
  ["CLO", "clothing"],
]);

const files = import.meta.glob<string>("../../circuit/shop/pictures/*.png", {
  eager: true,
  import: "default",
});

export function pictureOf(item: string | null): string {
  const family = FAMILIES.get(item?.split("-")[0] ?? "");
  return files[`../../circuit/shop/pictures/${family}.png`] ?? plain;
}
