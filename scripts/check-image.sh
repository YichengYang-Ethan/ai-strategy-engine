#!/usr/bin/env bash
# Builds the image, runs it and breaks it: no password, a killed worker, a restart. Needs Docker. Uses no model.
set -euo pipefail
export SE_PASSWORD="only-for-this-check-$RANDOM$RANDOM"
compose() { docker compose -p se-check "$@"; }
trap 'compose logs --tail 40; compose down -v' EXIT
url=http://127.0.0.1:8321
ok() { echo "ok  $1"; }
healthy() { for _ in $(seq 60); do curl -fs "$url/healthz" && echo && return; sleep 1; done; echo "never healthy"; return 1; }
code() { curl -s -o /dev/null -w '%{http_code}' "$@"; }
inside() { compose exec -T engine "$@"; }

compose up --build --detach
healthy; ok "page and worker are up"
[ "$(inside id -u)" != 0 ]; ok "not running as root"
[ "$(code $url/)" = 401 ] && [ "$(code $url/api/strategies)" = 401 ]; ok "closed without the password"
[ "$(code -u me:$SE_PASSWORD $url/)" = 200 ]; ok "the page opens with it"
inside codex --version; ok "the model's command is installed"

inside python - <<'PY'
from strategy_engine.adapters.sqlite_store import SqliteStore
from strategy_engine.domain.strategy import StrategySpec
from strategy_engine.interfaces.config import Config
spec = StrategySpec.model_validate({"name": "Kept", "position_usd": 10, "exit": {}, "entry_match": "all",
    "universe": {"venue": "kalshi", "league": "NBA", "scope": "every_game"},
    "entry": [{"type": "price_level", "op": "below", "value": 0.35}],
    "risk": {"max_open_positions": 1, "max_entries_per_market": 1, "max_spread": 0.05, "max_slippage": 0.02}})
SqliteStore(Config.from_env().database).create(spec, "check", 0)
PY
before=$(inside cat /data/worker.pid)
inside kill -9 "$before"
for _ in $(seq 30); do after=$(inside cat /data/worker.pid); [ "$after" != "$before" ] && break; sleep 1; done
[ "$after" != "$before" ]; healthy; ok "a killed worker came back ($before, then $after)"

start=$SECONDS; compose stop; [ $((SECONDS - start)) -lt 40 ]
compose logs | grep -q "Worker stopped"; ok "stopped cleanly in $((SECONDS - start)) s"
compose up --detach; healthy
curl -s -u "me:$SE_PASSWORD" $url/api/strategies | grep -q '"name":"Kept"'; ok "strategies survive a new start"
for _ in $(seq 20); do curl -s $url/healthz | grep -q '_pass":[0-9]' && break; sleep 1; done
curl -s $url/healthz; echo; ok "done"
