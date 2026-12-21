// Daily Azure Backup of the file share (T065 step 2): a Recovery Services vault, a
// snapshot-tier policy (one share snapshot a day, kept 7 days, stored and billed in the
// storage account) and the share registered under it. Postgres backups are set on the
// server itself (modules/postgres.bicep).
//
// Registering the storage account makes Azure Backup put a CanNotDelete lock
// (AzureBackupProtectionLock) on it, which needs Microsoft.Authorization/locks/write,
// so the first deployment of this module is made by the owner (infra/README.md). The
// storage firewall must let trusted Azure services in (modules/storage.bicep).
//
// Azure Backup stores the protected item under a hashed name, so what-if keeps showing
// `AzureFileShare;files` as a Create; deploying again updates the same item.

param location string
param vaultName string
param policyName string
param storageAccountName string
param shareName string
param tags object

@description('Daily snapshot time, UTC (HH:mm).')
param scheduleTimeUtc string = '02:00'

@minValue(1)
@maxValue(200)
param retentionDays int = 7

resource account 'Microsoft.Storage/storageAccounts@2023-05-01' existing = {
  name: storageAccountName
}

resource vault 'Microsoft.RecoveryServices/vaults@2024-04-01' = {
  name: vaultName
  location: location
  tags: tags
  sku: {
    name: 'RS0'
    tier: 'Standard'
  }
  properties: {
    publicNetworkAccess: 'Enabled'
    // Snapshot-tier backups keep no data in the vault; LRS avoids GRS charges if a
    // vaulted policy is ever added.
    redundancySettings: {
      standardTierStorageRedundancy: 'LocallyRedundant'
      crossRegionRestore: 'Disabled'
    }
  }
}

var scheduleTime = '2026-01-01T${scheduleTimeUtc}:00Z'

resource policy 'Microsoft.RecoveryServices/vaults/backupPolicies@2024-04-01' = {
  parent: vault
  name: policyName
  properties: {
    backupManagementType: 'AzureStorage'
    workLoadType: 'AzureFileShare'
    timeZone: 'UTC'
    schedulePolicy: {
      schedulePolicyType: 'SimpleSchedulePolicy'
      scheduleRunFrequency: 'Daily'
      scheduleRunTimes: [
        scheduleTime
      ]
    }
    retentionPolicy: {
      retentionPolicyType: 'LongTermRetentionPolicy'
      dailySchedule: {
        retentionTimes: [
          scheduleTime
        ]
        retentionDuration: {
          count: retentionDays
          durationType: 'Days'
        }
      }
    }
  }
}

resource container 'Microsoft.RecoveryServices/vaults/backupFabrics/protectionContainers@2024-04-01' = {
  name: '${vault.name}/Azure/storagecontainer;Storage;${resourceGroup().name};${account.name}'
  properties: {
    backupManagementType: 'AzureStorage'
    containerType: 'StorageContainer'
    sourceResourceId: account.id
  }
}

resource protectedShare 'Microsoft.RecoveryServices/vaults/backupFabrics/protectionContainers/protectedItems@2024-04-01' = {
  parent: container
  name: 'AzureFileShare;${shareName}'
  properties: {
    protectedItemType: 'AzureFileShareProtectedItem'
    sourceResourceId: account.id
    policyId: policy.id
  }
}

output vaultName string = vault.name
output policyName string = policy.name
