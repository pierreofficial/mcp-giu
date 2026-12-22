// The web and worker container apps and the migrate job (D15 component mapping).
// web gets the CMS-facing variables and the HMAC key; worker gets only DATABASE_URL
// (D09: the worker refuses to start with any GIU_* variable); migrate gets
// DATABASE_URL and APP_DB_PASSWORD.
//
// Each runs as its own identity, which can read only its own secrets (T066 F2). web
// and worker connect as the DML-only role (Key Vault secret database-url-app); only
// migrate gets the admin login, and the app role's password to set it up (T066 F3).

param location string
param webAppName string
param workerAppName string
param migrateJobName string
param environmentId string
param storageName string
param webIdentityId string
param workerIdentityId string
param migrateIdentityId string
param vaultUri string
param image string
param publicUrl string
@description('SITE_URL of web: the website\'s address, which the sign-in pages link to and / and /privacy redirect to (T107).')
param siteUrl string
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

func identityOf(id string) object => {
  type: 'UserAssigned'
  userAssignedIdentities: {
    '${id}': {}
  }
}

// An ACA secret read from Key Vault with the app's own identity. The ACA name stays
// database-url for every app (scripts/backup-restore-check.sh uses the migrate job's);
// the Key Vault secret behind it differs.
func vaultSecret(name string, vaultUri string, vaultSecretName string, identityId string) object => {
  name: name
  keyVaultUrl: '${vaultUri}secrets/${vaultSecretName}'
  identity: identityId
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
  identity: identityOf(webIdentityId)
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
        vaultSecret('database-url', vaultUri, 'database-url-app', webIdentityId)
        vaultSecret('hmac-key', vaultUri, 'hmac-key', webIdentityId)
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
            { name: 'SITE_URL', value: siteUrl }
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
  identity: identityOf(workerIdentityId)
  properties: {
    environmentId: environmentId
    workloadProfileName: 'Consumption'
    configuration: {
      activeRevisionsMode: 'Single'
      // No ingress, and no reference to hmac-key.
      secrets: [
        vaultSecret('database-url', vaultUri, 'database-url-app', workerIdentityId)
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
  identity: identityOf(migrateIdentityId)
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
        vaultSecret('database-url', vaultUri, 'database-url-admin', migrateIdentityId)
        vaultSecret('app-db-password', vaultUri, 'app-db-password', migrateIdentityId)
      ]
    }
    template: {
      containers: [
        {
          name: 'migrate'
          image: image
          // The migrations, then the app role unimcp_app (store/app_role.py).
          command: [
            'mcp-giu'
            'migrate'
          ]
          resources: {
            cpu: json('0.5')
            memory: '1Gi'
          }
          env: [
            { name: 'DATABASE_URL', secretRef: 'database-url' }
            { name: 'APP_DB_PASSWORD', secretRef: 'app-db-password' }
          ]
        }
      ]
    }
  }
}

output webFqdn string = web.properties.configuration.ingress.fqdn
