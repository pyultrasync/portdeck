# Setting up portdeck on a fresh machine

Held true by `tests/test_setup_doc.py`: the gate below is the one CI runs, every setting
the code reads is listed here, and so is every setting in `.env.example`, active or
commented out.

Follow one path: the [Installed path](#installed-path) when you have the `portdeck` command, or
the [Contributor path](#contributor-path) to work from a clone. The other sections serve both and
write each command as the installed `portdeck`.

## Requirements

Python 3.11 to 3.14 (`requires-python = ">=3.11,<3.15"` in `pyproject.toml`). For a Kubernetes service, also `kubectl` with a kubeconfig holding
the contexts named in the registry; `kubectl` is needed only for Kubernetes services, and a URL service needs none.

The contributor path also needs `uv`. The tests need neither `kubectl` nor a cluster: they
are hermetic (no network, no cluster, no browser). The suite also needs Node.js 24.11.1, the exact version CI installs (`node-version` in `.github/workflows/ci.yml`), on `PATH`: the page-script tests run the page's scripts under Node and fail rather than skip without it.

## Two kinds of service

portdeck lists two kinds of service, each one `[[services]]` table in the services file:

- A **Kubernetes service** names a `context`, `namespace`, `target`, `remotePort` and `localPort`. portdeck reaches it by running one supervised `kubectl port-forward` on its `localPort`, naming its context.
- A **URL service** names an `address` in place of those five keys: the http or https base address of an API already answering on this machine (an SSH tunnel, local Docker or Compose) or on a remote host. portdeck starts nothing for it and runs no `kubectl`.

One example of each kind:

```toml
[[services]]
name = "demo-orders"
context = "demo-cluster"
namespace = "demo"
target = "svc/demo-orders"
remotePort = 8080
localPort = 18080
openapiPath = "/openapi.json"
environment = "dev"
readOnly = false

[[services]]
name = "demo-ledger"
address = "http://127.0.0.1:18090"
openapiPath = "/openapi.json"
environment = "dev"
readOnly = true
```

What the page shows for each kind:

- The row: a Kubernetes service's row shows its namespace first; a URL service's row shows there its address's `host:port` (the scheme's default port when none is given), with the full address as the cell's hover title.
- The states: a Kubernetes service's forward cell shows its forward state, such as `Forwarding is running`, `Forwarding is retrying`, `Cluster login needed` or `Context is on the deny-list`. A URL service's forward cell shows only `Address is answering` (state `running`, reason `the address accepted a connection`), `Address is not answering` (state `not-answering`, reason `nothing accepted a connection at the address`) or `-`.
- The controls: a Kubernetes service's row has the start and stop control, which only `portdeck up` serves (see [Page controls](#page-controls)). A URL service's row has none, since there is nothing to start or stop, and keeps load again in every state.

An address check opens one TCP connection to the address's host and port, sends no bytes and closes it. `portdeck forward` and `portdeck up` check every URL service once at launch. Under `portdeck up`, each page load checks every URL service once before the page is shown, adding a URL service from the page checks it once before the add answers, and each spec or relay request for a URL service checks it first; while it is not answering the request is refused with 502 and `refused: <name> is not answering at <address>`, and nothing is sent. No timer re-checks it, and `portdeck serve` checks no address.

The relay always passes on `Authorization`, `Content-Type`, `Accept`, `Accept-*` and `User-Agent`. It never passes on `Cookie`, the portdeck token `x-portdeck-token`, the portdeck request header `x-portdeck-request`, `Origin`, `Referer`, `Proxy-Authorization`, `Forwarded`, `X-Forwarded-*`, `sec-*` or a per-connection header; every other header passes on unchanged. A document request carries none of the page's headers.

The relay hands a redirect back as it came, unfollowed. A document request follows a redirect only to the same scheme, host and port, at most 3 times; any other redirect is refused with one line naming where it pointed. Certificates are always verified: an untrusted certificate is refused with one line naming the host.

The deny list guards what portdeck starts, not what you start: it is matched only against a Kubernetes service's context before portdeck runs `kubectl`, so it never covers a URL service or whatever answers at its address.

## Installed path

This path starts with the `portdeck` command already installed and on `PATH`. It needs no copy of the repository and no `uv`.

1. Check the command and its resolved settings with `portdeck settings`. Every setting is optional, so nothing needs filling in first.
2. Only to change a setting, such as the dashboard port, preview it with `portdeck set 'PORTDECK_PORT=8791'`, then run the same command again with `--confirm` to write it to `~/.config/portdeck/settings.env`. "Settings" below lists them all.
3. Start the dashboard with `portdeck up` and keep it running. When the services file is missing, it creates one holding no services, owner-only, at `PORTDECK_REGISTRY` (default `~/.config/portdeck/services.toml`). It prints the dashboard address, `http://127.0.0.1:<port>/`. Stop it with Ctrl-C or a plain `kill`: either one ends every forward. After a forced kill (`kill -9`) or a crash, the next `up` ends the forwards left running while `PORTDECK_UP_END_LEFTOVERS` is on, as it is when blank.
4. Open that address in a browser and add the first service from the `Discovery` tab, as in [Managing services from the dashboard](#managing-services-from-the-dashboard).
5. While `up` keeps running, list the registered services from a second terminal with `portdeck services`.

To keep the agent skill that sets portdeck up in a project of your own, copy [`.claude/skills/portdeck/SKILL.md`](../.claude/skills/portdeck/SKILL.md) from this repository to the same path in that project. For GitHub Copilot alone, `.github/skills/portdeck/SKILL.md` works as well.

## Contributor path

This path works from a clone, where every portdeck command runs through `uv run`: put `uv run` before each `portdeck` command the other sections show.

1. Clone the `portdeck` repository and enter it.
2. Copy `.env.example` to `~/.config/portdeck/settings.env` (create the folder with `mkdir -p ~/.config/portdeck`; owner-readable only: `chmod 600 ~/.config/portdeck/settings.env`).
3. Fill in the settings below, or leave them blank for the defaults.
4. Run the gate.
5. Check the resolved settings with `uv run portdeck settings`.
6. Start everything with `uv run portdeck up`, the one command that serves the dashboard and runs the port-forwards in a single process: it listens on `127.0.0.1` at `PORTDECK_PORT` only and runs one supervised `kubectl port-forward` per service on its `localPort`, each naming its context. Stop it with Ctrl-C or a plain `kill`: either one ends every forward. A forced kill (`kill -9`) or a crash leaves the forwards running and holding their local ports. On a clean machine, when the services file is missing, `up` creates it at `PORTDECK_REGISTRY` owner-only (`0600`, in owner-only new directories) holding no services (only the comment `# portdeck services file: append one [[services]] table per service.`), so the first `[[services]]` table can be appended below it, prints one line naming it and serves the dashboard. It never changes a file that already exists; every other command still reports a missing file and exits 2.
7. While `up` keeps running, list the registered services from a second terminal in the same folder with `uv run portdeck services`.
8. Or, instead of `up` (stop it first), serve the dashboard alone with `uv run portdeck serve`; it listens on `127.0.0.1` at `PORTDECK_PORT` only and, whatever is set, serves only the load again, recent calls and free-form request controls.
9. Or, instead of `up` (stop it first), start the port-forwards alone with `uv run portdeck forward`: one supervised `kubectl port-forward` per service on its `localPort`, each naming its context. Stop it with Ctrl-C. One `forward` or `up` runs per services file at a time; a second prints one line naming the file and exits 2.

### The gate

```
uv sync --frozen
uv run ruff check . --no-cache
uv run pytest -q
```

## Commands

- `portdeck up`: serve the dashboard and run the port-forwards in one process; a plain `up` starts no forward at launch, each starts from the page, and services named after `up` start at launch. The services file it creates, how to stop it and what a forced kill leaves are in step 6 of the [Contributor path](#contributor-path).
- `portdeck serve`: serve the dashboard on `127.0.0.1` at the configured port.
- `portdeck forward`: start and supervise one `kubectl` port-forward per registered Kubernetes service, and check once that each URL service's address accepts a connection.
- `portdeck settings`: print the resolved settings and exit.
- `portdeck services`: list the registered services and exit.
- `portdeck edit <service> <key>=<value>`: change keys of one registered service in the services file, as described in [The services file](#the-services-file).
- `portdeck remove <service>`: remove one registered service from the services file, as described in [The services file](#the-services-file).
- `portdeck set <KEY>=<VALUE>`: change one setting in `~/.config/portdeck/settings.env`, as described in [Settings](#settings).

## Managing services from the dashboard

Under `portdeck up`, the dashboard adds, changes and removes services in the services file; editing the file by hand is only a fallback for what neither the page nor `portdeck edit` can do, such as adding a key to an entry. The page's edit form and `portdeck edit` both rename a service (see "The services file"). With nothing set, every control in the steps below is on under `portdeck up` and off under `portdeck serve`; [Page controls](#page-controls) says how to turn each one off, or that no setting does. Adding, editing and removing need `PORTDECK_PAGE_ADD_SERVICE` on, as it is when blank; checking addresses, listing local ports and adding listed cluster services also need `PORTDECK_PAGE_DISCOVERY` on, as it is when blank; listing a cluster needs its context in `PORTDECK_DISCOVERY_CONTEXTS`, which allows none when blank and where step 2 can add it. Open the `Discovery` tab, then:

1. **Choose a source**: under `find services in`, pick `Kubernetes cluster` or `Address (URL)`.
2. **List or check**: for a cluster not yet on the allow list, press `add` beside its name under `cluster contexts on this machine`, read the settings line it shows, then press `confirm add <name>`; then pick a `context` and type a `namespace`, then press `list`. For addresses, type them under `addresses, one per line` and press `check addresses`; `list local ports` lists the local ports already listening on this machine.
3. **Tick and add**: tick each listed service, or tick `select all listed services`, or tick each checked address; set its `environment`, then press `Add <n> selected services` or `Add <n> ticked addresses`. To add one address alone, fill in `add a service at an address`, press `preview`, then `add`.
4. **Choose access and confirm it**: every add and every edit has an `access` choice, `read-only` unless you change it. Choosing `read-write` shows the box `allow write methods: POST, PUT, PATCH, DELETE`; until you tick it, nothing is sent.
5. **Edit**: press `edit` on a row of `portdeck services`, change its fields or its `access`, press `preview`, then `save`. The answer names the copy of the earlier file: `service saved: <name>; earlier file kept as <file>.<n>.bak`.
6. **Remove**: press `remove` on a row, read the entry it shows, then press `confirm remove <name>`, or `cancel` to keep it.
7. **Where backups are kept**: every edit and every remove, from the page or from `portdeck edit` and `portdeck remove`, first saves the earlier services file owner-only beside it as `<file>.<n>.bak`, taking the first unused number from 1: with the default `PORTDECK_REGISTRY`, `~/.config/portdeck/services.toml.1.bak`, then `.2.bak`. Adding appends to the file and keeps no copy.
8. **Restore a backup**: The page has no restore control. Stop `portdeck up` with Ctrl-C, copy the backup over the services file, for example `cp ~/.config/portdeck/services.toml.1.bak ~/.config/portdeck/services.toml`, then start `portdeck up` again.

Two limits:

- An address has no deny list behind its access choice: `PORTDECK_CONTEXT_DENY` is matched only against a Kubernetes context, so read-write for an address is guarded only by the write-methods box.
- The list of clusters the page may list from stays in the settings file: `PORTDECK_DISCOVERY_CONTEXTS` names them. The page can add a context `kubectl` knows and the deny list allows; removing one is done in the file.

## Dashboard

The dashboard has two pages, the two tabs of its left rail. This is a short reference. For the steps in order, see [Managing services from the dashboard](#managing-services-from-the-dashboard). When each control is on, how to turn it off and further detail are under Page controls below.

### `portdeck services`

The registered services, one row each, and the API viewer.

- `filter by name or namespace`: shows only the rows whose name or namespace holds the typed text.
- `start all idle`: starts the forward of every registered service whose forward is not running.
- `start` and `stop`: on a row, start or stop that service's port-forward.
- `load again`: on a row, loads that service's document once more.
- `view`: on a row whose document is loaded, shows that service in the API viewer and keeps the choice in the page address.
- `recent calls`: on a row, lists the calls portdeck sent to that service; choosing one shows it, and `send again` sends it once more.
- `free-form request`: on a row, opens a form for one request to that service.
- `edit`: on a row, opens `edit a service` filled with that entry; `preview` shows the change and `save` writes it.
- `remove`: on a row, shows the entry; `confirm remove <name>` deletes it and `cancel` keeps it.
- `Find or add services in Discovery`: shown while no service is registered; opens the `Discovery` page.
- `API viewer`: browse the loaded service's OpenAPI endpoints, compose a request in the viewer's form and send it; the page adds its own token to each request, so a copied request run outside the page is refused.

### `Discovery`

Registers Kubernetes services and URL services in the services file.

- `find services in`: chooses the source, `Kubernetes cluster` or `Address (URL)`.
- `cluster contexts on this machine`: lists each context name kubectl knows and whether the page may list from it; `add` shows the settings change and `confirm add <name>` writes it.
- `list`: lists the services in one namespace of an allowed context.
- `select all listed services`: ticks every listed service.
- `Check <n> selected services`: asks each ticked service for its API document.
- `Add <n> selected services`: adds each ticked listed service to the services file.
- `addresses, one per line` and `check addresses`: check each typed address for its API document.
- `list local ports`: lists the local ports already listening on this machine.
- `Add <n> ticked addresses`: adds each ticked address as a URL service; disabled until a row is ticked.
- `add a service at an address` and `add a service by hand`: fill in one entry, press `preview`, then `add`.
- `access`: chooses `read-only` or `read-write` for the entry; step 4 of the walkthrough says what `read-write` needs.

## Settings

Every setting is optional. Set it in `~/.config/portdeck/settings.env` or in the environment. A blank value means the default.
Every command reads one settings file, then the environment: a non-blank
environment value wins over the file's, and a blank one never cancels it. The file is
`~/.config/portdeck/settings.env`; a setting in neither place takes its default. A `.env` in the
directory a command runs from is never read: move any portdeck setting kept in one to that file
or to the environment. The deny list, `PORTDECK_CONTEXT_DENY`, is read
the same way as every other setting.
A line may start with `export ` and a value may sit inside one pair of matching `"` or `'`
quotes; both are dropped, so `export KEY="value"` reads as `KEY=value`.
When a non-blank environment value overrides one or more of the file's values, the file's line
ends with `(N overridden by environment)`.

`portdeck set 'PORTDECK_CONTEXT_DENY=prod-*,*-live'` shows the per-user file and the key's
old and new line, and writes nothing until run again with `--confirm`. A confirmed change first
saves the earlier file owner-only beside it as `settings.env.<n>.bak`, or creates the file
owner-only when missing. A list is given whole and replaces
the old one, and a comment at the end of the changed line goes. An environment variable that wins
over the file is named. A running portdeck keeps its settings until it is restarted,
except `PORTDECK_DISCOVERY_CONTEXTS`, which `portdeck up` reads again from the file
on each discovery request.

- `PORTDECK_PORT`: the local port the dashboard serves on, bound to `127.0.0.1` only.
  Default 8790. A value that is not a whole number between 1024 and 65535 makes
  `portdeck settings` print one line to stderr and exit 2.
- `PORTDECK_REGISTRY`: path to the machine-local services file (TOML) naming each service,
  its Kubernetes context, namespace and ports. Default `~/.config/portdeck/services.toml`.
  It stays outside the repository and is never committed.
- `PORTDECK_CONTEXT_DENY`: comma-separated Kubernetes context-name patterns portdeck must
  never use, matched as shell-style globs (Python `fnmatch`), such as `prod-*,*-live`.
  Default blank: no context is denied. Spaces around each pattern are trimmed. An empty
  pattern or a pattern with an unclosed `[` makes `portdeck settings` print one line to
  stderr and exit 2. `portdeck forward` refuses a denied context before any `kubectl` call.
- `PORTDECK_PAGE_FORWARD`: lets `portdeck up` serve `POST /forward/{service}/start` and
  `POST /forward/{service}/stop`, which start or stop one registered service's port-forward.
  It switches the page's start and stop control.
  Default blank: on. `1`, `true`, `on` and `yes` also mean on. Set to `0`, `false`, `off` or
  `no` to turn it off, and the routes are not served. Any other value makes
  `portdeck settings` print one line to stderr and exit 2. `portdeck serve` never serves
  the routes.
- `PORTDECK_PAGE_ADD_SERVICE`: lets `portdeck up` serve `POST /services/preview` and
  `POST /services/add`, which preview and then append one new service entry, read-only unless the
  request also sets `confirmWrite` true, to the end of the services file, and the routes that
  edit and remove one entry. It switches the page's add service, edit and remove, address check,
  local ports and add listed services controls. Default blank: on. `1`, `true`, `on` and `yes`
  also mean on. Set to `0`, `false`, `off` or `no` to turn it off, and the routes are not served.
  Any other value makes `portdeck settings` print one line to stderr and exit 2. `portdeck serve`
  never serves the routes.
- `PORTDECK_DISCOVERY_CONTEXTS`: comma-separated exact Kubernetes context names whose service
  names `portdeck up` may list, one namespace at a time, at `GET /discovery/services`.
  Default blank: no context. `portdeck up` still serves the route, and it and the probe refuse
  every Kubernetes context until one is allowed, here or from the page itself. A change in the
  settings file counts on the next discovery request, with no restart; reload the page to choose a
  context added by hand. A file that cannot be read keeps the list last in force. Spaces around
  each name are trimmed.
  An empty name makes `portdeck settings` print one line to stderr and exit 2. A context
  matching `PORTDECK_CONTEXT_DENY` is still refused. `portdeck serve` never serves the route.
- `PORTDECK_PAGE_DISCOVERY`: lets `portdeck up` serve `POST /probe/{service}`, which asks one
  registered service's forward for its OpenAPI document at a fixed list of common paths and
  answers one result state. Default blank: on. `1`, `true`, `on` and `yes` also mean on. Set
  to `0`, `false`, `off` or `no` to turn it off, and the route is not served. Any other value
  makes `portdeck settings` print one line to stderr and exit 2. `portdeck serve` never
  serves the route. It switches the page's address check, local ports, probe and add listed
  services controls.
- `PORTDECK_FORWARD_STEADY_SECONDS`: how many seconds a forward must stay up, counted from
  when `kubectl` reports forwarding, before its attempt count goes back to zero, so a
  long-lived forward that drops now and then is not given up after 5 drops in total.
  Default blank: 60 seconds. Set to `false`, `off` or `no` to turn the reset off, and every
  forward gets at most 5 attempts per run. Any other value that is not a whole number of at
  least 1 makes `portdeck settings` print one line to stderr and exit 2.
- `PORTDECK_UP_DEFER_FORWARD`: makes `portdeck up` serve the dashboard and start no forward at
  launch except those of the services named on its command line, which still start; each
  other service's status is `not-started` until the page's start control starts it. Default
  blank: on when `PORTDECK_PAGE_FORWARD` is on, so a plain `portdeck up` starts no service,
  and off when `PORTDECK_PAGE_FORWARD` is off, so `up` starts every forward at launch.
  `1`, `true`, `on` and `yes` also mean on. Set to `0`, `false`, `off` or `no` to turn it
  off, and `up` starts every forward at launch, or only those of the services named on its
  command line. Any other value makes `portdeck settings` print one line to stderr and exit
  2. Set explicitly on, the deferred start needs the page's start and stop switch,
  `PORTDECK_PAGE_FORWARD`, on: without it, `up` prints one line and exits 2 before it starts
  anything. No other command reads or refuses the setting.
- `PORTDECK_REFUSE_NOT_FORWARDED`: `portdeck up` refuses `GET /spec/{service}` and every
  `/proxy/{service}/...` call with 409 and one line naming the forward's state, for a service
  whose forward is not `running`, before anything reaches its local port. Default blank: on.
  `1`, `true`, `on` and `yes` also mean on. Set to `0`, `false`, `off` or `no` to turn it
  off, and both routes answer as they did before. Any other value makes `portdeck settings`
  print one line to stderr and exit 2. `portdeck serve` supervises no forward and is never
  affected.
- `PORTDECK_UP_END_LEFTOVERS`: makes `portdeck up`, once it holds the claim and the dashboard port is free, end each `kubectl` port-forward the claim
  file records from a run that died without cleanup, when that process id still runs exactly
  its recorded command; a recorded id running anything else is named in one line and left
  alone. Default blank: on. `1`, `true`, `on` and `yes` also mean on. Set to `0`, `false`,
  `off` or `no` to turn it off, and nothing is looked up or ended. Any other value makes
  `portdeck settings` print one line to stderr and exit 2.

## Page controls

The page has twelve controls that start, change, list, check or send something. With nothing set, `portdeck up` serves every page control and `portdeck serve` serves only the load again, recent calls and free-form request controls; no setting makes `portdeck serve` serve the others. With nothing set, the discovery, probe and add listed services controls refuse every Kubernetes context until one is allowed, in `PORTDECK_DISCOVERY_CONTEXTS` or from the page itself with the allow a context control.

- **start and stop**: start or stop one registered service's port-forward. The `start all idle` button is served with it. With nothing set it is on under `portdeck up` and off under `portdeck serve`. To turn it off, set `PORTDECK_PAGE_FORWARD` to `0`, `false`, `off` or `no`. With `PORTDECK_UP_DEFER_FORWARD` on, as it is when blank, `portdeck up` starts no forward at launch except those of services named on its command line, and for every other service the start control is the only way a forward starts.
- **discovery**: list the service names in one namespace of an allowed context. With nothing set it is on under `portdeck up` and off under `portdeck serve`. No setting turns it off; while `PORTDECK_DISCOVERY_CONTEXTS` is blank it refuses every Kubernetes context until one is allowed, there or from the page itself.
- **allow a context**: show, then write, the settings change that adds one context `kubectl` knows and the deny-list allows to `PORTDECK_DISCOVERY_CONTEXTS`. With nothing set it is on under `portdeck up` and off under `portdeck serve`. No setting turns it off.
- **add service**: preview, then append one new service entry to the end of the services file, read-only unless the request also confirms read-write with `confirmWrite`. With nothing set it is on under `portdeck up` and off under `portdeck serve`. To turn it off, set `PORTDECK_PAGE_ADD_SERVICE` to `0`, `false`, `off` or `no`.
- **edit and remove**: on a services row, preview, then write a change to that service's entry, or its removal, in the services file. With nothing set it is on under `portdeck up` and off under `portdeck serve`. To turn it off, set `PORTDECK_PAGE_ADD_SERVICE` to `0`, `false`, `off` or `no`.
- **load again**: on a catalog row whose document load ended without a document, load that service's document once more. With nothing set it is on under `portdeck up` and on under `portdeck serve`. No setting turns it off.
- **recent calls**: on every services row, list the newest 50 calls portdeck sent to that service since it started, newest first, each with its method, path and answer status. They are kept in memory only, so a restart begins empty. Choosing a call shows its method, path, query and body and sends nothing; `send again` then sends that call once, at once, with the same method, path, query and body, and shows the outcome in one line. Typed headers are not kept and not sent again, and a call that cannot be sent unchanged has no `send again`. With nothing set it is on under `portdeck up` and on under `portdeck serve`. No setting turns it off.
- **free-form request**: on every services row, open a form for one request to that service, with or without an API document; it is sent once, exactly as typed, or refused in one line. With nothing set it is on under `portdeck up` and on under `portdeck serve`. No setting turns it off.
- **address check**: ask each typed address for its OpenAPI document before it is added. With nothing set it is on under `portdeck up` and off under `portdeck serve`. To turn it off, set `PORTDECK_PAGE_ADD_SERVICE` or `PORTDECK_PAGE_DISCOVERY` to `0`, `false`, `off` or `no`.
- **local ports**: list the local ports already listening on this machine. With nothing set it is on under `portdeck up` and off under `portdeck serve`. To turn it off, set `PORTDECK_PAGE_ADD_SERVICE` or `PORTDECK_PAGE_DISCOVERY` to `0`, `false`, `off` or `no`.
- **probe**: ask each ticked listed service for its OpenAPI document over a short-lived forward and show one result state; the button reads `Add <n> selected services`, or `Check <n> selected services` while `PORTDECK_PAGE_ADD_SERVICE` is off. With nothing set it is on under `portdeck up` and off under `portdeck serve`. To turn it off, set `PORTDECK_PAGE_DISCOVERY` to `0`, `false`, `off` or `no`. While `PORTDECK_DISCOVERY_CONTEXTS` is blank it refuses every Kubernetes context until one is allowed, there or from the page itself.
- **add listed services**: add each ticked listed service to the services file from its probe result. With nothing set it is on under `portdeck up` and off under `portdeck serve`. To turn it off, set `PORTDECK_PAGE_ADD_SERVICE` or `PORTDECK_PAGE_DISCOVERY` to `0`, `false`, `off` or `no`. While `PORTDECK_DISCOVERY_CONTEXTS` is blank it refuses every Kubernetes context until one is allowed, there or from the page itself.

## The services file

The services file is TOML with one `[[services]]` table per service. Every key is required,
except that a service may set `openapiFile` in place of `openapiPath`, or set neither for a
service with no API document; its spec request then answers one line saying no API document
is registered.
`defaultHeader` and `defaultHeaderEnv` are optional and are set together or not at all.
`callWaitSeconds` is optional.
A file with no `[[services]]` tables, or with `services = []`, holds no services; any other value under `services` is refused.

- `name`: the service's name; names must be unique.
- `context`: the Kubernetes context to use.
- `namespace`: the Kubernetes namespace.
- `target`: what to port-forward to, such as `svc/<name>`.
- `remotePort`: the service's port, a whole number between 1 and 65535.
- `localPort`: the local port to forward to, a whole number between 1 and 65535; local
  ports must be unique.
- `openapiPath`: the path of the service's OpenAPI document.
- `openapiFile`: in place of `openapiPath`, the path of a local OpenAPI document file, for
  a service whose served document is switched off. A service sets `openapiPath` or
  `openapiFile`, never both; setting both makes `portdeck services` print one line naming
  the service and both keys and exit 2. A relative path resolves
  against the folder holding the services file, not the working directory, and a leading
  `~` is your home folder. The file is read on each spec request and nothing is fetched
  over the network. A missing or unreadable file, or one that is not a JSON or YAML document
  declaring an `openapi` or `swagger` version, answers one line naming the service and the
  reason.
  A document larger than 10 MiB (10485760 bytes), whether fetched through `openapiPath` or
  read from `openapiFile`, is refused with one line naming the service and the limit.
- `environment`: a label such as `dev` or `staging`.
- `readOnly`: `true` or `false`.
- `defaultHeader`: optional, set together with `defaultHeaderEnv`: the name of one request
  header to add to every proxied call and API document fetch for this service. A header
  portdeck never passes on, such as `Cookie` or `Host`, is refused.
- `defaultHeaderEnv`: the name of the environment variable holding that header's full value,
  such as `Bearer <your token>`; portdeck adds no prefix. The services file holds
  only the two names, never the value. The variable must be set in the environment portdeck
  runs in, before it starts; the settings file does not supply it. It is read each time a
  request is sent. When it is
  unset, empty or not legal in a header, nothing is sent and one line names the variable;
  set it and start portdeck again. The same header filled in on the form wins, in any letter
  case; a blank one or a bare `Bearer` does not count as filled in. Both keys are set by
  editing this file; the page's edit keeps them. Health checks and probes never carry the
  header.
- `trustedCertificateFile`: optional, only on a service whose `address` starts with
  `https://`: the path of a PEM certificate file on this machine, such as a private or
  self-signed authority's. portdeck trusts it for this service alone, besides the usual
  authorities, on proxied calls, API document fetches and probes; the certificate and the
  host name are still verified. A relative path and a leading `~` resolve as for
  `openapiFile`. The file is read on each request and never copied; when it is missing,
  unreadable or not a PEM certificate, nothing is sent and one line names it. Set it by
  editing this file; the page's edit keeps it. The check of a typed address never uses it.
- `callWaitSeconds`: optional, on either kind of service: how many seconds a proxied call may wait
  on a silent service, a whole number between 1 and 86400; 30 when not set. An answer that keeps
  arriving is not cut off. A call that outlasts the wait is refused with one line naming the service
  and the wait. Raise it for a slow endpoint. API document fetches and probes never use it. Set it
  by editing this file; the page's edit keeps it.
- `address`: in place of `context`, `namespace`, `target`, `remotePort` and `localPort`, the
  http or https base address of an API reached without `kubectl`, such as an SSH tunnel,
  local Docker or Compose, or a remote host. It must start with `http://` or `https://`,
  name a host, and carry no user name or password and no query or fragment. It is never set
  together with a Kubernetes key or `localPort`, and `readOnly` is still required. A
  loopback address (`localhost`, `127.0.0.0/8` or `::1`) may not use a port another
  service forwards to as its `localPort`; with no port given, `http` counts as 80 and
  `https` as 443. `portdeck services` lists it with the address as its target; `forward`, `serve`
  and `up` all take it (see "Two kinds of service"); the page adds one from its
  `Address (URL)` source (see "Managing services from the dashboard").

A missing or invalid file makes `portdeck services` print one line to stderr and exit 2.

The page's `edit` and `remove` buttons change keys of one entry or remove one entry in place
(see "Managing services from the dashboard"). From the command line, run
`portdeck edit <service> <key>=<value>...` or `portdeck remove <service>`. Each
prints the entry's new or outgoing text and writes only with `--confirm`, first saving the earlier
file owner-only beside it as `<file>.<n>.bak`. `name=<new name>` renames the
service from the command line; a blank name or one another service uses is refused. The page's
edit form renames a service too, and its row shows the new name at once. After that command, a running `portdeck up` drops the old name on its next request, ends
its forward and forgets its recent calls, and shows the new name once `up` is started again. A key
the entry does not set yet or a change between a Kubernetes and an address entry is refused; edit
those by hand.

```toml
[[services]]
name = "demo-orders"
context = "demo-cluster"
namespace = "demo"
target = "svc/demo-orders"
remotePort = 8080
localPort = 18080
openapiPath = "/openapi.json"
environment = "dev"
readOnly = false

[[services]]
name = "sample-billing"
context = "demo-cluster"
namespace = "demo"
target = "svc/sample-billing"
remotePort = 8000
localPort = 18081
openapiPath = "/openapi.json"
environment = "staging"
readOnly = true
```

A service using a local document file, read from `specs/demo-inventory.json` beside the
services file:

```toml
[[services]]
name = "demo-inventory"
context = "demo-cluster"
namespace = "demo"
target = "svc/demo-inventory"
remotePort = 8080
localPort = 18082
openapiFile = "specs/demo-inventory.json"
environment = "dev"
readOnly = true
```

## Safety

Limits to know before you use portdeck:

- `readOnly` and the deny list are rules in portdeck, not in the cluster. Your own cluster access is unchanged, and any other tool can still use it.
- Any program on this machine can call through portdeck while it runs: it can read the token from the page, and portdeck adds a service's `defaultHeader` to its calls too.
- Any program on this machine can also reach a running forward's `localPort` directly, with no token and none of portdeck's checks, `readOnly` included.
- The address check sends none of your headers and follows no redirect. It asks a typed address for its API document at these paths only: `/openapi.json`, `/docs/openapi.json`, `/api/openapi.json`, `/v3/api-docs`, `/v2/api-docs`, `/swagger.json`, `/swagger/v1/swagger.json`, `/api-docs`, `/api-json`, `/docs-json`, `/openapi/v1.json`, `/swagger/doc.json`.
- The API viewer's `Open API Client` link opens an outside site, `client.scalar.com`, and passes on the page address, which can name your cluster context and namespace.

## Troubleshooting

- An invalid setting: `portdeck settings` prints one line and exits 2.
- `dashboard port 8790 on 127.0.0.1 is already in use`: something else holds the dashboard port, and the line ends with its name when portdeck can read it. Set `PORTDECK_PORT` to a free port, as in step 2 of the [Installed path](#installed-path), and start portdeck again.
- A missing or invalid services file: see [The services file](#the-services-file).
- A second `forward` or `up` on the same services file: see step 9 of the [Contributor path](#contributor-path).
- `kubectl: not found on PATH`: `kubectl` is not on your `PATH`.
- Status `needs-login`: the `kubectl` login expired; log in again.
- Status `denied`: the service's context matches the deny-list in `PORTDECK_CONTEXT_DENY`.
- `local port already in use`: first look for a leftover `kubectl port-forward` from an earlier run, such as one a forced kill left behind, and stop it; unless `PORTDECK_UP_END_LEFTOVERS` is turned off, `portdeck up` ends the ones that run recorded. If none is found, change that service's `localPort` in the services file.
