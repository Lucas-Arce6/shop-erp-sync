// Lo que necesita una persona: qué pasó, y las dos cosas que se pueden hacer.

import { type RefObject, useId, useLayoutEffect, useRef, useState } from "react";
import type { Board, Case, Lang } from "./types";
import { WORDS, sentence } from "./words";

/** En qué quedó lo que se pidió con un caso que sigue abierto. */
export type Note = "asked" | "same" | "failed" | "reason" | "not_recorded";
/** Cómo terminó uno que ya no está. */
export type What = "solved" | "closed" | "gone";

/** Quién recibe lo que decide la persona: el hub, o la grabación. */
export interface Desk {
  busy: string | null; // el caso que se está mandando
  notes: Partial<Record<string, Note>>;
  said: { what: What; one: Case } | null;
  again(one: Case): void;
  close(one: Case, note: string): void;
}

export const idle: Desk = { busy: null, notes: {}, said: null, again() {}, close() {} };

export const keyOf = (one: Case) =>
  one.order === null ? `product ${one.product}` : `order ${one.order}`;

const LONGEST = 500; // letras: lo que acepta el hub

export interface CasesProps {
  board: Board;
  lang: Lang;
  desk: Desk;
  off: boolean; // el hub no contesta: lo que se apriete no llega a nadie
}

export function Cases({ board, lang, desk, off }: CasesProps) {
  const words = WORDS[lang].case;
  const { said } = desk;
  const line = useRef<HTMLParagraphElement>(null);
  const lost = useRef(false); // se fue una tarjeta con el foco adentro
  useLayoutEffect(() => {
    if (lost.current) line.current?.focus({ preventScroll: true });
    lost.current = false;
  });
  return (
    <>
      {said && (
        // Cómo terminó. Si la tarjeta que se fue tenía el foco, pasa acá, para no perder el lugar.
        <p key={said.what + keyOf(said.one)} className="said" ref={line} tabIndex={-1} role="status">
          {words.said[said.what](nameOf(said.one, lang))}
        </p>
      )}
      {board.cases.map((one) => (
        <CaseCard key={keyOf(one)} one={one} lang={lang} desk={desk} off={off} lost={lost} />
      ))}
      {!board.cases.length && (
        <section className="calm">
          <h2>{words.none}</h2>
          <p>{words.noneMore}</p>
        </section>
      )}
    </>
  );
}

const nameOf = (one: Case, lang: Lang) => {
  const words = WORDS[lang].case;
  return one.order === null ? words.product(one.product ?? "") : words.order(one.order);
};

interface CardProps extends Omit<CasesProps, "board"> {
  one: Case;
  lost: RefObject<boolean>;
}

function CaseCard({ one, lang, desk, off, lost }: CardProps) {
  const words = WORDS[lang].case;
  const [closing, setClosing] = useState<boolean>(); // sin definir hasta que se toca
  const [how, setHow] = useState("");
  const field = useId();
  const card = useRef<HTMLElement>(null);
  useLayoutEffect(() => {
    const box = card.current;
    return () => {
      if (box?.contains(document.activeElement)) lost.current = true;
    };
  }, [lost]);
  const note = desk.notes[keyOf(one)];
  const busy = off || desk.busy !== null; // se manda de a una cosa por vez
  // No se usa `disabled`: le saca el foco al botón, y quien usa el teclado pierde el lugar.
  const press = (work: () => void) => ({ "aria-disabled": busy || undefined, onClick: () => busy || work() });
  return (
    <section className="case" ref={card}>
      <h2>{words.needs(nameOf(one, lang))}</h2>
      <p>{sentence(one.text[lang])}</p>
      {closing ? (
        <form
          onSubmit={(event) => {
            event.preventDefault();
            if (!busy) desk.close(one, how);
          }}
        >
          <label htmlFor={field}>{words.how}</label>
          <input
            id={field}
            value={how}
            maxLength={LONGEST}
            autoComplete="off"
            autoFocus
            aria-invalid={note === "reason"}
            onChange={(event) => setHow(event.target.value)}
          />
          <div className="actions">
            <button type="submit" aria-disabled={busy || undefined}>
              {words.done}
            </button>
            <button type="button" {...press(() => setClosing(false))}>
              {words.back}
            </button>
          </div>
        </form>
      ) : (
        <div className="actions">
          {one.again && (
            <button type="button" {...press(() => desk.again(one))}>
              {words.again}
            </button>
          )}
          <button
            type="button"
            autoFocus={closing === false} // al volver, el foco queda donde estaba
            {...press(() => setClosing(true))}
          >
            {words.close}
          </button>
        </div>
      )}
      <p className="note" role="status">
        {note && words.note[note]}
      </p>
    </section>
  );
}
