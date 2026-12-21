// Creates nothing: returns the Postgres server name main.bicep would use, evaluated by
// Azure with the same functions. scripts/azure-bootstrap.sh deploys it before
// foundation to tell whether the template's server already exists.

targetScope = 'resourceGroup'

import { namePrefix, nameSuffix, postgresServerName } from 'naming.bicep'

param environmentName string
param location string = resourceGroup().location
param postgresServerNameRevision string = ''

output name string = postgresServerName(
  namePrefix,
  environmentName,
  nameSuffix(resourceGroup().id, location),
  postgresServerNameRevision
)
