// La línea de tiempo de la grabación: cuántas compras esperan en cada momento, y dónde se está.

import { useMemo } from "react";
import type { Player, Playing } from "./player";
import { type Recording, at, waitingOver } from "./recorded";
import type { Lang } from "./types";
import { WORDS, howLong } from "./words";
import { waiting } from "./zones";

const HIGH = 56; // el dibujo se estira a lo ancho: una unidad es un segundo
const TALLEST = 38;

export function Timeline({ player, now, lang }: { player: Player; now: Playing; lang: Lang }) {
  const { recording } = player;
  const { off, on } = recording.moments;
  const words = WORDS[lang].recording;
  const area = useMemo(() => outline(recording), [recording]);
  const place = (second: number) => `${(second / recording.length) * 100}%`;
  const [second, end] = [howLong(now.second, lang), howLong(recording.length, lang)];
  return (
    <div className="time">
      <button
        type="button"
        className="play"
        aria-label={now.playing ? words.pause : words.play}
        onClick={player.toggle}
      >
        <svg viewBox="0 0 20 20" aria-hidden="true">
          <path d={now.playing ? "M4 2h4v16H4zM12 2h4v16h-4z" : "M4 1.5v17L18 10z"} />
        </svg>
      </button>
      <div className="track num">
        <svg viewBox={`0 0 ${recording.length} ${HIGH}`} preserveAspectRatio="none" aria-hidden="true">
          <rect className="cut" x={off} width={on - off} height={HIGH} />
          <path className="queue" d={area} />
        </svg>
        <span className="band" style={{ left: place(off), width: place(on - off) }}>
          {words.band}
        </span>
        <span className="cursor" style={{ left: place(now.second) }} />
        <span>{second}</span>
        <span>{end}</span>
        <input
          type="range"
          min={0}
          max={Math.ceil(recording.length)}
          value={Math.round(now.second)}
          aria-label={words.where}
          aria-valuetext={words.value(second, end, waiting(at(recording, now.second)))}
          onChange={(event) => player.jump(Number(event.target.value))}
        />
      </div>
      <button type="button" className="speed num" aria-label={words.speed(now.speed)} onClick={player.faster}>
        ×{now.speed}
      </button>
    </div>
  );
}

/** Una escalera: sube con cada compra que espera, y baja con cada una que entra. */
function outline(recording: Recording): string {
  const steps = waitingOver(recording);
  const most = Math.max(1, ...steps.map(([, count]) => count));
  const stairs = steps.map(([second, count]) => `H${second}V${HIGH - (count / most) * TALLEST}`);
  return `M0 ${HIGH}${stairs.join("")}H${recording.length}V${HIGH}Z`;
}
