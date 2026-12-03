#!/usr/bin/env bash
# Live integration: a real Prometheus scrapes the example server.
#
#  1. builds examples/server.ok in a clean Blade project (scripts/blade-project.sh)
#     and starts it;
#  2. starts prom/prometheus (PROMETHEUS_VERSION, default v3.16.0) in Docker,
#     scraping the server every second;
#  3. sends a known number of requests, some of them concurrently;
#  4. checks through Prometheus's HTTP API that every series and value arrived
#     (scripts/verify_scrape.py).
#
#     scripts/live-test.sh
#     PROMETHEUS_VERSION=v2.55.1 scripts/live-test.sh
#
# Needs okkama and blade (0.7.2) on PATH, docker, curl and python3. On Linux the
# container uses the host network; elsewhere (Docker Desktop) it reaches the
# server through host.docker.internal. The container and the server are
# stopped on exit.
set -euo pipefail
here="$(cd "$(dirname "$0")/.." && pwd)"
version="${PROMETHEUS_VERSION:-v3.16.0}"
port="${OKKAMA_PROMETHEUS_APP_PORT:-19464}"
prom_port="${OKKAMA_PROMETHEUS_PORT:-19090}"
work="$here/.test/live"
name="okkama-prometheus-live-$$"

app="$("$here/scripts/blade-project.sh" "$work/project" examples/server.ok)"
(cd "$app" && blade build)

mkdir -p "$work"
if [[ "$(uname -s)" == Linux ]]; then
    target="127.0.0.1:$port"
    address="127.0.0.1"
    network=(--network host)
    listen=(--web.listen-address="127.0.0.1:$prom_port")
else
    target="host.docker.internal:$port"
    address="0.0.0.0"
    network=(-p "127.0.0.1:$prom_port:9090")
    listen=()
fi
cat > "$work/prometheus.yml" <<YAML
global:
  scrape_interval: 1s
  scrape_timeout: 1s
scrape_configs:
  - job_name: okkama
    static_configs:
      - targets: ["$target"]
YAML
chmod 644 "$work/prometheus.yml"

server_pid=""
cleanup() {
    [[ -n "$server_pid" ]] && kill "$server_pid" 2>/dev/null || true
    docker rm -f "$name" >/dev/null 2>&1 || true
}
trap cleanup EXIT

(cd "$app" && ADDRESS="$address" PORT="$port" exec okkama exec target/app.spb) > "$work/server.log" 2>&1 &
server_pid=$!
for _ in $(seq 50); do
    curl -fs -o /dev/null "http://127.0.0.1:$port/metrics" && break
    sleep 0.2
done
curl -fs -o /dev/null "http://127.0.0.1:$port/metrics" || { cat "$work/server.log"; exit 1; }

docker run -d --name "$name" "${network[@]}" \
    -v "$work/prometheus.yml:/etc/prometheus/prometheus.yml:ro" \
    "prom/prometheus:$version" \
    --config.file=/etc/prometheus/prometheus.yml ${listen[@]+"${listen[@]}"} >/dev/null
for _ in $(seq 60); do
    curl -fs -o /dev/null "http://127.0.0.1:$prom_port/-/ready" && break
    sleep 0.5
done
curl -fs -o /dev/null "http://127.0.0.1:$prom_port/-/ready" || { docker logs "$name"; exit 1; }

# Traffic with known counts; GET /notes partly 40 requests, 8 at a time.
base="http://127.0.0.1:$port"
hit() { curl -s -o /dev/null -X "$1" "$base$2"; }
for _ in $(seq 10); do hit GET /notes; done
seq 40 | xargs -P 8 -I{} curl -s -o /dev/null "$base/notes"
for _ in $(seq 5); do hit GET /notes/2; done
for _ in $(seq 3); do hit GET /notes/9; done
for _ in $(seq 4); do hit POST /notes; done
for _ in $(seq 2); do hit GET /fail; done
for _ in $(seq 2); do hit GET /slow; done
expected='{"GET /notes": 50, "GET /notes/2": 5, "GET /notes/9": 3, "POST /notes": 4, "GET /fail": 2, "GET /slow": 2}'

# The report job fails on its third run, six seconds after the start.
sleep 7
python3 -I "$here/scripts/verify_scrape.py" "http://127.0.0.1:$prom_port" "$base/metrics" "$expected"
