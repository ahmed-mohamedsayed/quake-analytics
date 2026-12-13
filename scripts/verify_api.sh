#!/bin/sh
# End-to-end check of the running service: every analytics endpoint, the ingest
# token rules, and a real USGS ingest through HTTP. Prints one block per call.
#
#   uvicorn app.main:app --port 8020 &
#   BASE=http://127.0.0.1:8020 INGEST_TOKEN=local-dev-token \
#     START=2026-11-30 END=2026-12-13 sh scripts/verify_api.sh
set -e

BASE=${BASE:-http://127.0.0.1:8020}
PY=${PY:-python}
INGEST_TOKEN=${INGEST_TOKEN:-local-dev-token}

if [ -n "${START:-}" ]; then
  WINDOW="start=$START&end=${END:-$START}"
else
  WINDOW=""
fi

say() { printf '\n=== %s\n' "$1"; }

# url <path> [extra-params] - joins the path, the extra params and the window.
url() {
  if [ -n "$WINDOW" ]; then
    if [ -n "${2:-}" ]; then printf '%s%s?%s&%s' "$BASE" "$1" "$2" "$WINDOW"
    else printf '%s%s?%s' "$BASE" "$1" "$WINDOW"; fi
  else
    if [ -n "${2:-}" ]; then printf '%s%s?%s' "$BASE" "$1" "$2"
    else printf '%s%s' "$BASE" "$1"; fi
  fi
}

say "health"
curl -fsS "$(url /health)"; echo

say "daily activity (first 3 days, min magnitude 4.5)"
curl -fsS "$(url /analytics/daily min_magnitude=4.5)" \
  | "$PY" -c 'import json,sys; d=json.load(sys.stdin); print("window:", d["window"], "days:", d["count"]); [print(" ", r) for r in d["rows"][:3]]'

say "top 2 events per region"
curl -fsS "$(url /analytics/top-events 'n=2&min_magnitude=5')" \
  | "$PY" -c 'import json,sys; d=json.load(sys.stdin); print("rows:", d["count"]); [print(" ", r["region"], r["rank_in_region"], r["magnitude"], r["place"]) for r in d["rows"][:4]]'

say "second-highest magnitude per region (first 3 regions)"
curl -fsS "$(url /analytics/second-highest)" \
  | "$PY" -c 'import json,sys; d=json.load(sys.stdin); print("regions:", d["count"]); [print(" ", r) for r in d["rows"][:3]]'

say "station activity within 500 km"
curl -fsS "$(url /analytics/stations)" \
  | "$PY" -c 'import json,sys; d=json.load(sys.stdin); print("stations:", d["count"]); [print(" ", r["code"], r["events"], r["max_magnitude"], r["closest_km"]) for r in d["rows"][:3]]'

say "stations with no events in radius"
curl -fsS "$(url /analytics/stations)" \
  | "$PY" -c 'import json,sys; d=json.load(sys.stdin); quiet=[r["code"] for r in d["rows"] if r["events"]==0]; print("quiet:", quiet)'

say "percentiles by depth band"
curl -fsS "$(url /analytics/percentiles)" \
  | "$PY" -c 'import json,sys; d=json.load(sys.stdin); [print(" ", r) for r in d["rows"]]'

say "longest streaks of active days"
curl -fsS "$(url /analytics/streaks 'min_magnitude=4.5&limit=3')" \
  | "$PY" -c 'import json,sys; d=json.load(sys.stdin); [print(" ", r) for r in d["rows"]]'

say "ingest without a token (expected 401)"
curl -s -o /dev/null -w 'status=%{http_code}\n' -X POST "$(url /ingest/quakes)"

say "ingest with a bad token (expected 401)"
curl -s -o /dev/null -w 'status=%{http_code}\n' -X POST "$(url /ingest/quakes)" \
  -H 'X-Ingest-Token: wrong'

say "reload the station CSV through HTTP (idempotent: expect inserted 0)"
curl -fsS -X POST "$(url /ingest/stations)" -H "X-Ingest-Token: $INGEST_TOKEN" \
  -H 'Content-Type: text/csv' --data-binary @data/stations.csv \
  | "$PY" -c 'import json,sys; d=json.load(sys.stdin); print("read:", d["rows_read"], "written:", d["rows_written"], "inserted:", d["inserted"], "updated:", d["updated"])'

say "ingest the last 3 days from USGS through HTTP"
curl -fsS -X POST "$(url /ingest/quakes "start=$(date -d '3 days ago' +%F)&end=$(date +%F)&min_magnitude=4.5")" \
  -H "X-Ingest-Token: $INGEST_TOKEN" \
  | "$PY" -c 'import json,sys; d=json.load(sys.stdin); print("read:", d["rows_read"], "written:", d["rows_written"], "inserted:", d["inserted"], "updated:", d["updated"])'

say "ingest audit trail"
curl -fsS "$(url /ingest/runs limit=4)" \
  | "$PY" -c 'import json,sys; d=json.load(sys.stdin); [print(" ", r["id"], r["source"], r["status"], r["reads"], "->", r["writes"]) if False else print(" ", r["id"], r["source"], r["status"], r["rows_read"], "->", r["rows_written"]) for r in d["rows"]]'

say "done"
