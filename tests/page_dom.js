// A hand-written DOM stand-in and driver for the served page's inline scripts, in Node built-ins
// only. It reads one JSON payload from stdin: {origin, hash, tree, scripts, routes, steps}. It
// builds the stand-in from tree, runs each script in one vm context, runs steps, and prints one
// JSON line.
// Only what the page uses is stood in; any other selector throws, so a page change fails a test.
"use strict";
const vm = require("vm");

const ATTRS = Symbol("attrs");
const LISTENERS = Symbol("listeners");
let focused = null;
const scrolled = [];

class Text {
  constructor(data) {
    this.data = data;
    this.parentElement = null;
  }
  get textContent() {
    return this.data;
  }
}

function detach(node) {
  const parent = node.parentElement;
  if (parent !== null) {
    parent.childNodes.splice(parent.childNodes.indexOf(node), 1);
    node.parentElement = null;
  }
}

function adopt(parent, node) {
  const child = typeof node === "string" ? new Text(node) : node;
  detach(child);
  child.parentElement = parent;
  return child;
}

function camelToKebab(key) {
  return "data-" + key.replace(/[A-Z]/g, (c) => "-" + c.toLowerCase());
}

class Element {
  constructor(tag, attrs) {
    this.tagName = tag.toUpperCase();
    this[ATTRS] = new Map(Object.entries(attrs || {}));
    this[LISTENERS] = [];
    this.childNodes = [];
    this.parentElement = null;
    this._value = this[ATTRS].get("value") ?? "";
    this.dataset = new Proxy({}, {
      get: (_, key) => (typeof key === "string" ? this[ATTRS].get(camelToKebab(key)) : undefined),
      set: (_, key, value) => {
        this[ATTRS].set(camelToKebab(key), String(value));
        return true;
      },
      deleteProperty: (_, key) => {
        this[ATTRS].delete(camelToKebab(key));
        return true;
      },
    });
  }
  getAttribute(name) {
    return this[ATTRS].has(name) ? this[ATTRS].get(name) : null;
  }
  setAttribute(name, value) {
    this[ATTRS].set(name, String(value));
  }
  removeAttribute(name) {
    this[ATTRS].delete(name);
  }
  toggleAttribute(name, force) {
    const on = force === undefined ? !this[ATTRS].has(name) : Boolean(force);
    if (on) {
      this[ATTRS].set(name, "");
    } else {
      this[ATTRS].delete(name);
    }
    return on;
  }
  focus() {
    focused = this;
  }
  scrollIntoView() {
    scrolled.push(this.id);
  }
  get id() {
    return this[ATTRS].get("id") ?? "";
  }
  get type() {
    return this[ATTRS].get("type") ?? "";
  }
  set type(value) {
    this[ATTRS].set("type", String(value));
  }
  get content() {
    return this[ATTRS].get("content") ?? "";
  }
  get value() {
    return this._value;
  }
  set value(value) {
    this._value = String(value);
  }
  get disabled() {
    return this[ATTRS].has("disabled");
  }
  set disabled(value) {
    if (value) {
      this[ATTRS].set("disabled", "");
    } else {
      this[ATTRS].delete("disabled");
    }
  }
  get textContent() {
    return this.childNodes.map((n) => n.textContent).join("");
  }
  set textContent(value) {
    this.replaceChildren(String(value));
  }
  get children() {
    return this.childNodes.filter((n) => n instanceof Element);
  }
  get cells() {
    return this.children.filter((n) => n.tagName === "TD" || n.tagName === "TH");
  }
  get nextElementSibling() {
    const parent = this.parentElement;
    if (parent === null) {
      return null;
    }
    const siblings = parent.childNodes;
    for (let i = siblings.indexOf(this) + 1; i < siblings.length; i++) {
      if (siblings[i] instanceof Element) {
        return siblings[i];
      }
    }
    return null;
  }
  append(...nodes) {
    for (const node of nodes) {
      this.childNodes.push(adopt(this, node));
    }
  }
  after(node) {
    const parent = this.parentElement;
    const child = adopt(parent, node);
    parent.childNodes.splice(parent.childNodes.indexOf(this) + 1, 0, child);
  }
  remove() {
    detach(this);
  }
  replaceChildren(...nodes) {
    for (const child of this.childNodes) {
      child.parentElement = null;
    }
    this.childNodes = [];
    this.append(...nodes.filter((n) => n !== ""));
  }
  addEventListener(type, fn) {
    this[LISTENERS].push({ type, fn });
  }
  querySelector(sel) {
    return select(this, sel)[0] ?? null;
  }
  querySelectorAll(sel) {
    return select(this, sel);
  }
}

// Selectors: a descendant chain of compounds tag? #id? ([attr] | [attr="v"] | [attr=v])*.
const COMPOUND = /^([a-z][a-z0-9]*)?(?:#([\w-]+))?((?:\[[\w-]+(?:=(?:"[^"]*"|'[^']*'|[\w-]+))?\])*)$/;
const ATTR = /\[([\w-]+)(?:=(?:"([^"]*)"|'([^']*)'|([\w-]+)))?\]/g;

function parseSelector(sel) {
  const parts = sel.trim().split(/\s+/);
  return parts.map((part) => {
    const m = COMPOUND.exec(part);
    if (m === null || part === "") {
      throw new Error("page stand-in: unsupported selector: " + sel);
    }
    const attrs = [...(m[3] || "").matchAll(ATTR)].map((a) => [a[1], a[2] ?? a[3] ?? a[4]]);
    return { tag: m[1], id: m[2], attrs };
  });
}

function matches(el, c) {
  if (c.tag !== undefined && el.tagName !== c.tag.toUpperCase()) {
    return false;
  }
  if (c.id !== undefined && el.getAttribute("id") !== c.id) {
    return false;
  }
  return c.attrs.every(([name, value]) =>
    value === undefined ? el.getAttribute(name) !== null : el.getAttribute(name) === value);
}

function descendants(root) {
  const out = [];
  const walk = (node) => {
    for (const child of node.children) {
      out.push(child);
      walk(child);
    }
  };
  walk(root);
  return out;
}

function select(root, sel) {
  const chain = parseSelector(sel);
  const last = chain[chain.length - 1];
  return descendants(root).filter((el) => {
    if (!matches(el, last)) {
      return false;
    }
    let i = chain.length - 2;
    for (let up = el.parentElement; i >= 0 && up !== null; up = up.parentElement) {
      if (matches(up, chain[i])) {
        i--;
      }
    }
    return i < 0;
  });
}

function build(node) {
  if (typeof node === "string") {
    return new Text(node);
  }
  const el = new Element(node.tag, node.attrs);
  el.append(...node.children.map(build));
  return el;
}

async function main() {
  const chunks = [];
  for await (const chunk of process.stdin) {
    chunks.push(chunk);
  }
  const payload = JSON.parse(Buffer.concat(chunks).toString("utf8"));
  const origin = payload.origin;
  const root = build(payload.tree);
  const errors = [];
  const calls = [];
  const pending = [];
  const unrouted = [];
  const location = { origin, hash: payload.hash ?? "" };
  const replaced = [];
  const pushed = [];
  const history = {
    replaceState: (state, title, url) => {
      replaced.push(String(url));
      location.hash = String(url);
    },
    pushState: (state, title, url) => {
      pushed.push(String(url));
      location.hash = String(url);
    },
  };
  const windowListeners = [];
  const scalar = [];
  const routes = new Map(Object.entries(payload.routes));
  let result = null;
  process.on("unhandledRejection", (e) => errors.push("unhandled rejection: " + String(e)));

  const loaded = [];
  const document = {
    getElementById: (id) => descendants(root).find((el) => el.getAttribute("id") === id) ?? null,
    querySelector: (sel) => root.querySelector(sel),
    querySelectorAll: (sel) => root.querySelectorAll(sel),
    createElement: (tag) => new Element(tag, {}),
    addEventListener: (type, fn) => loaded.push({ type, fn }),
    get activeElement() {
      return focused;
    },
  };

  class PageRequest extends Request {
    constructor(input, init) {
      super(new URL(String(input), origin), init);
    }
  }

  function fetch(request) {
    const url = new URL(request.url);
    const path = url.pathname + url.search;
    const call = {
      method: request.method,
      path,
      token: request.headers.get("x-portdeck-token"),
      request: request.headers.get("x-portdeck-request"),
      contentType: request.headers.get("content-type"),
      body: null,
    };
    calls.push(call);
    if (request.body !== null) {
      pending.push(request.text().then((text) => {
        call.body = text;
      }));
    }
    const key = request.method + " " + path;
    const entries = routes.get(key);
    if (entries === undefined) {
      unrouted.push(key);
      return Promise.reject(new TypeError("Failed to fetch"));
    }
    const [status, body, headers] = entries.length > 1 ? entries.shift() : entries[0];
    if (request.redirect === "manual" && status >= 300 && status < 400) {
      return Promise.resolve({ type: "opaqueredirect", status: 0, headers: new Headers() });
    }
    const text = typeof body === "string" ? body : JSON.stringify(body);
    return Promise.resolve(new Response(text, { status, headers: headers ?? {} }));
  }

  // The virtual clock: timers live only in this context and fire only through tick(ms).
  let now = 0;
  let nextTimer = 1;
  const timers = new Map();
  function setTimeout(fn, ms, ...args) {
    const id = nextTimer++;
    timers.set(id, { at: now + Math.max(0, Number(ms) || 0), fn, args });
    return id;
  }
  function clearTimeout(id) {
    timers.delete(id);
  }

  async function settle() {
    for (let i = 0; i < 20; i++) {
      await new Promise((resolve) => setImmediate(resolve));
    }
  }

  async function tick(ms) {
    const until = now + ms;
    for (;;) {
      let due = null;
      for (const [id, t] of timers) {
        if (t.at <= until && (due === null || t.at < timers.get(due).at)) {
          due = id;
        }
      }
      if (due === null) {
        break;
      }
      const t = timers.get(due);
      timers.delete(due);
      now = t.at;
      t.fn(...t.args);
      await settle();
    }
    now = until;
  }

  async function click(el) {
    for (const { type, fn } of el[LISTENERS]) {
      if (type === "click") {
        fn({ type: "click", target: el });
      }
    }
    await settle();
  }

  async function press(el, key) {
    let prevented = false;
    const event = { type: "keydown", key, target: el, preventDefault: () => { prevented = true; } };
    for (const { type, fn } of el[LISTENERS]) {
      if (type === "keydown") {
        fn(event);
      }
    }
    await settle();
    return prevented;
  }

  async function choose(el, value) {
    el.value = value;
    for (const { type, fn } of el[LISTENERS]) {
      if (type === "change") {
        fn({ type: "change", target: el });
      }
    }
    await settle();
  }

  async function typeInto(el, text) {
    el.value = text;
    for (const { type, fn } of el[LISTENERS]) {
      if (type === "input") {
        fn({ type: "input", target: el });
      }
    }
    await settle();
  }

  function record(call, configs) {
    scalar.push({
      call,
      slugs: configs.map((c) => c.slug),
      contents: configs.map((c) => c.content),
      servers: configs.map((c) => c.servers),
    });
  }

  // The pinned viewer's selection rule: an update moves to the first configuration only when the
  // list of slugs changed, compared once per microtask flush.
  let shownSlugs = [];
  let shownSlug = null;
  let handed = null;
  function showFirst(configs) {
    const slugs = configs.map((c) => c.slug);
    if (JSON.stringify(slugs) !== JSON.stringify(shownSlugs)) {
      shownSlug = slugs[0];
    }
    shownSlugs = slugs;
  }
  function handOver(next) {
    if (handed === null) {
      Promise.resolve().then(() => {
        const last = handed;
        handed = null;
        showFirst(last);
      });
    }
    handed = next;
  }
  const ctx = vm.createContext({
    document,
    location,
    history,
    Request: PageRequest,
    Response,
    Headers,
    URL,
    URLSearchParams,
    TextEncoder,
    AbortSignal,
    encodeURIComponent,
    setTimeout,
    clearTimeout,
    fetch,
    Scalar: {
      createApiReference(sel, configs) {
        record("create", configs);
        showFirst(configs);
        return {
          updateConfiguration: (next) => {
            record("update", next);
            handOver(next);
          },
        };
      },
    },
    viewerShown: () => shownSlug,
    viewerPick: (slug) => {
      shownSlug = slug;
    },
    settle,
    tick,
    click,
    typeInto,
    choose,
    press,
    $: (sel) => document.querySelector(sel),
    $$: (sel) => document.querySelectorAll(sel),
    cellText: (rowIndex, column) => {
      const row = document.querySelectorAll("#portdeck-catalog tbody tr")[rowIndex];
      const cell = row === undefined ? null : row.querySelector('td[data-col="' + column + '"]');
      if (cell === null) {
        throw new Error("page stand-in: no services-table cell " + column + " in row " + rowIndex);
      }
      return cell.textContent;
    },
    partText: (rowIndex, column, part) => {
      const row = document.querySelectorAll("#portdeck-catalog tbody tr")[rowIndex];
      const cell = row === undefined ? null : row.querySelector('td[data-col="' + column + '"]');
      const span = cell === null ? null : cell.querySelector('span[data-part="' + part + '"]');
      if (span === null) {
        throw new Error(
          "page stand-in: no services-table part " + part + " of " + column + " in row " + rowIndex,
        );
      }
      return span.textContent;
    },
    rowTexts: () => document.querySelectorAll("#portdeck-catalog tbody tr")
      .map((row) => row.cells.map((cell) => cell.textContent)),
    addEventListener: (type, fn) => windowListeners.push({ type, fn }),
    outsideHash: async (hash, type) => {
      location.hash = String(hash);
      for (const listener of windowListeners) {
        if (listener.type === type) {
          listener.fn({ type });
        }
      }
      await settle();
    },
    route: (key, entries) => routes.set(key, entries),
    emit: (value) => {
      result = value;
    },
  });
  ctx.window = ctx;

  for (const script of payload.scripts) {
    try {
      vm.runInContext(script.code, ctx, { filename: script.name });
    } catch (e) {
      errors.push(`${script.name}: ${String(e)}`);
    }
  }
  for (const { type, fn } of loaded) {
    if (type === "DOMContentLoaded") {
      try {
        fn({ type });
      } catch (e) {
        errors.push("DOMContentLoaded: " + String(e));
      }
    }
  }
  await settle();
  try {
    await vm.runInContext(`(async () => {\n${payload.steps}\n})()`, ctx, { filename: "steps" });
  } catch (e) {
    errors.push(`steps: ${String(e)}`);
  }
  await Promise.all(pending);
  process.stdout.write(JSON.stringify({ result, errors, calls, unrouted, scalar, replaced, pushed, scrolled }) +"\n");
  process.exit(0);
}

main().catch((e) => {
  process.stderr.write(String(e && e.stack ? e.stack : e) + "\n");
  process.exit(1);
});
