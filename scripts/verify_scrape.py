#!/usr/bin/env python3
"""Checks, through a real Prometheus's HTTP API, that the series the example
server exposes arrived with the right values.

    verify_scrape.py PROMETHEUS_URL METRICS_URL EXPECTED_JSON

PROMETHEUS_URL is e.g. http://127.0.0.1:19090, METRICS_URL the example's
/metrics, EXPECTED_JSON the request counts scripts/live-test.sh sent. Waits
(up to 60 s) until Prometheus has scraped the traffic, then compares every
http_requests_total series, the histogram counts and the job metrics with
what the server itself shows. Exits 1 with a list of mismatches.
"""

import json
import sys
import time
import urllib.parse
import urllib.request

prometheus, metrics_url, expected_json = sys.argv[1:4]
expected = json.loads(expected_json)
failures = []


def api(path, **params):
    url = prometheus + path + ("?" + urllib.parse.urlencode(params) if params else "")
    with urllib.request.urlopen(url, timeout=10) as reply:
        body = json.load(reply)
    if body.get("status") != "success":
        raise RuntimeError(f"{url}: {body}")
    return body["data"]


def query(expr):
    """Instant query: {frozenset(labels.items()): float}."""
    data = api("/api/v1/query", query=expr)
    return {frozenset(r["metric"].items()): float(r["value"][1]) for r in data["result"]}


def series_value(expr):
    values = list(query(expr).values())
    return values[0] if len(values) == 1 else None


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name + (f": {detail}" if detail else ""))
    if not ok:
        failures.append(name)


def exposition():
    """The example's own /metrics, parsed just enough: {sample line key: value}."""
    with urllib.request.urlopen(metrics_url, timeout=10) as reply:
        content_type = reply.headers["Content-Type"]
        text = reply.read().decode("utf-8")
    samples = {}
    for line in text.splitlines():
        if line and not line.startswith("#"):
            key, _, value = line.rpartition(" ")
            samples[key] = float(value)
    return content_type, samples


build = api("/api/v1/status/buildinfo")
print(f"Prometheus {build['version']} (revision {build['revision'][:12]})")

# 1. The target is up and scraped without error.
deadline = time.time() + 60
while True:
    targets = api("/api/v1/targets")["activeTargets"]
    healthy = [t for t in targets if t["labels"].get("job") == "okkama" and t["health"] == "up"]
    if healthy or time.time() > deadline:
        break
    time.sleep(1)
check("target okkama is up", bool(healthy), json.dumps(targets)[:500])
if healthy:
    check("last scrape had no error", healthy[0]["lastError"] == "", healthy[0]["lastError"])

# 2. Wait until a scrape after the traffic has arrived.
want_notes = expected['GET /notes']
expr = 'http_requests_total{route="/notes",method="GET",status="2xx"}'
while series_value(expr) != want_notes and time.time() < deadline:
    time.sleep(1)
check("a scrape after the traffic arrived", series_value(expr) == want_notes,
      f"{series_value(expr)} != {want_notes}")

# 3. Request counters, by route, method and status class.
counts = {
    ("/notes", "GET", "2xx"): expected["GET /notes"],
    ("/notes", "POST", "2xx"): expected["POST /notes"],
    ("/notes/:id", "GET", "2xx"): expected["GET /notes/2"],
    ("/notes/:id", "GET", "4xx"): expected["GET /notes/9"],
    ("/slow", "GET", "2xx"): expected["GET /slow"],
    ("/fail", "GET", "5xx"): expected["GET /fail"],
}
got = query("http_requests_total")
check("http_requests_total has exactly the expected series", len(got) == len(counts),
      f"{len(got)} series")
for (route, method, status), want in counts.items():
    value = series_value(
        f'http_requests_total{{route="{route}",method="{method}",status="{status}"}}')
    check(f"http_requests_total {method} {route} {status} = {want}", value == want, str(value))

# 4. Latency histograms: _count per route, cumulative +Inf bucket, quantile.
for route, method, want in [("/notes", "GET", expected["GET /notes"]),
                            ("/slow", "GET", expected["GET /slow"])]:
    sel = f'route="{route}",method="{method}"'
    count = series_value(f"http_request_duration_seconds_count{{{sel}}}")
    inf = series_value(f'http_request_duration_seconds_bucket{{{sel},le="+Inf"}}')
    check(f"latency count {route} = {want}", count == want, str(count))
    check(f"latency +Inf bucket {route} = count", inf == count, f"{inf} vs {count}")
    buckets = query(f"http_request_duration_seconds_bucket{{{sel}}}")
    ordered = sorted(((float(dict(k)["le"]), v) for k, v in buckets.items()))
    check(f"latency buckets {route} are cumulative",
          all(a[1] <= b[1] for a, b in zip(ordered, ordered[1:])), str(ordered))
slow_sum = series_value('http_request_duration_seconds_sum{route="/slow",method="GET"}')
check("latency sum /slow >= 0.3 s per request", slow_sum is not None
      and slow_sum >= 0.3 * expected["GET /slow"], str(slow_sum))
p50 = series_value('histogram_quantile(0.5, sum by (le) '
                   '(http_request_duration_seconds_bucket{route="/slow"}))')
check("histogram_quantile over /slow is between 0.25 and 0.5", p50 is not None
      and 0.25 <= p50 <= 0.5, str(p50))

# 5. Background jobs.
ok_runs = series_value('jobs_runs_total{task="cleanup",outcome="ok"}')
failed = series_value('jobs_runs_total{task="report",outcome="failed"}')
check("cleanup job ran", ok_runs is not None and ok_runs >= 3, str(ok_runs))
check("report job failures are counted", failed is not None and failed >= 1, str(failed))
last = series_value('job_last_success_timestamp_seconds{task="cleanup"}')
check("last success is recent", last is not None and abs(time.time() - last) < 120, str(last))
duration_count = series_value('job_duration_seconds_count{task="cleanup"}')
check("job duration count equals cleanup runs", duration_count == ok_runs,
      f"{duration_count} vs {ok_runs}")

# 6. Escaped label values and HELP text arrive as they were declared.
info = query("example_build_info")
note = 'say "hi" \\ café\nbye'
check("escaped label value arrives intact",
      any(dict(k).get("note") == note and v == 1.0 for k, v in info.items()),
      repr([dict(k) for k in info]))
meta = api("/api/v1/metadata", metric="example_build_info").get("example_build_info", [])
check("HELP and TYPE arrive", bool(meta) and meta[0]["type"] == "gauge"
      and meta[0]["help"] == "The example's build: version and a note.\nAlways 1.", repr(meta))
meta = api("/api/v1/metadata", metric="http_request_duration_seconds").get(
    "http_request_duration_seconds", [])
check("histogram TYPE arrives", bool(meta) and meta[0]["type"] == "histogram", repr(meta))

# 7. Prometheus holds what the server shows now for the counters (traffic has
# stopped, so they no longer move).
content_type, own = exposition()
check("Content-Type is text format 0.0.4",
      content_type == "text/plain; version=0.0.4; charset=utf-8", content_type)
for (route, method, status), want in counts.items():
    key = f'http_requests_total{{route="{route}",method="{method}",status="{status}"}}'
    check(f"server shows {key} = {want}", own.get(key) == want, str(own.get(key)))

print(f"{len(failures)} failure(s)")
sys.exit(1 if failures else 0)
