#!/usr/bin/env bash
# Checks a restore from the daily backups (T065; docs/engineering/operations.md#backups).
#
# Needs the Azure CLI signed in with access to the resource group, and python3. Works
# in Azure Cloud Shell and in Git Bash on Windows. Prints no secret.
#
# Usage: scripts/backup-restore-check.sh <command> [args]
#
#   postgres <server>  Runs one execution of the migrate job, with the image it already
#                      uses and its database-url secret, but with the host swapped for
#                      <server> (a server restored with `az postgres flexible-server
#                      restore`). Prints `alembic current` and `alembic heads` for the
#                      restored server and the row count of every table on both. Exits
#                      non-zero unless the restored server is at head. Reads production;
#                      writes nothing.
#   hash <path>...     SHA-256 of files on the share, relative to /data/files, computed
#                      inside the worker container (the storage firewall keeps the share
#                      closed to other networks).
#
# Environment:
#   RESOURCE_GROUP     Default rg-unimcp-prod.

set -euo pipefail

RESOURCE_GROUP="${RESOURCE_GROUP:-rg-unimcp-prod}"
MIGRATE_JOB="unimcp-migrate"
WORKER_APP="unimcp-worker"
FILE_STORE_DIR="/data/files"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

case "$(uname -s)" in
  MINGW* | MSYS* | CYGWIN*)
    export MSYS_NO_PATHCONV=1 MSYS2_ARG_CONV_EXCL='*'
    native_path() { cygpath -m "$1"; }
    ;;
  *)
    native_path() { printf '%s\n' "$1"; }
    ;;
esac

log() { printf '==> %s\n' "$*" >&2; }
die() { printf 'error: %s\n' "$*" >&2; exit 1; }
az_tsv() { az "$@" -o tsv | tr -d '\r'; }

check_postgres() {
  local server="${1:-}"
  [[ -n "$server" ]] || die "usage: $0 postgres <restored-server-name>"

  local host image workspace
  host="$(az_tsv postgres flexible-server show -g "$RESOURCE_GROUP" -n "$server" \
    --query fullyQualifiedDomainName)"
  [[ -n "$host" ]] || die "no server $server in $RESOURCE_GROUP"
  image="$(az_tsv containerapp job show -n "$MIGRATE_JOB" -g "$RESOURCE_GROUP" \
    --query 'properties.template.containers[0].image')"
  workspace="$(az_tsv monitor log-analytics workspace list -g "$RESOURCE_GROUP" \
    --query '[0].customerId')"

  # The execution template: the migrate container with its secret, running the
  # check instead of `alembic upgrade head`.
  local tmp
  tmp="$(mktemp -d)"
  # shellcheck disable=SC2064 # expand now: tmp is local to this function
  trap "rm -rf '$tmp'" EXIT
  python3 - "$(native_path "$SCRIPT_DIR/backup_restore_check.py")" "$image" "$host" \
    >"$tmp/execution.yaml" <<'PY'
import json, sys
script, image, host = sys.argv[1:4]
code = open(script, encoding="utf-8").read()
# JSON is valid YAML, and json.dumps quotes the script safely.
print(json.dumps({"containers": [{
    "name": "migrate",
    "image": image,
    "command": ["python", "-c", code],
    "env": [
        {"name": "DATABASE_URL", "secretRef": "database-url"},
        {"name": "RESTORE_HOST", "value": host},
    ],
    "resources": {"cpu": 0.5, "memory": "1Gi"},
}]}, indent=2))
PY

  log "starting $MIGRATE_JOB with the restore check against $host"
  local execution status
  execution="$(az_tsv containerapp job start -n "$MIGRATE_JOB" -g "$RESOURCE_GROUP" \
    --yaml "$(native_path "$tmp/execution.yaml")" --query name)"
  [[ -n "$execution" ]] || die "the job did not start"
  log "execution $execution"

  for _ in $(seq 1 60); do
    status="$(az_tsv containerapp job execution show -n "$MIGRATE_JOB" -g "$RESOURCE_GROUP" \
      --job-execution-name "$execution" --query properties.status)"
    [[ "$status" == "Running" || "$status" == "Processing" ]] || break
    sleep 10
  done
  log "execution status: $status"

  # Console logs reach Log Analytics a few minutes after the execution ends. The query
  # goes through `az rest` because `az monitor log-analytics query` needs an extension.
  local body lines=""
  body="$(native_path "$tmp/query.json")"
  printf '{"query": "%s"}' "ContainerAppConsoleLogs_CL | where ContainerGroupName_s startswith '${execution}' | where Log_s has 'restore-check' | order by TimeGenerated asc | project Log_s" \
    >"$tmp/query.json"
  for _ in $(seq 1 30); do
    lines="$(az_tsv rest --method post --resource https://api.loganalytics.io \
      --url "https://api.loganalytics.io/v1/workspaces/$workspace/query" \
      --headers Content-Type=application/json --body "@$body" \
      --query 'tables[0].rows[*][0]')"
    [[ "$lines" == *"restore-check: done"* ]] && break
    sleep 20
  done
  [[ -n "$lines" ]] || die "no log lines for $execution yet; query Log Analytics later"
  printf '%s\n' "$lines"
  [[ "$status" == "Succeeded" ]] || die "the check failed ($status)"
}

hash_files() {
  (($# > 0)) || die "usage: $0 hash <path relative to $FILE_STORE_DIR>..."
  local paths=() path
  for path in "$@"; do
    [[ "$path" =~ ^[A-Za-z0-9._/-]+$ && "$path" != *..* ]] || die "unexpected path: $path"
    paths+=("$FILE_STORE_DIR/$path")
  done
  az containerapp exec -n "$WORKER_APP" -g "$RESOURCE_GROUP" \
    --command "sha256sum ${paths[*]}" 2>/dev/null | tr -d '\r' | grep -E '^[0-9a-f]{64} '
}

case "${1:-}" in
  postgres) shift; check_postgres "$@" ;;
  hash) shift; hash_files "$@" ;;
  *) sed -n '2,22p' "$0"; exit 2 ;;
esac
