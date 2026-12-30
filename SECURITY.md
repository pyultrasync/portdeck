# Security policy

## Which versions get a fix

Only the latest release gets security fixes. Before you report, check that the problem is still
there in the latest release.

## Report a vulnerability in private

Report it on this repository's private reporting page, which needs a GitHub account:

<https://github.com/pyultrasync/portdeck/security/advisories/new>

Please do not open a public issue for a vulnerability.

Say which version you ran (`portdeck --version`), the steps that show the problem and what someone
could do with it. Leave out real tokens, passwords and the names of private services.

What portdeck guards is described in
[the design](https://github.com/pyultrasync/portdeck/blob/main/docs/DESIGN.md#safety-requirements-binding-on-v1),
and what it does not in
[Safety in the setup guide](https://github.com/pyultrasync/portdeck/blob/main/docs/SETUP.md#safety).
