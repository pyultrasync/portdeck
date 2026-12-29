# portdeck design of record

Settled after a build-or-adopt review of the existing tools. This is the design of record;
change it in the same pull request as any change to what it says.

## What it is for

One local page from which a developer can reach the backend services they work on and
exercise their HTTP APIs. A service is one of two kinds: a Kubernetes service portdeck
port-forwards, or a URL service at a local or remote address:

1. **Register** services in one file: a name; for a Kubernetes service its context,
   namespace, target (a service or pod), remote port and the local port to use, or for a URL
   service its `address`; where the OpenAPI document is served, an environment label, and
   whether the service is read-only.
2. **Port-forward** to each registered Kubernetes service on the local port the registry
   names; a URL service is reached at its address and portdeck starts no `kubectl` for it.
3. **Discover** every endpoint from the service's OpenAPI document.
4. **Show the schema** for each endpoint: parameters, body fields, types, enums, required
   fields.
5. **Compose and send**: an interactive form fills path and query parameters into the URL
   for a GET, or builds the JSON body for a POST, then sends it and shows the response.

A target is either a Kubernetes service reached with `kubectl port-forward`, or a URL service,
an http or https base address named by a services-file entry's `address` key (another
orchestrator's forward, an SSH tunnel, local Docker or Compose, a remote host). An address entry
loads and `portdeck services` lists it, `portdeck forward` and `portdeck up` check it once (see
the supervisor below), `portdeck serve` shows it as a catalog row, and the page's add routes
add one, which the running app serves at once.

Data does not go only to a forwarded service. Requests, responses and OpenAPI documents go to
a forwarded Kubernetes service, to a URL service's address and, through `kubectl`, to the
cluster, as "Data stays on the machine" below sets out. A URL service's address carrying a user
name or password is refused, the relay never sends the portdeck token or `Cookie`, a redirect is
followed only by the spec fetch and only to the same scheme, host and port (see "Spec refusals"
below), and certificates are always verified. The deny list guards what portdeck starts and
not what the user starts: it is checked before any `kubectl` call portdeck makes, and a URL
service, which the user starts and portdeck never does, is never checked against it.

## The decision: wrap, do not build from scratch

No existing tool does all five together. Tools that forward ports do not render API
documents with a request form, and tools with a request form do not forward ports.
portdeck therefore builds only the glue and adopts the rest:

| Piece | Owner | Notes |
|---|---|---|
| Service registry | portdeck | one TOML file, machine-local and gitignored |
| Port-forward supervisor | portdeck | drives `kubectl port-forward` as a child process |
| Local same-origin proxy | portdeck | sends the page's requests on to the forwarded port, or to an address entry's address, avoiding CORS |
| Spec fetch | portdeck | reads each service's OpenAPI document through the forward, or from an address entry's address |
| API reference and request form | Scalar API Reference (MIT), adopted | configured with `defaultRequestBodyView: 'form'`, its schema-driven body form, which meets need 5 by configuration |

Swagger UI was rejected for need 5 because its request body editor is a plain text area.
Writing a schema form from scratch was rejected because Scalar already has one.

Expected size of v1, tests included: about 1,500 to 3,000 lines.

## Safety requirements (binding on v1)

One rule governs settings. New behaviour ships on by default; a setting is added only where a change spends, publishes outward or deletes irreversibly.

### The local proxy is a security surface

A proxy on localhost that sends requests to internal services can be reached by any web
page open in the same browser, through cross-site requests and DNS rebinding. Every
proxied call must therefore pass all of these checks:

- the server binds `127.0.0.1` only, never `0.0.0.0`;
- a request whose `Host` header is not this server's own loopback host and port is
  refused;
- a non-GET request must carry a custom header that a cross-site form cannot send;
- a request whose `Sec-Fetch-Site` header is present and not `same-origin` is refused; when it
  is `none`, an address typed into the browser, the refusal line tells the user to open the
  portdeck page instead of naming a cross-site request;
- no `Access-Control-Allow-Origin` header is ever sent;
- a per-process random token, embedded in the served page, must be presented on every
  proxied call.

The spec route, `GET /spec/{service}`, passes the same checks as every proxied call. It
reads the service's `openapiPath` on request: for a Kubernetes service from `127.0.0.1` at
its `localPort`, and for an address entry from its `address`, over http or https, the path
joined after any path the address already carries, with no
caching, and returns the document only when it parses as JSON or YAML and declares an `openapi` or
`swagger` version; otherwise it answers one readable line naming the service and the
reason. One reader, `read_document`, tries JSON first and reads the text as YAML only when that
fails; the page always receives JSON. A YAML tag never creates an object: a tag outside the
standard scalars, lists and maps is refused. Mapping keys, dates and any value JSON cannot carry
are kept as their text, as are unquoted `yes`, `no`, `on` and `off`. A YAML document whose aliases
expand past `SPEC_MAX_BYTES` is refused with 413, and one whose alias refers to itself is refused.
The probe and the address check read each answer through the same reader and ask no extra path.
A service may name a local document file with
`openapiFile` in place of `openapiPath`, never both. The spec route then reads that file on
request, with no caching, after the same checks, and returns it through the same validation
as a fetched document; nothing is fetched over the network. A missing or unreadable file, or
one that fails validation, answers the same one readable line naming the service and the
reason. A document larger than `SPEC_MAX_BYTES` (10 MiB, 10485760 bytes), fetched or local,
is refused with 413 and one readable line naming the service and the limit; the route stops
reading once it holds more than the limit. The page treats that refusal as final and does
not retry it. A service that sets neither `openapiPath` nor `openapiFile` has no API document: after the
same checks the spec route answers `SPEC_FINAL_STATUS` with the one line `spec unavailable
for <name>: no API document is registered` and makes no request. The page requests no
document for such a service, under `serve` and under `up`: its row's document cell shows
`no API document` from first paint, with no operation count and no `load again`, and its
forward controls work as on any other row.

The viewer route, `GET /viewer/standalone.js`, serves the packaged copy of the pinned API viewer
build, `src/portdeck/viewer/standalone.js`, with its licence notice in the same directory. It
passes the loopback client, `Host` and `Sec-Fetch-Site` checks through the same code as every
proxied call. A script tag cannot carry the token, so in its place the route requires
`Sec-Fetch-Site: same-origin` to be present, and refuses an `Origin` that is not this server's
own. It makes no upstream request and has no setting. The page loads its viewer from this route in
every mode and names no outside host to load anything from.

The status route, `GET /status`, passes the same request checks as every proxied call,
through the same code, and makes no upstream or `kubectl` call. It answers a JSON list with
one entry per registered service, in services-file order, and each entry carries exactly
three fields: `name`, `state` and `reason`. Under `portdeck up`, `state` is the service's
live state, one of `starting`, `running`, `retrying`, `needs-login`, `denied`, `failed`,
`stopped` or `not-answering`, and `reason` is one of the supervisor's fixed reasons: `launching kubectl
port-forward`, `kubectl reported forwarding`, `kubectl login expired`, `cluster refused the
connection`, `forward exited after running`, `forward ended without running`, `kubectl could not be started`, `context
matches the deny-list`, `local port already in use`, `supervisor stopped`, `kubectl ended by a stop signal`, `the address accepted a connection` or `nothing accepted a connection at the address`. A service with no live state yet, and every
Kubernetes service under `portdeck serve`, gets the not-started entry: state `not-started`, reason
`forward not started`. A service whose context matches the deny-list is listed as `denied`,
and the status read is still answered. The report never carries the context, namespace,
target, local or remote port, environment label, token or any `kubectl` output, in any form,
except that a forward that failed for good on a missing context or a not-found resource
carries, as its `reason`, exactly one of two fixed wordings built only from the parsed
`kubectl` line: `failed: context "<name>" does not exist` or `failed: <resource> "<name>" not found`;
the context name, or the resource kind and name, appears only there and nowhere else.

### Spec refusals: final and retried

The spec route answers each refusal that waiting cannot fix with `SPEC_FINAL_STATUS` (422),
and the size limit keeps 413. The page shows either once, with its reason, and does not
retry it. The final refusals are: not a JSON document, not a JSON or YAML document, holds a YAML
tag, key or alias that cannot be carried as JSON, declares no openapi or swagger
version, local document not found, cannot read local document, upstream answered 404 or
any other 4xx except 408 and 429 (`SPEC_RETRIED_CLIENT`), upstream answered any 3xx except
304 (`SPEC_REDIRECT_RETRIED`) that the fetch does not follow, and larger than `SPEC_MAX_BYTES`.
Two refusals stay 502 and are retried every `LOAD_EVERY_MS` (1 s), at most `LOAD_ATTEMPTS`
(20) times: nothing answering on the local port, when the forward is not answering yet, and
any other non-2xx upstream answer, 304, 408 and 429 and a server error included. Every reason
line is unchanged except the nothing-answering one, whose remedy depends on the command.
Under `serve`, and under `up` with the page's start control off, it ends
`; is portdeck forward running?` (`SPEC_REMEDY_SERVE`). Under `up` with the start control
shown, it ends `; see the row's forward state; press start if it shows not forwarding`
(`SPEC_REMEDY_UP`) and does not name the forward command.

The spec fetch follows a 301, 302, 303, 307 or 308 whose `Location`, resolved against the URL just
asked, has the scheme, host and port of the service's own base address, at most
`SPEC_REDIRECTS_MAX` (3) times. Host case does not matter and an omitted port is the scheme's
default. Each target is checked before anything is sent to it. Each request carries the same headers
and the same trusted certificate file as the first, and no cookie an earlier answer set. A redirect
that leaves that scheme, host and port, carries a user name or password, or comes after the last
allowed one is refused with one line naming the service, the status, the target and why. The target
is shown without its user name, password, query and fragment, cut to `SPEC_REDIRECT_SHOWN` (200)
characters. Behind a forward the own address is `127.0.0.1:<port>`, so a redirect naming the
in-cluster host is refused. A redirect with no `Location`, and any other 3xx but 304, is refused as
`upstream answered <status> with no redirect to follow`, and one whose `Location` names no host,
such as `mailto:`, as `upstream answered a redirect whose Location is not an address`. The
registered address and document path are never rewritten. The relay hands every redirect back
unfollowed.

The spec fetch waits at most `SPEC_FETCH_TIMEOUT` (10 s) on each request, for every service. A local
port that accepts the connection but sends no answer within that bound is
answered with `SPEC_FINAL_STATUS` and the timed-out line
`spec unavailable for <name>: no answer from 127.0.0.1:<port> within 10 s` (`SPEC_TIMED_OUT`),
distinct from the nothing-answering line. The page shows it once, offers load again and does
not retry it. A refused connection keeps its 502 and is retried as before. For an address entry
both lines name the address in place of `127.0.0.1:<port>` and name no forward: the
nothing-answering line is `spec unavailable for <name>: nothing answering on <address>`, with
no remedy, and the timed-out line is `spec unavailable for <name>: no answer from <address>
within 10 s`.

A service may state its own wait for its proxied calls with `callWaitSeconds`, a whole number of
seconds from 1 to 86400; the default is 30 s. The wait limits silence, not the whole call: it bounds
connecting, each stretch in which the service takes none of the request and each stretch in which no
part of the answer arrives, so an answer that keeps arriving is not cut off. A connected call that
outlasts its wait, before or in the middle of the answer, is refused by name: the relay answers 502
with the one line `upstream timed out: <name>: it kept portdeck waiting longer than <seconds> s`
(`RELAY_TIMED_OUT`), passes on no part of the answer and keeps the call in the call history as one
with no answer, status 502. A connection not made within the wait stays `upstream unreachable:
<name>`. The spec fetch and the probes never use this wait.

The relay reads a service's answer in pieces and passes on at most `RELAY_MAX_BYTES` (50 MiB,
52428800 bytes), counted after any `Content-Encoding` is undone and never taken from
`Content-Length`. An answer of exactly that size is passed on whole. Once the total passes it, the
relay stops reading, closes the connection to the service and answers 502 with the one line
`upstream answer refused: <name>: it is larger than the 50 MiB limit` (`RELAY_TOO_LARGE`); no part
of the answer is passed on. The call is kept in the call history as one with no answer, status 502.
The limit covers every service, with no setting.

An address whose certificate is not trusted is answered once, as a final outcome. When a
certificate-verification error (`ssl.SSLCertVerificationError`) sits anywhere in the failure's
cause or context chain, the spec route answers `CERT_UNTRUSTED_STATUS` (`SPEC_FINAL_STATUS`,
422) with `spec unavailable for <name>: the certificate of <host> is not trusted`, and the
relay answers the same status with `upstream unreachable: <name>: the certificate of <host> is
not trusted`. The page shows the line once and does not retry. Certificate verification stays
on; nothing skips or relaxes it. Any other connection failure keeps its line and its retry.

### Kubernetes context and credentials

- Every `kubectl` call passes `--context` explicitly, except one: the read-only listing of
  context names, `kubectl config get-contexts --output=name`, which contacts no cluster. The
  kubeconfig's current context is never used implicitly.
- Each service shows its environment label on the page.
- A service marked `readOnly` refuses any method except GET, HEAD and OPTIONS, at the
  proxy and not only in the page.
- The page marks each read-only service before any write is tried: its catalog environment
  cell and its viewer configuration title end with `read-only: GET, HEAD, OPTIONS only`
  (`READ_ONLY_MARK`), keyed on the same `readOnly` field and method set the proxy refuses on.
- An optional deny-list of context-name patterns refuses matching contexts before any
  `kubectl` call.
- The proxy and the spec route refuse, with 403 and before any upstream call, a service
  whose context matches the deny-list. An address entry names no context, and the deny-list
  is not consulted for it.
- When a forward fails, the supervisor tells an expired login apart from a dropped
  connection. It retries a dropped connection with a bounded backoff. An expired login
  shows a "needs login" state instead of retrying in a loop.
- The supervisor is run by `portdeck forward` and by `portdeck up`, which runs it beside
  the dashboard; no other command starts `kubectl`. It makes at most 5 attempts per service
  per run. The wait before the next attempt starts at 1 s, doubles each time and is capped
  at 30 s, so the waits between the 5 attempts are 1, 2, 4 and 8 s. A forward that ran and then exited, and a cluster that refuses the connection,
  are retried within that cap. An expired login gives `needs-login` after 1 attempt, with
  no retry. A credential plugin that exits with an error gives `needs-login` the same way.
  A context that `kubectl` says does not exist, or any resource it says is not found (a line
  `Error from server (NotFound): <kind> "<name>" not found` with a non-empty name), gives
  `failed` after 1 attempt, with no retry and no wait; its live-state reason is `failed: context "<name>" does not exist` or
  `failed: <resource> "<name>" not found`, built only from the parsed context name or resource
  kind and name (`forward ended without running` when that name holds a `"`), and the `kubectl` line that names the missing context or resource
  is printed once when the forward stops and is its final output. A denied context gives `denied` with no `kubectl` call. A `kubectl` that cannot be started,
  because it is not found or permission is denied, gives `failed` after 1 attempt, with no
  retry and no wait; its live-state reason is `kubectl could not be started`, and its final
  output names the not-found or permission-denied cause. Empty output and any output it
  does not recognise give `failed`, with the final output, once the cap is used up; none is
  ever read as running. The report
  states are exactly `running`, `needs-login`, `denied`, `failed`, `stopped` and `not-answering`. A forward
  ended by a stop, of the whole supervisor or of that one service from the page, is reported
  `stopped` with its attempts and detail as before; a service that had already given
  `needs-login`, `denied` or `failed` before the stop keeps that state.
  A forward whose `kubectl` ends with exit status 0, or is ended by SIGINT or SIGTERM, when
  portdeck did not stop it itself, is a stop: it is reported `stopped` with reason `kubectl
  ended by a stop signal`, after that attempt, with no retry and no wait, and prints `<name>:
  kubectl ended by a stop signal; not retrying` once. Every other exit is retried as above.
  With `PORTDECK_FORWARD_STEADY_SECONDS` at a whole number of seconds, at least 1, a
  forward that stayed up at least that long, counted from when `kubectl` reports forwarding
  until it exits, has its attempt count put back to zero after the wait that follows it, so
  its next launch is attempt 1 again and only quick repeated failures reach the 5-attempt
  stop. A forward that never reported forwarding never earns a reset. Blank or unset is the
  default and means 60 seconds; `false`, `off` or `no` turns it off: at most 5 attempts per
  service per run, never reset. The waits, the report states and the final report do not
  change.
- Stopping the supervisor ends every running `kubectl port-forward` child promptly. It asks
  each child to terminate, waits at most 5 s for it to exit, then kills it and reports the
  kill, and it waits for every child so none is left behind. `portdeck forward` uses the
  same stop when it is interrupted, so it ends all of its forwards. While it waits on its
  forwards it wakes at least every 0.5 s, so an interrupt that lands just before a wait
  begins is still seen.
- While it runs, the supervisor keeps each service's live state on its stop: `starting`,
  `running` or `retrying`, then one of `needs-login`, `denied`, `failed` or `stopped`.
  Each state comes with a reason from a fixed list in the code, never from `kubectl`
  output. The final report and what `portdeck forward` prints do not change.
- `portdeck forward` also takes a services file's address entries. For each it starts no
  `kubectl` and does not apply the deny-list; it checks once, sending no bytes, whether anything
  accepts a TCP connection at the address's host and port (the scheme's default when none is
  given), closes that connection at once and never checks again. The entry is reported
  `running` with reason `the address accepted a connection`, or `not-answering` with reason
  `nothing accepted a connection at the address`; neither the report nor the live state carries
  the address, host or port. A file holding only address entries prints its rows and exits at
  once: 0 when every entry answers, 1 otherwise. Beside Kubernetes services the address rows
  are printed with the rest, in services-file order, and the run ends and exits as before. The
  check is in `src/portdeck/ports.py`; tests answer it in `tests/conftest.py`.
- Before it starts a service's forward, the supervisor asks whether that service's
  `localPort` is free on `127.0.0.1`. If it is taken, it prints one line naming the service
  and the port, starts no `kubectl` and makes no retry; the service's live state is `failed`
  with reason `local port already in use`, and the other services start as usual. A service
  already being supervised is reported as already running without the check. Before
  `portdeck serve` or `portdeck up` reads or creates the services file or takes the claim, it
  asks whether the dashboard port can be bound on `127.0.0.1` and then on `0.0.0.0`; if either
  is held, the command prints one line naming the port, the held address and, when
  `lsof -nP -iTCP:<port> -sTCP:LISTEN -Fc` can read it, the holding process's name, creates
  no file, starts no forward and no server, and exits 2. Both checks are in
  `src/portdeck/ports.py`; tests replace its probes in `tests/conftest.py`, so no test opens a
  socket, and `lsof` runs through the one place `ps` and `kill` run.
- With `PORTDECK_PAGE_DISCOVERY` on, `portdeck up` also serves `GET /discovery/listening`. Each
  request runs `lsof -nP -iTCP -sTCP:LISTEN -Fcn` once, through the one place `ps` and `kill`
  run. It answers a JSON list of `port` and `process` pairs in port order: the TCP ports
  listening on `127.0.0.1`, `::1` or every address (`*`), less the dashboard port and every
  Kubernetes service's `localPort`. lsof's `p` (process id) lines only separate one process from
  the next; no process id is kept, answered, looked up or signalled. It opens no connection.
  When lsof cannot start, runs past 5 s or exits non-zero, it answers 502 with the one line
  `lsof could not list the listening TCP ports` and none of lsof's output. It passes the same
  request checks as a proxied call. `portdeck serve` never serves it, and with the setting off
  it answers as any unknown route.
- After the services file loads and before any forward starts, `portdeck up` and
  `portdeck forward` take an exclusive claim on that file: an advisory `flock` on an
  owner-only (`0600`) file named `.<name>.claim` beside the services file's resolved path,
  in `src/portdeck/claim.py`. If another run holds the claim, the run prints one line naming
  the services file, starts no forward and no server, and exits 2; it never waits. The claim
  is released when the run ends, and the kernel drops it if the run crashes, so a claim file
  left behind never blocks the next run.
  When a run ends with every forward it started ended and the claim file recording none, it
  removes the claim file while it still holds the claim, after it removes the holder file and
  before it releases the claim; a run killed without its cleanup leaves the file for the next
  run. A run that takes the claim then checks, by device and inode, that the claim file's
  path still names the file it locked; if not, it tries again, at most 3 times, so two runs
  never hold the claim on one services file at once.
  The run holding the claim also writes an owner-only (`0600`) file named `.<name>.holder`
  beside it, holding one JSON object: its process id under `pid` and, for `portdeck up` only,
  its dashboard port under `port`. It removes the file before it releases the claim. A refused
  run reads that file and names the holder's process id in its refusal line, and the dashboard
  port when one is recorded; a holder file that is missing, unreadable or malformed gives the
  refusal line without them. No process id in the holder file is ever looked up or signalled.
  While a run holds the claim, the claim file records each live forward as one JSON line
  holding its process id and its full `kubectl` command, sorted by process id. The record is
  rewritten in place through the held descriptor, one forward at a time, when a forward starts,
  when a retry replaces its process and when its process ends, so the lock is never dropped.
  It is empty once every forward has ended. With `PORTDECK_UP_END_LEFTOVERS` on (on when
  absent or blank; `0`, `false`, `off` or `no` turns it off), `portdeck up`, once it holds the
  claim and the dashboard port is free and before any forward starts, reads the record a run
  that died without cleanup left. For each recorded process id it runs
  `ps -ww -o args= -p <pid>`, and only when the output equals the recorded command joined by
  single spaces does it run `kill -TERM <pid>`. A recorded id that now runs
  anything else is named in one line and left alone; an id that is gone is skipped. No process
  id that is not in the record is ever looked up or signalled. `ps` and `kill` are run only
  through `_run_once` in `src/portdeck/forward.py`; tests replace it in `tests/conftest.py`.
  `portdeck serve` neither takes nor checks the claim.
- `portdeck up` prints the dashboard address, serves the dashboard on `127.0.0.1` and runs
  the same supervisor beside it in one process. The dashboard serves until `up` is
  interrupted, whatever the forwards do. When every forward has ended, `up` prints each
  service's final state once and keeps serving. When it is interrupted, or the server stops,
  it stops the server first, then uses the same stop to end every forward and waits for each
  one, prints each service's final state if they were not already printed, prints
  `portdeck: up stopped` and exits 0. If the server raises, it ends every forward the same
  way and the error is not caught.
- `portdeck up` and `portdeck forward` treat a terminate signal (SIGTERM, a plain `kill`)
  exactly as an interrupt: while the server runs or the forwards are waited on, SIGTERM
  raises the same interrupt, so every forward ends, the same lines print and the exit code
  is the interrupt's. The SIGTERM handler installed before the command started is put back
  when it returns, on every path. The server's own signal capture puts the command's
  handler back and raises the signal again once it has shut down, so the handler that ends
  the forwards is the one that fires.
- With `PORTDECK_UP_DEFER_FORWARD` on (on when absent or blank and `PORTDECK_PAGE_FORWARD`
  is on, off when absent or blank and it is off, read with the other settings), `portdeck up`
  serves the dashboard and starts no forward at launch unless services are named on its
  command line, which still start; each other service's status is `not-started` until the
  page's start control starts it. Set explicitly on, the setting needs
  `PORTDECK_PAGE_FORWARD` on: without it, `up` prints one line and exits 2 before it creates
  the services file, takes the claim, checks the port, starts any forward or starts the
  server. No other command reads or refuses the setting.
- `portdeck up` also takes a services file's address entries. At launch it checks every address
  entry in the file once, the same check `portdeck forward` makes, whether
  `PORTDECK_UP_DEFER_FORWARD` is on or off and whether or not services are named on its command
  line. It starts no `kubectl` for one, and the entry's live state is `running` or
  `not-answering` with the reasons above. Kubernetes services start at launch as before.
- Under `portdeck up`, each spec or relay request for an address entry first checks that entry
  alone, with the same check, after the request checks and the read-only rule and before any
  upstream call. Its live state follows the result. While it is not answering, the request is
  refused with 502 and one line, `refused: <name> is not answering at <address>`, and nothing
  is sent. No timer re-checks it. Each page load first checks every address entry the services
  file still names once, all at once, before the page is rendered; a `/status` read never
  checks one, a removed entry is never checked again, and Kubernetes services are unchanged.
  An add from the page checks each address entry it joined once, all at once, before it answers.
- `portdeck serve` makes the same address checks as `portdeck up`, on each page load and on each
  spec or relay request for one entry, with no timer; it starts nothing.
- `portdeck up` takes optional service names (`portdeck up demo-orders sample-billing`).
  With none it starts every registered service's forward, as above. With names it starts at
  launch only the forwards of the services named, each once, in services-file order; a name
  is matched exactly against the registered names. The dashboard still lists every
  registered service, and the ones not started show `not-started`. If any name is not
  registered, `up` prints one line, `portdeck: not in the services file: <names>`, naming
  each unregistered name once, and exits 2 after the services file loads and before it
  takes the claim, ends leftovers, starts any forward or starts the server.
- While `portdeck up` runs, each page, `/status` or per-service request first re-reads the
  services file. A service held in memory that the file no longer names, matched exactly by
  name, leaves the running app: the next page omits its row, its spec, proxy and forward
  routes answer 404 `unknown service: <name>`, its probe answers `refused`, and its forward
  ends once through the same stop as the page's stop control. Every other service, its
  routes and its forward are untouched. A file that cannot be read, is blank or fails the
  services loader's validation changes nothing. A service added or edited by hand is picked
  up at the next start. `portdeck serve` never re-reads the file.

### Data stays on the machine

- No request, response, OpenAPI document or credential is sent anywhere except to the
  forwarded service, to an address entry's address and, through `kubectl`, to the cluster.
- The relay may send to an address entry's `address`, over http or https, with the request
  path joined after any path the address already carries. The read-only rule still applies:
  a `readOnly` address entry refuses any method except GET, HEAD and OPTIONS before any
  upstream call. The deny-list is not consulted for an address entry. The relay follows no
  redirect, the spec fetch follows one only to the same scheme, host and port, and certificates
  are always verified.
- Scalar's `proxyUrl` is never set to a hosted proxy. The renderer is pinned to an exact
  version.
- Credentials are never written to the page, browser storage or logs. The one exception: the
  query and body of a call already sent through this running portdeck may be shown on the page,
  as text, when a person chooses that call, though either may hold a credential that person
  typed. A credential portdeck itself holds or adds, a default-header value included, never
  appears there.
- A services-file entry may set `defaultHeader`, one header name, and `defaultHeaderEnv`, the
  environment variable holding its full value, both or neither. The relay and the spec fetch
  add that header through one helper, `_with_default_header`, after every check has passed,
  reading the variable at send time and sending it only to the service's own scheme, host and port.
  The same header filled in on the form wins, matched in any case; a blank value or a bare
  `Bearer`, which the viewer sends for an unfilled credential field, does not count. An unset,
  empty or illegal value answers 422 with one line naming the variable, never the value, and
  nothing is sent. Only the two names are stored. A header the relay never sends is refused
  when the file loads. Probes and address checks never carry it.
- An https address entry may set `trustedCertificateFile`, the path of a PEM file. The relay,
  the spec fetch and `POST /probe/{service}` build their client through one helper,
  `_service_trust`: httpx's default context, certificate and host name verification on, with
  that file's certificates added to its authorities, for that service alone. The file is read
  afresh each time and only its path is stored. A missing, unreadable or invalid file answers
  422 with one line naming it, before any connection and with no fallback; the spec route
  answers so for an entry with a local document too. The loader refuses the key on a Kubernetes
  entry or an http address. An entry without the key connects as before, and the check of a
  typed address never uses one.
- The relay sends no `Origin`, `Referer`, `sec-*`, `Proxy-Authorization`, `Forwarded` or
  `X-Forwarded-*` header, no per-connection header (`Connection`, `Keep-Alive`,
  `Proxy-Connection`, `TE`, `Trailer`, `Transfer-Encoding`, `Upgrade`, or a name the incoming
  `Connection` header lists, except `Authorization`, `Content-Type`, `Accept`, `Accept-*` and
  `User-Agent`), and never the portdeck token, the portdeck request header or `Cookie`. Names
  match in any case, for every service, with no setting. Every other header passes unchanged.
- portdeck writes one line to stderr per request, when it ends:
  `portdeck: request <time> <method> <path> <status> <ms>ms`, with local time and offset to the
  millisecond and the duration from a monotonic clock. A request that raises gets its line with
  status 500. The line carries the path alone, never the query string, a header or a body. The
  page's status poll, `GET /status`, writes no line when it answers 2xx; a refused or failed
  status poll writes its line as any other request does.
  uvicorn's own access log, which prints the query string, is switched off where the listener
  starts.
- uvicorn's own `date` and `server` headers are switched off in the same place, with no setting, so
  a relayed answer carries the service's own values, once each. portdeck's own answers carry
  neither.
- The running portdeck keeps, per service and in memory only, the newest
  `CALL_HISTORY_MAX` (50) calls the relay sent, each with its method, path, query, body and
  answer status, in `src/portdeck/call_history.py`. A body is kept up to
  `CALL_BODY_MAX` (65536 bytes) and marked when cut; the service still receives all of it. No
  request header, default header, response header or response body is kept. A call that got no
  upstream answer keeps the status portdeck returned and is marked as not answered; a call
  refused before sending is not kept. Nothing is written to a file or a log, a removed
  service's calls are dropped, and every start begins empty. There is no setting.
  `GET /calls/{service}`, served under `up` and `serve`, passes the same request checks as every
  proxied call, through the same code, and answers that service's kept calls as a JSON list,
  newest first, whether or not its forward is running. Each entry carries exactly seven
  fields: `method`, `path`, `query`, `body`, `exact`, `status` and `answered`. `exact` is false
  when the body text is not the whole body sent: it was cut, or it is not UTF-8. No header,
  default-header value or response body is in the answer. The read changes nothing and makes no
  upstream or `kubectl` call. `tests/test_call_history.py` checks this.
- Every services row has a `recent calls` button, under `up` and `serve`, with no setting. It
  opens `#portdeck-history` and reads `GET /calls/{service}` once; a service with no kept calls
  gets one line saying so. Choosing a call shows its method, path, query and body through
  `textContent` only, and sends nothing. The query and body are on the page only then, never in
  browser storage, the page address or a log. `send again` sends that call once through
  `/proxy/{service}`, past every check, with its method, path, query and body unchanged, and
  shows the answer's status or portdeck's refusal as one line; a redirect is not followed.
  Headers are not kept, so a typed header is not sent again, and a body that parses as JSON goes
  as `application/json`. A call whose `exact` is false, or that the browser would change or
  refuse to send, gets one line and no `send again`. portdeck marks its own refusals with the
  header `x-portdeck-refused`, and the relay drops that name from a service's answer.
  `tests/test_page_history.py` checks this.
- Every services row, one with no API document included, has a `free-form request` button, under
  `up` and `serve`, with no setting. It opens `#portdeck-free` for a method, path, query, headers
  and body. One `send` press sends exactly one request through `/proxy/{service}`, past every
  check; opening, typing and the status poll send none. The request goes as typed or not at all: a
  path or query the browser would rewrite, a body on GET or HEAD, and a header the browser or the
  relay would drop, change or join get one line and nothing is sent. A blank value or a bare
  `Bearer` is refused because the relay treats it as unfilled. The body goes as bytes, so no
  `Content-Type` is added. The browser still adds its own headers, and `no-store` keeps its cache
  from answering. Status, headers and body show through `textContent` until the next send, and a
  redirect is not followed. Typed headers are only in the form's field, cleared when another
  service's form opens or the service leaves, never in browser storage, the page address, the call
  history or a log; the query and body are kept in the call history as for any call.
  `tests/test_page_free_request.py` checks this.
- The root page loads Scalar API Reference `1.77.0` from `/viewer/standalone.js`, pinned by a
  `sha384` integrity hash, with `telemetry`, default fonts and the agent switched off. Each
  service is one configuration titled with its name and environment label. It reads
  `/spec/{service}` and sends to `/proxy/{service}` followed by the document's base path. The
  base path is the path of the first `servers` entry, or a Swagger 2 `basePath`; the
  document's scheme, host and port never decide where a call goes. The spec route sends it in
  the `x-portdeck-base-path` header. Template variables take their declared defaults, and a
  relative server address is resolved against the document's own address, or against the
  service's base address for a local file. A path the registered address already carries is
  not added twice. A base path that is missing, malformed, or holds a doubled slash, a
  backslash, an encoded dot segment or an unfilled variable adds nothing. A free-form request
  is sent exactly as typed. `tests/test_viewer_base_path.py` checks this. Its `customFetch`
  adds the token and the custom header only to same-origin requests.
- The page's own style rules never reach inside the viewer. Every selector starts with
  `#portdeck-catalog `, `#portdeck-rail ` or `.portdeck-panel > section `, or is exactly one of
  those three names, with no `+` or `~` combinator. Ten selectors are the only others, each
  matched whole: the layout rules `#portdeck-shell` and `#portdeck-shell > .portdeck-panel`, and
  the text rules `#portdeck-shell > footer`, `#portdeck-viewer-empty`,
  `#portdeck-discovery-empty` and `#portdeck-press-off`, none of which is the mount, an
  ancestor of it or inside it. The viewer mounts on `<div id="app">`, a `div` outside every
  section.
  The other four are the hidden-rail layout rules
  `#portdeck-shell:has(#portdeck-rail-toggle[aria-expanded="false"])`,
  `#portdeck-rail:has(> #portdeck-rail-toggle[aria-expanded="false"])` and that rail selector
  followed by ` > #portdeck-rail-body` or by ` > h1`, which reach only the shell, the rail and
  its children.
  `tests/test_page_viewer_style_isolation.py` checks every page style rule on every page variant.
- The page fetches each service's document itself from the relative path
  `/spec/{service}` through `customFetch`, and hands Scalar the loaded document. Each
  service's load runs on its own: its outcome is recorded, and a loaded document reaches
  Scalar through the one mount, when that load ends, with no wait for the other services.
  When a document's load ends without one, that row's document cell shows the spec route's
  one-line reason after `not loaded: `; the page prints no per-service line of its own
  below the catalog or the API reference. A 502 is retried every `LOAD_EVERY_MS` (1 s), at most `LOAD_ATTEMPTS` (20)
  times. Any other refusal is shown once and is not retried. An address entry's load asks
  `/spec` once and is never retried on a timer; its row keeps `load again`. When a service's load ended
  without a document and its forward state in the catalog then changes to `running`, the
  page runs the same load once more for that service and hands Scalar the result through
  the same mount. Under `up`, the page first reads `/status` once, stores each forward
  state it reads where the catalog keeps them, and requests a document only for a service
  whose forward is `running`; every other service shows its forward reason, or `forward
  state not read` when that read fails or runs past its time limit, with no document
  request until a later read shows its forward `running`. Under `up`, when a catalog read
  shows a forward that was `running` in any other state, the page drops that service's
  document and operation count, discards any load of it still in flight, and hides the API
  reference while no document remains; the row then reads as a load that ended without a
  document, so the next change to `running` loads it once more and counts its operations
  again. The first read and each catalog
  read under `up` are each limited to `STATUS_READ_LIMIT_MS` (2 s). The catalog poll starts
  at once, without waiting for the first read to answer. Under `serve` every document loads
  at once. The page is never reloaded. With `PORTDECK_REFUSE_NOT_FORWARDED` on, the page under `up` is the one
  exception to `up` serving the `serve` page with only that gate: a row whose load ended
  without a document, while its forward state is read and is not `running`, shows no
  `load again`; its document cell shows the one line `not loaded: forward is <state>`,
  ending `; press start` only while that row offers a start control. A row whose forward is
  `running` keeps `load again`. An address entry's row keeps `load again` in every state.
  Under `serve`, or with the setting off, the page is
  byte-for-byte the page with only that gate. The routes' refusal line is unchanged.
- Above the API reference, the page shows a read-only catalog: one row per registered
  service with its name, environment label, forward state and reason, document outcome and
  operation count. It reads state and reason from `/status` through `customFetch` every
  `CATALOG_EVERY_MS` (2 s) and updates the rows in place. The document outcome and
  operation count come from the page's own document load, with no second read. The catalog
  shows no context or target, and no port except an address entry's. A row whose document
  load ended without a document
  shows a `load again` button, with every setting off; a press runs the same bounded load
  once more for that service through the same `/spec/{service}` request and `customFetch`,
  and a press while that row's load is in flight, the first load included, starts nothing.
  A row whose document is loaded shows a `view` button after its operation count, and no other row
  does. A press records `view=<service name>` in the page address through `recordAddress`, hands
  the viewer that service first and scrolls to the `API viewer` heading. The pinned viewer moves
  to the first configuration only when its list of services changes, so the press hands it that
  service alone, then the full list with that service first. Every later hand-over keeps the
  recorded service first while its document is loaded; a name that is unknown or has no loaded
  document changes nothing, and the viewer opens on its default. A pick in the viewer's own list
  is not recorded. There is no setting. `tests/test_page_view_service.py` checks this.
  Beyond those buttons and the services filter below, the catalog has no control unless the page
  forward control below is on.
  The services table has six columns, headed `namespace`, `service`, `environment`, `forward`,
  `API document` and `action`, the last only with the page forward control on. The namespace
  column comes first and shows each service's registered namespace, read-only; an address
  entry's row shows there its address's `host:port` (the scheme's default port when none is
  given) with the full address as the cell's hover title, shows in its forward cell only
  `Address is answering` for a read `running` state or `Address is not answering` for a read
  `not-answering` state and `-` otherwise, and has no start or stop control. Every catalog
  cell, rendered by the server or added by the page, carries `data-col` naming its column
  (`namespace`, `service`, `environment`, `forward`, `document`, `action`), and the page
  scripts find a
  row's cell only by that name through `catalogCell(row, name)`, never by position. The forward
  cell holds the state and its reason, and the document cell holds the outcome and its operation
  count, each value in its own `data-part` span (`state`, `reason`, `outcome`, `count`) found
  through `catalogPart(row, name, part)`; a `/status` read or a document load rewrites only
  those spans, in place.
  Every catalog cell also carries `data-label`, its column's header text, taken from the same
  `CATALOG_LABELS` table in `src/portdeck/page.py` that renders the header; the page script
  sets it on each first-paint row on load and on each row it adds. At phone width
  (`max-width: 600px`) the header row is hidden only visually, each row shows as a block of
  stacked cells, and each cell shows its label before its value through
  `content: attr(data-label)`.
  A value breaks only between words, so a host and port or a hyphenated name stays whole. The
  namespace and service cells hold one value on one line, with the full text (the full address
  for an address row) as `title`. The environment label with its mark, the forward reason, the
  not-loaded line and the start or stop answer are built word by word, by `_words` in
  `src/portdeck/page.py` and `wordsSpan` in the page script: each word is a `portdeck-word` span
  inside one span whose `title` is the full text. A value or word wider than `min(16em, 14vw)`,
  or than its cell at phone width, is cut with an ellipsis, and hovering shows the full text.
  Added and edited rows carry the same titles. No row button sits inside a cut element, and
  columns keep no fixed width. `tests/test_page_table_layout.py` checks this.
  The forward cell shows a plain phrase for the state, such as `Forwarding is running` for
  `running`, with the raw state word as its hover title, on first paint and after each
  `/status` read; a probe answer does the same for its result. One table in
  `src/portdeck/page.py` gives every phrase to the first paint and to the page script alike.
- The rail ends with a footer, the page's one contentinfo landmark, inside no section. It reads
  `portdeck serve http://127.0.0.1:{port}/`, with `PORTDECK_PORT` as the port the dashboard is
  bound to. Under `up` the gate changes only the command word, to `portdeck up`. No setting turns
  it off.
- The services table's summary line sits on the catalog heading's line, after it, in the muted
  text colour: the catalog section opens with `<div id="portdeck-services-head">`, holding the
  h2 `portdeck services` and then the summary line, and the
  table points at it through `aria-describedby`. When the page is served it reads
  `services: {n}`, where n is the number of registered services, and it never claims a running
  count. After each successful status read the catalog already makes, it reads
  `services: {n}, running: {m}`, where m counts the services whose forward state is exactly
  `running`. A failed read leaves the line as it was. There is no new request and no setting.
- The page declares its language on its root element, `<html lang="en">`. Each section opens
  with a heading: the rail's `portdeck` is the page's one h1, the catalog section opens with its
  heading row, whose first child is the h2 `portdeck services`, and the
  listing, batch-add and add-service sections each open with an h2. The services table carries
  `aria-describedby="portdeck-summary"`, and every header cell carries `scope="col"`.
  `tests/test_page_accessibility_tree.py` checks these on the parsed page.
- Every answer line is a polite live status: the start/stop answer in each catalog row, the
  listing answer, each listed row's probe answer, the add-service answer and the batch-add
  answer each carry `role="status"` and `aria-live="polite"`, from the one pair `ANSWER_LIVE`
  in `src/portdeck/page_labels.py`. Served lines carry it in markup; the page script sets it on each
  probe answer when it creates it, before any text. No other element is a live region.
  `tests/test_page_answer_live.py` checks both.
- The page opens with a left rail, `<div id="portdeck-rail">`, beside the panels in
  `<div id="portdeck-shell">`, which stays open to the end of the page. The rail's first child,
  at its top left, is a menu-icon button (three bars in an `aria-hidden` svg, no visible text),
  `id="portdeck-rail-toggle"`, with `aria-expanded` and `aria-controls="portdeck-rail-body"`. Its
  accessible name is `Hide sections` while the rail is open and `Show sections` while it is hidden
  (`RAIL_HIDE`/`RAIL_SHOW` in `page.py`). After it come the page's one h1, `portdeck`, and
  `<div id="portdeck-rail-body">`, holding the tabs and the footer. A press hides or shows all of
  the rail but the button: the rail body, with the tabs and the footer, is removed, and the h1 is
  hidden from sight only, never removed, so the page keeps its one h1 in the accessibility tree
  either way. The rail holds a
  `role="tablist"` named `Sections` (`RAIL_LABEL` in `page.py`) with two tabs.
  `portdeck services {n}`, where n is the number of registered
  services, controls the panel holding the catalog section and the API viewer. `Discovery`
  controls the panel holding the contexts, listing, batch-add and add-service sections; it is always
  shown. The panel opens with the h2 `Discovery` and the plain line
  `Find services in a cluster and add them to portdeck services.`, `DISCOVERY_HEAD` in
  `page.py`. When none of the sections is served, the panel then holds one plain line,
  `DISCOVERY_EMPTY` in `page.py`, naming `portdeck up` and the settings
  `PORTDECK_DISCOVERY_CONTEXTS`, `PORTDECK_PAGE_ADD_SERVICE` and `PORTDECK_PAGE_DISCOVERY`. The
  add-service form keeps its heading first and folds its fields into a `<details>` after it,
  whose summary reads `add a service by hand`, closed while the listing is served and open while
  it is not. `tests/test_page_discovery_tab.py` checks both. The fold is a
  bordered rounded box, and in the batch section the answer line and the results list sit
  together in one bordered rounded box, `#portdeck-batch-summary`, whose border and padding drop
  away while both are empty; both boxes take their colours from the palette, have no setting, and
  `tests/test_page_add_boxes.py` checks them. Each tab
  carries `aria-selected` and `aria-controls`, and each panel carries `role="tabpanel"` and
  `aria-labelledby`.
  While the add-service form is served, the Discovery panel holds, right after its
  introduction line, the section `#portdeck-source` with one source choice,
  `#portdeck-source-choice`, of two options, `Kubernetes cluster` and `Address (URL)`
  (`SOURCE_LABELS` in `page.py`). Kubernetes cluster shows the contexts, listing, batch-add and
  add-service sections; Address (URL) shows only the address sections: `#portdeck-add-address`, a form of service
  name, address, environment label and an optional API document path that previews and adds
  through `/services/preview` and `/services/add`; an added row shows the address's host:port
  in its first cell. Below it, `#portdeck-add-address-list` takes several addresses, one per
  line; check sends one `POST /discovery/addresses` with the non-blank lines and shows one row per
  address with a tick box, the completed address, an editable name and the result in words; only a
  row found or answering without a document, and not already added, can be ticked. One add press,
  with an environment and the access choice, previews then appends every ticked row in one
  several-entries write; each added service gains a services row with its host:port and in its
  forward cell `added just now`, before its live state, and the ticks clear. The add button is
  disabled until a row is ticked and disabled again when the last tick is cleared. A refusal
  sends no write and keeps the ticks.
  While `GET /discovery/listening` is served, the section also has a `list local ports` button:
  each press sends that one request and adds one unticked row per port not already listed, showing
  `http://127.0.0.1:<port>` and the process name as text; a refusal or failure writes its one line
  and changes no row. Ticking a listed row checks that one address at once, the same way a typed
  address is checked: one `POST /discovery/addresses` naming only it, its answer shown as a checked
  row. It stays ticked and counts on `Add <n> ticked addresses` only when that answer says it can be
  added; otherwise, or when the check fails, it is unticked. Unticking it drops its checked row and
  any answer still on the way. A `check addresses` press sends every ticked listed row with the
  typed lines, and the last answer for an address decides its tick and count.
  Switching sends no request. The choice is recorded in the fragment as
  `source=kubernetes` or `source=address` beside the recorded listing and tab, and with none
  recorded the page opens on Kubernetes cluster while the listing is served and on
  Address (URL) while it is not. With the form not served, as under `serve`, the page is
  unchanged. `tests/test_page_discovery_source.py` checks this.
  Up/Left and Down/Right move to the previous and next tab, wrapping round, and Home and End
  move to the first and last; moving selects the tab. The page opens on the tab its URL fragment
  names, `tab=services` or `tab=discovery`; with no tab named, or an unknown one, it opens on
  `Discovery` when the fragment records a listing and on `portdeck services` otherwise. Choosing
  a tab by click or key records it in the fragment beside the recorded listing through
  `history.replaceState`, and neither erases the other; opening the page records nothing.
  The page holds the fragment it recorded. When anything else changes the fragment, whether by a
  `hashchange`, a `popstate` or a `history.replaceState` or `history.pushState` call such as
  the API viewer's own deep links, the page writes the held fragment back through
  `history.replaceState`. With nothing recorded it leaves the fragment alone.
  `tests/test_page_fragment_restore.py` checks this. When the changed fragment names a tab,
  `tab=services` or `tab=discovery`, the page first selects that tab and records it as a click
  does, so the fragment it writes back names the tab now shown; a changed fragment naming no tab,
  or an unknown one, leaves the shown tab as it is. No other key of the changed fragment is taken.
  `tests/test_page_address_tab_follow.py` checks this.
  Colour, font and spacing rules are scoped to `.portdeck-panel > section` and the rail, so none
  reaches the viewer; the wrapper `#portdeck-shell` carries only the palette's `--portdeck-*`
  colours, the background and non-inherited layout that makes it cover the whole window, which
  the viewer does not read. The footer and the two empty-message lines take the font and text
  colour from their own exact selectors. The `API viewer` heading (`#portdeck-viewer-heading`),
  the `Discovery` heading (`#portdeck-discovery-heading`) and the Discovery introduction line
  (`#portdeck-discovery-intro`) also take the page font from their own exact selectors: both
  headings in the text colour, the `API viewer` heading at the sub-heading size of the approved
  mockup (1.05rem, weight 650), and the introduction line in the muted colour;
  `tests/test_page_base_text.py` checks it. The look is the system UI font at 15px with line height
  1.5, one approved light and one dark colour set, sections and tables as bordered rounded cards
  with a row hover tint; both tables, the services table and the Discovery listing, are card
  tables that fill the content width, with a tinted header row of small upper-case muted labels
  that never break, rows divided by one line, and no fixed column widths or anywhere-wrap on
  header cells (`tests/test_page_table_layout.py` checks it); rounded controls with a hover
  tint, compact buttons inside table rows, field labels above their inputs in small muted text,
  and one primary button, add selected (`#portdeck-batch-press`), filled with the accent colour
  while start all stays a plain button (`tests/test_page_control_style.py` checks it); and the
  port-taken banner as an
  amber box whose text is in the normal text colour; `tests/test_page_palette.py` checks it.
  The filter's no-match line is centred in the services card, the Discovery no-contexts line is
  a bordered rounded note, each listed row's add result line carries `data-outcome` (`ok`,
  `warning` or `refused`) and is coloured by it in the on, warn or bad colour, and each action
  answer, every `role="status"` line, is a smaller muted line under its control;
  `tests/test_page_notices_style.py` checks it.
  The selected tab is filled with the accent fill, `--portdeck-accent-fill`, and stays bold. The
  services count after its label sits in its own rounded pill, `<span class="portdeck-tab-count">`,
  with no brackets, and one space separates it from the label, so the tab reads
  `portdeck services {n}`; `tests/test_page_rail_pill.py` checks it.
  The rail's top line holds the toggle and, beside it on the same line, the h1 `portdeck` as a
  small name at 1.05rem and weight 650, per the approved mockup; the rule sits outside
  the phone-width block, so the name stays beside the toggle on the top bar too, and the hidden
  rail still shows only the toggle, its name hidden from sight only by a 1px clip (never
  `display: none`, `visibility: hidden`, `hidden` or `aria-hidden`), per the approved design.
  `tests/test_page_rail_top.py` checks it.
  The rail is a fixed column the full height of the window that stays in place while the content
  scrolls, 13.5rem wide when open and 3rem when hidden, when only its toggle shows; the shell's
  left padding keeps the panels clear of it. The rail's last line is its footer, naming the mode
  and the address: `portdeck serve http://<address>/`, or `portdeck up http://<address>/` under
  `up`. The
  tabs are full-width rows in the muted text colour, the selected one also carries a left accent
  bar, and the footer is small muted text. Wider than phone width the rail is a grid: the toggle
  and the name share its top row, and the rail body fills the rest of the rail's height as a
  column, so the footer, still the last element inside the part the toggle hides, sits at the
  rail's bottom per the approved mockup; `tests/test_page_rail_bottom.py` checks it.
  At phone width (`max-width: 600px`) the rail is a static full-width top bar whose tabs sit side
  by side, the selected one underlined in the accent colour.
  `tests/test_page_rail_column.py` and `tests/test_page_phone_width.py` check it.
  `tests/test_page_rail_tabs.py` checks these.
- The rail carries no section jump links and no `<nav>`; `tests/test_page_jump_bar.py` checks that no page variant has one.
- Inside the catalog section, after the heading row, the port-taken line is a banner,
  `class="portdeck-banner"`, hidden while empty. After it one toolbar,
  `<div id="portdeck-services-toolbar">`, holds in order the name filter and,
  with the page forward control under `up`, the `start all idle` button; the services table
  follows it directly. In the toolbar a text box
  labelled `filter by name or namespace` filters the rows in the browser. On each
  input, a row stays visible only when its service name or its namespace contains the typed
  text, trimmed and matched case-insensitively; a row with no namespace matches by name only.
  An empty box shows every row. It only hides and shows rows: no request, no
  stored text, no change to the summary line, and no setting. It then refreshes the empty line
  described next.
- With no services registered, the services table is hidden and one centred card,
  `EMPTY_CARD_ELEMENT` in `page.py`, takes its place inside the catalog section; it is the
  services tab's only no-services message. Where the page serves the discovery listing or the
  add-service form, the card is `EMPTY_CARD_FIND_ELEMENT`: it reads `No services yet.`, then
  `Find services in a cluster, or add one by hand.`, with one primary button,
  `Find or add services in Discovery`, which selects the Discovery tab and records
  `tab=discovery` in the address exactly as a rail-tab click does. Otherwise the card holds the
  one line `No services are registered. Add them to the services file described in
  docs/SETUP.md.` The page script shows the card and hides the table on load and after each row
  the page adds, so the first added row removes the card and shows the table without a reload.
  Nothing is written into the API viewer's place. The card has no setting.
- Below the services table, inside the catalog section, one plain line, `CATALOG_EMPTY_ELEMENT`,
  reads `No services match "<typed text>".`, where `<typed text>` is the filter box's text,
  trimmed and set as text (never markup), while the filter hides every row, and is empty
  otherwise. The page script sets it on load, after each filter input and after each row the page
  adds. Between the catalog section and the API viewer, the h2 `API viewer` (`VIEWER_HEADING`),
  then one plain line, `VIEWER_EMPTY_ELEMENT`, reads
  `No API document is loaded yet. Start a forward and its document loads here.` while no document
  has been handed to the viewer; it is hidden each time a document reaches the viewer and shown
  again when none remains. With no services registered it stays hidden. Neither line has a setting.
- Every Scalar configuration sets `showDeveloperTools: 'never'`. The pinned build's
  default, `localhost`, shows its developer toolbar exactly when portdeck runs locally, and
  the toolbar's Share, Deploy and Generate SDK actions upload the OpenAPI document to an
  outside service. The setting keeps them off the page.

### The page's content security policy

- Every response that serves the page, at `/`, carries an enforcing
  `Content-Security-Policy` header, never the report-only one. It is always on: no setting,
  environment variable or flag turns it off, loosens it or makes it report-only.
- It sets `default-src 'self'`, `connect-src 'self'`, `object-src 'none'`, `base-uri 'self'`
  and `frame-ancestors 'none'`. Every request the page makes goes to its own origin:
  `/spec`, `/status`, `/forward`, `/services`, `/discovery`, `/probe` and Scalar's sends to
  `/proxy`.
- `script-src`, `style-src` and `font-src` allow `'self'` and name no outside host: the pinned
  Scalar build is served from the page's own origin. `img-src` allows `'self'` and `data:`, for the
  page's inline icon.
- The page's own inline `<script>` blocks stay permitted by hash, and scripts stay hash-only. The
  policy lists the `sha256` hash of each script block in the exact body it is sent with, computed
  when the response is built. Every value written into the page is escaped, so every block in the
  body is portdeck's own. An injected script block, or any script block whose text differs, has a
  hash the policy does not list. `script-src` has no `'unsafe-inline'`, the policy has no
  `'unsafe-eval'` and no nonce, and `script-src` and `connect-src` have no wildcard or bare scheme.
- `style-src` allows `'unsafe-inline'` and lists no style hash and no nonce. This is deliberate.
  The viewer's code editor writes `<style>` blocks at run time, and their
  text changes as views open, so no fixed hash can hold. A policy that blocked them showed a
  response body as a bare column of line numbers. A browser ignores `'unsafe-inline'` when a hash
  or nonce is present in the same directive, so `style-src` carries neither. This covers the
  page's own `<style>` block, the viewer's styles and the `style` attributes it sets. The policy
  has no separate `style-src-elem` or `style-src-attr`.
- The tests read the policy and the body as text. A person checks in a browser whether
  Scalar renders and sends under the policy, including any style it inserts at run time.

## Actions the page may trigger

Start forward, stop forward, add service and discovery are built as server routes. Until a
setting below is switched on, the page triggers nothing
beyond the proxied call, the spec route and the status route described above.

The page may trigger exactly these actions, each on one registered service named in the
request:

- **start forward**: start the supervisor's `kubectl port-forward` for that service;
- **stop forward**: end that service's forward with the supervisor's stop;
- **discovery**: ask a forward for its OpenAPI document at a fixed list of common paths,
  qualifying each answer as the spec route does; it names one registered service, or one
  listed service by context, namespace and service name, as the service listing names a
  context, and both are described below;
- **add service**: append one new service to the services file.
- **service listing**: list the service names in one namespace of one allow-listed context;
  it names a context, not a registered service, and is described below.
- **address check**: ask up to twenty typed addresses that are not registered yet for their
  OpenAPI document at the same fixed paths as discovery; it names addresses, not a registered
  service, and is described below.

Each page-triggered action passes the same six checks as a proxied call, listed under "The
local proxy is a security surface", and two more checks on the server before any `kubectl`
call or file write. The service is looked up in the registry on the server, never taken
from the page: an unknown name is refused, and a new entry for add service must pass the
same validation as the services file. A service whose context matches the deny-list
(`PORTDECK_CONTEXT_DENY`) is refused with 403, except by the edit preview and apply below, which
start and reach nothing.

Each action is gated by its own setting, on when absent or blank and turned off by `0`,
`false`, `off` or `no`: `PORTDECK_PAGE_FORWARD` gates start forward and stop forward,
`PORTDECK_PAGE_DISCOVERY` gates discovery and `PORTDECK_PAGE_ADD_SERVICE` gates add service.
While a setting is off, its action's route is not served and the page shows no control for
it. The code reads all three, and `.env.example` lists all three.

Built: with `PORTDECK_PAGE_FORWARD` on, `portdeck up` serves `POST /forward/{service}/start`
and `POST /forward/{service}/stop`; `portdeck serve` never serves them, whatever the
setting. Each passes the same request checks as a proxied call, through the same code, then
the registry lookup and the deny-list check. A read-only service may still be started and
stopped. Start runs the supervisor's per-service start on a new thread and answers 202; a
service already supervised starts no second child. Stop uses the supervisor's per-service
stop and answers 200 once the child has ended. A stop that lands while the forward waits
before its next attempt ends that wait at once, so the service can be started again straight
away. A start for a forward already starting, running or retrying launches nothing and answers
202 with `forward for {service} is already {state}; nothing to start`. A stop for a forward in
any other state, one never started included, calls no stop, leaves the recorded state as it was
and answers 200 with `no live forward for {service}: it is {state}; nothing to stop`.
Interrupting `up` ends a page-started forward with the same stop as every other. With
the setting on under `up`, each catalog row shows one button, stop while that forward is
starting, running or retrying and start otherwise, picked from the live state when the page
is served and set again from that row's state on every status read the catalog already
makes, so a forward that ends by itself offers start; a button whose press has not answered
is left alone. A press posts through `customFetch` to the row's relative
`/forward/{service}/start` or `/stop` and shows the route's one-line answer in that row.
After a start answered 202, the first status read the catalog already makes that shows that
forward neither starting, running nor retrying replaces the row's answer with one line,
`forward start ended: ` followed by that state's reason; a new press clears it. A press's
answered start or stop line is cleared on the first status read that shows that forward
`running` after a start or `stopped` after a stop; a read showing any other state leaves it,
and the ended line is never cleared this way.
Each row's button carries an `aria-label` of its visible word, one space, then that row's service
name, such as `start demo-orders`. The label is written when the page is served and rewritten
wherever the button's word changes, so it never keeps the old word.
With the same setting under `up`, the services toolbar shows one `start all idle` button last,
above the table. It posts once through `customFetch` to `POST /forward/start-all`, which passes the same
request checks. For each registered service, in registry order, it refuses a service whose
context matches the deny-list without starting it, starts nothing for a forward that is already
starting, running or retrying, and otherwise makes the same per-service start as the row's start
button. It answers 200 with one JSON entry per service: `name`, `outcome` (`started`, `skipped` or
`refused`) and `answer`, the line the per-row route would have given. The page writes each answer
into that row's answer, and a started or skipped row follows the same clearing as a row's
answered start.
Before each button the row shows its forward state as a word, `forwarding` while that
forward is starting, running or retrying and `not forwarding` otherwise, with the same state
in its `data-forward-state` hook (`forwarding` or `not-forwarding`). It is picked from the
live state when the page is served and set together with the button on every status read
that sets the button, so the word and the button never disagree after a read. The page's
light and dark colour rules each give both words a colour; the word alone carries the state.
Before each word a small round dot, drawn by CSS alone as a `::before` with empty content that
assistive technology does not announce, is green while forwarding and grey otherwise, coloured
from the marker rule's `--portdeck-dot` in each scheme; `tests/test_forward_state_dot.py` checks it.
Under `serve`, or with the setting off, the page is byte-for-byte the catalog page.
With `PORTDECK_UP_DEFER_FORWARD` also on and no service named, these start routes are the only way a forward starts under `up`.
An address entry starts and stops nothing and reaches neither the supervisor nor the deny-list:
its start answers 202 with `{service} is reached at its address; nothing was started`, its stop
answers 200 with `{service} is reached at its address; nothing was stopped`, and start all
reports it `skipped` with the same start line.

Built: with `PORTDECK_PAGE_DISCOVERY` on, `portdeck up` serves `POST /probe/{service}`;
`portdeck serve` never serves it, whatever the setting, and with the setting off it answers
as any unknown route. It passes the same request checks as a proxied call, through the same
code, then the registry lookup and the deny-list check. An unknown or denied service answers
`refused` with no upstream request. It sends one GET with no headers to
`127.0.0.1:{localPort}` for each path in `PROBE_PATHS`, all at once, and resolves them in
that order: the earliest path in `PROBE_PATHS` that finds a document or fails decides the
answer, as asking one path after another would, and the requests still unanswered then are
cancelled. Each request is bounded by `PROBE_TIMEOUT` (5 s) and follows no redirect. A 2xx
answer that is not `text/html` is read up to `SPEC_MAX_BYTES` and qualified by the spec
route's own code. The first that qualifies answers `found`, with that path and the document's
`info.title` and `info.version`. Otherwise it answers `web-page` when some path answered 2xx
`text/html`, and `no-document` when none did. A connection that nothing accepts, or that times
out while connecting, answers `refused`. A connected request that times out answers
`timed-out`. Any other failure to get an HTTP answer answers `not-http`. Each of the three
ends the probe once every earlier path has answered without deciding. Every answer is a JSON
object with one `state`, except the one-line refusal of a bad `trustedCertificateFile`. No answer
carries upstream text except the found title and version. The result is shown, never written to the
services file. No page control posts to the route yet.
For an address entry it asks each path at the entry's address, any trailing `/` removed, in
place of `127.0.0.1:{localPort}`; the deny-list is not consulted for it.

Built: with `PORTDECK_PAGE_DISCOVERY` on, `portdeck up` also serves `POST /discovery/addresses`,
the address check; `portdeck serve` never serves it, and with the setting off it answers as any
unknown route. It passes the same request checks as a proxied call, through the same code. Its
JSON body carries `addresses`, a list of 1 to `ADDRESS_CHECK_LIMIT` (20) strings; any other body,
a twenty-first address included, refuses the whole request with 422 and probes nothing. A bare
port becomes `http://127.0.0.1:{port}` and an address with no scheme gets `http://`. Each must
pass the services file's address rules, and the dashboard's own address is refused; a refused
address answers `invalid` with its reason and no address echoed, and is never asked. Every other
address is probed as `POST /probe/{service}` probes an address entry, at most `PROBE_ALL_LIMIT`
at once, with one more state, `untrusted-certificate`. Each result carries the completed address,
state, found path, title and version, a proposed name unique among registered services and the
other results, and `registered`, true when a registered address entry already names that
address. Nothing is written and no `kubectl` runs.

Built: with `PORTDECK_PAGE_DISCOVERY` on and `PORTDECK_DISCOVERY_CONTEXTS` naming one or more
contexts, `portdeck up` serves
`POST /discovery/probe?context={context}&namespace={namespace}&service={service}`, which
probes one listed service that need not be registered; `portdeck serve` never serves it, and
with `PORTDECK_PAGE_DISCOVERY` off it answers as any unknown route. It passes the same request
checks as a proxied call, through the same code, then, before any `kubectl` call, the listing's own
refusals of the context and the namespace, and 422 for a service name that is not a
Kubernetes DNS label. Through the one kubectl module and with that `--context` and
`--namespace`, it reads the first port the service declares with
`kubectl get service {name} --output=json`, then opens one short-lived
`kubectl port-forward service/{name} :{port}` on a local port `kubectl` chooses. No caller
chooses either port. It runs the discovery probe above against that local port and ends the
forward however the probe ends; a forward not reported within `LISTED_START_WAIT` (10 s) is
ended and answers `forward-failed` with its own fixed reason, that it did not become ready in
time. A `found`, `no-document` or `web-page` answer, each meaning the service answered, also
carries `port`, the service's declared port; `refused`, `timed-out` and `not-http` answers
carry no `port`. A forward that cannot start answers `forward-failed` with one fixed reason,
never `kubectl` text. Nothing is written to the services file. The listing view below carries
the one page control that posts to it.

The status report, `GET /status` above, which the page reads to show each forward's state,
carries only each service's name, live state and that state's reason. The status report
never carries credentials, the per-process token, kubeconfig contents, `kubectl` output beyond
the parsed name and resource kind in the two missing-context and not-found wordings above, or
any request, response or OpenAPI document.

A write to the services file is shown first as a preview: the exact TOML text of the one new
`[[services]]` entry, validated together with the file as it is on disk. Only a second, explicit
confirmation from the page appends that text unchanged to the end of the file. If the file has
changed since the preview, the append is refused and a new preview is needed. The one exception is
adding selected listed services in one press: the press itself is the confirmation, no preview is
shown, and the write is refused, with the file left byte-for-byte as it was, when the file changed
since the listing was read. Existing entries are never reordered from the page, and one is removed only through the remove preview and apply below. From
the page an existing entry is rewritten only through the edit preview and apply below, one named
entry at a time; the `edit` and `remove` commands below rewrite it from the command line.

Built: `portdeck edit SERVICE KEY=VALUE...` sets keys the named entry already sets, and
`portdeck remove SERVICE` removes the named entry. Each prints the preview, the entry's exact new
text or the exact text that goes, and writes only with `--confirm`, through
`src/portdeck/services_rewrite.py`. It reads the file again and refuses when the file changed since
the preview or the proof (the SHA-256 of the file's bytes and of the request) does not match, runs
the preview again, saves the earlier bytes owner-only (`0600`) beside the file as `<file>.<n>.bak`
under a number no earlier copy has, writes the new bytes to a temporary file in the same folder
with the file's own access mode and renames it over the file in one step. Only the entry's own
lines change and every other byte is kept; a changed key's line is replaced whole, except that
`name=NEW` renames the service by replacing only the name's value on its line. A running `up` treats
a command-line rename as a hand edit: the old name is dropped on the next request and the new one is picked up at
the next start. A name the services loader refuses, one another service uses included, a key
the entry does not set, a key that would change the entry's kind (Kubernetes or address), an entry
spread over lines it cannot rewrite, or a result that does not load through the services loader as
the same services with only that entry changed or gone is refused in one line with exit 2, and
nothing is written. Old copies are never pruned.

Built: `portdeck set KEY=VALUE` changes one key of the per-user settings file from the command line; the one server route that changes a setting is the allow-list apply described below, through the same guarded change.
`src/portdeck/settings_rewrite.py` takes the known keys, line format and value rules from the
settings loader. The preview prints the path, old line and new line, and only `--confirm` writes,
through the same save-and-replace as `edit`; a missing file is created `0600` in `0700` folders.
The last line setting the key is the one changed and every other byte is kept, and the whole new
text must load first. An unknown key, an invalid or blank value, or a file the loader refuses is
refused in one line with exit 2. An environment override is named in one line. Settings come only
from the environment and that file; a `.env` in the working directory is never read.

Built: with `PORTDECK_PAGE_ADD_SERVICE` on, `portdeck up` also serves `POST /services/edit/preview`
and `POST /services/edit/apply`; `portdeck serve` never serves them, and with the setting off they
answer as any unknown route. Each passes the same request checks as a proxied call, through the
same code, and no deny-list check, since an edit starts and reaches nothing: a service whose context
matches the deny-list stays changeable. The JSON body carries `name`, `values` (keys the entry
already sets, each text, a whole number or true/false) and, for apply, `proof`. Preview answers the
entry's exact new text and the proof; apply runs the same guarded rewrite as `portdeck edit
--confirm`, under the same lock as add, and answers `name` and `saved`, the saved copy's file name.
Setting `readOnly` false needs `confirmWrite` true in the same request. A refusal writes nothing,
leaves the file and its folder as they were and names one reason: `unknown` (404), `invalid` or
`unconfirmed` (422), `proof` or `changed` (409). A `name` key in `values` renames the service,
and apply then answers the new name; a new name the services loader refuses, one another service
uses included, is refused as `invalid`. The page's edit form sends one when its name field was changed. Adding an entry is
not possible through them.

The running `up` serves an applied edit at once, with no restart: after a successful apply it reads
the file again and replaces the held entry of that name with the file's new one, so the next page,
status report, settings read, relay or spec fetch uses the new values and a later start forwards
the new ports. A renamed service keeps its place under its new name, its old name is answered as
unknown and its kept calls are forgotten. When the edit changes a Kubernetes service's `name`,
`remotePort` or `localPort` and its forward is starting, running or retrying, that forward is ended
once and not started again; the user starts it again from the page. Any other change leaves a live
forward as it is. A refused apply changes nothing held and ends no forward.

Built: with `PORTDECK_PAGE_ADD_SERVICE` on, `portdeck up` also serves `POST /services/remove/preview`
and `POST /services/remove/apply`; `portdeck serve` never serves them, and with the setting off they
answer as any unknown route. Each passes the same request checks as a proxied call, through the
same code, and no deny-list check: a service whose context matches the deny-list stays removable.
The JSON body carries `name` and, for apply, `proof`. Preview answers the entry's exact outgoing
text and the proof; apply runs the same guarded cut as `portdeck remove --confirm` and answers
`name` and `saved`, the saved copy's file name. A refusal writes nothing, leaves the file and its
folder as they were and names one reason: `unknown` (404), `invalid` (422), `proof` or `changed`
(409). A removed service leaves the running `up` at once: the next page and status report no
longer show it and its own requests are answered as unknown. A Kubernetes service whose forward is
starting, running or retrying has that forward ended once; every other forward is left as it is,
and an address service is removed with no kubectl call.

Built: with `PORTDECK_PAGE_ADD_SERVICE` on, `portdeck up` serves `POST /services/preview` and
`POST /services/add`; `portdeck serve` never serves them, whatever the setting. Each passes the
same request checks as a proxied call, through the same code, then the deny-list check on the
new entry's context. Preview answers the exact entry text and a proof: the SHA-256 of the
file's bytes and of the entry text. Add takes the same entry and that proof and appends the
text only when the proof matches the entry and the file is byte-for-byte as it was at preview,
and only when the file with the entry appended loads through the services loader's own
validation with every prior service unchanged. A refusal writes nothing and names one reason:
`invalid`, `proof` or `changed`. An entry added from the page is read-only by default: an entry
that leaves `readOnly` out or sets it true is rendered `readOnly = true`, and the proxy then
refuses every method except GET, HEAD and OPTIONS for it. An entry that sets `readOnly` false is
rendered `readOnly = false` only when the same request also carries `confirmWrite` true, a field
separate from `readOnly`; without it the request is refused as `invalid` in one line and nothing
is written. The deny-list check on the entry's context comes first. An address entry carries
`name`, `address`, `environment`, an optional `openapiPath` or `openapiFile` and `readOnly`, and is
rendered as `name`, `address`, `openapiPath` or `openapiFile`, `environment`, `readOnly`, with no
`localPort`; one carrying `context`, `namespace`, `target`, `remotePort` or `localPort`, or an
address with a user name or password, is refused as `invalid` in one line before the write
confirmation is checked, and nothing is written. The running `up` serves an added service at once,
with no restart: the next page lists it, the status report carries it as not started, and with
`PORTDECK_PAGE_FORWARD` on its row's control and its start and stop routes work as for any service
loaded at start. It is never forwarded on its own; only its start route starts it. If a service
held in memory already uses its name or local port, which only a hand edit of the file since start
can cause, the append stands, the answer adds `; served from the next start`, and the service is
served from the next start. With the setting off, both routes answer as any unknown route and the
page is unchanged.

Built: with `PORTDECK_PAGE_ADD_SERVICE` on, `portdeck up` also serves
`GET /services/{service}/settings`; `portdeck serve` never serves it. It passes the same request
checks as the status read, through the same code, then answers one registered service's settings
from the services held in memory, as JSON with `Cache-Control: no-store`: `kind` (`kubernetes` or
`address`), then `remotePort` and `localPort` for a Kubernetes service or `address` for an address
service, and for both `readOnly`, `openapiPath`, `openapiFile` (the resolved path) and
`environment`, null where not set. It calls no `kubectl`, reaches no service and applies no
deny-list check, since nothing is started or reached. An unregistered name is refused 404 in one
line. With the setting off it answers as any unknown route. The page's first paint is unchanged.

Built: with the setting on under `up`, each services table row gains an `edit` button, named `edit
{service}`, after its environment. Pressing it reads `GET /services/{service}/settings` once and
opens the one edit form under the table, filled with that service's values and holding only its
kind's fields: service name, remote port, local port, API document path and environment label for a
Kubernetes service; service name, address, API document path and environment label for an address
service; then the access choice and its write-methods box. Preview posts only the values that differ
from the read ones to
`/services/edit/preview` and shows the answered entry text. Save is enabled only by that answer and
disabled again by any field or access change, and it posts exactly the previewed change with its
proof to `/services/edit/apply`. Read-write needs the write-methods box ticked, as in the add form.
A successful save writes `service saved: {name}; earlier file kept as {saved}` and updates the row's
first cell, environment and read-only mark in place, with no reload. A saved rename keeps the row in
its place under the new name: its buttons and their requests use the new name, an open remove
confirmation closes, its document is dropped until its state is read as running, and the forward
states are read at once. A refusal writes its one line
and changes no row. Every answered text is written through `textContent` only. Under `serve`, or
with the setting off, the page is byte-for-byte the page without the form. A row the add form
appends gains no edit button until the page is loaded again.

Built: with the setting on under `up`, each services table row also gains a `remove` button,
named `remove {service}`, after its `edit` button. Pressing it posts only the name to
`/services/remove/preview` and disables itself; a confirmation row then opens directly under that
service row, with one cell spanning every column, and shows the answered entry text, a
`confirm remove {service}` button and a `cancel` button, while the service row's own cells keep
their content. Cancel sends nothing and takes the confirmation row out, so the table is back as
it was. Only a confirm press posts the name with the answered proof to
`/services/remove/apply`, once per preview: a second press sends nothing. A successful removal
takes the service row and its confirmation row out of the table and updates the services count and the summary line, and shows
the empty card when it was the last row, with no reload. A refusal writes its one line in the confirmation
row and the service row stays; cancel takes the confirmation row out and a new remove press asks for a new preview. Every
answered text is written through `textContent` only. Under `serve`, or with the setting off, the
page is byte-for-byte the page without these buttons. A row the add form appends gains no remove
button until the page is loaded again. A successful removal also writes `service removed: {service}; earlier file kept as {file}` in a notice line after the services table, outside every row, so it stays after the row is gone. A successful save empties the remove notice line and a successful removal empties the edit form's saved line, so only the latest result shows; a refused save or removal leaves the other line as it was. A successful removal of the service the edit form is open on also closes the form, so nothing can be saved to a service that is gone; removing another service, or a refused removal, leaves the form open with its values as they were. The confirmation row is never a service row: the services count, the summary line, the filter and the status updates skip it, and the filter hides or shows it with its service row.

Built: either route also takes a body with an `entries` list in place of `entry`, for several new
entries at once. Preview fills in `localPort` for any Kubernetes entry that leaves it out, and
never for an address entry: the lowest port from 18080 up that no service in the file and no other
entry in the list uses as its `localPort` or as the port of a loopback `address` (localhost,
127.0.0.0/8 or ::1). It answers each entry's exact text with its values and one proof over the file
and all the texts, and writes nothing. Add takes the entries as previewed and that proof and
appends all their text in one write, only when every entry passes the same validation in list
order. A refusal of any entry writes nothing, leaves the file byte-for-byte as it was, and names
the entry by its position (`entry 2: ...`). A body with both `entry` and `entries`, or with an
empty list, is refused as `invalid`. One `confirmWrite` true covers every entry in the list that
sets `readOnly` false; without it the whole list is refused and nothing is written. The answer is
`services added: {names}`, and any entry that clashes with memory is listed after `; served from
the next start: `.

Built: with the setting on under `up`, the page shows an add-service form after the catalog
and any listing view: one input per services-file field except `readOnly`. Its preview
button posts the entry through `customFetch` to the relative `/services/preview` and shows
the answered entry text; only its add button, enabled by that answer and cleared by any
edit, posts the previewed entry with the answered proof to the relative `/services/add`.
The entry text and either route's one-line answer are written through `textContent` only.
When add answers exactly `service added: {name}` for the entry it sent, the form appends one
row for that service to the catalog table at once, with no reload and no further request: its
namespace, name and environment, then `-` in every other column, through `textContent`
only. Under `up` that row, and each row the one-press add appends, then joins the page's
services through one script function, `joinRow`: it gains the start control a row present at
load has, the catalog poll reads its forward state, and its document loads once its forward is
`running`, never before. A page that loaded with no services starts that poll with the first
joined row. A row added for an address joins through `joinRow` too, with no start control: the
add route has already checked its address once, so the page reads `/status` for that row through
the same step it uses at load, `gateDocuments`, then loads its document when the address answers
or shows the one-line reason when it does not. There is no setting.
`tests/test_page_added_row_live.py` and `tests/test_page_added_address_row.py` check this. Every
row a Discovery add appends, from this form, the address form, the several-address list or the
one-press add, also updates the services count and the summary line at once, through the same
step a removal uses; an added service starts no forward, so the running count stays as it was.
Any other answer, a refusal, the `; served from the next start` answer or no answer, adds no
row.
A preview with any input empty sends nothing and answers one line naming every empty field by
its label words, in form order. Under `serve`, or with the setting off, the page is
byte-for-byte the page without the form. Every input of the add form and the listing view sits
inside a `<label>` whose plain words come from one table, `FIELD_LABELS` in `page_labels.py`,
followed by `(required)`, and carries `required` and `aria-required="true"`. The add button is
described, through `aria-describedby`, by the visible note `add becomes available after preview`.

Built: the by-hand form, the address form and the add-selected section each carry one access
choice, `read-only` first and selected, then `read-write`, and a write-method box labelled
`allow write methods: POST, PUT, PATCH, DELETE`, shown only while `read-write` is chosen. These
two controls are not services-file fields and carry no `(required)`. With `read-only` the request
carries no access entry. With `read-write` and the box unticked, a preview, add or add-selected
press sends nothing and answers `read-write needs the write-methods box ticked; nothing was sent`.
With the box ticked, the entry, or every selected row, carries `readOnly` false and the request
carries `confirmWrite` true. Any field change, row tick change, access change or source switch
unticks the box. An added row carries the read-only mark unless `read-write` was chosen.

Built: with `PORTDECK_DISCOVERY_CONTEXTS` naming one or more contexts, `portdeck up` serves
`GET /discovery/services?context={context}&namespace={namespace}`, a read-only listing of the
service names in one namespace of one context; `portdeck serve` never serves it; `portdeck up`
serves it with the setting blank too and then refuses every context. The allow-list is read again
from the settings file, under the same environment precedence as at launch, on each page load and
each discovery request that names or marks a context, with no restart; an open page offers a context
added by hand once reloaded, and one added from the page at once; a missing or unreadable file, or
an invalid line or list, keeps the list last in force; a file read with the setting blank or absent
gives the empty list; every other setting, the deny-list included, is read at launch only.
It passes the same request checks as a proxied
call, through the same code. Then, before any `kubectl` call, it refuses with 403 a context not
named exactly in `PORTDECK_DISCOVERY_CONTEXTS`, with 403 a context matching the deny-list even
when it is named, with 422 `refused: enter a namespace` a blank namespace, and with 422 a namespace that is not a Kubernetes DNS label. It runs one
`kubectl get services --output=name` with that `--context` and `--namespace`, through the one
kubectl module, and answers a JSON list. Under `portdeck up` each entry is `{"name",
"readiness", "reason", "registered"}`, read for the whole namespace at once: one `kubectl get service
--output=json` and, unless that read already decides every listed service, one `kubectl get
endpointslices --output=json`, both with that `--context` and `--namespace`. A service whose
clusterIP is `None` is `headless`; each other service is matched to the endpointslices whose
`kubernetes.io/service-name` label equals its name exactly. `readiness` is `ready` when any
endpoint's ready condition is not false and `no-ready-pods` otherwise. A read that cannot
complete leaves `readiness` null and sets `reason` to one fixed reason, never `kubectl` text,
for every service that needed that read, and the rest of the list still answers. That is a fixed
three `kubectl` reads per listing whatever the number of services (the names, the services, the
endpointslices), fewer only when a later read is not needed, run one after another. Concurrent listings of the same context and namespace share one set of these reads: a listing that arrives while one for that pair is reading waits for it and answers from its names and readiness, or from its failure; nothing is kept once the reads end, so the next listing reads afresh, and listings of different pairs never wait on each other. A forbidden
answer, an expired login and any output it does not recognise
each answer 502 with one fixed reason, never `kubectl` text. `kubectl`'s exact `error: context "<context>" does not exist` line for the requested context, with a non-zero exit, answers 502 with the forward path's reason `failed: context "<context>" does not exist`, built from the requested context only. When the names read finds no
services, one `kubectl get namespace {namespace} --output=name` with that `--context` tells an
empty namespace from a missing one: kubectl's exact NotFound answer for that namespace answers 404
`namespace "{namespace}" does not exist`, which the page shows as the route's one-line refusal, and
any other answer leaves the empty list. It lists no other resource kind,
no contexts and never all namespaces; namespace names come only from the namespace listing below. With the route served, the page shows a
listing view after the catalog: a choice of each context `PORTDECK_DISCOVERY_CONTEXTS` names,
escaped, and a namespace input. Its list button requests the relative `/discovery/services`
through `customFetch` and writes each listed name with its readiness, or that name's reason, or
the route's one-line refusal, through `textContent` only. Under `up` the view is shown with the
setting blank too, offering no context until one is added. Under `serve` the page is
byte-for-byte the page without the view.

Built: each entry's `registered` is true exactly when a registered service has that entry's
context and namespace and a target of `service/{name}`, `services/{name}` or `svc/{name}` naming
it, and false otherwise; the page shows `registered` in a third cell of that row through
`textContent` only, and an empty cell otherwise.
An address service has no target and never marks an entry.

Built: after each listing the route answers, the view writes one line,
`listed: {n}, already added: {m}`, through `textContent` only, where n is the number of rows the
listing wrote and m the number of those rows marked `registered`; a row marked `registered` is
never left out of n. Each new list request clears the line, and a refusal or a request that fails
leaves it empty. The count of ticked rows on the add button is unchanged.

Built: a listing the route answers is recorded in the page's own URL fragment,
`#context={context}&namespace={namespace}`, through `history.replaceState`; the fragment never
reaches the server. On load, a recorded namespace whose context is one of the view's choices is
listed again through the same list request; with none recorded the page makes no listing request.

Built: with the listing view shown and `POST /discovery/probe` served, each listed row also
carries a probe button. It posts that row's name, with the context and namespace the list was
run with, through `customFetch` to the relative `/discovery/probe`, and writes the one-line
result, or the route's one-line refusal, through `textContent` only. With the add-service form
also shown, a `found` result also offers a fill button. Fill sets only the form's `name`,
`context`, `namespace`, `target` (`service/{name}`), `remotePort` (the found `port`) and
`openapiPath` (the found `path`), clears any earlier preview and sends no request; `localPort`
and `environment` are left to the user, and preview and add stay the user's next steps. Fill
then writes into the form's answer line, through `textContent` only, `fill changed: ` and each
field whose value it set or changed, in form order, or `fill changed nothing` when every value
was already the same. With `PORTDECK_PAGE_DISCOVERY` off, the page is byte-for-byte the page
without the probe control, and with the add-service form off the page carries no fill code.

Built: with the fill offered, a `found` result on a row the listing does not mark `registered`
enables that row's checkbox, and a batch section follows the listing view: one `environment` input,
one `preview selected` button, the previews, an `add selected` button and an answer line.
`preview selected` posts every ticked row in listing order, as the fill would set it plus that
environment and any local port already shown for it, as one `entries` body through
`customFetch` to the relative `/services/preview`, and shows each answered entry text with an
editable local-port input holding its answered port. With nothing ticked it answers `no services
selected`, with no environment `missing required field: environment`, and sends nothing. Only
`add selected`, enabled by that answer and disabled by any port edit, posts every previewed entry
with its port input's value and the answered proof, once, to the relative `/services/add`. A
refusal of either is written as `refused entry: {name}; ` when it names an entry by position,
then its one line, then `; ` and `nothing was written: the services file is unchanged`. When add
answers exactly `services added: {names}` for the entries it sent, each gets one catalog row.
Every text is written through `textContent` only.

Built: with the batch section served, the listing table's first column is a checkbox column. Each
listed row opens with a checkbox cell, disabled until a `found` result on a row the listing does not
mark `registered` enables it. Every later probe of the row unticks it, and any other result disables
it again. The column's header cell holds one checkbox, `select all found services`, that ticks or
unticks every enabled row checkbox and leaves every disabled one unticked and disabled. It shows
ticked only while every enabled row is ticked. The services filter acts on the services table only,
so select-all covers every listed row. `preview selected` reads the ticked enabled rows, keyed on
each checkbox, never on a column position. The `environment` input sits directly before the
`preview selected` button. Without the batch section the listing has no checkbox column.
The header row that holds select-all also holds three header cells after it, `service`, `pods`
and `result`, one over each text cell of a listed row, written through `textContent` only.

Built: the probe script also adds one `probe all` button after the listing's `list` button, so
it is shown exactly when each row's probe button is. It presses every listed row's probe from
one action. Each row shows `probing` from the moment it is queued until its own result or
refusal replaces it, and at most `PROBE_ALL_LIMIT`, a fixed 4 read from no setting, are in
flight at once. Each row's request and answer are its own, so one row's failure neither stops
nor overwrites another. A row whose probe is already running is not probed again. A single
row's probe button shows the same `probing` while it runs.

Built: with the listing served, `portdeck up` also serves `POST /discovery/add`, the one-press add.
Its JSON body names the selected listed services, each by context, namespace and service, plus
`environment` and `read`. It passes the same request checks as a proxied call, then the listing's
own refusals of every context, namespace and name before any `kubectl` call. With
`PORTDECK_PAGE_DISCOVERY` off it refuses with 403 naming that setting. It probes each service as
`POST /discovery/probe` does, at most `PROBE_ALL_LIMIT` at once, and sorts each as `found`,
`no-document` (no document or a web page) or `not-added` with its reason. A name already registered,
or shared by two services in the press, becomes `{name}-{namespace}`, then
`{name}-{namespace}-{context}`; every rename is answered. The listing answers the services file's
SHA-256 in `x-portdeck-services-read`; the press sends it as `read`, and every addable service is
appended in one write, a no-document one with no `openapiPath`, only when the file is
unchanged since that listing. Each is read-only unless its selection sets `readOnly` false and
the body carries `confirmWrite` true; with adding on, a selection setting `readOnly` false
without it refuses the whole press as `invalid` before any probe, and nothing is written. With `PORTDECK_PAGE_ADD_SERVICE` off it probes and answers each
result, writes nothing and names that setting. Each service the press adds gets a services-table
row showing its namespace, its environment followed by the same read-only mark as a registered
read-only row, and in its forward cell `added just now`, before its live forward state. Rows
registered before the press gain no such mark.
After a press that wrote, every checkbox in the listing is cleared, since the services file has
changed since the listing was read, and the result offers an `Open portdeck services` button that
switches to the services tab exactly as pressing that tab does. A press that wrote nothing keeps
its ticks and shows no such button.

Built: with the listing served, `portdeck up` also serves
`GET /discovery/namespaces?context={context}`, a read-only listing of the namespace names in one
context; `portdeck serve` never serves it. It passes the same request checks as a proxied call,
through the same code, then, before any `kubectl` call, refuses with 403 a context not named
exactly in `PORTDECK_DISCOVERY_CONTEXTS` and a context matching the deny-list, the same gate as
the service listing. It runs one `kubectl get namespaces --output=name` with that `--context`,
through the one kubectl module, and answers a JSON list of names in kubectl's order. A forbidden
answer answers 403 `refused: the cluster did not allow listing namespaces in this context; type
the namespace`; an expired login and any output it does not recognise answer 502 with one fixed
reason, never `kubectl` text. Choosing a context in the listing view requests it through
`customFetch` and offers each name as a choice on the namespace input; typing stays possible,
and a refusal is written as the route's one line in the listing's answer line through
`textContent` only. Loading the page requests no namespace listing.

Built: `portdeck up` also serves `GET /discovery/contexts`, a read-only listing of the context
names `kubectl` knows on this machine, whether or not `PORTDECK_DISCOVERY_CONTEXTS` names any;
`portdeck serve` never serves it. It passes the same request checks as a proxied call, through
the same code, before any `kubectl` call. It runs one `kubectl config get-contexts
--output=name` through the one kubectl module, the only `kubectl` call that names no context;
it reads names only and contacts no cluster. It answers a JSON list in kubectl's order, each
entry a `name` and one `mark`: `refused` when the name matches the deny-list, even when
`PORTDECK_DISCOVERY_CONTEXTS` also names it, else `allowed` when that setting names it exactly,
else `neither`. No contexts answers an empty list. A `kubectl` that cannot be started, fails or
does not end within 10 s answers 502 `kubectl could not list contexts`, never `kubectl` text.
The page under `up` requests it once on load and once after each addition, and shows it as
below.

Built: `portdeck up` also serves `POST /discovery/contexts/preview` and
`POST /discovery/contexts/apply`; `portdeck serve` never serves them. Each passes the same request
checks as a proxied call, through the same code. The JSON body carries `context` and, for apply,
`proof`. Both refuse, before any `kubectl` call, a context matching the deny-list in force or the
one the settings hold now (403), then a name `kubectl` does not list (404), and answer 502 when the
names cannot be read. Preview answers the old line, the new line, the proof (the SHA-256 of the
file before and after) and whether anything changes, and writes nothing. Apply plans again and
writes only with the matching proof (else 409), through the same guarded change as
`portdeck set --confirm`, and names the saved copy. A name already listed writes nothing. A name
with a comma or a blank edge is refused (422). An environment value that wins over the file
is named in `note`; otherwise the running `up` uses the added context on the next discovery
request, with no restart.

Built: under `up`, with no setting, the Discovery panel opens its Kubernetes cluster sections with
`#portdeck-contexts`: one row for each context name the listing answers, through `textContent`
only, with its mark in words (`CONTEXT_MARKS` in `page.py`). Only a name marked `neither` has an
`add` button. `add` posts the preview and shows the old and new settings line with one
`confirm add {name}` button; nothing is written before that second press, which posts apply with
the preview's proof. The page then reads the names again and offers each one marked `allowed` in
the listing view's context choice, with no reload, and starts no listing. A refusal shows its one
line, drops the preview and offers nothing new. No contexts or a failing `kubectl` shows one line.
`tests/test_page_contexts.py` checks this.

Never possible from the page:

- removing, renaming or rewriting an existing service other than one named entry at a time through
  the edit and remove previews and applies above;
- changing any setting, including the deny-list and the switches above, except adding one known
  context name to the discovery allow-list through the preview and apply above;
- running any `kubectl` command other than `port-forward` and the service listing above (with
  its readiness reads and its namespace check) and the namespace listing above and the one
  context-name listing above, or using a context that is not the registered service's own,
  except a context the listing's allow-list names;
- reading the kubeconfig or any credential, except the context names alone, through that one
  context-name listing;
- sending a request anywhere except to the forwarded service, a registered address, or an
  unregistered address typed into the address check, which is asked only for its API document.
