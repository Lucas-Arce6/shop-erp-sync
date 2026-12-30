// La página entera, a partir de un tablero. La usan la de verdad y la demo.

import { type ReactNode, useMemo } from "react";
import { Cases, type Desk, idle } from "./Case";
import { Log } from "./Log";
import { Pass } from "./Pass";
import type { Board, Lang } from "./types";
import { WORDS, clock } from "./words";
import { headline } from "./zones";

export interface PageProps {
  board: Board;
  lang: Lang;
  choose: (lang: Lang) => void;
  silent?: number | undefined; // hace cuántos segundos que el hub no contesta
  still?: boolean;
  when?: (moment: string) => string; // cómo se escribe una hora
  timeline?: ReactNode;
  desk?: Desk; // quién recibe lo que decide la persona
  title?: string | undefined; // en lugar de lo que diría el tablero
  foot?: string; // en lugar del último control
  code?: string; // dónde está el código, para quien llega por un link
}

export function Page({ board, lang, choose, silent, still, when, timeline, desk = idle, ...said }: PageProps) {
  const words = WORDS[lang];
  const found = headline(board, lang, silent);
  const title = said.title ? { kind: "said", text: said.title, rest: [] } : found;
  const time = when ?? ((moment: string) => clock(moment, board.now, lang));
  // Para quien escucha la página: se lee cuando pasa algo, y no cada segundo que pasa.
  const heard = useMemo(() => title.text, [title.kind, lang]);
  return (
    <>
      <div className="bar">
        <b>{words.project}</b>
        <span className="links">
          {said.code && (
            <a className="link" href={said.code}>
              {words.code}
            </a>
          )}
          <button type="button" className="link" onClick={() => choose(lang === "es" ? "en" : "es")}>
            {words.other}
          </button>
        </span>
      </div>
      <header className="head">
        <h1 className="num">{title.text}</h1>
        <p className="heard" role="status">
          {heard}
        </p>
        {title.rest.length > 0 && (
          <ul className="alerts">
            {title.rest.map((text) => (
              <li key={text}>{text}</li>
            ))}
          </ul>
        )}
      </header>
      <main className="wrap">
        <Pass board={board} lang={lang} silent={silent} still={still ?? false}>
          {timeline}
        </Pass>
        <div className="under">
          <div className="cases">
            <Cases board={board} lang={lang} desk={desk} off={silent !== undefined} />
          </div>
          <Log recent={board.recent} lang={lang} when={time} />
        </div>
        <p className="foot">
          {said.foot ??
            (board.last_check &&
              `${words.check(time(board.last_check.made))} ${board.last_check.text[lang]}`)}
        </p>
      </main>
    </>
  );
}
