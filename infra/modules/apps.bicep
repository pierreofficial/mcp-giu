// The web and worker container apps, the migrate job (D15 component mapping) and the
// notifier (D18, T124). web gets the CMS-facing variables and the HMAC key; worker
// gets only DATABASE_URL (D09: the worker refuses to start with any GIU_* variable);
// migrate gets DATABASE_URL and APP_DB_PASSWORD (and NOTIFIER_DB_PASSWORD once the
// notifier's secrets exist); the notifier gets only its own database URL, the bot
// token, its HMAC key and the ID of its Key Vault key.
//
// Each runs as its own identity, which can read only its own secrets (T066 F2). web
// and worker connect as the DML-only role (Key Vault secret database-url-app); only
// migrate gets the admin login, and the app role's password to set it up (T066 F3).

param location string
param webAppName string
param workerAppName string
param migrateJobName string
param notifierAppName string
param environmentId string
param storageName string
param webIdentityId string
param workerIdentityId string
param migrateIdentityId string
param notifierIdentityId string
@description('Client ID of the notifier\'s identity: AZURE_CLIENT_ID, so its Key Vault client picks that identity.')
param notifierIdentityClientId string
@description('Versionless ID of notifier-vault-key (NOTIFIER_VAULT_KEY_ID).')
param notifierKeyUri string
@description('Key Vault secret with the unimcp_notifier role\'s password (T113).')
param notifierDbPasswordSecretName string
@description('The notifier\'s secrets exist and are granted: migrate gets NOTIFIER_DB_PASSWORD.')
param notifierSecretsReady bool
@description('Create the notifier app. Needs notifierSecretsReady and an image with `mcp-giu notifier` (T117).')
param deployNotifier bool
param vaultUri string
param image string
param publicUrl string
@description('SITE_URL of web: the website\'s address, which the sign-in pages link to and / and /privacy redirect to (T107).')
param siteUrl string
param trustedProxies string
param cmsGlobalRps int
param portalGlobalRps int
@description('TELEGRAM_BOT_USERNAME of web: the bot students open from the settings page (T112). Not a secret.')
param telegramBotUsername string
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

@minValue(1)
@maxValue(1)
param notifierMinReplicas int

@minValue(1)
@maxValue(1)
param notifierMaxReplicas int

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
            { name: 'TELEGRAM_BOT_USERNAME', value: telegramBotUsername }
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
      secrets: concat(
        [
          vaultSecret('database-url', vaultUri, 'database-url-admin', migrateIdentityId)
          vaultSecret('app-db-password', vaultUri, 'app-db-password', migrateIdentityId)
        ],
        notifierSecretsReady
          ? [vaultSecret('notifier-db-password', vaultUri, notifierDbPasswordSecretName, migrateIdentityId)]
          : []
      )
    }
    template: {
      containers: [
        {
          name: 'migrate'
          image: image
          // The migrations, then the app role unimcp_app (store/app_role.py) and, with
          // NOTIFIER_DB_PASSWORD, the notifier role unimcp_notifier (T113).
          command: [
            'mcp-giu'
            'migrate'
          ]
          resources: {
            cpu: json('0.5')
            memory: '1Gi'
          }
          env: concat(
            [
              { name: 'DATABASE_URL', secretRef: 'database-url' }
              { name: 'APP_DB_PASSWORD', secretRef: 'app-db-password' }
            ],
            notifierSecretsReady ? [{ name: 'NOTIFIER_DB_PASSWORD', secretRef: 'notifier-db-password' }] : []
          )
        }
      ]
    }
  }
}

// The notifier (D18, T124): Telegram long polling and the background checks, one
// replica always on (no ingress, so nothing would wake it from zero). It gets only its
// own three secrets: no hmac-key, no app or admin database URL, no GIU_* variable and
// no file share. Created only with deployNotifier, once the image has the
// `mcp-giu notifier` command (T117); before that it would crash-loop.
resource notifier 'Microsoft.App/containerApps@2024-03-01' = if (deployNotifier) {
  name: notifierAppName
  location: location
  tags: tags
  identity: identityOf(notifierIdentityId)
  properties: {
    environmentId: environmentId
    workloadProfileName: 'Consumption'
    configuration: {
      activeRevisionsMode: 'Single'
      secrets: [
        vaultSecret('database-url', vaultUri, 'database-url-notifier', notifierIdentityId)
        vaultSecret('telegram-bot-token', vaultUri, 'telegram-bot-token', notifierIdentityId)
        vaultSecret('notifier-hmac-key', vaultUri, 'notifier-hmac-key', notifierIdentityId)
      ]
    }
    template: {
      containers: [
        {
          name: 'notifier'
          image: image
          command: [
            'mcp-giu'
            'notifier'
          ]
          resources: {
            cpu: json('0.25')
            memory: '0.5Gi'
          }
          env: [
            { name: 'DATABASE_URL', secretRef: 'database-url' }
            { name: 'TELEGRAM_BOT_TOKEN', secretRef: 'telegram-bot-token' }
            { name: 'NOTIFIER_HMAC_KEY', secretRef: 'notifier-hmac-key' }
            { name: 'NOTIFIER_VAULT_KEY_ID', value: notifierKeyUri }
            { name: 'AZURE_CLIENT_ID', value: notifierIdentityClientId }
          ]
        }
      ]
      scale: {
        minReplicas: notifierMinReplicas
        maxReplicas: notifierMaxReplicas
      }
    }
  }
}

output webFqdn string = web.properties.configuration.ingress.fqdn
