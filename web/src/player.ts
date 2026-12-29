// El reproductor: en qué segundo está la grabación, si avanza y a qué velocidad.

import { type Desk, keyOf } from "./Case";
import { type Recording, onset } from "./recorded";
import { Store } from "./store";
import type { Case } from "./types";

const SPEEDS = [1, 4, 8, 20];

export interface Playing {
  second: number;
  playing: boolean;
  speed: number;
  notes: Desk["notes"];
}

export class Player extends Store<Playing> {
  constructor(
    readonly recording: Recording,
    quiet: boolean, // la persona pidió menos movimiento
  ) {
    super({ ...onset(recording, quiet), speed: 8, notes: {} });
  }

  private go(second: number, playing: boolean) {
    this.show({ second: Math.min(Math.max(0, second), this.recording.length), playing, notes: {} });
  }

  /** La persona movió la línea: se queda ahí, para que pueda mirar. */
  jump = (second: number) => this.go(second, false);

  toggle = () => {
    const { second, playing } = this.shown;
    this.go(!playing && second >= this.recording.length ? 0 : second, !playing);
  };

  faster = () => {
    this.show({ speed: SPEEDS[(SPEEDS.indexOf(this.shown.speed) + 1) % SPEEDS.length]! });
  };

  /** Pasaron estos segundos de verdad. */
  tick(seconds: number) {
    const { second, playing, speed, notes } = this.shown;
    if (!playing) return;
    const next = Math.min(second + seconds * speed, this.recording.length);
    this.show({ second: next, playing: next < this.recording.length, notes });
  }

  /** En la grabación una persona apretó ese botón: se va a ese momento, y se ve qué pasó. */
  again = (_: Case) => this.go(Math.max(this.shown.second, this.recording.moments.again), true);

  close = (one: Case, _: string) => this.show({ playing: false, notes: { [keyOf(one)]: "not_recorded" } });
}
