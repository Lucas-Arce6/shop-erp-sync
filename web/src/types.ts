// Lo que la página usa de lo que contesta `/api/board` (ver hub/screen.py). La demo guarda justo esto.

export type Lang = "es" | "en";
export type Both = Record<Lang, string>;
export type System = "shop" | "warehouse";
export type State =
  | "new"
  | "waiting_payment"
  | "loaded"
  | "shipped"
  | "cancelled"
  | "nothing"
  | "by_hand";

/** Un pedido de la tienda. `item` es el código de lo primero que se compró. */
export interface Order {
  order: number;
  state: State;
  item: string | null;
  sale: string | null; // cómo se llama en el depósito
  shop_status: string | null;
  noted: string | null; // cuándo avisó la tienda; `null` si lo encontró el repaso
}

export interface Waiting {
  order: number;
  state: State;
  item: string | null;
  since: string;
  tries: number; // cuántas veces seguidas falló
}

/** Algo que espera a una persona: un pedido o un producto. */
export interface Case {
  order: number | null;
  product: string | null;
  state: State | null;
  item: string | null;
  reason: string;
  again: boolean; // si se puede pedir que lo pruebe de nuevo
  text: Both;
}

export interface Event {
  id: number;
  moment: string;
  order: number | null;
  what: string;
  text: Both;
}

export interface Board {
  now: string;
  down: Partial<Record<System, { since: string }>>;
  last_check: { made: string; text: Both } | null;
  counts: Partial<Record<State, number>>;
  waiting: Waiting[];
  cases: Case[];
  orders: Order[];
  recent: Event[];
  alerts: { what: string; text: Both }[];
}
