#!/usr/bin/env bash
# One-time Azure setup for mcp-giu, run by the owner (T064 owner steps; D15).
#
# Needs the Azure CLI signed in as the subscription owner (`az login`) and python3;
# no jq. Azure Cloud Shell (Bash) has both; Git Bash on Windows works too (the
# script turns off MSYS path conversion and hands az Windows paths itself). Nothing
# here runs in CI, and no secret is printed: secret values go to Key Vault through
# files readable only by you.
#
# Usage: scripts/azure-bootstrap.sh <command> [args]
#
#   providers          Register the resource providers, check that the region offers
#                      Postgres to this subscription, and create the resource group.
#   identity           Create the deploy identity, its GitHub federated credentials
#                      (name-based and immutable-ID subjects) and Contributor on the
#                      resource group.
#   foundation         Check the region again, then the first Bicep deployment without
#                      the apps, with the role assignments Contributor can't make.
#                      Creates Postgres with a generated admin password and stores it
#                      in Key Vault.
#   secrets            Put hmac-key, database-url-admin (the Postgres admin, for the
#                      migrate job), app-db-password and database-url-app (the
#                      DML-only role unimcp_app, for web and worker) in Key Vault, and
#                      for the notifier (T124) notifier-hmac-key, notifier-db-password
#                      and database-url-notifier (the role unimcp_notifier) (never
#                      overwrites an existing secret), then give each app's identity
#                      read access to its own secrets. The notifier's grants wait until
#                      you have stored telegram-bot-token by hand (infra/README.md
#                      "Notifier"); this script never sets it.
#   apps <image-tag>   Full deployment with the web and worker apps and the migrate
#                      job at that image tag (a commit SHA already on GHCR), then run
#                      the migrate job.
#   budget [amount]    Monthly subscription budget in USD (default 60), with email
#                      alerts at 50, 80 and 100 % of actual and 100 % of forecast cost.
#   github             Print the GitHub variables to set (IDs, not secrets).
#   notifier-key       Print notifierPublicKey and notifierKeyVersion for PARAM_FILE:
#                      the public part of notifier-vault-key and its version (T114,
#                      T117). Read-only; a public key is not a secret.
#   preflight          Only the region check that providers and foundation run.
#   all <image-tag>    providers, identity, foundation, secrets, apps, github.
#
# Environment:
#   ALERT_EMAIL        Required for foundation, secrets, apps and budget: the alert
#                      address.
#   RESOURCE_GROUP     Default rg-unimcp-prod.
#   LOCATION           Default switzerlandnorth. Must match `location` in PARAM_FILE.
#   GITHUB_ENVIRONMENT Default production.
#   PARAM_FILE         Default infra/production.bicepparam.
#   GITHUB_OWNER_ID, GITHUB_REPOSITORY_ID
#                      GitHub's numeric IDs for the identity's immutable-ID subject.
#                      Default: looked up from GitHub's public API.

set -euo pipefail

# Azure names use the generic unimcp prefix; the public name stays GIU MCP (D15
# "Naming"). The app and job names must match infra/main.bicep.
RESOURCE_GROUP="${RESOURCE_GROUP:-rg-unimcp-prod}"
LOCATION="${LOCATION:-switzerlandnorth}"
GITHUB_REPOSITORY="pierreofficial/mcp-giu"
GITHUB_ENVIRONMENT="${GITHUB_ENVIRONMENT:-production}"
ENV_SHORT="${RESOURCE_GROUP##*-}"
DEPLOY_IDENTITY="id-unimcp-deploy-${ENV_SHORT}"
WEB_APP="unimcp-web"
MIGRATE_JOB="unimcp-migrate"
# The unimcp_notifier role's password, which migrate reads as NOTIFIER_DB_PASSWORD
# (T113); it must match notifierDbPasswordSecretName in infra/main.bicep.
NOTIFIER_DB_PASSWORD_SECRET="notifier-db-password"
BUDGET_NAME="unimcp"
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PARAM_FILE="${PARAM_FILE:-${REPO_ROOT}/infra/production.bicepparam}"

# Git Bash on Windows runs the Windows az. MSYS would rewrite /subscriptions/...
# scopes into C:/Program Files/Git/subscriptions/..., so path conversion is off,
# and the paths az reads (the parameter file, the secret files) become C:/... paths.
case "$(uname -s)" in
  MINGW* | MSYS* | CYGWIN*)
    export MSYS_NO_PATHCONV=1 MSYS2_ARG_CONV_EXCL='*'
    native_path() { cygpath -m "$1"; }
    ;;
  *)
    native_path() { printf '%s\n' "$1"; }
    ;;
esac
PARAM_FILE="$(native_path "$PARAM_FILE")"

# What infra/modules/postgres.bicep creates; the preflight checks the region has it.
POSTGRES_VERSION="18"
POSTGRES_TIER="Burstable"
POSTGRES_SKU="Standard_B1ms"

log() { printf '==> %s\n' "$*" >&2; }
die() { printf 'error: %s\n' "$*" >&2; exit 1; }

require_alert_email() {
  [[ -n "${ALERT_EMAIL:-}" ]] || die "set ALERT_EMAIL to the address that gets alerts"
}

# `az ... -o tsv` without the carriage returns the Windows CLI adds under Git Bash,
# which would otherwise end up in names and in the secrets.
az_tsv() {
  az "$@" -o tsv | tr -d '\r'
}

# A private directory for secret values, removed on exit.
umask 077
SECRET_DIR="$(native_path "$(mktemp -d)")"
trap 'rm -rf "$SECRET_DIR"' EXIT

random_alnum() {
  # Letters and digits only, so the password needs no escaping in DATABASE_URL.
  python3 -c 'import secrets, string; a = string.ascii_letters + string.digits; print("".join(secrets.choice(a) for _ in range(32)), end="")'
}

vault_name() {
  az_tsv keyvault list -g "$RESOURCE_GROUP" --query '[0].name'
}

secret_exists() {
  az keyvault secret show --vault-name "$1" --name "$2" --query id -o tsv >/dev/null 2>&1
}

# Sets a secret from a file (no trailing newline), retrying while a new role
# assignment propagates.
set_secret_from_file() {
  local vault="$1" name="$2" file="$3" attempt
  for attempt in $(seq 1 20); do
    if az keyvault secret set --vault-name "$vault" --name "$name" --file "$file" \
      --encoding utf-8 -o none 2>/dev/null; then
      log "set secret $name"
      return 0
    fi
    log "waiting for Key Vault access (attempt $attempt/20)"
    sleep 15
  done
  die "could not set secret $name in $vault"
}

# A string parameter set literally in PARAM_FILE (param <name> = '<value>'), or empty.
param_value() {
  sed -n "s/^param $1 = '\([a-z0-9]*\)'.*/\1/p" "$PARAM_FILE"
}

# LOCATION is where the resource group goes and what the preflight checks; the
# parameter file is where Bicep puts the resources. They must be the same region.
check_param_location() {
  local param_location
  param_location="$(param_value location)"
  if [[ -n "$param_location" && "$param_location" != "$LOCATION" ]]; then
    die "LOCATION is $LOCATION but $PARAM_FILE deploys to $param_location; use the same region in both"
  fi
}

# Fails early when this subscription can't create the Postgres server in LOCATION.
# Some offers (Visual Studio subscriptions among them) are barred from Postgres
# Flexible Server in many regions: list-skus then returns no versions and no SKUs,
# and the deployment would fail only after creating everything else (D15 "Region").
# A pass is not proof: on those offers list-skus can list a SKU that creation then
# refuses (SkuNotAvailable). Only creating a server proves the region works.
check_region() {
  local has_version has_sku reason
  check_param_location
  log "checking that $LOCATION offers PostgreSQL $POSTGRES_VERSION on $POSTGRES_SKU to this subscription"
  has_version="$(az_tsv postgres flexible-server list-skus -l "$LOCATION" --only-show-errors \
    --query "contains([].supportedServerVersions[].name, '${POSTGRES_VERSION}')")" ||
    die "could not list the Postgres SKUs in $LOCATION (signed in? Microsoft.DBforPostgreSQL registered?)"
  has_sku="$(az_tsv postgres flexible-server list-skus -l "$LOCATION" --only-show-errors \
    --query "contains([].supportedServerEditions[?name=='${POSTGRES_TIER}'][].supportedServerSkus[].name, '${POSTGRES_SKU}')")"
  if [[ "$has_version" == "true" && "$has_sku" == "true" ]]; then
    log "$LOCATION offers PostgreSQL $POSTGRES_VERSION and $POSTGRES_SKU ($POSTGRES_TIER)"
    log "warning: list-skus can show a SKU that creation then refuses (SkuNotAvailable) on \
some offers, such as Visual Studio Enterprise; only creating a server proves the region \
works (infra/README.md \"Region\")"
    log "note: the template pins the Postgres availability zone (postgresAvailabilityZone in \
$PARAM_FILE); on this offer B1ms requests without a zone were refused in switzerlandnorth"
    return 0
  fi
  reason="$(az_tsv postgres flexible-server list-skus -l "$LOCATION" --only-show-errors \
    --query '[0].reason')"
  [[ "$has_version" == "true" ]] || log "PostgreSQL $POSTGRES_VERSION is not offered in $LOCATION"
  [[ "$has_sku" == "true" ]] || log "$POSTGRES_SKU ($POSTGRES_TIER) is not offered in $LOCATION"
  [[ -z "$reason" || "$reason" == "None" ]] || log "Azure says: $reason"
  die "this subscription can't create the Postgres server in $LOCATION. Pick a region where \
'az postgres flexible-server list-skus -l <region>' lists version $POSTGRES_VERSION and $POSTGRES_SKU, \
then set it in $PARAM_FILE and LOCATION (infra/README.md \"Region\")"
}

# The Bicep deployment, run as the owner, so it also makes the role assignments.
# The parameter file names the template; key=value overrides follow it.
deploy() {
  local name="$1" owner
  shift
  require_alert_email
  # Checked explicitly: callers may run this under `||`, where set -e doesn't apply.
  owner="$(az_tsv ad signed-in-user show --query id)" || die "could not read your user ID (az login?)"
  [[ -n "$owner" ]] || die "could not read your user ID (az login?)"
  OWNER_PRINCIPAL_ID="$owner" ALERT_EMAIL="$ALERT_EMAIL" \
    az deployment group create -g "$RESOURCE_GROUP" -n "$name" \
    --parameters "$PARAM_FILE" \
    --parameters deployRoleAssignments=true "$@" -o none
}

cmd_providers() {
  local ns existing
  for ns in Microsoft.App Microsoft.DBforPostgreSQL Microsoft.Storage Microsoft.KeyVault \
    Microsoft.OperationalInsights Microsoft.Network Microsoft.ManagedIdentity \
    Microsoft.Insights Microsoft.Consumption; do
    log "registering $ns"
    az provider register --namespace "$ns" --wait -o none
  done
  check_region
  existing="$(az_tsv group show -n "$RESOURCE_GROUP" --query location 2>/dev/null || true)"
  if [[ -n "$existing" && "$existing" != "$LOCATION" ]]; then
    die "resource group $RESOURCE_GROUP already exists in $existing, not $LOCATION. Delete it \
(az group delete -n $RESOURCE_GROUP) and wait until it is gone, or set RESOURCE_GROUP"
  fi
  log "creating resource group $RESOURCE_GROUP in $LOCATION"
  az group create -n "$RESOURCE_GROUP" -l "$LOCATION" -o none
}

# Creates the federated credential $1 for subject $2 unless it already exists.
add_federated_credential() {
  if az identity federated-credential show -g "$RESOURCE_GROUP" --identity-name "$DEPLOY_IDENTITY" \
    -n "$1" -o none 2>/dev/null; then
    log "federated credential $1 exists"
    return 0
  fi
  log "adding federated credential $1 for $2"
  az identity federated-credential create -g "$RESOURCE_GROUP" --identity-name "$DEPLOY_IDENTITY" \
    -n "$1" --issuer https://token.actions.githubusercontent.com --subject "$2" \
    --audiences api://AzureADTokenExchange -o none
}

# GitHub's numeric owner and repository IDs, "<owner ID> <repository ID>", from its
# public REST API (the repository is public, so no token), or GITHUB_OWNER_ID and
# GITHUB_REPOSITORY_ID when both are set.
github_ids() {
  if [[ -n "${GITHUB_OWNER_ID:-}" && -n "${GITHUB_REPOSITORY_ID:-}" ]]; then
    printf '%s %s\n' "$GITHUB_OWNER_ID" "$GITHUB_REPOSITORY_ID"
    return 0
  fi
  python3 - "$GITHUB_REPOSITORY" <<'PY'
import json, sys, urllib.request
req = urllib.request.Request(
    "https://api.github.com/repos/" + sys.argv[1],
    headers={"Accept": "application/vnd.github+json", "User-Agent": "azure-bootstrap"},
)
with urllib.request.urlopen(req, timeout=30) as resp:
    repo = json.load(resp)
print(repo["owner"]["id"], repo["id"])
PY
}

cmd_identity() {
  local principal scope ids owner_id repo_id
  log "creating deploy identity $DEPLOY_IDENTITY"
  az identity create -g "$RESOURCE_GROUP" -n "$DEPLOY_IDENTITY" -l "$LOCATION" -o none
  # GitHub's OIDC token can carry either subject: the name-based one, or the one with
  # immutable IDs (repo:<owner>@<owner ID>/<repo>@<repo ID>:...), which GitHub now
  # sends for this repository (AADSTS700213 on 2026-12-21; D15 "Infrastructure as
  # code and deploys"). Azure matches the subject exactly, so the identity trusts both.
  add_federated_credential "github-${GITHUB_ENVIRONMENT}" \
    "repo:${GITHUB_REPOSITORY}:environment:${GITHUB_ENVIRONMENT}"
  ids="$(github_ids | tr -d '\r')" || die "could not read the GitHub IDs of $GITHUB_REPOSITORY; \
set GITHUB_OWNER_ID and GITHUB_REPOSITORY_ID (gh api repos/$GITHUB_REPOSITORY --jq '.owner.id, .id')"
  read -r owner_id repo_id <<<"$ids"
  [[ "$owner_id" =~ ^[0-9]+$ && "$repo_id" =~ ^[0-9]+$ ]] ||
    die "unexpected GitHub IDs for $GITHUB_REPOSITORY: '$ids'"
  add_federated_credential "github-${GITHUB_ENVIRONMENT}-ids" \
    "repo:${GITHUB_REPOSITORY%%/*}@${owner_id}/${GITHUB_REPOSITORY#*/}@${repo_id}:environment:${GITHUB_ENVIRONMENT}"
  principal="$(az_tsv identity show -g "$RESOURCE_GROUP" -n "$DEPLOY_IDENTITY" --query principalId)"
  scope="$(az_tsv group show -n "$RESOURCE_GROUP" --query id)"
  log "granting Contributor on $RESOURCE_GROUP to the deploy identity"
  az role assignment create --assignee-object-id "$principal" --assignee-principal-type ServicePrincipal \
    --role Contributor --scope "$scope" -o none
}

# The Postgres server name the template will use, from Azure itself: deploys
# infra/postgres-name.bicep, which creates nothing and shares main.bicep's naming
# (infra/naming.bicep), with the parameter file's environment, location and revision.
postgres_server_name() {
  local env revision name
  local -a extra=()
  env="$(param_value environmentName)"
  revision="$(param_value postgresServerNameRevision)"
  [[ -n "$env" ]] || die "no environmentName in $PARAM_FILE"
  [[ -z "$revision" ]] || extra=(postgresServerNameRevision="$revision")
  name="$(az_tsv deployment group create -g "$RESOURCE_GROUP" -n postgres-name \
    --template-file "$(native_path "$REPO_ROOT/infra/postgres-name.bicep")" \
    --parameters environmentName="$env" location="$LOCATION" ${extra[@]+"${extra[@]}"} \
    --query properties.outputs.name.value)" ||
    die "could not work out the Postgres server name (infra/postgres-name.bicep)"
  [[ -n "$name" ]] || die "could not work out the Postgres server name (infra/postgres-name.bicep)"
  printf '%s\n' "$name"
}

cmd_foundation() {
  local server others vault status=0 password_file="$SECRET_DIR/postgres-admin-password"
  check_region
  server="$(postgres_server_name)"
  log "the template's Postgres server is $server"
  # Only that exact server counts: another one in the group (an older revision, a
  # test server) is not this template's and gets no password from this run.
  others="$(az_tsv postgres flexible-server list -g "$RESOURCE_GROUP" \
    --query "[?name!='$server'].name" 2>/dev/null || true)"
  [[ -z "$others" ]] || log "ignoring other Postgres servers in $RESOURCE_GROUP: ${others//$'\n'/ }"
  if [[ -n "$(az_tsv postgres flexible-server list -g "$RESOURCE_GROUP" \
    --query "[?name=='$server'].name | [0]" 2>/dev/null || true)" ]]; then
    log "Postgres $server exists; deploying the foundation without changing its password"
    deploy foundation deployApps=false
    return 0
  fi

  # The template's server doesn't exist yet. An earlier run that failed may have stored a password without
  # creating the server; reuse it, so Key Vault always holds the password the server
  # gets. Otherwise make a new one.
  vault="$(vault_name 2>/dev/null || true)"
  if [[ -n "$vault" ]] && secret_exists "$vault" postgres-admin-password; then
    log "reusing postgres-admin-password from $vault for the new server (stored by an earlier run)"
    az_tsv keyvault secret show --vault-name "$vault" --name postgres-admin-password --query value |
      tr -d '\n' >"$password_file"
  else
    random_alnum >"$password_file"
  fi
  [[ -s "$password_file" ]] || die "could not prepare the Postgres admin password"

  log "deploying the foundation (creates Postgres with the admin password)"
  POSTGRES_ADMIN_PASSWORD="$(cat "$password_file")" deploy foundation deployApps=false || status=$?

  # Store the password even if the deployment failed: the server may have been
  # created before another resource failed, and the password can't be read back.
  vault="$(vault_name 2>/dev/null || true)"
  if [[ -z "$vault" ]]; then
    die "the foundation deployment failed before the Key Vault existed, so the Postgres password \
could not be stored. If 'az postgres flexible-server list -g $RESOURCE_GROUP' shows a server, \
reset its password (az postgres flexible-server update --admin-password) after fixing the cause \
and store it as postgres-admin-password; otherwise just rerun foundation"
  fi
  set_secret_from_file "$vault" postgres-admin-password "$password_file"
  [[ "$status" -eq 0 ]] || die "the foundation deployment failed (exit $status). The Postgres \
password is saved in $vault, so after fixing the cause, rerunning foundation reuses it"
}

foundation_output() {
  az_tsv deployment group show -g "$RESOURCE_GROUP" -n foundation \
    --query "properties.outputs.$1.value"
}

cmd_secrets() {
  local vault login fqdn db tls
  vault="$(vault_name)"
  [[ -n "$vault" ]] || die "no Key Vault in $RESOURCE_GROUP; run foundation first"

  if secret_exists "$vault" hmac-key; then
    log "hmac-key exists; keeping it (it must outlive the database)"
  else
    python3 -c 'import secrets; print(secrets.token_urlsafe(32), end="")' >"$SECRET_DIR/hmac-key"
    set_secret_from_file "$vault" hmac-key "$SECRET_DIR/hmac-key"
  fi

  login="$(foundation_output postgresAdminLogin)"
  fqdn="$(foundation_output postgresFqdn)"
  db="$(foundation_output databaseName)"
  [[ -n "$login" && -n "$fqdn" && -n "$db" ]] || die "the foundation deployment has no Postgres outputs; run foundation"
  # The server's certificate is checked against the Azure roots the image bundles
  # (Dockerfile, T066 F9).
  tls="sslmode=verify-full&sslrootcert=/etc/ssl/azure-postgres-roots.pem"

  # The admin login, for the migrate job only (T066 F3).
  if secret_exists "$vault" database-url-admin; then
    log "database-url-admin exists; keeping it"
  else
    secret_exists "$vault" postgres-admin-password || die "postgres-admin-password is not in $vault. \
Reset the server's password (az postgres flexible-server update --admin-password), store it as \
postgres-admin-password, then rerun"
    az_tsv keyvault secret show --vault-name "$vault" --name postgres-admin-password --query value \
      >"$SECRET_DIR/postgres-admin-password"
    printf 'postgresql://%s:%s@%s:5432/%s?%s' \
      "$login" "$(cat "$SECRET_DIR/postgres-admin-password")" "$fqdn" "$db" "$tls" \
      >"$SECRET_DIR/database-url-admin"
    set_secret_from_file "$vault" database-url-admin "$SECRET_DIR/database-url-admin"
  fi

  # The DML-only role unimcp_app that web and worker use. The migrate job creates it
  # with this password (mcp-giu migrate, APP_DB_PASSWORD).
  if secret_exists "$vault" app-db-password; then
    log "app-db-password exists; keeping it"
  else
    random_alnum >"$SECRET_DIR/app-db-password"
    set_secret_from_file "$vault" app-db-password "$SECRET_DIR/app-db-password"
  fi
  if secret_exists "$vault" database-url-app; then
    log "database-url-app exists; keeping it"
  else
    az_tsv keyvault secret show --vault-name "$vault" --name app-db-password --query value \
      >"$SECRET_DIR/app-db-password"
    printf 'postgresql://unimcp_app:%s@%s:5432/%s?%s' \
      "$(cat "$SECRET_DIR/app-db-password")" "$fqdn" "$db" "$tls" >"$SECRET_DIR/database-url-app"
    set_secret_from_file "$vault" database-url-app "$SECRET_DIR/database-url-app"
  fi

  # The notifier (D18, T124). Its HMAC key keys the hashes in its own tables, so like
  # hmac-key it is kept once set.
  if secret_exists "$vault" notifier-hmac-key; then
    log "notifier-hmac-key exists; keeping it"
  else
    python3 -c 'import secrets; print(secrets.token_urlsafe(32), end="")' >"$SECRET_DIR/notifier-hmac-key"
    set_secret_from_file "$vault" notifier-hmac-key "$SECRET_DIR/notifier-hmac-key"
  fi
  # The role unimcp_notifier (owner decision O4). The migrate job creates it with this
  # password (T113); only the notifier gets the URL.
  if secret_exists "$vault" "$NOTIFIER_DB_PASSWORD_SECRET"; then
    log "$NOTIFIER_DB_PASSWORD_SECRET exists; keeping it"
  else
    random_alnum >"$SECRET_DIR/notifier-db-password"
    set_secret_from_file "$vault" "$NOTIFIER_DB_PASSWORD_SECRET" "$SECRET_DIR/notifier-db-password"
  fi
  if secret_exists "$vault" database-url-notifier; then
    log "database-url-notifier exists; keeping it"
  else
    az_tsv keyvault secret show --vault-name "$vault" --name "$NOTIFIER_DB_PASSWORD_SECRET" --query value \
      >"$SECRET_DIR/notifier-db-password"
    printf 'postgresql://unimcp_notifier:%s@%s:5432/%s?%s' \
      "$(cat "$SECRET_DIR/notifier-db-password")" "$fqdn" "$db" "$tls" >"$SECRET_DIR/database-url-notifier"
    set_secret_from_file "$vault" database-url-notifier "$SECRET_DIR/database-url-notifier"
  fi

  # Each app's identity gets read access to its own secrets, now that they exist
  # (T066 F2). The notifier's need telegram-bot-token too, which the owner stores by
  # hand from BotFather (T112); a role assignment on a missing secret would fail.
  local notifier_ready=false
  if secret_exists "$vault" telegram-bot-token; then
    notifier_ready=true
  else
    log "telegram-bot-token is not in $vault yet: the notifier's identity and the migrate \
job don't get the notifier's secrets now. Store the token (infra/README.md \"Notifier\"), then rerun secrets"
  fi
  log "granting the apps' identities their secrets"
  deploy secret-access deployApps=false grantSecretAccess=true notifierSecretsReady="$notifier_ready"
}

run_migrations() {
  local execution status attempt
  execution="$(az_tsv containerapp job start -n "$MIGRATE_JOB" -g "$RESOURCE_GROUP" --query name)"
  log "migrate job execution $execution started"
  for attempt in $(seq 1 60); do
    status="$(az_tsv containerapp job execution show -n "$MIGRATE_JOB" -g "$RESOURCE_GROUP" \
      --job-execution-name "$execution" --query properties.status)"
    case "$status" in
      Succeeded)
        log "migrations done"
        return 0
        ;;
      Failed | Stopped | Degraded) die "migrate job $execution ended with status $status" ;;
    esac
    log "migrate job is ${status:-starting} (check $attempt/60)"
    sleep 10
  done
  die "migrate job $execution did not finish in 10 minutes"
}

cmd_apps() {
  local tag="${1:-}" fqdn
  [[ -n "$tag" ]] || die "usage: apps <image-tag> (a commit SHA published to GHCR)"
  log "deploying everything at image tag $tag"
  # The apps start with the migrate job; web and worker recover once it has run.
  IMAGE_TAG="$tag" deploy "apps-${tag:0:12}" deployApps=true
  run_migrations
  fqdn="$(az_tsv containerapp show -n "$WEB_APP" -g "$RESOURCE_GROUP" --query properties.configuration.ingress.fqdn)"
  log "web is at https://${fqdn}; check https://${fqdn}/healthz"
}

cmd_budget() {
  local amount="${1:-60}" subscription start body
  require_alert_email
  [[ "$amount" =~ ^[0-9]+$ ]] || die "amount must be a whole number of USD"
  subscription="$(az_tsv account show --query id)"
  start="$(date -u +%Y-%m-01)T00:00:00Z"
  body="$(ALERT_EMAIL="$ALERT_EMAIL" BUDGET_START="$start" BUDGET_AMOUNT="$amount" python3 -c '
import json, os

def alert(threshold, kind):
    return {"enabled": True, "operator": "GreaterThanOrEqualTo", "threshold": threshold,
            "thresholdType": kind, "contactEmails": [os.environ["ALERT_EMAIL"]]}

print(json.dumps({"properties": {
    "category": "Cost", "amount": int(os.environ["BUDGET_AMOUNT"]), "timeGrain": "Monthly",
    "timePeriod": {"startDate": os.environ["BUDGET_START"]},
    "notifications": {"actual50": alert(50, "Actual"), "actual80": alert(80, "Actual"),
                      "actual100": alert(100, "Actual"), "forecast100": alert(100, "Forecasted")}}}))
')"
  log "creating the monthly subscription budget $BUDGET_NAME of $amount USD"
  az rest --method put \
    --url "https://management.azure.com/subscriptions/${subscription}/providers/Microsoft.Consumption/budgets/${BUDGET_NAME}?api-version=2023-05-01" \
    --body "$body" -o none
}

# Read-only: the public part of notifier-vault-key and its current version, for
# notifierPublicKey and notifierKeyVersion in PARAM_FILE (T114, T117). A public key is
# not a secret; the private part never leaves Key Vault.
cmd_notifier_key() {
  local vault kid version
  vault="$(vault_name)"
  [[ -n "$vault" ]] || die "no Key Vault in $RESOURCE_GROUP (run foundation first)"
  kid="$(az_tsv keyvault key show --vault-name "$vault" --name notifier-vault-key --query key.kid)" ||
    die "could not read notifier-vault-key in $vault"
  version="${kid##*/}"
  az keyvault key download --vault-name "$vault" --name notifier-vault-key --version "$version" \
    -e DER -f "$SECRET_DIR/notifier-public.der" -o none
  cat <<EOF
Set these in $PARAM_FILE (not secrets), then deploy with deployNotifier = true:

param notifierPublicKey = '$(python3 -c 'import base64, sys; sys.stdout.write(base64.b64encode(open(sys.argv[1], "rb").read()).decode())' "$SECRET_DIR/notifier-public.der")'
param notifierKeyVersion = '${version}'
EOF
}

cmd_github() {
  local client tenant subscription
  client="$(az_tsv identity show -g "$RESOURCE_GROUP" -n "$DEPLOY_IDENTITY" --query clientId)"
  tenant="$(az_tsv account show --query tenantId)"
  subscription="$(az_tsv account show --query id)"
  cat <<EOF
Set these as repository variables (Settings > Secrets and variables > Actions >
Variables). They are IDs, not secrets: the federated credential only accepts jobs
that run in the '${GITHUB_ENVIRONMENT}' GitHub environment.

  AZURE_CLIENT_ID=${client}
  AZURE_TENANT_ID=${tenant}
  AZURE_SUBSCRIPTION_ID=${subscription}
  AZURE_RESOURCE_GROUP=${RESOURCE_GROUP}

Also set ALERT_EMAIL (the alert address) for the infra workflow.
EOF
}

main() {
  local command="${1:-}"
  [[ $# -gt 0 ]] && shift
  case "$command" in
    providers) cmd_providers ;;
    identity) cmd_identity ;;
    foundation) cmd_foundation ;;
    secrets) cmd_secrets ;;
    apps) cmd_apps "$@" ;;
    budget) cmd_budget "$@" ;;
    github) cmd_github ;;
    notifier-key) cmd_notifier_key ;;
    preflight) check_region ;;
    all)
      [[ $# -eq 1 ]] || die "usage: all <image-tag>"
      cmd_providers
      cmd_identity
      cmd_foundation
      cmd_secrets
      cmd_apps "$1"
      cmd_github
      ;;
    *)
      sed -n '2,51p' "${BASH_SOURCE[0]}"
      exit 2
      ;;
  esac
}

main "$@"
