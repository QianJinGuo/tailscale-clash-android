#!/usr/bin/env bash
# clash_api.sh — call the Clash Meta diagnostic API (external controller) on the phone via adb, print the raw response.
#
# Usage:
#     CLASH_SERIAL=<adb serial> CLASH_SECRET=<external-controller secret> ./clash_api.sh '/rules'
# Optional environment variables:
#     CLASH_ADDR=127.0.0.1:9090                 API address on the phone (default; loopback only)
#     CLASH_TIMEOUT=10                          timeout in seconds (default 10)
#     CLASH_METHOD=PUT CLASH_BODY='{"name":"x"}'  for PUT / POST
# Examples:
#     CLASH_METHOD=PUT CLASH_BODY='{"name":"node name"}' ./clash_api.sh '/proxies/<group>'
#     ./clash_api.sh '/dns/query?name=probe-check.ts.net&type=A'
#
# The API is reached through `adb forward`, so curl runs on this computer, not on the phone: the
# phone needs no curl, and the secret never enters the phone's process list. The secret does appear
# in this computer's process list while curl runs (like any command-line argument).
set -euo pipefail

ep="${1:?usage: CLASH_SERIAL=<adb serial> CLASH_SECRET=<secret> clash_api.sh <endpoint, e.g. /rules>}"
while [[ "$ep" == /* ]]; do ep="${ep#/}"; done
serial="${CLASH_SERIAL:?set CLASH_SERIAL}"
secret="${CLASH_SECRET:?set CLASH_SECRET}"
addr="${CLASH_ADDR:-127.0.0.1:9090}"
timeout="${CLASH_TIMEOUT:-10}"
method="${CLASH_METHOD:-GET}"

case "$ep" in
    *$'\n'*|*$'\r'*) echo "problem: the endpoint must not contain newlines" >&2; exit 2 ;;
esac
case "$secret" in
    *$'\n'*|*$'\r'*) echo "problem: CLASH_SECRET must not contain newlines" >&2; exit 2 ;;
esac

# The forward lands on the phone's loopback, so only a loopback address makes sense. Validate the
# port before it reaches adb.
api_host="${addr%:*}"
api_port="${addr##*:}"
case "$api_host" in
    127.0.0.1|localhost|'[::1]') ;;
    *) echo "problem: CLASH_ADDR must be a loopback address:port such as 127.0.0.1:9090 (the API is reached through adb forward), got $addr" >&2; exit 2 ;;
esac
case "$api_port" in
    ''|*[!0-9]*) echo "problem: CLASH_ADDR has no numeric port: $addr" >&2; exit 2 ;;
esac
if (( api_port < 1 || api_port > 65535 )); then
    echo "problem: CLASH_ADDR port must be 1-65535, got $api_port" >&2
    exit 2
fi
case "$timeout" in
    ''|*[!0-9]*) echo "problem: CLASH_TIMEOUT must be a whole number of seconds, got $timeout" >&2; exit 2 ;;
esac
case "$method" in
    GET|PUT|POST|PATCH|DELETE) ;;
    *) echo "problem: CLASH_METHOD must be one of GET, PUT, POST, PATCH, DELETE, got $method" >&2; exit 2 ;;
esac
if ! command -v curl >/dev/null 2>&1; then
    echo "problem: curl is required on this computer (the API is reached through adb forward)" >&2
    exit 2
fi

local_port="$(adb -s "$serial" forward tcp:0 "tcp:$api_port")" || {
    echo "problem: adb forward failed; is the phone connected and authorized?" >&2
    exit 2
}
case "$local_port" in
    ''|*[!0-9]*) echo "problem: adb forward returned no local port: $local_port" >&2; exit 2 ;;
esac
trap 'adb -s "$serial" forward --remove "tcp:$local_port" >/dev/null 2>&1 || true' EXIT

# curl runs here, so the endpoint and the body are plain arguments: no phone-side shell is involved.
# --noproxy keeps a system HTTP proxy from intercepting the loopback request.
url="http://127.0.0.1:$local_port/$ep"
curl_args=(-s -m "$timeout" -X "$method" --noproxy '*' -H "Authorization: Bearer $secret")
if [ -n "${CLASH_BODY:-}" ]; then
    curl_args+=(-H 'Content-Type: application/json' --data-raw "$CLASH_BODY")
fi
curl_args+=("$url")
curl "${curl_args[@]}"
