#!/usr/bin/env bash
# One-time Azure setup for mcp-giu, run by the owner (T064 owner steps; D15).
#
# Needs the Azure CLI signed in as the subscription owner (`az login`), python3 and
# jq. Azure Cloud Shell (Bash) has all three. Nothing here runs in CI, and no secret
# is printed: secret values go to Key Vault through files readable only by you.
#
# Usage: scripts/azure-bootstrap.sh <command> [args]
#
#   providers          Register the resource providers and create the resource group.
#   identity           Create the deploy identity, its GitHub federated credential and
#                      Contributor on the resource group.
#   foundation         First Bicep deployment without the apps, with the role
#                      assignments Contributor can't make. Creates Postgres with a
#                      generated admin password and stores it in Key Vault.
#   secrets            Put database-url and giu-hmac-key in Key Vault (never
#                      overwrites an existing secret).
#   apps <image-tag>   Full deployment with web, worker and migrate at that image tag
#                      (a commit SHA already on GHCR), then run the migrate job.
#   budget [amount]    Monthly subscription budget in USD (default 60), with email
#                      alerts at 50, 80 and 100 % of actual and 100 % of forecast cost.
#   github             Print the GitHub variables to set (IDs, not secrets).
#   all <image-tag>    providers, identity, foundation, secrets, apps, github.
#
# Environment:
#   ALERT_EMAIL        Required for foundation, apps and budget: the alert address.
#   RESOURCE_GROUP     Default rg-mcp-giu-prod.
#   LOCATION           Default germanywestcentral.
#   GITHUB_ENVIRONMENT Default production.
#   PARAM_FILE         Default infra/production.bicepparam.

set -euo pipefail

RESOURCE_GROUP="${RESOURCE_GROUP:-rg-mcp-giu-prod}"
LOCATION="${LOCATION:-germanywestcentral}"
GITHUB_REPOSITORY="pierreofficial/mcp-giu"
GITHUB_ENVIRONMENT="${GITHUB_ENVIRONMENT:-production}"
ENV_SHORT="${RESOURCE_GROUP##*-}"
DEPLOY_IDENTITY="id-mcp-giu-deploy-${ENV_SHORT}"
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PARAM_FILE="${PARAM_FILE:-${REPO_ROOT}/infra/production.bicepparam}"

log() { printf '==> %s\n' "$*" >&2; }
die() { printf 'error: %s\n' "$*" >&2; exit 1; }

require_alert_email() {
  [[ -n "${ALERT_EMAIL:-}" ]] || die "set ALERT_EMAIL to the address that gets alerts"
}

# A private directory for secret values, removed on exit.
umask 077
SECRET_DIR="$(mktemp -d)"
trap 'rm -rf "$SECRET_DIR"' EXIT

random_alnum() {
  # Letters and digits only, so the password needs no escaping in DATABASE_URL.
  python3 -c 'import secrets, string; a = string.ascii_letters + string.digits; print("".join(secrets.choice(a) for _ in range(32)), end="")'
}

vault_name() {
  az keyvault list -g "$RESOURCE_GROUP" --query '[0].name' -o tsv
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

# The Bicep deployment, run as the owner, so it also makes the role assignments.
# The parameter file names the template; key=value overrides follow it.
deploy() {
  local name="$1"
  shift
  require_alert_email
  OWNER_PRINCIPAL_ID="$(az ad signed-in-user show --query id -o tsv)" ALERT_EMAIL="$ALERT_EMAIL" \
    az deployment group create -g "$RESOURCE_GROUP" -n "$name" \
    --parameters "$PARAM_FILE" \
    --parameters deployRoleAssignments=true "$@" -o none
}

cmd_providers() {
  local ns
  for ns in Microsoft.App Microsoft.DBforPostgreSQL Microsoft.Storage Microsoft.KeyVault \
    Microsoft.OperationalInsights Microsoft.Network Microsoft.ManagedIdentity \
    Microsoft.Insights Microsoft.Consumption; do
    log "registering $ns"
    az provider register --namespace "$ns" --wait -o none
  done
  log "creating resource group $RESOURCE_GROUP in $LOCATION"
  az group create -n "$RESOURCE_GROUP" -l "$LOCATION" -o none
}

cmd_identity() {
  local principal scope
  log "creating deploy identity $DEPLOY_IDENTITY"
  az identity create -g "$RESOURCE_GROUP" -n "$DEPLOY_IDENTITY" -l "$LOCATION" -o none
  if ! az identity federated-credential show -g "$RESOURCE_GROUP" --identity-name "$DEPLOY_IDENTITY" \
    -n "github-${GITHUB_ENVIRONMENT}" -o none 2>/dev/null; then
    log "adding federated credential for repo:${GITHUB_REPOSITORY}:environment:${GITHUB_ENVIRONMENT}"
    az identity federated-credential create -g "$RESOURCE_GROUP" --identity-name "$DEPLOY_IDENTITY" \
      -n "github-${GITHUB_ENVIRONMENT}" \
      --issuer https://token.actions.githubusercontent.com \
      --subject "repo:${GITHUB_REPOSITORY}:environment:${GITHUB_ENVIRONMENT}" \
      --audiences api://AzureADTokenExchange -o none
  fi
  principal="$(az identity show -g "$RESOURCE_GROUP" -n "$DEPLOY_IDENTITY" --query principalId -o tsv)"
  scope="$(az group show -n "$RESOURCE_GROUP" --query id -o tsv)"
  log "granting Contributor on $RESOURCE_GROUP to the deploy identity"
  az role assignment create --assignee-object-id "$principal" --assignee-principal-type ServicePrincipal \
    --role Contributor --scope "$scope" -o none
}

cmd_foundation() {
  local server
  server="$(az postgres flexible-server list -g "$RESOURCE_GROUP" --query '[0].name' -o tsv 2>/dev/null || true)"
  if [[ -n "$server" ]]; then
    log "Postgres $server exists; deploying the foundation without changing its password"
    deploy foundation deployApps=false
    return 0
  fi
  random_alnum >"$SECRET_DIR/postgres-admin-password"
  log "deploying the foundation (creates Postgres with a new admin password)"
  POSTGRES_ADMIN_PASSWORD="$(cat "$SECRET_DIR/postgres-admin-password")" deploy foundation deployApps=false
  set_secret_from_file "$(vault_name)" postgres-admin-password "$SECRET_DIR/postgres-admin-password"
}

cmd_secrets() {
  local vault outputs login fqdn db
  vault="$(vault_name)"
  [[ -n "$vault" ]] || die "no Key Vault in $RESOURCE_GROUP; run foundation first"

  if secret_exists "$vault" giu-hmac-key; then
    log "giu-hmac-key exists; keeping it (it must outlive the database)"
  else
    python3 -c 'import secrets; print(secrets.token_urlsafe(32), end="")' >"$SECRET_DIR/giu-hmac-key"
    set_secret_from_file "$vault" giu-hmac-key "$SECRET_DIR/giu-hmac-key"
  fi

  if secret_exists "$vault" database-url; then
    log "database-url exists; keeping it"
    return 0
  fi
  secret_exists "$vault" postgres-admin-password || die "postgres-admin-password is not in $vault. \
Reset the server's password (az postgres flexible-server update --admin-password), store it as \
postgres-admin-password, then rerun"
  outputs="$(az deployment group show -g "$RESOURCE_GROUP" -n foundation --query properties.outputs -o json)"
  login="$(jq -r .postgresAdminLogin.value <<<"$outputs")"
  fqdn="$(jq -r .postgresFqdn.value <<<"$outputs")"
  db="$(jq -r .databaseName.value <<<"$outputs")"
  az keyvault secret show --vault-name "$vault" --name postgres-admin-password --query value -o tsv \
    >"$SECRET_DIR/postgres-admin-password"
  printf 'postgresql://%s:%s@%s:5432/%s?sslmode=require' \
    "$login" "$(cat "$SECRET_DIR/postgres-admin-password")" "$fqdn" "$db" >"$SECRET_DIR/database-url"
  set_secret_from_file "$vault" database-url "$SECRET_DIR/database-url"
}

run_migrations() {
  local execution status attempt
  execution="$(az containerapp job start -n migrate -g "$RESOURCE_GROUP" --query name -o tsv)"
  log "migrate job execution $execution started"
  for attempt in $(seq 1 60); do
    status="$(az containerapp job execution show -n migrate -g "$RESOURCE_GROUP" \
      --job-execution-name "$execution" --query properties.status -o tsv)"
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
  fqdn="$(az containerapp show -n web -g "$RESOURCE_GROUP" --query properties.configuration.ingress.fqdn -o tsv)"
  log "web is at https://${fqdn}; check https://${fqdn}/healthz"
}

cmd_budget() {
  local amount="${1:-60}" subscription start body
  require_alert_email
  [[ "$amount" =~ ^[0-9]+$ ]] || die "amount must be a whole number of USD"
  subscription="$(az account show --query id -o tsv)"
  start="$(date -u +%Y-%m-01)T00:00:00Z"
  body="$(jq -n --arg email "$ALERT_EMAIL" --arg start "$start" --argjson amount "$amount" '
    def alert($threshold; $type): {enabled: true, operator: "GreaterThanOrEqualTo",
      threshold: $threshold, thresholdType: $type, contactEmails: [$email]};
    {properties: {category: "Cost", amount: $amount, timeGrain: "Monthly",
      timePeriod: {startDate: $start},
      notifications: {actual50: alert(50; "Actual"), actual80: alert(80; "Actual"),
        actual100: alert(100; "Actual"), forecast100: alert(100; "Forecasted")}}}')"
  log "creating the monthly subscription budget mcp-giu of $amount USD"
  az rest --method put \
    --url "https://management.azure.com/subscriptions/${subscription}/providers/Microsoft.Consumption/budgets/mcp-giu?api-version=2023-05-01" \
    --body "$body" -o none
}

cmd_github() {
  local client tenant subscription
  client="$(az identity show -g "$RESOURCE_GROUP" -n "$DEPLOY_IDENTITY" --query clientId -o tsv)"
  tenant="$(az account show --query tenantId -o tsv)"
  subscription="$(az account show --query id -o tsv)"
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
      sed -n '2,30p' "${BASH_SOURCE[0]}"
      exit 2
      ;;
  esac
}

main "$@"
