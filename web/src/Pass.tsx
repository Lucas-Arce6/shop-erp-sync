// El pase: tres zonas, y cada compra es una ficha que va de la tienda al depósito.

import { type ReactNode, type RefObject, useLayoutEffect, useRef } from "react";
import { pictureOf } from "./pictures";
import type { Board, Lang } from "./types";
import { WORDS, type Words, between, howLong } from "./words";
import { type Place, type Ticket, bought, loaded, stopped, waiting, zones } from "./zones";

export interface PassProps {
  board: Board;
  lang: Lang;
  silent?: number | undefined;
  still?: boolean; // que las fichas aparezcan en su lugar, sin viajar
  children?: ReactNode; // lo que va abajo, en el mismo panel
}

const TRIP: KeyframeAnimationOptions = { duration: 520, easing: "cubic-bezier(.2,.8,.2,1)" };

export function Pass({ board, lang, silent, still = false, children }: PassProps) {
  const words = WORDS[lang];
  const { shop, middle, warehouse, last } = zones(board);
  const pass = useRef<HTMLDivElement>(null);
  const places = [shop, middle, warehouse].map((zone) => zone.tickets.map((one) => one.order).join());
  useTrips(pass, places.join("/"), still);

  const off = (cut?: { since: string }) => cut && words.off(howLong(between(cut.since, board.now), lang));
  const halted = silent !== undefined || stopped(board) !== undefined;
  const queue = waiting(board);
  return (
    <div className="panel">
      <div className="pass" ref={pass}>
        <section className={`zone shop${board.down.shop ? " off" : ""}`}>
          <h2>{words.shop.name}</h2>
          <p className="num">{off(board.down.shop) ?? words.shop.count(bought(board))}</p>
          {last ? (
            <div className="last num">
              <img src={pictureOf(last.item)} alt="" width="132" height="132" />
              <b>{words.shop.last(last.order)}</b>
              {last.noted && (
                <span>{words.shop.ago(howLong(between(last.noted, board.now), lang))}</span>
              )}
            </div>
          ) : (
            <p className="empty">{words.shop.none}</p>
          )}
          <Tickets place="shop" words={words} {...shop} />
        </section>
        <section className={`zone middle${halted ? " off" : ""}`}>
          <h2>{words.middle.name}</h2>
          <p className="num">{halted ? words.middle.off : words.middle.count(queue)}</p>
          {middle.tickets.length === 0 && !halted && <p className="empty">{words.middle.none}</p>}
          <Tickets place="middle" words={words} {...middle} />
        </section>
        <section className={`zone warehouse${board.down.warehouse ? " off" : ""}`}>
          <h2>{words.warehouse.name}</h2>
          <p className="num">{off(board.down.warehouse) ?? words.warehouse.count(loaded(board))}</p>
          {loaded(board) === 0 && <p className="empty">{words.warehouse.none}</p>}
          <Tickets place="warehouse" words={words} {...warehouse} />
        </section>
      </div>
      {children}
    </div>
  );
}

interface TicketsProps {
  place: Place;
  words: Words;
  tickets: Ticket[];
  more: number;
}

function Tickets({ place, words, tickets, more }: TicketsProps) {
  if (!tickets.length) return null;
  return (
    <>
      <ul className="tickets num">
        {tickets.map((one) => {
          const said = label(one, words);
          const style = one.person ? " person" : place === "shop" ? " gone" : "";
          return (
            <li key={one.order} className={`ticket${style}`} data-order={one.order} data-place={place}>
              <img src={pictureOf(one.item)} alt="" width="84" height="84" />
              {one.sale ? (
                <span title={words.order(one.order)}>
                  <span className="heard">{words.order(one.order)}: </span>
                  {one.sale}
                </span>
              ) : (
                <span>{one.order}</span>
              )}
              {said && <small>{said}</small>}
            </li>
          );
        })}
      </ul>
      {more > 0 && <p className="more num">{words.more(more)}</p>}
    </>
  );
}

function label({ state, person, called_off, failed }: Ticket, { ticket }: Words): string {
  if (person) return ticket.person;
  if (failed) return ticket.failed;
  if (state === "shipped") return ticket.shipped;
  if (state === "by_hand") return ticket.by_hand;
  if (state === "cancelled" || (state === "nothing" && called_off)) return ticket.cancelled;
  return state === "nothing" || state === "waiting_payment" ? ticket.unpaid : "";
}

interface Spot {
  x: number;
  y: number;
  place: string | undefined;
}

/** Cuando una ficha cambia de lugar, viaja: arranca dibujada donde estaba y va hasta donde está. Una compra
 * nueva sale de la tienda, aunque el tablero ya la traiga en el depósito.
 *
 * Las posiciones son las del dibujo en reposo (`offsetLeft`), así una ficha en pleno viaje no confunde a
 * la cuenta siguiente. En el depósito viaja solo la que llega: que se corran todas no dice nada. */
function useTrips(pass: RefObject<HTMLDivElement | null>, places: string, still: boolean) {
  const before = useRef<{ width: number; spots: Map<string, Spot> }>(null);
  useLayoutEffect(() => {
    const box = pass.current;
    if (!box) return;
    const quiet = still || matchMedia("(prefers-reduced-motion: reduce)").matches;
    const spots = new Map<string, Spot>();
    const old = before.current;
    const newest = Math.max(0, ...(old ? [...old.spots.keys()].map(Number) : []));
    const door = box.querySelector<HTMLElement>(".last");
    for (const ticket of box.querySelectorAll<HTMLElement>("[data-order]")) {
      const { order, place } = ticket.dataset;
      const spot = { x: ticket.offsetLeft, y: ticket.offsetTop, place };
      spots.set(order!, spot);
      const bought = old && door && Number(order) > newest;
      const from = bought
        ? { x: door.offsetLeft, y: door.offsetTop, place: "shop" }
        : old?.spots.get(order!);
      if (quiet || !from || old?.width !== box.clientWidth) continue;
      const [x, y] = [from.x - spot.x, from.y - spot.y];
      if ((from.place === place && place !== "middle") || Math.abs(x) + Math.abs(y) < 40) continue;
      ticket.animate([{ transform: `translate(${x}px, ${y}px)` }, { transform: "none" }], TRIP);
    }
    before.current = { width: box.clientWidth, spots };
  }, [pass, places, still]);
}
