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
a remote host or in a Kubernetes cluster. portdeck reads each one's OpenAPI document and gives you a
form for calling it.

For example, you work on an orders API in a development cluster and an inventory API on your laptop.
portdeck shows both on one page. It opens the `kubectl port-forward` to the cluster when you press
`start`, and you fill in a form instead of writing each request by hand.

![A fuller example on invented services: the services list with demo-orders, demo-inventory and demo-shipping answering, above the API viewer for demo-orders with one call answered](https://github.com/pyultrasync/portdeck/raw/main/docs/readme-demo.png)

## Example

This needs [uv](https://docs.astral.sh/uv/) and no cluster. It makes one folder with a small
stand-in API and the services file that names it:

```sh
mkdir portdeck-demo && cd portdeck-demo

cat > openapi.json <<'END'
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
END

echo '{"message": "Hello from the demo service"}' > hello.json

cat > services.toml <<'END'
[[services]]
name = "demo-hello"
address = "http://127.0.0.1:9100"
openapiPath = "/openapi.json"
environment = "demo"
readOnly = true
END

uvx python -m http.server 9100 --bind 127.0.0.1
```

The last line starts the stand-in API. Leave it running, and start portdeck in a second terminal, in
the same folder:

```sh
PORTDECK_REGISTRY=services.toml uvx portdeck up
```

It prints the address of the page:

```text
portdeck: dashboard at http://127.0.0.1:8790/
```

If that port is taken, put `PORTDECK_PORT=8791` in front of the command. Open the page, press
`free-form request` on the `demo-hello` row, type `/hello.json` as the `path` and press `send`. The
page shows the status, the response headers and the body:

```text
answered with status 200
...
{"message": "Hello from the demo service"}
```

Press Ctrl-C in both terminals to stop, then delete the folder.

## Install

You need macOS or Linux and `uv`. portdeck runs on Python 3.11 to 3.14, and `uv` downloads one if
you have none. `kubectl` is needed only for Kubernetes services.

```sh
uv tool install portdeck
```

Then run `portdeck up`, open the address it prints and add your services from the `Discovery` tab.
The [setup guide](https://github.com/pyultrasync/portdeck/blob/main/docs/SETUP.md#installed-path) has the details.

Or let your AI coding agent set it up. Paste this prompt:

```text
Set up portdeck on this machine. Read this skill file and follow it:
https://raw.githubusercontent.com/pyultrasync/portdeck/main/.claude/skills/portdeck/SKILL.md
If you cannot read it, stop. Show me the services file entries and every command first.
Install and change nothing before my yes. Make every entry read-only unless I ask otherwise.
Never enter, copy or read a credential, token, key or kubeconfig secret.
Never point portdeck at a production service or a production cluster context; when unsure,
leave it out and ask. If nothing fits, say so and change nothing.
```

## How it works

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://github.com/pyultrasync/portdeck/raw/main/docs/how-it-works-dark.svg">
    <img src="https://github.com/pyultrasync/portdeck/raw/main/docs/how-it-works-light.svg" width="940" alt="The services file lists your services, and portdeck reads it. portdeck runs on 127.0.0.1 only. Your browser talks only to portdeck's page. The page sends each call to portdeck's local proxy, which reaches a Kubernetes service through a kubectl port-forward, or a URL service at its address directly.">
  </picture>
</p>

1. **List.** The services file has one entry per API. A Kubernetes entry names a context, a namespace
   and a port. A URL entry names an http or https address.
2. **Connect.** portdeck runs `kubectl port-forward` for a Kubernetes service, and calls a URL
   service at its address.
3. **Call.** Your browser talks only to portdeck's page. Each call goes through portdeck's local
   proxy, which checks it and sends it on.

## Features

- **A form for each endpoint**, built from the API's OpenAPI document. The viewer is
  Scalar API Reference, served from your own machine.
- **Free-form requests**, for an API with no OpenAPI document.
- **Discovery.** List the services of a cluster namespace, or check addresses you type, and add the
  ones you choose. It lists a cluster context only after you allow it.
- **Read-only services.** An entry added from the page is read-only unless you choose otherwise.
  portdeck then refuses every method except GET, HEAD and OPTIONS.
- **Reconnecting.** A dropped forward is started again, at most 5 attempts in a row.
- **Recent calls.** See the last calls to each service and send one again.
- **A header from the environment.** An entry can name an environment variable that holds an
  `Authorization` value, so the token stays out of the file.
- **A deny-list.** Contexts that match `PORTDECK_CONTEXT_DENY`, such as `prod-*`, are refused before
  any `kubectl` call.

## When to use it

It suits one developer who works on several backend APIs. If you call one API that already has its
own docs page with a request form, use that page. portdeck is not a shared team tool, and it does not
save request collections.

## Limits and safety

- portdeck acts with your own cluster access. A read-write service changes real data when you send it
  a POST, PUT, PATCH or DELETE.
- Read-only and the deny-list are rules in portdeck, not in the cluster. The deny-list does not cover
  URL services.
- Any program on your machine can send calls through portdeck while it runs, with any token it adds.
  It can also reach a running forward's local port directly, without portdeck's checks.
- The page is served on `127.0.0.1` only, and [each call is checked](https://github.com/pyultrasync/portdeck/blob/main/docs/DESIGN.md#the-local-proxy-is-a-security-surface)
  so that other websites cannot use it.
- portdeck sends no telemetry. It contacts the services you list, the addresses you type into the
  address check, and your cluster through `kubectl`. The viewer's `Open API Client` link opens
  client.scalar.com and passes on the page address, which can name your cluster context and namespace.
- Recent calls, with their queries and bodies, are kept in memory and are gone when portdeck stops.
- It does not run on Windows. The tests run on Ubuntu with Python 3.12 and 3.14.
- Before version 1.0, a minor version may change behaviour.

## Documentation

- [Setup guide](https://github.com/pyultrasync/portdeck/blob/main/docs/SETUP.md): [commands](https://github.com/pyultrasync/portdeck/blob/main/docs/SETUP.md#commands), [services file](https://github.com/pyultrasync/portdeck/blob/main/docs/SETUP.md#the-services-file), [settings](https://github.com/pyultrasync/portdeck/blob/main/docs/SETUP.md#settings) and [troubleshooting](https://github.com/pyultrasync/portdeck/blob/main/docs/SETUP.md#troubleshooting)
- [Design](https://github.com/pyultrasync/portdeck/blob/main/docs/DESIGN.md): how portdeck is built, and its safety rules in full
- [Changelog](https://github.com/pyultrasync/portdeck/blob/main/CHANGELOG.md)

Found a problem? [Open an issue](https://github.com/pyultrasync/portdeck/issues). To report a
vulnerability in private, see [SECURITY.md](https://github.com/pyultrasync/portdeck/blob/main/SECURITY.md). To work on the code, see
[CONTRIBUTING.md](https://github.com/pyultrasync/portdeck/blob/main/CONTRIBUTING.md).

## Licence

[Apache-2.0](https://github.com/pyultrasync/portdeck/blob/main/LICENSE). The bundled API viewer has its own
[MIT licence](https://github.com/pyultrasync/portdeck/blob/main/src/portdeck/viewer/LICENSE).
