// Los textos de la página en el idioma elegido, y lo que se arma con ellos.

import type { Lang } from "./types";
import { EN, type Words } from "./words.en";
import { ES } from "./words.es";

export type { Words };
export const WORDS: Record<Lang, Words> = { en: EN, es: ES };

export const range = (count: number) => Array.from({ length: count }, (_, place) => place);

/** Las frases del hub empiezan en minúscula, porque a veces van después del número del pedido. */
export const sentence = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

/** Los segundos entre dos horas. La de ahora es la del hub: la de esta compu puede estar mal. */
export const between = (since: string, now: string) => (Date.parse(now) - Date.parse(since)) / 1000;

/** Un rato, corto: "2:40", "3 h 20 min", "2 días". */
export function howLong(seconds: number, lang: Lang): string {
  const { day, hour, minute } = WORDS[lang].time;
  const whole = Math.max(0, Math.floor(seconds));
  const minutes = Math.floor(whole / 60);
  if (minutes < 60) return `${minutes}:${String(whole % 60).padStart(2, "0")}`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours} ${hour}${minutes % 60 ? ` ${minutes % 60} ${minute}` : ""}`;
  const days = Math.floor(hours / 24);
  return `${days} ${days === 1 ? day[0] : day[1]}`;
}

/** La hora de algo, con el día si no es de hoy. */
export function clock(moment: string, now: string, lang: Lang): string {
  const [then, today] = [new Date(moment), new Date(now)];
  const day = then.toDateString() === today.toDateString() ? {} : { day: "numeric", month: "short" };
  return then.toLocaleString(WORDS[lang].locale, {
    ...(day as Intl.DateTimeFormatOptions),
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  });
}
