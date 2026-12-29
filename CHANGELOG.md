# Changelog

What each portdeck release contains, for someone deciding whether to install it.

## 0.1.0

The first release. It contains:

- A dashboard on `127.0.0.1` that lists your backend APIs from one services file. `portdeck up` starts it.
- Kubernetes services, reached through a supervised `kubectl port-forward` that you start and stop from the page.
- URL services, reached at an http or https address on this machine or on a remote host, with no `kubectl`.
- An API viewer that shows each service's OpenAPI endpoints and sends the requests you compose in its form.
- A free-form request form for each service, with or without an OpenAPI document.
- A list of recent calls for each service, kept in memory only, from which a call can be sent again.
- A `Discovery` tab that finds services in a cluster context you allow, or checks addresses you type, and adds the ones you choose.
- Adding, editing and removing services from the page. The commands `portdeck edit` and `portdeck remove` change the same file.
- Services added from the page are read-only unless you choose read-write. A read-only service refuses every method except GET, HEAD and OPTIONS.

It runs on macOS and Linux with Python 3.11 to 3.14. The [README](https://github.com/pyultrasync/portdeck/blob/main/README.md) has a quick start and the safety limits, and the [setup guide](https://github.com/pyultrasync/portdeck/blob/main/docs/SETUP.md) describes every command and setting.
