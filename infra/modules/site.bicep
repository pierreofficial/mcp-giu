// The public website (D17, T103): a Static Web App on the Free plan, and the identity
// the site workflow (.github/workflows/site.yml) logs in with. The workflow reads the
// deployment token at run time with `az staticwebapp secrets list`, so no token is stored
// in GitHub. The identity can do nothing but manage this one Static Web App.

@description('Region of the Static Web App. It holds only metadata; the files are served from the global edge.')
param siteLocation string

@description('Region of the deploy identity: the resource group\'s region, like the other identities.')
param identityLocation string

param staticSiteName string
param identityName string
param tags object

@description('Subjects of the GitHub OIDC tokens the identity trusts, by credential name.')
param federatedSubjects object

@description('Create the role assignment. Needs Owner or User Access Administrator, so only the owner deploys with true (D15).')
param deployRoleAssignments bool

var contributor = 'b24988ac-6180-42a0-ab88-20f7382dd24c'

resource site 'Microsoft.Web/staticSites@2024-11-01' = {
  name: staticSiteName
  location: siteLocation
  tags: tags
  sku: {
    name: 'Free'
    tier: 'Free'
  }
  properties: {
    // Not linked to the repository: the site workflow builds and uploads the files.
    allowConfigFileUpdates: true
    stagingEnvironmentPolicy: 'Enabled'
  }
}

resource deployIdentity 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: identityName
  location: identityLocation
  tags: tags
}

// Azure rejects concurrent writes of federated credentials on one identity.
@batchSize(1)
resource federated 'Microsoft.ManagedIdentity/userAssignedIdentities/federatedIdentityCredentials@2023-01-31' = [
  for item in items(federatedSubjects): {
    parent: deployIdentity
    name: item.key
    properties: {
      issuer: 'https://token.actions.githubusercontent.com'
      subject: item.value
      audiences: [
        'api://AzureADTokenExchange'
      ]
    }
  }
]

resource deployCanManageSite 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (deployRoleAssignments) {
  scope: site
  name: guid(site.id, deployIdentity.id, contributor)
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', contributor)
    principalId: deployIdentity.properties.principalId
    principalType: 'ServicePrincipal'
  }
}

output defaultHostname string = site.properties.defaultHostname
output deployClientId string = deployIdentity.properties.clientId
