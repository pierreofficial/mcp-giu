// Azure Database for PostgreSQL Flexible Server (D15 component mapping): Burstable
// B1ms, PostgreSQL 18, 32 GiB, private access only, 7-day locally redundant backups
// (T065 step 1), no high availability, in a pinned availability zone.

param location string
param serverName string
param databaseName string
param administratorLogin string
param delegatedSubnetId string
param privateDnsZoneId string
param tags object

@description('Availability zone (1, 2 or 3). Always set: without a zone, Azure refused B1ms in switzerlandnorth for the owner\'s subscription (SkuNotAvailable).')
param availabilityZone string

@secure()
@description('Only needed when the server is created. Empty on later deploys, which leave the password as it is.')
param administratorLoginPassword string = ''

var baseProperties = {
  version: '18'
  administratorLogin: administratorLogin
  availabilityZone: availabilityZone
  storage: {
    storageSizeGB: 32
    autoGrow: 'Disabled'
  }
  backup: {
    backupRetentionDays: 7
    geoRedundantBackup: 'Disabled'
  }
  highAvailability: {
    mode: 'Disabled'
  }
  network: {
    delegatedSubnetResourceId: delegatedSubnetId
    privateDnsZoneArmResourceId: privateDnsZoneId
    publicNetworkAccess: 'Disabled'
  }
  authConfig: {
    passwordAuth: 'Enabled'
    activeDirectoryAuth: 'Disabled'
  }
}

resource server 'Microsoft.DBforPostgreSQL/flexibleServers@2024-08-01' = {
  name: serverName
  location: location
  tags: tags
  sku: {
    name: 'Standard_B1ms'
    tier: 'Burstable'
  }
  properties: empty(administratorLoginPassword)
    ? baseProperties
    : union(baseProperties, { administratorLoginPassword: administratorLoginPassword })
}

resource database 'Microsoft.DBforPostgreSQL/flexibleServers/databases@2024-08-01' = {
  parent: server
  name: databaseName
  properties: {
    charset: 'UTF8'
    collation: 'en_US.utf8'
  }
}

output fqdn string = server.properties.fullyQualifiedDomainName
output serverName string = server.name
output databaseName string = database.name
