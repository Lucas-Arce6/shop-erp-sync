import { readFileSync } from "node:fs";
import { defineConfig, type Plugin } from "vitest/config";

const SITE = "https://lucas-arce6.github.io/shop-erp-sync/"; // donde la publica GitHub Pages

/** Lo que se ve al compartir el link de la demo: el título, la descripción y una foto. */
function shareCard() {
  return {
    name: "share-card",
    apply: "build",
    transformIndexHtml: (html: string) => {
      const title = /<title>(.+)<\/title>/.exec(html)![1]!;
      const description = /<meta name="description" content="([^"]+)"/.exec(html)![1]!;
      const card = {
        "og:type": "website",
        "og:url": SITE,
        "og:title": title,
        "og:description": description,
        "og:image": `${SITE}preview.png`,
        "twitter:card": "summary_large_image",
      };
      return Object.entries(card).map(([name, content]) => ({
        tag: "meta",
        attrs: { [name.startsWith("og:") ? "property" : "name"]: name, content },
        injectTo: "head" as const,
      }));
    },
    generateBundle() {
      const source = readFileSync("../docs/media/preview.png");
      this.emitFile({ type: "asset", fileName: "preview.png", source });
    },
  } satisfies Plugin;
}

/** La barra de arriba: la publica el portfolio (Lucas-Arce6.github.io) en el mismo dominio que la demo.
 *  Si el archivo no está, la demo anda igual, con su propio botón de idioma. */
function portfolioFrame() {
  return {
    name: "portfolio-frame",
    apply: "build",
    transformIndexHtml: () => [
      {
        tag: "script",
        attrs: { src: "/frame.js", "data-project": "shop-erp-sync" },
        injectTo: "body-prepend" as const,
      },
    ],
  } satisfies Plugin;
}

// La página de verdad vive en la raíz del hub, que es quien la entrega. La demo tiene que andar en
// cualquier carpeta de cualquier servidor de archivos.
export default defineConfig(({ mode }) => ({
  base: mode === "demo" ? "./" : "/",
  plugins: mode === "demo" ? [shareCard(), portfolioFrame()] : [],
  build: { assetsInlineLimit: 0 }, // cada archivo aparte: el hub no deja que la página use otra cosa
  test: { css: true }, // sin esto Vitest vacía los estilos, y un test los lee
  server: {
    fs: { allow: [".."] }, // los dibujos de los productos son los de la tienda
    // `npm run dev` es para tocar la página: le pide los datos al hub, que corre aparte.
    proxy: { "/api": { target: "http://127.0.0.1:8090", changeOrigin: true } },
  },
}));
