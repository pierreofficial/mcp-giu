// Key Vault and one user-assigned identity per app (D15 "Secrets", T066 F2). The owner
// sets the secret values once with `az keyvault secret set` (scripts/azure-bootstrap.sh);
// they never pass through Bicep, the repository or a workflow.
//
// Each identity can read only the secrets its app uses, through role assignments
// scoped to the single secret:
//   web      database-url-app, hmac-key
//   worker   database-url-app
//   migrate  database-url-admin, app-db-password (and the notifier role's password)
//   notifier database-url-notifier, telegram-bot-token, notifier-hmac-key
// database-url-app is the DML-only role unimcp_app; database-url-admin is the server
// admin, which only the migrate job gets (T066 F3).
//
// The notifier (D18, T124) also gets Key Vault Crypto User on the key
// notifier-vault-key, scoped to that key alone, to unwrap students' notifications
// copies. No other identity gets a role on the key: web wraps with the public key it
// is given as a setting (T114, F8), and the deploy workflow fails if anyone else can
// unwrap or decrypt with it (scripts/check_notifier_key_access.py). The owner gets Key
// Vault Reader on that key alone, to read its public part and version for
// `scripts/azure-bootstrap.sh notifier-key` (T114): no crypto operation, no secret.

param location string
param vaultName string
param webIdentityName string
param workerIdentityName string
param migrateIdentityName string
param notifierIdentityName string
param tags object

@description('Resource ID of the Log Analytics workspace that gets the vault\'s audit log (AuditEvent only, T066 F7).')
param workspaceId string

@description('Create the role assignments. Needs Owner or User Access Administrator, so only the owner deploys with true (D15).')
param deployRoleAssignments bool

@description('Create the apps\' secret-scoped role assignments. The secrets must exist first, so the bootstrap\'s first run passes false.')
param grantSecretAccess bool

@description('Object ID of the owner, who gets Key Vault Secrets Officer to set the secrets and Key Vault Reader on notifier-vault-key to read its public part. Empty: no assignment.')
param ownerPrincipalId string

@description('Name of the Key Vault secret with the unimcp_notifier role\'s password, which only migrate reads (T113 creates the role).')
param notifierDbPasswordSecretName string

@description('Give the notifier\'s identity its three secrets and migrate the notifier role\'s password. Those secrets, telegram-bot-token included, must exist first (infra/README.md "Notifier").')
param notifierSecretsReady bool

var keyVaultSecretsUser = '4633458b-17de-408a-b874-0445c86b69e6'
var keyVaultSecretsOfficer = 'b86a8fe4-44ce-4948-aee5-eccb2c155cd7'
var keyVaultCryptoUser = '12338af0-0e69-4776-bea7-57ae8d297424'
var keyVaultReader = '21090545-7ca7-4776-b22c-e363652d74d2'
var grantSecrets = deployRoleAssignments && grantSecretAccess
var grantNotifierSecrets = grantSecrets && notifierSecretsReady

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

resource notifierIdentity 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: notifierIdentityName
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

resource databaseUrlNotifier 'Microsoft.KeyVault/vaults/secrets@2023-07-01' existing = {
  parent: vault
  name: 'database-url-notifier'
}

resource notifierDbPassword 'Microsoft.KeyVault/vaults/secrets@2023-07-01' existing = {
  parent: vault
  name: notifierDbPasswordSecretName
}

// The owner stores the BotFather token by hand (T112); Bicep never writes it.
resource telegramBotToken 'Microsoft.KeyVault/vaults/secrets@2023-07-01' existing = {
  parent: vault
  name: 'telegram-bot-token'
}

resource notifierHmacKey 'Microsoft.KeyVault/vaults/secrets@2023-07-01' existing = {
  parent: vault
  name: 'notifier-hmac-key'
}

// The notifications key (D18 decision 1, T114): RSA 2048, software-protected, in this
// Standard vault (owner decision O5). Key Vault never releases the private part. A
// redeploy doesn't touch an existing key: the ARM PUT creates only the first version
// and never updates or rotates it, so rotation (re-wrapping, T114 F9) is done outside
// Bicep.
resource notifierKey 'Microsoft.KeyVault/vaults/keys@2023-07-01' = {
  parent: vault
  name: 'notifier-vault-key'
  tags: tags
  properties: {
    kty: 'RSA'
    keySize: 2048
    keyOps: [
      'wrapKey'
      'unwrapKey'
    ]
    attributes: {
      enabled: true
      exportable: false
    }
  }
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

resource migrateReadsNotifierPassword 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (grantNotifierSecrets) {
  scope: notifierDbPassword
  name: guid(notifierDbPassword.id, migrateIdentity.id, keyVaultSecretsUser)
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', keyVaultSecretsUser)
    principalId: migrateIdentity.properties.principalId
    principalType: 'ServicePrincipal'
  }
}

resource notifierReadsDatabaseUrl 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (grantNotifierSecrets) {
  scope: databaseUrlNotifier
  name: guid(databaseUrlNotifier.id, notifierIdentity.id, keyVaultSecretsUser)
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', keyVaultSecretsUser)
    principalId: notifierIdentity.properties.principalId
    principalType: 'ServicePrincipal'
  }
}

resource notifierReadsBotToken 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (grantNotifierSecrets) {
  scope: telegramBotToken
  name: guid(telegramBotToken.id, notifierIdentity.id, keyVaultSecretsUser)
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', keyVaultSecretsUser)
    principalId: notifierIdentity.properties.principalId
    principalType: 'ServicePrincipal'
  }
}

resource notifierReadsHmacKey 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (grantNotifierSecrets) {
  scope: notifierHmacKey
  name: guid(notifierHmacKey.id, notifierIdentity.id, keyVaultSecretsUser)
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', keyVaultSecretsUser)
    principalId: notifierIdentity.properties.principalId
    principalType: 'ServicePrincipal'
  }
}

// Unwrap (and the other key operations) on this key only, for the notifier only. The
// key exists as soon as this template has run, so it doesn't wait for the secrets.
resource notifierUsesKey 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (deployRoleAssignments) {
  scope: notifierKey
  name: guid(notifierKey.id, notifierIdentity.id, keyVaultCryptoUser)
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', keyVaultCryptoUser)
    principalId: notifierIdentity.properties.principalId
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

// Secrets Officer covers secrets only, so `az keyvault key show` and `key download`
// were refused (ForbiddenByRbac). Key Vault Reader's data actions are `*/read` and
// secrets' readMetadata: on this key, its metadata and public part, never a secret's
// value or an unwrap.
resource ownerReadsKey 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (deployRoleAssignments && !empty(ownerPrincipalId)) {
  scope: notifierKey
  name: guid(notifierKey.id, ownerPrincipalId, keyVaultReader)
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', keyVaultReader)
    principalId: ownerPrincipalId
    principalType: 'User'
  }
}

output vaultName string = vault.name
output vaultUri string = vault.properties.vaultUri
output webIdentityId string = webIdentity.id
output workerIdentityId string = workerIdentity.id
output migrateIdentityId string = migrateIdentity.id
output notifierIdentityId string = notifierIdentity.id
output notifierIdentityClientId string = notifierIdentity.properties.clientId
@description('The notifier identity\'s object ID: the only caller expected in the key\'s unwrap audit (T126 alerts).')
output notifierPrincipalId string = notifierIdentity.properties.principalId
output notifierKeyUri string = notifierKey.properties.keyUri
