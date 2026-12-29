import { defineConfig } from "vitest/config";

// La página de verdad vive en la raíz del hub, que es quien la entrega. La demo tiene que andar en
// cualquier carpeta de cualquier servidor de archivos.
export default defineConfig(({ mode }) => ({
  base: mode === "demo" ? "./" : "/",
  build: { assetsInlineLimit: 0 }, // cada archivo aparte: el hub no deja que la página use otra cosa
  test: { css: true }, // sin esto Vitest vacía los estilos, y un test los lee
  server: {
    fs: { allow: [".."] }, // los dibujos de los productos son los de la tienda
    // `npm run dev` es para tocar la página: le pide los datos al hub, que corre aparte.
    proxy: { "/api": { target: "http://127.0.0.1:8090", changeOrigin: true } },
  },
}));
