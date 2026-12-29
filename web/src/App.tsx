// La página de verdad: el tablero del hub, al día.

import { useEffect, useState, useSyncExternalStore } from "react";
import { Page } from "./Page";
import { http } from "./hub";
import { useLang } from "./lang";
import { Live, follow } from "./live";
import { WORDS } from "./words";

export function App() {
  const [lang, choose] = useLang();
  const [live] = useState(() => new Live(http));
  const { board, silent, busy, notes, said } = useSyncExternalStore(live.subscribe, live.read);
  useEffect(() => follow(live), [live]);
  if (!board)
    return silent === undefined ? null : (
      <header className="head">
        <h1>{WORDS[lang].title.never}</h1>
      </header>
    );
  const desk = { busy, notes, said, again: live.again, close: live.close };
  return <Page board={board} lang={lang} choose={choose} silent={silent} desk={desk} />;
}
