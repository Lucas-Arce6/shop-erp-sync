// La demo: la misma página, con una grabación en lugar del hub.

import { useEffect, useState, useSyncExternalStore } from "react";
import { Page } from "./Page";
import { Timeline } from "./Timeline";
import { useLang } from "./lang";
import { Player } from "./player";
import { at, demo, secondOf } from "./recorded";
import type { Lang } from "./types";
import { WORDS, howLong } from "./words";

const CODE = "https://github.com/Lucas-Arce6/shop-erp-sync";
const EVERY = 100; // milisegundos entre un dibujo y el otro

export function DemoPage({ player, lang, choose }: { player: Player; lang: Lang; choose: (lang: Lang) => void }) {
  const now = useSyncExternalStore(player.subscribe, player.read, player.read);
  const { recording } = player;
  const words = WORDS[lang].recording;
  const { orders, loaded, cancelled } = recording.count;
  const { on, off } = recording.moments;
  const board = at(recording, now.second);
  // Las dos puntas las cuenta la grabación, y lo del medio, el tablero.
  const title = !board.orders.length
    ? words.start(orders, Math.round((on - off) / 60))
    : now.second >= recording.length
      ? words.end(orders, loaded, cancelled)
      : undefined;
  useEffect(() => {
    if (!now.playing) return;
    let last = performance.now();
    const timer = setInterval(() => {
      const time = performance.now();
      if (!document.hidden) player.tick(Math.min(time - last, 5 * EVERY) / 1000); // tapada, espera
      last = time;
    }, EVERY);
    return () => clearInterval(timer);
  }, [player, now.playing]);
  return (
    <Page
      board={board}
      lang={lang}
      choose={choose}
      still={!now.playing}
      when={(moment) => howLong(secondOf(recording, moment), lang)}
      title={title}
      desk={{ busy: null, notes: now.notes, said: null, again: player.again, close: player.close }}
      timeline={<Timeline player={player} now={now} lang={lang} />}
      code={CODE}
      foot={words.foot(
        new Date(recording.began).toLocaleDateString(WORDS[lang].locale, { dateStyle: "long", timeZone: "UTC" }),
      )}
    />
  );
}

export function App() {
  const [lang, choose] = useLang();
  const [player] = useState(() => new Player(demo, matchMedia("(prefers-reduced-motion: reduce)").matches));
  return <DemoPage player={player} lang={lang} choose={choose} />;
}
