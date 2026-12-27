#!/usr/bin/env bash
# docker/start.sh: what the container runs when it starts (the Dockerfile's CMD).
#
# One container, four programs, in this order:
#   1. create the database files if the folder is empty (first start, or after a restart: the disk is new)
#   2. start Postgres and wait until it answers
#   3. run the migrations (create or update the tables)
#   4. start the worker (processes the email jobs) and the API (the page + /api)
#
# If ANY of them stops, everything is stopped and the container exits with an error. Hugging Face then
# restarts it. That is better than a site that looks alive while its worker is dead behind it.
#
# Settings come from env vars set in the Dockerfile (PGDATA, APP_DATABASE_URL, ...) and secrets from the
# Space's settings. If APP_DATABASE_URL points to another server (a hosted database), steps 1-2 are skipped.

# -e: stop at the first failing command. -u: an unset variable is an error, not "". -o pipefail: a failure
# inside a pipe (a | b) counts as a failure.
set -euo pipefail

log() { echo "[start] $*"; }

pids=()  # the programs we started, to stop them all at the end

stop_all() {
  log "stopping"
  # SIGTERM = "please stop": the API finishes its requests, Postgres writes its data and closes cleanly.
  for pid in "${pids[@]}"; do kill -TERM "$pid" 2>/dev/null || true; done
  wait || true
}
# Hugging Face (or `docker stop`) sends SIGTERM to this script when the container must stop: pass it on.
trap 'stop_all; exit 0' TERM INT

local_db=false
if [[ "$APP_DATABASE_URL" == *"@127.0.0.1"* ]]; then local_db=true; fi

if $local_db; then
  # 1. A new, empty data folder: create the database files. The superuser is "app" (our user);
  #    trust = no password, which is safe ONLY because Postgres listens inside the container (step 2).
  if [[ ! -s "$PGDATA/PG_VERSION" ]]; then
    log "creating the database files in $PGDATA"
    initdb --username=app --auth=trust --encoding=UTF8 --locale=C.UTF-8 -D "$PGDATA" > /dev/null
  fi

  # 2. Start Postgres in the background. listen_addresses=127.0.0.1: reachable only from inside the
  #    container, never from the internet (only port 7860, the API, is published).
  log "starting Postgres"
  postgres -D "$PGDATA" -c listen_addresses=127.0.0.1 -c unix_socket_directories=/tmp &
  pids+=($!)

  for _ in $(seq 1 30); do
    if pg_isready -q -h 127.0.0.1; then break; fi
    sleep 1
  done
  pg_isready -q -h 127.0.0.1 || { log "Postgres did not start"; stop_all; exit 1; }

  # Our database (the name in APP_DATABASE_URL), created once.
  if ! psql -h 127.0.0.1 -d postgres -tAc "SELECT 1 FROM pg_database WHERE datname = 'orderdesk'" | grep -q 1; then
    createdb -h 127.0.0.1 orderdesk
  fi
fi

# 3. Tables. Safe to run at every start: applied migrations are skipped.
log "running migrations"
python scripts/migrate.py

mkdir -p "$STORAGE_DIR"

# 4. The worker and the API, both in the background, so this script can watch them.
log "starting the worker"
python scripts/run_workers.py &
pids+=($!)

log "starting the API on $API_HOST:$API_PORT"
python scripts/run_api.py &
pids+=($!)

# Wait until the FIRST of them stops (wait -n). In normal running, none ever does.
set +e
wait -n
code=$?
set -e
log "a program stopped (exit code $code): stopping the others"
stop_all
exit 1
