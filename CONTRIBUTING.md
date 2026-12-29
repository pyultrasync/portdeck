# Contributing to portdeck

## Report a problem

Open an issue:

<https://github.com/pyultrasync/portdeck/issues>

Say which version you ran (`portdeck --version`), your operating system, what you did, what you
expected and what happened. Leave out real tokens, passwords and the names of private services.

Do not report a vulnerability there. Follow the
[security policy](https://github.com/pyultrasync/portdeck/blob/main/SECURITY.md) instead.

## Run the checks

To try a change, work from a clone of the repository. The setup guide lists
[what the checks need](https://github.com/pyultrasync/portdeck/blob/main/docs/SETUP.md#requirements).
Then run these commands in the clone:

```sh
uv sync --frozen
uv run ruff check . --no-cache
uv run pytest -q
```
