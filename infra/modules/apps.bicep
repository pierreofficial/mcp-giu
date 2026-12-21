// The web and worker container apps and the migrate job (D15 component mapping).
// web gets the CMS-facing variables and the HMAC key; worker and migrate get only
// DATABASE_URL (D09: the worker refuses to start with any GIU_* variable).

param location string
param webAppName string
param workerAppName string
param migrateJobName string
param environmentId string
param storageName string
param appsIdentityId string
param vaultUri string
param image string
param publicUrl string
param trustedProxies string
param cmsGlobalRps int
param portalGlobalRps int
param tags object

@minValue(0)
@maxValue(1)
param webMinReplicas int

@minValue(1)
@maxValue(1)
param webMaxReplicas int

@minValue(1)
@maxValue(1)
param workerMinReplicas int

@minValue(1)
@maxValue(1)
param workerMaxReplicas int

var fileStoreDir = '/data/files'
// SMB has no Unix owners: every file shows these; the image runs as uid 10001 (D15).
var mountOptions = 'uid=10001,gid=10001,dir_mode=0750,file_mode=0640'

var identity = {
  type: 'UserAssigned'
  userAssignedIdentities: {
    '${appsIdentityId}': {}
  }
}

var databaseUrlSecret = {
  name: 'database-url'
  keyVaultUrl: '${vaultUri}secrets/database-url'
  identity: appsIdentityId
}

var hmacKeySecret = {
  name: 'hmac-key'
  keyVaultUrl: '${vaultUri}secrets/hmac-key'
  identity: appsIdentityId
}

var filesVolume = {
  name: 'files'
  storageType: 'AzureFile'
  storageName: storageName
  mountOptions: mountOptions
}

var filesMount = {
  volumeName: 'files'
  mountPath: fileStoreDir
}

resource web 'Microsoft.App/containerApps@2024-03-01' = {
  name: webAppName
  location: location
  tags: tags
  identity: identity
  properties: {
    environmentId: environmentId
    workloadProfileName: 'Consumption'
    configuration: {
      // A new revision takes traffic only once it is ready; until then the
      // previous one keeps serving.
      activeRevisionsMode: 'Single'
      ingress: {
        external: true
        targetPort: 8000
        transport: 'auto'
        allowInsecure: false
      }
      secrets: [
        databaseUrlSecret
        hmacKeySecret
      ]
    }
    template: {
      containers: [
        {
          name: 'web'
          image: image
          command: [
            'mcp-giu'
            'web'
          ]
          resources: {
            cpu: json('0.5')
            memory: '1Gi'
          }
          env: [
            { name: 'DATABASE_URL', secretRef: 'database-url' }
            { name: 'GIU_HMAC_KEY', secretRef: 'hmac-key' }
            { name: 'PUBLIC_URL', value: publicUrl }
            { name: 'GIU_TRUSTED_PROXIES', value: trustedProxies }
            { name: 'GIU_CMS_GLOBAL_RPS', value: string(cmsGlobalRps) }
            { name: 'GIU_PORTAL_GLOBAL_RPS', value: string(portalGlobalRps) }
            { name: 'WEB_PORT', value: '8000' }
            { name: 'FILE_STORE_DIR', value: fileStoreDir }
          ]
          // operations.md "Health endpoint": readiness and startup on /healthz with a
          // timeout of 3 s or more; liveness on TCP so a database outage restarts nothing.
          probes: [
            {
              type: 'Startup'
              httpGet: {
                path: '/healthz'
                port: 8000
              }
              timeoutSeconds: 3
              periodSeconds: 10
              failureThreshold: 10
            }
            {
              type: 'Readiness'
              httpGet: {
                path: '/healthz'
                port: 8000
              }
              timeoutSeconds: 3
              periodSeconds: 10
              failureThreshold: 3
            }
            {
              type: 'Liveness'
              tcpSocket: {
                port: 8000
              }
              timeoutSeconds: 3
              periodSeconds: 10
              failureThreshold: 3
            }
          ]
          volumeMounts: [
            filesMount
          ]
        }
      ]
      scale: {
        minReplicas: webMinReplicas
        maxReplicas: webMaxReplicas
      }
      volumes: [
        filesVolume
      ]
    }
  }
}

resource worker 'Microsoft.App/containerApps@2024-03-01' = {
  name: workerAppName
  location: location
  tags: tags
  identity: identity
  properties: {
    environmentId: environmentId
    workloadProfileName: 'Consumption'
    configuration: {
      activeRevisionsMode: 'Single'
      // No ingress, and no reference to hmac-key.
      secrets: [
        databaseUrlSecret
      ]
    }
    template: {
      containers: [
        {
          name: 'worker'
          image: image
          command: [
            'mcp-giu'
            'worker'
          ]
          resources: {
            cpu: json('1.0')
            memory: '2Gi'
          }
          env: [
            { name: 'DATABASE_URL', secretRef: 'database-url' }
            { name: 'FILE_STORE_DIR', value: fileStoreDir }
          ]
          volumeMounts: [
            filesMount
          ]
        }
      ]
      scale: {
        minReplicas: workerMinReplicas
        maxReplicas: workerMaxReplicas
      }
      volumes: [
        filesVolume
      ]
    }
  }
}

resource migrate 'Microsoft.App/jobs@2024-03-01' = {
  name: migrateJobName
  location: location
  tags: tags
  identity: identity
  properties: {
    environmentId: environmentId
    workloadProfileName: 'Consumption'
    configuration: {
      triggerType: 'Manual'
      replicaTimeout: 900
      replicaRetryLimit: 0
      manualTriggerConfig: {
        parallelism: 1
        replicaCompletionCount: 1
      }
      secrets: [
        databaseUrlSecret
      ]
    }
    template: {
      containers: [
        {
          name: 'migrate'
          image: image
          command: [
            'alembic'
            'upgrade'
            'head'
          ]
          resources: {
            cpu: json('0.5')
            memory: '1Gi'
          }
          env: [
            { name: 'DATABASE_URL', secretRef: 'database-url' }
          ]
        }
      ]
    }
  }
}

output webFqdn string = web.properties.configuration.ingress.fqdn
