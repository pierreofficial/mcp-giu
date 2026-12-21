// Key Vault and the apps' user-assigned identity (D15 "Secrets"). The owner sets the
// secret values once with `az keyvault secret set` (scripts/azure-bootstrap.sh); they
// never pass through Bicep, the repository or a workflow.

param location string
param vaultName string
param identityName string
param tags object

@description('Create the role assignments. Needs Owner or User Access Administrator, so only the owner deploys with true (D15).')
param deployRoleAssignments bool

@description('Object ID of the owner, who gets Key Vault Secrets Officer to set the secrets. Empty: no assignment.')
param ownerPrincipalId string

var keyVaultSecretsUser = '4633458b-17de-408a-b874-0445c86b69e6'
var keyVaultSecretsOfficer = 'b86a8fe4-44ce-4948-aee5-eccb2c155cd7'

resource appsIdentity 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: identityName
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
    publicNetworkAccess: 'Enabled'
  }
}

resource appsCanReadSecrets 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (deployRoleAssignments) {
  scope: vault
  name: guid(vault.id, appsIdentity.id, keyVaultSecretsUser)
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', keyVaultSecretsUser)
    principalId: appsIdentity.properties.principalId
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
output appsIdentityId string = appsIdentity.id
