# okkama-prometheus

Prometheus metrics for [Okkama](https://github.com/Okkama-lang/okkama): counters, gauges and
histograms with declared, bounded labels, written out in the Prometheus text exposition format
0.0.4, a `/metrics` endpoint and request metrics for std's web stack. Pure Okkama over the
standard library: no native code, no Rust, nothing to compile but Okkama.

Status: 0.1.0, work in progress on branch `work/prometheus-package`. Not released, not tagged.

License: MIT OR Apache-2.0, at your option; see [License](#license).

## Requirements and compatibility

| Component | Version | Notes |
|---|---|---|
| Okkama / Blade | 0.7.2 (released archives) | std `web`, `http`, `async/atomic`, `time` |
| Prometheus | 3.16.0, 2.55.1 | both tested live (scrape + HTTP API); any server that reads text format 0.0.4 should work |
| Live tests | Docker, `curl`, `python3` | `prom/prometheus` images, pinned by tag |

| Platform | Unit tests, clean Blade project | Live Prometheus |
|---|---|---|
| macOS arm64 | verified locally | verified locally (Docker Desktop) |
| Linux x86_64 | CI on `ubuntu-24.04`; also verified locally: released Linux archive, `scripts/check.sh` from a clean clone, in Docker under amd64 emulation | verified locally: the example in a linux/amd64 container scraped by Prometheus 3.16.0 in another, checked with `scripts/verify_scrape.py`; `scripts/live-test.sh` runs on `ubuntu-24.04` in CI, Prometheus v3.16.0 and v2.55.1 |

CI: [GitHub Actions](https://github.com/Okkama-lang/okkama-prometheus/actions/workflows/ci.yml)
([.github/workflows/ci.yml](.github/workflows/ci.yml)) on every push and pull request: the checks
and unit tests with the released Okkama 0.7.2 (sha256 checked), and the live run against
Prometheus v3.16.0 and v2.55.1 on `ubuntu-24.04`.

## Install

The package is a Blade dependency like any other. From a git repository (version tags `vX.Y.Z`):

```sh
blade add prometheus https://github.com/Okkama-lang/okkama-prometheus 0.1.0
```

or from a local checkout, in your `blade.toml`:

```toml
[dependencies]
prometheus = { path = "../okkama-prometheus", version = "0.1.0" }
```

`blade sync` installs it into `pkg/prometheus`; import its two modules as
`pkg/prometheus/src/prometheus` (metrics, registry, exposition) and `pkg/prometheus/src/http`
(the `/metrics` endpoint and request metrics). There is no `[native]` section: nothing is
built but Okkama.

From a clean checkout of this repository, `scripts/check.sh` does exactly that in a fresh
project (copy of the repository as the dependency, `blade sync`, `blade build`, `blade run` of the
quickstart), see [Tests](#tests).

## Quickstart

This is `examples/quickstart.ok`. `scripts/check.sh` runs it through `blade run` in a clean
Blade project and compares its output with `examples/quickstart.expected`, which is shown below;
it also checks that both blocks here are those files, byte for byte.

<!-- quickstart:begin -->
```okkama
module quickstart;

import "pkg/prometheus/src/prometheus" take Registry, Label, Counter;
import "pkg/prometheus/src/http" take HttpMetrics, MetricsEndpoint;
import "web/app" take WebApplication;
import "web/routing" take WebRoutes, Get, Resource, Around;
import "web/request" take WebRequest;
import "web/reply" take TextReply;
import "http/message" take Responding;
import "http/client" take HttpClient;
import "http/endpoint" take LoopbackEndpoints;
import "time/duration" take Duration;
import "io/stdout" take Stdout;

// The application's endpoint; it counts what it does.
object Shop {
    has orders is Counter;

    // A shop that counts its orders in orders.
    Shop(:orders);

    // Takes an order paid by card.
    async order(request is WebRequest) is Responding {
        orders.inc(["payment": "card"]);
        TextReply("ordered");
    }
}

async main() is int {
    let out = Stdout();
    let registry = Registry();

    // Metrics of your own: every label lists the values it may take.
    let orders = registry.counter(
        name: "shop_orders_total",
        help: "Orders taken, by payment method.",
        labels: [Label(name: "payment", values: ["card", "cash"])]
    );
    let basket = registry.histogram(
        name: "shop_basket_items",
        help: "Items per order.",
        buckets: [1.0, 5.0, 20.0]
    );
    let open_carts = registry.gauge(name: "shop_open_carts", help: "Carts not checked out yet.");
    orders.add(3, ["payment": "cash"]);
    basket.observe(3.0);
    open_carts.set(7);

    // Request metrics around a route, and the endpoint Prometheus scrapes.
    let http = HttpMetrics(registry: registry, routes: ["/order"]);
    let routes = WebRoutes(
        Resource("/order", Around(http.route("/order")), Get(Shop(orders: orders).order)),
        Get(path: "/metrics", endpoint: MetricsEndpoint(registry: registry).reply)
    );

    // Serve on a free port, call it, and read /metrics as Prometheus would.
    let server = (await WebApplication(routes).server("127.0.0.1", 0)).started();
    let base = "http://127.0.0.1:" + server::Local::port.string();
    let client = HttpClient(endpoints: LoopbackEndpoints());
    await client.get(base + "/order");
    await client.get(base + "/order");
    let scrape = await client.get(base + "/metrics");
    out.writeln(
        "GET /metrics -> ",
        scrape::Head::code,
        " ",
        scrape::Head::headers.text("Content-Type")
    );
    for (await scrape.text()).split("\n") -> line {
        // Latencies differ from run to run; the rest is printed as it is.
        next if line.starts_with("http_request_duration_seconds");
        out.writeln(line) if line != "";
    }
    client.close();
    await server.drain(limit: Duration(seconds: 5.rat()));
    0;
}
```
<!-- quickstart:end -->

Output:

<!-- output:begin -->
```text
GET /metrics -> 200 text/plain; version=0.0.4; charset=utf-8
# HELP http_request_duration_seconds Time taken to answer HTTP requests, by route and method.
# TYPE http_request_duration_seconds histogram
# HELP http_requests_in_flight HTTP requests being answered now, by route.
# TYPE http_requests_in_flight gauge
http_requests_in_flight{route="/order"} 0
# HELP http_requests_total HTTP requests answered, by route, method and status class.
# TYPE http_requests_total counter
http_requests_total{route="/order",method="GET",status="2xx"} 2
# HELP shop_basket_items Items per order.
# TYPE shop_basket_items histogram
shop_basket_items_bucket{le="1"} 0
shop_basket_items_bucket{le="5"} 1
shop_basket_items_bucket{le="20"} 1
shop_basket_items_bucket{le="+Inf"} 1
shop_basket_items_sum 3
shop_basket_items_count 1
# HELP shop_open_carts Carts not checked out yet.
# TYPE shop_open_carts gauge
shop_open_carts 7
# HELP shop_orders_total Orders taken, by payment method.
# TYPE shop_orders_total counter
shop_orders_total{payment="card"} 2
shop_orders_total{payment="cash"} 3
```
<!-- output:end -->

`examples/server.ok` is the fuller example that the live test scrapes: request metrics on five
routes (successes, a 404, a failing endpoint, a slow one), two background jobs with run counters,
a duration histogram and a last-success timestamp, and a build-info gauge whose label value needs
escaping. Run it in a Blade project (`scripts/blade-project.sh DIR examples/server.ok`, then
`blade run` in `DIR/app`); it serves on `ADDRESS:PORT`, `127.0.0.1:9464` unless set.

## Metric types

All three are made by a `Registry`, which keeps them and writes them out. Values are `float`
(binary64, like Prometheus's own); the actions also take an `int`.

| Type | Actions | Semantics |
|---|---|---|
| `Counter` | `inc()`, `add(amount)` | Starts at 0 and only goes up. A negative amount is refused (`RejectedSample.negative_increment`) and changes nothing. Name it `…_total`. |
| `Gauge` | `set(value)`, `add(amount)`, `inc()`, `dec()` | Any value, up or down. |
| `Histogram` | `observe(value)`, `observe(elapsed is Duration)` | Counts observations at or below each upper bound. The buckets written out are cumulative, end in `le="+Inf"` (equal to `_count`), and come with `_sum` and `_count`. A `Duration` is observed in seconds. |

Every action has a second form that takes the sample's labels as a map:
`requests.inc(["method": "GET", "status": "2xx"])`.

```okkama
let registry = Registry();
let latency = registry.histogram(
    name: "db_query_seconds",
    help: "Time a query took.",
    labels: [Label(name: "query", values: ["load", "save"])],
    buckets: ExponentialBuckets(start: 0.001, factor: 4.0, count: 6).bounds()
);
latency.observe(0.012, ["query": "load"]);
let text = registry.exposition();
```

Buckets: `DEFAULT_BUCKETS` (5 ms to 10 s, as the official clients) unless told;
`LinearBuckets(start:, width:, count:)` and `ExponentialBuckets(start:, factor:, count:)` make
others. Bounds must be strictly increasing; `+Inf` is always added.

### Labels are declared and bounded

A label is declared with every value it may take: `Label(name: "status", values: ["2xx",
"4xx", "5xx"])`. A metric therefore has at most as many series as the product of its labels'
value sets, whatever the program does. A sample is refused with `RejectedSample`, and the metric
left as it was, when it

- names a label the metric does not declare (`undeclared_label`),
- lacks a declared label (`missing_label`),
- gives a value the label does not declare (`undeclared_value`).

Map raw input onto a declared value before recording it: a status code onto its class, an
unknown method onto `"other"`, a path onto its route pattern.

Declarations are checked when they are made, and `InvalidMetric` refuses a metric name outside
`[a-zA-Z_:][a-zA-Z0-9_:]*`, a label name outside `[a-zA-Z_][a-zA-Z0-9_]*` or starting with
`__`, a label without values or with a value twice, a value containing NUL, `le` on a histogram,
a label declared twice, bad buckets, and a name (or a `_bucket`/`_sum`/`_count` a histogram
writes) that the registry already has.

Avoid the label names `job` and `instance`: Prometheus attaches its own to every scraped series
and renames yours to `exported_job`/`exported_instance` (the example's background jobs use
`task`).

### Exposition

`registry.exposition()` is the whole registry in text format 0.0.4, and it is deterministic:

- families in the order of their names, each with `# HELP` (omitted when the help is empty) and
  `# TYPE`;
- series in the order of their label values, label by label in declared order (code point
  order), whatever order they were recorded in;
- labels in declared order, histogram buckets in increasing order with `le` last;
- label values escaped (`\` as `\\`, `"` as `\"`, line feed as `\n`), HELP text escaped
  (`\` and line feed); everything else, UTF-8 included, is written as it is;
- a metric without labels shows `0` (empty buckets) before its first sample; a labelled one shows
  a series from its first sample on;
- numbers as Okkama's shortest round-trip form (`0.25`, `3`, `1.7e+09`), counts as integers;
  Okkama floats are always finite, so no `NaN` or `±Inf` sample is ever written.

`EXPOSITION_MEDIA_TYPE` is `text/plain; version=0.0.4; charset=utf-8`.

### Tasks and processes

Recording is synchronous and has no suspension point, so it is whole with respect to the other
tasks of the run: any number of async tasks (request handlers, background jobs) may record into
one metric, and nothing is lost (`tests/concurrency.ok`). A worker process started by `spawn` of
a synchronous action has its own memory: record its result in the task that awaits it. Metrics
live in one process; there is no push, remote write or aggregation across processes.

## HTTP

`MetricsEndpoint(registry: registry).reply` is the endpoint Prometheus scrapes:

```okkama
Get(path: "/metrics", endpoint: MetricsEndpoint(registry: registry).reply)
```

`HttpMetrics(registry:, routes:, buckets: DEFAULT_BUCKETS, clock: SystemClock())` registers
three metrics for the routes you declare, and `http.route(pattern)` is the `Surrounding` to put
in each route's `Resource` (or `Scope`):

| Metric | Labels | Meaning |
|---|---|---|
| `http_requests_total` | `route`, `method`, `status` | Requests answered; `status` is the class `1xx`…`5xx`. A web `Exception` counts with its status; any other error from the endpoint counts as `5xx`. |
| `http_request_duration_seconds` | `route`, `method` | Histogram of the time the endpoint (and what runs inside the `Around`) took. |
| `http_requests_in_flight` | `route` | Requests being answered now. |

`route` is the route's pattern (`/notes/:id`), never the request's path, so the number of series
stays bounded. Methods other than `GET HEAD POST PUT PATCH DELETE OPTIONS` count as `other`. A
request cancelled while it is answered leaves the in-flight gauge and is not counted. The pattern
is written twice (in `routes:` and in `http.route(…)`, which refuses an undeclared one) because a
`WebRequest` does not tell an `Around` which route matched yet (Okkama #1268).

## Limits

- Text format 0.0.4 only: no OpenMetrics, protobuf or native histograms; no summaries.
- No exemplars, timestamps or units on samples; no `_created` series.
- No remote write, push gateway client, server or dashboards.
- No metric is ever unregistered and no series is ever removed (they are bounded anyway).
- A label's values are fixed when it is declared.

## Tests

```sh
scripts/install-okkama.sh 0.7.2 macos-aarch64 "$PWD/.test/okkama"   # or linux-x86_64; checks the .sha256
export PATH="$PWD/.test/okkama/bin:$PATH"
scripts/check.sh       # fmt, lint, check, unit tests, README, clean Blade project
scripts/live-test.sh   # a real Prometheus scrapes examples/server.ok
PROMETHEUS_VERSION=v2.55.1 scripts/live-test.sh
```

- **Unit tests** are Okkama `test` blocks, run with `okkama run -t`: next to the code in
  `src/prometheus.ok` (labels, names, registry, each metric type, buckets, escaping) and in
  `tests/`: `exposition.ok` (exact text, ordering independent of recording order, escaping,
  cardinality bounds, refused samples change nothing), `concurrency.ok` (eight tasks recording
  into shared metrics, interleaved, nothing lost), `http.ok` (routes through `WebTestClient` with
  a manual clock: exact latencies, status classes, methods, in-flight gauge, content type).
- **Live integration** (`scripts/live-test.sh`) builds `examples/server.ok` in a clean Blade
  project, runs `prom/prometheus` in Docker scraping it every second, sends a known set of
  requests (part of them concurrently), and checks through the Prometheus HTTP API
  (`scripts/verify_scrape.py`) that the target is up without scrape errors, every
  `http_requests_total` series has its exact count, histogram counts and `+Inf` buckets agree and
  are cumulative, `histogram_quantile` works, the background jobs' runs, failures and timestamps
  arrived, an escaped label value and a multi-line HELP arrived intact, and Prometheus holds what
  the server shows. Ports: `OKKAMA_PROMETHEUS_APP_PORT` (19464) and `OKKAMA_PROMETHEUS_PORT`
  (19090).

Okkama issues found while writing this package: #1267 (index fallback rejects `else throw`),
#1268 (the matched route pattern), #1269 (`WebTestClient` and errors other than `Exception`).

## License

Licensed under either of

- Apache License, Version 2.0 ([LICENSE-APACHE](LICENSE-APACHE) or
  <https://www.apache.org/licenses/LICENSE-2.0>)
- MIT license ([LICENSE-MIT](LICENSE-MIT) or <https://opensource.org/licenses/MIT>)

at your option.

Unless you explicitly state otherwise, any contribution intentionally submitted for inclusion in
this package by you, as defined in the Apache-2.0 license, shall be dual licensed as above, without
any additional terms or conditions.
