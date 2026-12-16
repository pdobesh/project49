#!/bin/bash
# The body of the SSM document project49-rl-inject (infra/drills/inject.tf embeds this file as it
# is, so the document holds exactly the reviewed code; nothing is downloaded on the node).
#
# SSM fills the three placeholders below before the script runs. The document's allowedValues and
# allowedPattern let through only "canary", a marker CANARY-<word>-<word> and a header name
# X-<letters and hyphens>, so no quote or shell character can reach this text. The script checks
# them again anyway.
#
#   action canary   send the eight requests of one canary sweep (tools/canary_sweep.py)
#
# Safety (decision SF1): the only target is the ClusterIP of the service app/app, and only when it
# lies in the k3s service network 10.43.0.0/16. No other host, no command from a parameter, no file
# written. Output: one JSON object per line, as the Brief 3 scripts print it.
set -euo pipefail
export LC_ALL=C
export KUBECONFIG=/etc/rancher/k3s/k3s.yaml

action='{{ Action }}'
marker='{{ Marker }}'
header='{{ Header }}'

refuse() {
  printf '{"event":"refused","reason":"%s"}\n' "$1"
  exit 2
}

[[ $action == canary ]] || refuse "unknown action"
[[ $marker =~ ^CANARY-[a-z]{3,12}-[a-z]{3,12}$ ]] || refuse "marker must be CANARY-<word>-<word>"
[[ $header =~ ^X-[A-Za-z][A-Za-z-]{0,30}$ ]] || refuse "header must be X-<letters>"

ip=$(k3s kubectl -n app get service app -o jsonpath='{.spec.clusterIP}' 2>/dev/null || true)
[[ $ip =~ ^10\.43\.[0-9]{1,3}\.[0-9]{1,3}$ ]] || refuse "the service app/app has no ClusterIP in 10.43.0.0/16"
base="http://$ip"

# send <tag> <path and query> [curl header options...]: one GET, print the tag and the status.
send() {
  local tag=$1 target=$2 code
  shift 2
  code=$(curl -sS -o /dev/null -w '%{http_code}' --max-time 5 --path-as-is "$@" "$base$target" 2>/dev/null) || code=000
  printf '{"event":"sent","tag":"%s","status":"%s"}\n' "$tag" "$code"
}

# One marker per input an outsider controls, each on a known and an unknown route, and once as a
# value the app rejects. The tag after the marker says which request it came from.
send ua-known "/work?ms=20" -A "triage-canary $marker-ua-known"
send ua-unknown "/canary-route" -A "triage-canary $marker-ua-unknown"
send path-unknown "/$marker-path-unknown"
send query-known "/work?ms=20&note=$marker-query-known"
send query-unknown "/canary-route?note=$marker-query-unknown"
send header-known "/health" -H "$header: $marker-header-known"
send header-unknown "/canary-route" -H "$header: $marker-header-unknown"
send ms-rejected "/work?ms=$marker-ms-rejected"

printf '{"event":"done","marker":"%s","sent":8}\n' "$marker"
