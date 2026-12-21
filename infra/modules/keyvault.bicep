// Key Vault and one user-assigned identity per app (D15 "Secrets", T066 F2). The owner
// sets the secret values once with `az keyvault secret set` (scripts/azure-bootstrap.sh);
// they never pass through Bicep, the repository or a workflow.
//
// Each identity can read only the secrets its app uses, through role assignments
// scoped to the single secret:
//   web      database-url-app, hmac-key
//   worker   database-url-app
//   migrate  database-url-admin, app-db-password
// database-url-app is the DML-only role unimcp_app; database-url-admin is the server
// admin, which only the migrate job gets (T066 F3).

param location string
param vaultName string
param webIdentityName string
param workerIdentityName string
param migrateIdentityName string
param tags object

@description('Resource ID of the Log Analytics workspace that gets the vault\'s audit log (AuditEvent only, T066 F7).')
param workspaceId string

@description('Create the role assignments. Needs Owner or User Access Administrator, so only the owner deploys with true (D15).')
param deployRoleAssignments bool

@description('Create the apps\' secret-scoped role assignments. The secrets must exist first, so the bootstrap\'s first run passes false.')
param grantSecretAccess bool

@description('Object ID of the owner, who gets Key Vault Secrets Officer to set the secrets. Empty: no assignment.')
param ownerPrincipalId string

var keyVaultSecretsUser = '4633458b-17de-408a-b874-0445c86b69e6'
var keyVaultSecretsOfficer = 'b86a8fe4-44ce-4948-aee5-eccb2c155cd7'
var grantSecrets = deployRoleAssignments && grantSecretAccess

resource webIdentity 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: webIdentityName
  location: location
  tags: tags
}

resource workerIdentity 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: workerIdentityName
  location: location
  tags: tags
}

resource migrateIdentity 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: migrateIdentityName
  location: location
  tags: tags
}

resource vault 'Microsoft.KeyVault/vaults@2023-07-01' = {
  name: vaultName
  location: location
  tags: tags
  properties: {
    tenantId: subscription().tenantId
    sku: {
      family: 'A'
      name: 'standard'
    }
    enableRbacAuthorization: true
    enableSoftDelete: true
    softDeleteRetentionInDays: 90
    // GIU_HMAC_KEY must outlive the database (dev-setup); a purge can't be undone.
    enablePurgeProtection: true
    // ACA resolves the secret references over the public endpoint; RBAC guards it
    // (T066 F8, accepted by the owner).
    publicNetworkAccess: 'Enabled'
  }
}

// Who read or changed which secret, and who was refused (T066 F7). Only AuditEvent:
// the metrics and the other categories cost without helping an investigation.
resource vaultAudit 'Microsoft.Insights/diagnosticSettings@2021-05-01-preview' = {
  scope: vault
  name: 'audit-to-log-analytics'
  properties: {
    workspaceId: workspaceId
    logs: [
      {
        category: 'AuditEvent'
        enabled: true
      }
    ]
  }
}

resource databaseUrlApp 'Microsoft.KeyVault/vaults/secrets@2023-07-01' existing = {
  parent: vault
  name: 'database-url-app'
}

resource databaseUrlAdmin 'Microsoft.KeyVault/vaults/secrets@2023-07-01' existing = {
  parent: vault
  name: 'database-url-admin'
}

resource appDbPassword 'Microsoft.KeyVault/vaults/secrets@2023-07-01' existing = {
  parent: vault
  name: 'app-db-password'
}

resource hmacKey 'Microsoft.KeyVault/vaults/secrets@2023-07-01' existing = {
  parent: vault
  name: 'hmac-key'
}

resource webReadsDatabaseUrl 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (grantSecrets) {
  scope: databaseUrlApp
  name: guid(databaseUrlApp.id, webIdentity.id, keyVaultSecretsUser)
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', keyVaultSecretsUser)
    principalId: webIdentity.properties.principalId
    principalType: 'ServicePrincipal'
  }
}

resource webReadsHmacKey 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (grantSecrets) {
  scope: hmacKey
  name: guid(hmacKey.id, webIdentity.id, keyVaultSecretsUser)
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', keyVaultSecretsUser)
    principalId: webIdentity.properties.principalId
    principalType: 'ServicePrincipal'
  }
}

resource workerReadsDatabaseUrl 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (grantSecrets) {
  scope: databaseUrlApp
  name: guid(databaseUrlApp.id, workerIdentity.id, keyVaultSecretsUser)
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', keyVaultSecretsUser)
    principalId: workerIdentity.properties.principalId
    principalType: 'ServicePrincipal'
  }
}

resource migrateReadsAdminUrl 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (grantSecrets) {
  scope: databaseUrlAdmin
  name: guid(databaseUrlAdmin.id, migrateIdentity.id, keyVaultSecretsUser)
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', keyVaultSecretsUser)
    principalId: migrateIdentity.properties.principalId
    principalType: 'ServicePrincipal'
  }
}

resource migrateReadsAppPassword 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (grantSecrets) {
  scope: appDbPassword
  name: guid(appDbPassword.id, migrateIdentity.id, keyVaultSecretsUser)
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', keyVaultSecretsUser)
    principalId: migrateIdentity.properties.principalId
    principalType: 'ServicePrincipal'
  }
}

resource ownerCanSetSecrets 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (deployRoleAssignments && !empty(ownerPrincipalId)) {
  scope: vault
  name: guid(vault.id, ownerPrincipalId, keyVaultSecretsOfficer)
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', keyVaultSecretsOfficer)
    principalId: ownerPrincipalId
    principalType: 'User'
  }
}

output vaultName string = vault.name
output vaultUri string = vault.properties.vaultUri
output webIdentityId string = webIdentity.id
output workerIdentityId string = workerIdentity.id
output migrateIdentityId string = migrateIdentity.id