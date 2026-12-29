---
name: portdeck
description: Set up portdeck, a local dashboard for backend APIs, on this machine. Find the user's local and dev services, show the services file entries and every command before changing anything, then install portdeck, add the entries, start it and explain how to undo it. Use when the user asks to install, set up, try or remove portdeck, or wants one local page to browse and call the OpenAPI endpoints of services on this machine, on a dev host or in a non-production Kubernetes context. Never for production services.
license: Apache-2.0
---

# Set up portdeck for local and dev services

portdeck is a dashboard that runs on the user's own machine and serves one page on `127.0.0.1`
only. It reads a services file that lists each API, reads each one's OpenAPI document and gives a
form for calling it. A service is one of two kinds:

- a **Kubernetes service**, reached through a `kubectl port-forward` that portdeck runs, naming its
  context;
- a **URL service**, an http or https address on this machine or on a remote host, reached
  directly. portdeck runs no `kubectl` for it.

## Hard rules

These hold for every step. If the user asks you to break one, give the command or the text and let
the user do it.

- Never enter, copy or read a credential, token, key or kubeconfig secret, and never print or
  type a password. Never run `kubectl config view`, never open a kubeconfig file, never open `.env` files and never
  print an environment variable that may hold a secret.
- Never point portdeck at a production service or a production cluster context. When unsure
  whether a context, host or service is production, leave it out and ask. A name, host or label
  holding `prod`, `production` or `live` counts as production until the user says otherwise.
- Every entry is read-only (`readOnly = true`) unless the user asks otherwise for that entry.
- Install nothing, write no file and change no setting before the user's yes in step 3. Before
  it, run only the read-only commands listed in steps 1 and 2.
- Stop or kill no process you did not start.
- If nothing fits, say so and change nothing.

## Use it when

- The machine runs macOS or Linux. portdeck refuses to start on any other system.
- The user has at least one backend API that serves, or could serve, an OpenAPI document, on this
  machine, on a dev host or in a Kubernetes context the user confirms is not production.

## Do not use it when

- The system is Windows. Say so and stop.
- The only services the user names are production ones.
- The user wants a shared team tool, a hosted service or saved request collections. portdeck is
  for one person on one machine, and its recent calls are kept in memory only.
- You cannot run commands or edit files. Then give the steps as text and say nothing was done.

## Steps

1. **Check the requirements.** Read only.
   - `uname -s` prints `Darwin` or `Linux`. Anything else: stop.
   - `uv --version`. portdeck is installed with `uv`; `uv` downloads a Python 3.11 to 3.14 when
     the machine has none. Without `uv`, say so, point the user at <https://docs.astral.sh/uv/>
     and stop until it is installed.
   - `kubectl version --client`, only if the user has Kubernetes services. `kubectl` is needed only
     for those.
   - `portdeck --version` tells you whether portdeck is already installed. If it is, run
     `portdeck settings`: its `registry path:` line is the services file and its `port:` line the
     dashboard port.

2. **Find the services.** Read only. Ask the user first which local or dev APIs they have; then
   look:
   - **On this machine:** `lsof -nP -iTCP -sTCP:LISTEN` lists the listening ports, and
     `docker compose ps` lists Compose services when the project uses Compose. For a likely API
     port, ask for its document with a plain GET and no headers, such as
     `curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:<port>/openapi.json`. Common paths are
     `/openapi.json`, `/docs/openapi.json`, `/api/openapi.json`, `/v3/api-docs`, `/v2/api-docs`,
     `/swagger.json`, `/api-docs` and `/openapi/v1.json`. Send no other method.
   - **In Kubernetes:** `kubectl config get-contexts --output=name` prints only context names and
     contacts no cluster. Show the names and ask which are local or dev, such as `kind-*`,
     `minikube`, `docker-desktop` or `k3d-*`. Only for a context the user confirms, and a namespace
     the user names, run
     `kubectl --context <context> --namespace <namespace> get services`.
   - **A dev host the user names:** an http or https address. Check its document the same way, by
     GET.

   If nothing fits the rules, say so and stop here.

3. **Show everything and wait for the yes.** Tell the user:
   - the services file path: the `registry path:` from step 1, or else the default
     `~/.config/portdeck/services.toml`;
   - each entry exactly as it would be written (see "The entries" below);
   - every command you would run, in order, from the list in step 4, and any setting you would
     change;
   - that a Kubernetes service's forward listens on `127.0.0.1` at its `localPort`, and any program
     on this machine can reach that port without portdeck's token.

   Offer one extra safety setting when the user has production contexts in the kubeconfig: a
   deny-list of their names, such as `portdeck set 'PORTDECK_CONTEXT_DENY=prod-*,*-live'`, then the
   same command with `--confirm`. portdeck then refuses those contexts before any `kubectl` call.
   Add it only if the user says yes to it.

   Wait for the user's yes. After it, do nothing that was not on the list.

4. **Install and add the entries.**
   - `uv tool install portdeck`, unless step 1 found it installed.
   - If the services file does not exist, create its folder (`mkdir -p ~/.config/portdeck` for the
     default path), write the entries to it and make it owner-only with `chmod 600`. If it exists,
     append the entries to its end and change no entry already there.
   - `portdeck services` lists the registered services. A file it cannot load makes it print one
     line and exit 2: fix the entry you wrote, or remove it.

5. **Start portdeck.** Run `portdeck up` in a terminal of its own and keep it running. It prints
   `portdeck: dashboard at http://127.0.0.1:<port>/`. If the dashboard port is taken by another
   program, do not stop that program: ask, then choose a free port with
   `portdeck set 'PORTDECK_PORT=<port>'` and the same command with `--confirm`. A plain `up` starts
   no forward; each Kubernetes service's forward starts from the `start` control on its row, or
   name the service at launch: `portdeck up <name>`.

6. **Report:** the page address, the entries added, the file they are in, how to stop portdeck
   (Ctrl-C, or a plain `kill` of the `portdeck up` process; either ends every forward) and how to
   undo (below).

## The entries

The services file is TOML, one `[[services]]` table per service. Names must be unique, and so must
`localPort` values. Pick a `localPort` that `lsof` shows nobody listening on.

A Kubernetes service:

```toml
[[services]]
name = "orders-dev"
context = "kind-dev"
namespace = "orders"
target = "svc/orders"
remotePort = 8080
localPort = 18080
openapiPath = "/openapi.json"
environment = "dev"
readOnly = true
```

A URL service:

```toml
[[services]]
name = "ledger-local"
address = "http://127.0.0.1:9000"
openapiPath = "/openapi.json"
environment = "local"
readOnly = true
```

- `openapiPath` is the document path you found. For a service with no document, leave
  `openapiPath` out; portdeck then answers that no API document is registered.
- `address` starts with `http://` or `https://`, names a host, and carries no user name, password,
  query or fragment. It is never set together with `context`, `namespace`, `target`, `remotePort`
  or `localPort`. A loopback address may not use a port another service forwards to.
- `readOnly = true` makes portdeck refuse every method except GET, HEAD and OPTIONS for that
  service. Write `false` only when the user asks for that entry.
- Add no `defaultHeader` or `defaultHeaderEnv` unless the user asks. If the user does, write only
  the two names, and tell the user to set that environment variable themselves before starting
  portdeck. Never write, read or print its value.

## Undo

1. Stop `portdeck up` with Ctrl-C.
2. Remove each added entry: `portdeck remove <name>` shows it, and the same command with
   `--confirm` removes it, keeping the earlier file beside it as `<file>.<n>.bak`. If you created
   the services file in step 4 and it holds only your entries, the user may delete it instead.
3. Undo a setting you changed with `portdeck set`. A confirmed `set` keeps the earlier settings
   file beside it as `settings.env.<n>.bak`, or creates the file when it was missing, and prints
   `the earlier file is saved as <path>`. Note each printed path. To return to the file as it was
   before you started, copy back the path printed by your FIRST confirmed `set`; or delete the
   file if your first `set` created it. Removals in step 2 print their saved path the same way.
   `portdeck set` cannot reset a setting to blank.
4. `uv tool uninstall portdeck`, if you installed it.
