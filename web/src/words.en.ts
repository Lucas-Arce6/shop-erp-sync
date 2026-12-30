// What the page says, in English. What happened to each order is written by the hub (hub/words_en.py).

const many = (count: number, one: string, more: string) => `${count} ${count === 1 ? one : more}`;

export const EN = {
  locale: "en-GB",
  project: "Keeping a shop and its warehouse in agreement",
  other: "Español",
  code: "Code",
  tab: "Shop and warehouse in agreement",
  shop: {
    name: "Shop",
    count: (count: number) => many(count, "purchase", "purchases"),
    last: (order: number) => `Purchase ${order}`,
    ago: (time: string) => `${time} ago`,
    none: "Nobody has bought anything yet.",
  },
  middle: {
    name: "The connector",
    count: (count: number) => (count ? `${count} waiting, in order` : "Nobody is waiting"),
    none: "Purchases come through here and move on in seconds.",
    off: "Stopped",
  },
  warehouse: {
    name: "Warehouse",
    count: (count: number) => many(count, "order loaded", "orders loaded"),
    none: "Nothing has reached the warehouse yet.",
  },
  off: (time: string) => `Down for ${time}`,
  more: (count: number) => `and ${count} more`,
  ticket: {
    failed: "failed",
    person: "needs a person",
    shipped: "shipped",
    cancelled: "cancelled",
    unpaid: "not paid",
    by_hand: "solved by hand",
  },
  order: (order: number) => `Order ${order}`,
  title: {
    never: "The hub does not answer. start.py turns it on.",
    silent: (time: string) => `The hub has not answered for ${time}. This is the last thing it said.`,
    warehouse: (time: string, waiting: number) => {
      const wait =
        waiting === 1
          ? "One purchase is written down, waiting."
          : `${waiting} purchases are written down, waiting.`;
      return `The warehouse has been down for ${time}. ${waiting ? wait : "The shop keeps selling."}`;
    },
    shop: (time: string) =>
      `The shop has been down for ${time}. When it is back, work goes on from where it was.`,
    both: (time: string) =>
      `Both the shop and the warehouse have been down for ${time}. When they are back, work goes on from where it was.`,
    behind: (count: number) => `Catching up, in order: ${many(count, "purchase", "purchases")} to go.`,
    person: (orders: number, products: number) => {
      const [one, more] = products ? (orders ? ["", "things"] : ["product", "products"]) : ["order", "orders"];
      const count = orders + products;
      return `Up to date. ${count === 1 ? `One ${one} needs` : `${count} ${more} need`} a person.`;
    },
    good: "All good. Every purchase reaches the warehouse on its own.",
    empty: "All set. Buy something in the shop and watch it arrive.",
  },
  case: {
    order: (order: number) => `Order ${order}`,
    product: (code: string) => `Product ${code}`,
    needs: (name: string) => `${name} needs a person`,
    none: "Nothing needs a person",
    noneMore: "Anything that cannot be sorted out automatically shows up here in red. The rest carry on.",
    again: "Try again",
    close: "I solved it by hand",
    how: "How did you solve it?",
    done: "Close the case",
    back: "Go back",
    note: {
      asked: "Trying it again. This takes a few seconds, or until everything is back.",
      same: "It was tried again and nothing changed.",
      failed: "That did not go through. Press it again.",
      reason: "Say what you did, even in two words. It stays in the history.",
      not_recorded: "This is a recording, and in it nobody pressed this.",
    },
    said: {
      solved: (name: string) => `${name} is solved.`,
      closed: (name: string) => `${name} is closed.`,
      gone: (name: string) => `${name} was already solved.`,
    },
  },
  log: {
    name: "What happened",
    none: "Nothing yet. Each step of each order is written down here.",
    more: "Show more",
    less: "Show less",
  },
  recording: {
    play: "Play",
    pause: "Pause",
    speed: (times: number) => `Speed: ×${times}`,
    where: "Moment of the recording",
    value: (now: string, end: string, waiting: number) => `${now} of ${end}, ${waiting} waiting`,
    band: "Warehouse down",
    start: (orders: number, minutes: number) =>
      `This is a recording: ${orders} purchases and a ${minutes}-minute outage.`,
    end: (orders: number, loaded: number, cancelled: number) =>
      `${orders} purchases: ${loaded} in the warehouse and ${cancelled} cancelled. None lost, none duplicated.`,
    foot: (date: string) =>
      `By Lucas Arce. Recording of a real outage, made on my computer on ${date} with WooCommerce and Odoo. The company and its customers are made up.`,
  },
  check: (time: string) => `Last check, ${time}.`,
  time: { day: ["day", "days"], hour: "h", minute: "min" },
};

export type Words = typeof EN;
