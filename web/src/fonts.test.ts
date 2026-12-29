import { expect, test } from "vitest";
import styles from "./styles.css?raw";

const HERE = Object.keys(import.meta.glob("./fonts/*"));

test("cada letra que pide la página está, y lleva su licencia al lado", () => {
  const asked = [...styles.matchAll(/url\("(.+?)\.woff2"\)/g)].map((found) => found[1]);
  expect(asked).toHaveLength(1);
  for (const name of asked) {
    expect(HERE).toContain(`${name}.woff2`);
    expect(HERE).toContain(`${name}-OFL.txt`);
  }
});
