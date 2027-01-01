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

portdeck is a dashboard you run on your own machine. You list your backend APIs in one small file.
portdeck reads each one's OpenAPI document and gives you a form for calling it.

Say you work on an orders API in a development cluster and an inventory API on your laptop.
portdeck shows both on one page, and opens the `kubectl port-forward` when you press `start`.

![The services list with demo-orders, demo-inventory and demo-shipping, above the API viewer](https://github.com/pyultrasync/portdeck/raw/main/docs/readme-demo.png)

## Features

- **A form for each endpoint**, built from the API's OpenAPI document.
- **Free-form requests**, for an API without one.
- **Discovery.** List a namespace's services in a cluster context you allow, or check addresses you type, and
  add the ones you choose.
- **Read-only services.** An entry added from the page is read-only unless you choose otherwise.
  portdeck then refuses every method except GET, HEAD and OPTIONS.
- **Reconnecting.** A dropped forward is started again, at most 5 attempts in a row.
- **Recent calls.** See the last calls to each service and send one again.
- **A deny-list.** Contexts that match `PORTDECK_CONTEXT_DENY`, such as `prod-*`, are refused before
  any `kubectl` call.

It suits one developer who works on several backend APIs.

## Example

This needs [uv](https://docs.astral.sh/uv/) and no cluster. It makes a small API and a services file:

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

Leave it running. In a second terminal, in the same folder, run:

```sh
PORTDECK_REGISTRY=services.toml uvx portdeck up
```

It prints:

```text
portdeck: dashboard at http://127.0.0.1:8790/
```

If that port is taken, put `PORTDECK_PORT=8791` in front of the command. Open the page, press
`free-form request` on the `demo-hello` row, type `/hello.json` as the `path` and press `send`. The
page shows the answer:

```text
answered with status 200
...
{"message": "Hello from the demo service"}
```

Press Ctrl-C in both terminals to stop, then delete the folder.

## Install

You need macOS or Linux and `uv`. portdeck runs on Python 3.11 to 3.14, and needs `kubectl` for
Kubernetes services.

```sh
uv tool install portdeck
```

Then run `portdeck up`, open the address it prints and add your services from the `Discovery` tab.
Or paste this prompt into your AI coding agent:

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
    <img src="https://github.com/pyultrasync/portdeck/raw/main/docs/how-it-works-light.svg" width="940" alt="Your browser calls portdeck, and portdeck calls your services">
  </picture>
</p>

portdeck sends each call on through a `kubectl port-forward`, or to the service's own http or https
address.

## Safety

- portdeck acts with your own cluster access. A read-write service changes real data when you send it
  a POST, PUT, PATCH or DELETE.
- Read-only and the deny-list are rules in portdeck, not in the cluster. The deny-list does not cover
  services listed by address.
- Any program on your machine can send calls through portdeck while it runs, with any token it adds,
  or reach a running forward's port directly.
- The page is served on `127.0.0.1`, and
  [each call is checked](https://github.com/pyultrasync/portdeck/blob/main/docs/DESIGN.md#the-local-proxy-is-a-security-surface)
  so that other websites cannot use it.
- portdeck sends no telemetry. The viewer's `Open API Client` link sends client.scalar.com the page
  address, which can name your cluster context and namespace.

## Where it can improve

- **Windows.** It does not run on Windows. A tested port would help.
- **macOS tests.** The tests run on Ubuntu with Python 3.12 and 3.14.
- **Open ports.** Needed: a way to keep other programs off a forward's port.

Before version 1.0, a minor version may change behaviour.

## Help

The [setup guide](https://github.com/pyultrasync/portdeck/blob/main/docs/SETUP.md) covers commands, settings and
[troubleshooting](https://github.com/pyultrasync/portdeck/blob/main/docs/SETUP.md#troubleshooting).
[Open an issue](https://github.com/pyultrasync/portdeck/issues) or report a vulnerability
[in private](https://github.com/pyultrasync/portdeck/blob/main/SECURITY.md).

## Licence

[Apache-2.0](https://github.com/pyultrasync/portdeck/blob/main/LICENSE). The bundled API viewer has its own
[MIT licence](https://github.com/pyultrasync/portdeck/blob/main/src/portdeck/viewer/LICENSE).
