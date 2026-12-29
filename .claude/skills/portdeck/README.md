<img src="https://github.com/pyultrasync/portdeck/raw/main/docs/portdeck-mark.png" alt="portdeck" width="64">

# portdeck

Trying the endpoints of several backend APIs means writing each request by hand. This plugin helps
Claude set up the open source dashboard [portdeck](https://github.com/pyultrasync/portdeck) on your
own machine: one page that lists your APIs, reads their OpenAPI documents and gives you a form for
calling them. It reaches a Kubernetes service through `kubectl port-forward`, and an http or https
address directly.

## What Claude does

1. Checks the requirements: macOS or Linux, `uv`, and `kubectl` only for Kubernetes services.
2. Finds your local and dev services, or says that nothing fits and changes nothing.
3. Shows you the exact services file entries and every command it would run.
4. Waits for your yes.
5. Installs portdeck, adds the entries, starts it and reports how to open the page and how to undo.

## Try it

- "Set up portdeck for the APIs running on this machine."
- "Add the services in my kind-dev cluster's orders namespace to portdeck. Show me before you change anything."
- "Remove portdeck and the entries you added."

## Good to know

- portdeck runs on macOS and Linux, for one person on one machine. It serves its page on
  `127.0.0.1` only.
- Every entry is read-only unless you ask otherwise: portdeck then refuses every method except GET,
  HEAD and OPTIONS for that service.
- Claude never points portdeck at a production service or a production cluster context. When it
  cannot tell, it leaves the service out and asks.
- portdeck acts with your own kubeconfig access, and a forward's local port can be reached by any
  program on your machine.

## What it runs and installs

The plugin is one text file of instructions, with no hooks, no servers and no scripts of its own.
Before your yes, Claude runs only read-only commands: it lists listening ports and Kubernetes
context names, lists services in the contexts you confirm, and asks a likely API for its OpenAPI
document with a plain GET. After your yes, Claude installs `portdeck` from PyPI with
`uv tool install`, writes the entries to the services file and starts `portdeck up`. Claude never
enters, copies or reads a credential, token, key or kubeconfig secret.

## Privacy

The plugin sends nothing to its authors and has no tracking. portdeck sends no telemetry: it
sends requests only to the services its services file names, to an address you type into its
address check, and to your cluster through `kubectl`. Its list of recent calls is kept in memory
only. While Claude works, it reads your project and the output of the commands above, as it does in
any other session.

## Help

[Open an issue](https://github.com/pyultrasync/portdeck/issues). Do not paste private data into it.
Licence: Apache-2.0.
