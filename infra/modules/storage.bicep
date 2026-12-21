// Storage account and SMB share for /data/files (D15 "Azure Files for the file
// store"). Standard LRS; the firewall lets in only the Container Apps subnet, through
// its Storage service endpoint, and trusted Azure services (Azure Backup, T065).
// Share soft delete keeps a deleted share for 14 days.

param location string
param accountName string
param shareName string
param shareQuotaGiB int
param acaSubnetId string
param tags object

resource account 'Microsoft.Storage/storageAccounts@2023-05-01' = {
  name: accountName
  location: location
  tags: tags
  kind: 'StorageV2'
  sku: {
    name: 'Standard_LRS'
  }
  properties: {
    accessTier: 'Hot'
    minimumTlsVersion: 'TLS1_2'
    supportsHttpsTrafficOnly: true
    allowBlobPublicAccess: false
    // The environment mounts the SMB share with the account key (D15).
    allowSharedKeyAccess: true
    networkAcls: {
      defaultAction: 'Deny'
      // Azure Backup takes and restores the share snapshots as a trusted service (T065).
      bypass: 'AzureServices'
      virtualNetworkRules: [
        {
          id: acaSubnetId
          action: 'Allow'
        }
      ]
    }
  }
}

resource fileServices 'Microsoft.Storage/storageAccounts/fileServices@2023-05-01' = {
  parent: account
  name: 'default'
  properties: {
    // A deleted share can be undeleted for 14 days (T065). Azure Backup sets 14 days
    // when it protects a share, so a lower value here would only drift back.
    shareDeleteRetentionPolicy: {
      enabled: true
      days: 14
    }
  }
}

resource share 'Microsoft.Storage/storageAccounts/fileServices/shares@2023-05-01' = {
  parent: fileServices
  name: shareName
  properties: {
    enabledProtocols: 'SMB'
    shareQuota: shareQuotaGiB
  }
}

output accountName string = account.name
output fileServicesId string = fileServices.id
output shareName string = share.name
