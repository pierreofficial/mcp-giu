// Log Analytics and the Container Apps environment (D15): workload profiles,
// Consumption only, in the custom VNet; console logs to a workspace with a daily cap.
// Also the environment's storage definition for the file share.

param location string
param workspaceName string
param environmentName string
param acaSubnetId string
param storageAccountName string
param shareName string
param tags object

@description('Daily ingestion cap in GB (D15 "Logs and monitoring").')
param dailyQuotaGb string = '0.15'

resource workspace 'Microsoft.OperationalInsights/workspaces@2023-09-01' = {
  name: workspaceName
  location: location
  tags: tags
  properties: {
    sku: {
      name: 'PerGB2018'
    }
    retentionInDays: 30
    workspaceCapping: {
      dailyQuotaGb: json(dailyQuotaGb)
    }
  }
}

resource storageAccount 'Microsoft.Storage/storageAccounts@2023-05-01' existing = {
  name: storageAccountName
}

resource environment 'Microsoft.App/managedEnvironments@2024-03-01' = {
  name: environmentName
  location: location
  tags: tags
  properties: {
    appLogsConfiguration: {
      destination: 'log-analytics'
      logAnalyticsConfiguration: {
        customerId: workspace.properties.customerId
        sharedKey: workspace.listKeys().primarySharedKey
      }
    }
    vnetConfiguration: {
      infrastructureSubnetId: acaSubnetId
      internal: false
    }
    workloadProfiles: [
      {
        name: 'Consumption'
        workloadProfileType: 'Consumption'
      }
    ]
    zoneRedundant: false
  }
}

// The account key is read at deploy time and never stored by us (D15 "Secrets").
// The uid/gid mount options are set on each app's volume (apps.bicep).
resource files 'Microsoft.App/managedEnvironments/storages@2024-03-01' = {
  parent: environment
  name: 'files'
  properties: {
    azureFile: {
      accountName: storageAccount.name
      accountKey: storageAccount.listKeys().keys[0].value
      shareName: shareName
      accessMode: 'ReadWrite'
    }
  }
}

output environmentId string = environment.id
output defaultDomain string = environment.properties.defaultDomain
@description('The value of a custom hostname\'s TXT asuid record (T068).')
output customDomainVerificationId string = environment.properties.customDomainConfiguration.?customDomainVerificationId ?? ''
output storageName string = files.name
output workspaceId string = workspace.id
