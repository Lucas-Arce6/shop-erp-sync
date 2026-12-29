// Algo que cambia, y avisa a la página cada vez (es lo que pide `useSyncExternalStore`).

export class Store<Shown extends object> {
  private listeners = new Set<() => void>();

  constructor(protected shown: Shown) {}

  subscribe = (listener: () => void) => {
    this.listeners.add(listener);
    return () => void this.listeners.delete(listener);
  };

  read = () => this.shown;

  protected show(changes: Partial<Shown>) {
    this.shown = { ...this.shown, ...changes };
    for (const listener of this.listeners) listener();
  }
}
