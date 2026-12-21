// Azure name parts shared by main.bicep and postgres-name.bicep. The bootstrap script
// deploys postgres-name.bicep (no resources) to learn the exact Postgres server name,
// so the naming logic lives only here (D15 "Naming").

@export()
@description('Generic product prefix of Azure names; public branding stays GIU MCP.')
var namePrefix = 'unimcp'

// Seeded with the location too: a redeploy in another region never reuses a name that
// a soft-deleted resource still holds (Key Vault keeps its name for 90 days with purge
// protection, Log Analytics for 14), even when the resource group name is the same.
@export()
@description('Short suffix of globally unique names.')
func nameSuffix(resourceGroupId string, location string) string =>
  take(uniqueString(resourceGroupId, location), 5)

@export()
@description('psql-<prefix>-<environment>-<suffix>, plus -<revision> when a revision is set.')
func postgresServerName(prefix string, environmentName string, suffix string, revision string) string =>
  empty(revision)
    ? 'psql-${prefix}-${environmentName}-${suffix}'
    : 'psql-${prefix}-${environmentName}-${suffix}-${revision}'
