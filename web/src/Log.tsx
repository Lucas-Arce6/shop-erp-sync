// Qué fue pasando, lo último primero.

import { useState } from "react";
import type { Event, Lang } from "./types";
import { WORDS, sentence } from "./words";

const FEW = 8;

export interface LogProps {
  recent: Event[];
  lang: Lang;
  when: (moment: string) => string;
}

export function Log({ recent, lang, when }: LogProps) {
  const words = WORDS[lang].log;
  const [all, setAll] = useState(false);
  return (
    <section>
      <h2>{words.name}</h2>
      {recent.length ? (
        <ol className="log num">
          {recent.slice(0, all ? undefined : FEW).map((event) => (
            <li key={event.id}>
              <time dateTime={event.moment}>{when(event.moment)}</time>
              {event.order === null ? (
                <span>{sentence(event.text[lang])}</span>
              ) : (
                <span>
                  <b>{event.order}</b> {event.text[lang]}
                </span>
              )}
            </li>
          ))}
        </ol>
      ) : (
        <p>{words.none}</p>
      )}
      {recent.length > FEW && (
        <button type="button" className="link" aria-expanded={all} onClick={() => setAll(!all)}>
          {all ? words.less : words.more}
        </button>
      )}
    </section>
  );
}
