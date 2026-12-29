<div align="center">
<img src="https://github.com/pyultrasync/portdeck/raw/main/docs/portdeck-mark.png" alt="portdeck" width="96">
<h1>portdeck</h1>
<p><strong>Browse and call your backend APIs from one page on your own machine.</strong></p>
<p>
<a href="https://github.com/pyultrasync/portdeck/blob/main/LICENSE"><img src="https://img.shields.io/badge/licence-Apache--2.0-blue" alt="Licence: Apache-2.0"></a>
<img src="https://img.shields.io/badge/python-3.11%20to%203.14-blue" alt="Python: 3.11 to 3.14">
</p>
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://github.com/pyultrasync/portdeck/raw/main/docs/family-badge-dark.png">
  <img src="https://github.com/pyultrasync/portdeck/raw/main/docs/family-badge-light.png" alt="from the pyultrasync family" width="234">
</picture>
</div>

portdeck is a dashboard you run on your own machine to look through your backend APIs and send them
requests from the browser. You list the APIs in one small file, whether they run on this machine, on
a remote host or in a Kubernetes cluster, and portdeck reads each one's OpenAPI document and gives
you a form for calling it.

It suits a developer who works on several backend APIs and wants to try their endpoints without
writing each request by hand. It is for one person on one machine, not a team server.

![A fuller example on invented services: the services list with demo-orders, demo-inventory and demo-shipping answering, above the API viewer for demo-orders with one call answered](https://github.com/pyultrasync/portdeck/raw/main/docs/readme-demo.png)

## Set it up with your AI coding agent

**Copy this prompt, paste it into your agent, and it does the setup.** It finds your local and dev
APIs, shows you the services file entries and every command it would run, and waits for your yes.

```text
Set up portdeck on this machine. Read this skill file and follow it:
https://raw.githubusercontent.com/pyultrasync/portdeck/main/.claude/skills/portdeck/SKILL.md
If you cannot read it, stop.

1. Check the requirements: macOS or Linux, uv, and kubectl only for Kubernetes services.
2. Find my local and dev backend APIs: ones answering on this machine, and services in
   Kubernetes contexts I confirm are not production.
3. Show me the exact services file entries and every command you would run. Install and
   change nothing before my yes.
4. Install portdeck, add the entries, start it and check that the services load.
5. Report how to open the page and how to undo it.

Rules: never enter, copy or read a credential, token, key or kubeconfig secret. Never point
portdeck at a production service or a production cluster context; when unsure whether
something is production, leave it out and ask. Every entry is read-only unless I ask
otherwise. If nothing fits, say so and change nothing.
```

Works with Claude Code, GitHub Copilot, Cursor, or any agent that can run commands and edit files. A
plain chat window can only give instructions. Prefer to do it yourself? Go to
[Requirements and install](#requirements-and-install).

To keep the skill in your own project, copy
[`.claude/skills/portdeck/SKILL.md`](https://github.com/pyultrasync/portdeck/blob/main/.claude/skills/portdeck/SKILL.md)
to the same path there: Claude Code and GitHub Copilot both read project skills from
`.claude/skills`. For Copilot alone, `.github/skills/portdeck/SKILL.md` works as well.

## What portdeck is and is not

portdeck is a local dashboard for backend APIs of two kinds: Kubernetes services, which it
port-forwards to through `kubectl`, and URL services, an http or https address on this machine
or on a remote host. Register services, browse their OpenAPI endpoints, compose requests in a
form and send them.

It is not a hosted or shared service: it runs on your own machine and binds `127.0.0.1`
only. The page loads its API viewer from portdeck's own origin, pinned to an exact version,
and names no outside host to load anything from.

## How it compares

A review of the existing tools, made before portdeck's design was settled on 2026-11-09, found none
that does all of its job.
The [design of record](https://github.com/pyultrasync/portdeck/blob/main/docs/DESIGN.md#the-decision-wrap-do-not-build-from-scratch)
keeps its result:

- Tools that forward ports do not show API documents with a request form, and tools with a request form do not forward ports. portdeck does both.
- Swagger UI edits a request body in a plain text area. portdeck's page gives you a form built from the API's schema.
- Scalar API Reference is the API viewer inside portdeck, and that form is Scalar's. portdeck adds the services file, the port-forwards and the local proxy around it.

## When you do not need it

- You call one API that already serves its own docs page with a request form, at an address you can open.
- You need a shared team tool or a hosted service: portdeck is for one person and binds `127.0.0.1` only.
- You want saved request collections: the recent calls list is kept in memory only.
- You work on Windows: portdeck runs on macOS and Linux only.

## Where your data goes

portdeck sends no telemetry, and it sends nothing anywhere except to:

- the services its services file names: a Kubernetes service through its forward, a URL service at its address;
- an address typed into the page's address check, asked only for its API document, at the fixed document paths, with none of your headers or credentials and no redirect followed;
- the cluster, through `kubectl`.

The recent calls list is kept in memory only and is gone when portdeck stops.

## Requirements and install

- portdeck runs on macOS and Linux.
- `uv`, to install the command.
- Python 3.11 to 3.14; `uv` downloads one if this machine has none.
- `kubectl` with a kubeconfig holding the contexts the services file names, needed only for Kubernetes services: portdeck runs no `kubectl` for a URL service.

```sh
uv tool install portdeck
```

## Quick start

Try portdeck against a tiny stand-in API on this machine. It needs no cluster and no `kubectl`, and
it keeps every file in one new folder.

### 1. Make the demo folder

```sh
mkdir portdeck-demo
cd portdeck-demo
```

Save these three files in it. `openapi.json` describes the stand-in API:

```json
{
  "openapi": "3.1.0",
  "info": {"title": "Demo hello", "version": "1"},
  "paths": {
    "/hello.json": {
      "get": {
        "summary": "Say hello",
        "responses": {"200": {"description": "A greeting"}}
      }
    }
  }
}
```

`hello.json` is the answer it gives:

```json
{"message": "Hello from the demo service"}
```

`services.toml` tells portdeck where to find it:

```toml
[[services]]
name = "demo-hello"
address = "http://127.0.0.1:9100"
openapiPath = "/openapi.json"
environment = "demo"
readOnly = true
```

### 2. Start the stand-in API

```sh
uvx python -m http.server 9100 --bind 127.0.0.1
```

This is Python's own file server, answering on this machine only. Leave it running.

### 3. Start portdeck

In a second terminal, in the same folder:

```sh
PORTDECK_REGISTRY=services.toml portdeck up
```

### 4. Open the page and send a request

1. Open the address `portdeck up` prints, `http://127.0.0.1:<port>/`, in a browser. The `demo-hello` row shows `Address is answering`, and the `API viewer` below shows the one endpoint its document describes.
2. On that row press `free-form request`, type `/hello.json` as the `path` and press `send`. The answer is the greeting from `hello.json`.

Press Ctrl-C in both terminals to stop, then delete the folder.

## How it works

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://github.com/pyultrasync/portdeck/raw/main/docs/how-it-works-dark.svg">
    <img src="https://github.com/pyultrasync/portdeck/raw/main/docs/how-it-works-light.svg" width="940" alt="The services file lists your services, and portdeck reads it. portdeck runs on 127.0.0.1 only. Your browser talks only to portdeck's page. The page sends each call to portdeck's local proxy, which reaches a Kubernetes service through a kubectl port-forward, or a URL service at its address directly.">
  </picture>
</p>

portdeck reads the services file and serves one page on `127.0.0.1`. Your browser talks only to
that page; each call goes to portdeck's local proxy, which checks it and sends it on. A Kubernetes
service is reached through a `kubectl port-forward` that portdeck runs, and a URL service at its
own address.

## Use your own services

`portdeck up` is the one command for everyday use too. To set it up for your own services, follow
[the installed path in the setup guide](https://github.com/pyultrasync/portdeck/blob/main/docs/SETUP.md#installed-path).

The services file holds one `[[services]]` table per service. One Kubernetes service and one URL
service:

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
defaultHeader = "Authorization"
defaultHeaderEnv = "DEMO_ORDERS_AUTH"

[[services]]
name = "demo-ledger"
address = "http://127.0.0.1:9000"
openapiPath = "/openapi.json"
environment = "dev"
readOnly = true
```

Every key, required or optional, is described in
[The services file in the setup guide](https://github.com/pyultrasync/portdeck/blob/main/docs/SETUP.md#the-services-file).

When a forward's connection drops, portdeck starts that forward again. It makes at most 5 attempts
in a row, then reports the forward as failed. With nothing set, a forward that stays up for a while
puts the count back to zero. An expired login is not retried.

## Safety model and its limits

Every proxied call passes all six checks in `docs/DESIGN.md`:

- the server binds `127.0.0.1` only;
- a request whose `Host` header is not the server's own loopback host and port is refused;
- a non-GET request must carry a custom header that a cross-site form cannot send;
- a request whose `Sec-Fetch-Site` header is present and not `same-origin` is refused;
- no `Access-Control-Allow-Origin` header is ever sent;
- a per-process random token, embedded in the served page, must be presented on every proxied call.

Beyond those checks:

- a `readOnly` service refuses every method except GET, HEAD and OPTIONS, at the proxy;
- a context matching `PORTDECK_CONTEXT_DENY` is refused before any `kubectl` call;
- every `kubectl` call names its context with `--context`, except the one read-only listing of context names, `kubectl config get-contexts --output=name`, which contacts no cluster;
- the fetch of a registered service's API document follows a redirect only to the same scheme, host and port, at most 3 times, and a proxied call's redirect is handed back unfollowed;
- a call to a service always verifies certificates, and no portdeck token, cookie or kubeconfig credential is sent to any service;
- with nothing set, `portdeck up` serves every page control and `portdeck serve` serves only the load again, recent calls and free-form request controls; [Page controls in the setup guide](https://github.com/pyultrasync/portdeck/blob/main/docs/SETUP.md#page-controls) says how to turn each one off, or that no setting does;
- with nothing set, the cluster listing and the probe refuse every Kubernetes context until one is allowed, in `PORTDECK_DISCOVERY_CONTEXTS` or from the page itself.

Its limits:

- portdeck acts with your own kubeconfig access;
- `readOnly` and the deny-list are enforced by portdeck, not by the cluster;
- the deny-list guards only what portdeck starts, not what you start: it is never consulted for any URL service, whether its address is a forward or tunnel you started on this machine or a remote host;
- each forward's local port can be reached by any program on this machine without the token: the token and the six checks guard the proxy route, not the forwarded port;
- `readOnly` is enforced only on the proxy route; a request sent straight to a forward's local port reaches the service unchecked;
- the page loads its API viewer from portdeck's own origin, pinned to an exact version, and names no outside host to load anything from;
- it is for one developer's machine, never a shared service.

## Versions

Before 1.0, a minor version may change behaviour; the changelog says what.

## Links

- [Commands](https://github.com/pyultrasync/portdeck/blob/main/docs/SETUP.md#commands): what each `portdeck` command does.
- [Dashboard](https://github.com/pyultrasync/portdeck/blob/main/docs/SETUP.md#dashboard): what each control on the page does.
- [Page controls](https://github.com/pyultrasync/portdeck/blob/main/docs/SETUP.md#page-controls): when each control is on and how to turn it off.
- [Settings](https://github.com/pyultrasync/portdeck/blob/main/docs/SETUP.md#settings): where to set one, and each setting's meaning and default.
- [Troubleshooting](https://github.com/pyultrasync/portdeck/blob/main/docs/SETUP.md#troubleshooting): what an error line or a status means.
- [Page layout](https://github.com/pyultrasync/portdeck/blob/main/docs/DESIGN.md#data-stays-on-the-machine): the left rail and its tabs, in the design of record.
- [Design](https://github.com/pyultrasync/portdeck/blob/main/docs/DESIGN.md): the design of record.

## Report a problem

Open an issue at <https://github.com/pyultrasync/portdeck/issues>. The
[contributor guide](https://github.com/pyultrasync/portdeck/blob/main/CONTRIBUTING.md) says what to put in it.
Report a vulnerability in private instead, as the
[security policy](https://github.com/pyultrasync/portdeck/blob/main/SECURITY.md) explains. The
[changelog](https://github.com/pyultrasync/portdeck/blob/main/CHANGELOG.md) says what each release contains.

## Licence

portdeck is under the Apache-2.0 licence: see
[LICENSE](https://github.com/pyultrasync/portdeck/blob/main/LICENSE). The API viewer it bundles is
under its own MIT licence: see
[src/portdeck/viewer/LICENSE](https://github.com/pyultrasync/portdeck/blob/main/src/portdeck/viewer/LICENSE).
