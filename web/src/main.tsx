import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "./styles.css";

// Una sola página con dos orígenes: el hub, o la grabación. Al armarla queda adentro solo la elegida.
const { App } = await (import.meta.env.MODE === "demo" ? import("./Demo") : import("./App"));

createRoot(document.getElementById("root") as HTMLElement).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
