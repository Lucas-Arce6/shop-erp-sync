// En qué idioma está la página: el que pide la dirección, el que se eligió la última vez o el del navegador.

import { useCallback, useEffect, useState } from "react";
import type { Lang } from "./types";
import { WORDS } from "./words";

const KEY = "shop-erp-sync-lang";

/** `asked` es lo que va después del "?" en la dirección: así se comparte un link en castellano. */
export function pickLang(asked: string, saved: string | null, browser: string): Lang {
  const choice = new URLSearchParams(asked).get("lang") || saved || browser;
  return choice.toLowerCase().startsWith("es") ? "es" : "en";
}

function remember(lang: Lang) {
  try {
    localStorage.setItem(KEY, lang);
  } catch {
    // no se recuerda, pero anda igual
  }
}

/** Con qué idioma arranca. Si lo pidió la dirección se anota. */
export function firstLang(): Lang {
  let saved = null;
  try {
    saved = localStorage.getItem(KEY);
  } catch {
    // sin memoria en el navegador, se elige por su idioma
  }
  const lang = pickLang(location.search, saved, navigator.language);
  if (new URLSearchParams(location.search).get("lang")) remember(lang);
  return lang;
}

export function useLang(): [Lang, (lang: Lang) => void] {
  const [lang, setLang] = useState(firstLang);
  useEffect(() => {
    document.documentElement.lang = lang;
    document.title = WORDS[lang].tab;
  }, [lang]);
  const choose = useCallback((next: Lang) => {
    setLang(next);
    remember(next);
    // Si quedara "?lang=es" en la dirección, al recargar volvería a ese idioma.
    const address = new URL(location.href);
    address.searchParams.delete("lang");
    history.replaceState(history.state, "", address);
  }, []);
  // En la demo publicada, el botón del idioma está en la barra del portfolio.
  useEffect(() => {
    const fromBar = (event: Event) => choose((event as CustomEvent<Lang>).detail);
    addEventListener("demo:lang", fromBar);
    return () => removeEventListener("demo:lang", fromBar);
  }, [choose]);
  return [lang, choose];
}
