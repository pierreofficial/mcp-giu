// Production: resource group rg-unimcp-prod, Switzerland North (D15 "Region", T064).
// The owner chose on 2026-12-21 to deploy production directly, without a separate
// staging environment. A staging file can be added later with environmentName 'stg'.
using 'main.bicep'

param environmentName = 'prod'
// Moved from germanywestcentral, then francecentral, on 2026-12-21: the owner's
// subscription couldn't create Postgres Flexible Server B1ms in either (D15 "Region").
// Must match the resource group's location.
param location = 'switzerlandnorth'

// Postgres B1ms is only created with an explicit zone here (SkuNotAvailable without
// one, 2026-12-21; D15 "Region").
param postgresAvailabilityZone = '1'

// The server is psql-unimcp-prod-<suffix>-r2: after a failed create, Azure kept
// refusing the name without -r2 (SkuNotAvailable), 2026-12-21; D15 "Region". Change
// it only when no Postgres server exists in the resource group.
param postgresServerNameRevision = 'r2'

// The deploy workflow and the bootstrap script pass the image tag (commit SHA).
param imageTag = readEnvironmentVariable('IMAGE_TAG', '')

// Empty until the custom domain (T068): the free *.azurecontainerapps.io address.
param publicUrl = ''

param alertEmail = readEnvironmentVariable('ALERT_EMAIL', '')
param ownerPrincipalId = readEnvironmentVariable('OWNER_PRINCIPAL_ID', '')

// Only when the server is created (scripts/azure-bootstrap.sh); never committed.
param postgresAdminPassword = readEnvironmentVariable('POSTGRES_ADMIN_PASSWORD', '')

param webMinReplicas = 1
param webMaxReplicas = 1

// Owner decision 2026-12-21: the worker stays on, so queued file jobs start at once
// and the hourly retention sweep runs. Scaling to zero would need a wake-up rule.
param workerMinReplicas = 1
param workerMaxReplicas = 1

param cmsGlobalRps = 5
param portalGlobalRps = 5

param fileShareQuotaGiB = 100
param fileShareAlertGiB = 50
