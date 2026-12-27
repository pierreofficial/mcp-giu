// mcp-giu on Azure Container Apps (D15). One resource group per environment; the
// first and only environment so far is production (T064). Deploy with
// scripts/azure-bootstrap.sh the first time, then with the infra workflow.

targetScope = 'resourceGroup'

import { namePrefix, nameSuffix, postgresServerName } from 'naming.bicep'

@description('Short environment name used in resource names: lowercase letters and digits, for example prod.')
@minLength(2)
@maxLength(7)
param environmentName string

param location string = resourceGroup().location

@description('Image repository on GHCR. Public, so ACA pulls it without credentials (D15 "Image registry").')
param imageRepository string = 'ghcr.io/pierreofficial/mcp-giu'

@description('Image tag to run: the commit SHA published by CI. Required when deployApps is true.')
param imageTag string = ''

@description('PUBLIC_URL of web (scheme and host only). Empty: the free https://unimcp-web.<environment default domain> address. Ignored once serverDomainStage is live: PUBLIC_URL is then https://<serverHostLabel>.<dnsZoneName> (T068).')
param publicUrl string = ''

@description('The project\'s Azure DNS zone, adopted as it is (T068): unimcp.online, created by hand on 2026-12-22. Empty: no DNS resources and no custom hostname.')
param dnsZoneName string = ''

@description('The MCP server\'s host name inside dnsZoneName: connect.giu for GIU (owner, 2026-12-22; one subdomain per university). Its CNAME, TXT asuid.<label>, managed certificate, hostname binding and PUBLIC_URL all come from it. Empty: no custom hostname.')
param serverHostLabel string = ''

@description('How far the server\'s custom hostname is rolled out (T068, infra/README.md "Custom domain"). off: nothing. dns: the CNAME and TXT records. hostname: also the hostname on web (not bound) and the managed certificate. live: the certificate bound with SNI and PUBLIC_URL on the hostname. Move one stage per Infra run, and never back from live while students are connected.')
@allowed([
  'off'
  'dns'
  'hostname'
  'live'
])
param serverDomainStage string = 'off'

@description('SITE_URL of web: the website\'s address (scheme and host only), which the sign-in pages link to and / and /privacy redirect to (T107). Empty: the Static Web App\'s default https address. Set it when the website gets its domain (T108).')
param siteUrl string = ''

@description('Email address of the alert action group and the owner.')
param alertEmail string

@description('Also push alerts to the Azure mobile app signed in as alertEmail, which must then be an Azure account (operations.md "Wiring the channels at deploy time").')
param alertPush bool = false

@description('Object ID of the owner (az ad signed-in-user show --query id). Gets Key Vault Secrets Officer, and Key Vault Reader on notifier-vault-key, when deployRoleAssignments is true.')
param ownerPrincipalId string = ''

@description('Deploy web, worker and migrate. False on the first bootstrap run, before the Key Vault secrets exist.')
param deployApps bool = true

@description('Create role assignments. Needs Owner or User Access Administrator: only the owner deploys with true; the workflow identity is Contributor.')
param deployRoleAssignments bool = false

@description('With deployRoleAssignments: give each app\'s identity read access to its own Key Vault secrets (T066 F2). Those secrets must exist, so the bootstrap\'s first run passes false.')
param grantSecretAccess bool = deployApps

@secure()
@description('Postgres administrator password. Only when the server is created; empty on later deploys.')
param postgresAdminPassword string = ''

param postgresAdminLogin string = 'unimcp'
param databaseName string = 'unimcp'

@description('Availability zone of the Postgres server. Pinned, because on the owner\'s subscription Azure refused B1ms in switzerlandnorth (SkuNotAvailable) whenever no zone was given (D15 "Region"). Changing it later doesn\'t move an existing server.')
@allowed([
  '1'
  '2'
  '3'
])
param postgresAvailabilityZone string = '1'

@description('Appended to the Postgres server name as -<revision> when set, for example r3. On this subscription Azure refused B1ms (SkuNotAvailable) for some server names every time while other names worked with the same request (D15 "Region"); a new revision gives a fresh name. Change it only when no server exists: on an existing server, a new value creates a second, empty server.')
@maxLength(8)
param postgresServerNameRevision string = ''

param vnetAddressPrefix string = '10.40.0.0/24'
@description('ACA infrastructure subnet, at least /27. Also GIU_TRUSTED_PROXIES: the ingress connects from it.')
param acaSubnetPrefix string = '10.40.0.0/27'
param postgresSubnetPrefix string = '10.40.0.32/28'

@description('web must stay single-replica: the CMS limits are in-process (D15 "Scale and sizing").')
@minValue(0)
@maxValue(1)
param webMinReplicas int = 1
@minValue(1)
@maxValue(1)
param webMaxReplicas int = 1

@description('The worker stays on (owner decision 2026-12-21): it has no ingress, so nothing would wake it from zero, and it runs the hourly retention sweep. Scaling to zero would need a KEDA PostgreSQL rule on the jobs table and a scheduled sweep job (D15 "Scale and sizing").')
@minValue(1)
@maxValue(1)
param workerMinReplicas int = 1
@minValue(1)
@maxValue(1)
param workerMaxReplicas int = 1

@description('Give the notifier\'s identity its secrets (database-url-notifier, telegram-bot-token, notifier-hmac-key) and the migrate job the unimcp_notifier password (D18, T124). Only once those secrets exist: the bot token is stored by hand (T112), the others by scripts/azure-bootstrap.sh secrets.')
param notifierSecretsReady bool = false

@description('Create the notifier app and turn notifications on in web (D18, T124, T117). Only once the image has the `mcp-giu notifier` command (T117) and notifierSecretsReady is true; before that the app would crash-loop. Takes effect only with notifierPublicKey and notifierKeyVersion set (output notificationsLive).')
param deployNotifier bool = false

@description('NOTIFIER_PUBLIC_KEY of web and the notifier: the public part of the Key Vault key notifier-vault-key, as one line of base64 DER (or a PEM), which `scripts/azure-bootstrap.sh notifier-key` prints (T114). Not a secret. Empty: notifications stay off.')
param notifierPublicKey string = ''

@description('NOTIFIER_KEY_VERSION: the version of notifier-vault-key that notifierPublicKey is the public part of. The notifier refuses to start if they don\'t match (T111 F8). Empty: notifications stay off.')
param notifierKeyVersion string = ''

@description('NOTIFY_CMS_RPS of the notifier: its share of GIU_CMS_GLOBAL_RPS for background checks (T116, D18 decision 5). A string, because Bicep has no decimals.')
param notifyCmsRps string = '2.5'
@description('NOTIFY_PORTAL_RPS of the notifier: its share of GIU_PORTAL_GLOBAL_RPS (T116).')
param notifyPortalRps string = '2.5'

@description('The notifier is one replica, always on: it long-polls Telegram and has no ingress, so nothing would wake it from zero (D18).')
@minValue(1)
@maxValue(1)
param notifierMinReplicas int = 1
@minValue(1)
@maxValue(1)
param notifierMaxReplicas int = 1

@description('TELEGRAM_BOT_USERNAME of web: the notifications bot\'s username, without the @ (T112). Not a secret; the token is the Key Vault secret telegram-bot-token. Empty: no bot.')
param telegramBotUsername string = ''

@description('GIU_CMS_GLOBAL_RPS (decided 2026-12-20: 5).')
param cmsGlobalRps int = 5
@description('GIU_PORTAL_GLOBAL_RPS.')
param portalGlobalRps int = 5

@description('Quota of the file share in GiB. Standard pay-as-you-go bills only what is used.')
param fileShareQuotaGiB int = 100

@description('Alert when the shared file cache (originals and page images, D12, never evicted) uses more than this many GiB.')
@minValue(1)
param fileShareAlertGiB int = 50

@description('Region of the website\'s Static Web App. It holds only metadata; the files are served from the global edge (D17). Static Web Apps has no Switzerland North region, and West Europe refused this subscription on 2026-12-21 ("not accepting new customers").')
param siteLocation string = 'eastus2'

@description('The website\'s host name inside dnsZoneName: giu for GIU (owner, 2026-12-22; one subdomain per university, T108). Its CNAME and the Static Web App custom domain come from it. Empty: no website domain.')
param siteHostLabel string = ''

@description('How far the website\'s domains are rolled out (T108, infra/README.md "Website domain"). off: nothing. subdomain: the CNAME <siteHostLabel> to the Static Web App and its custom domain (cname-delegation). apex: also the bare domain\'s ALIAS record to the Static Web App and its TXT validation records (siteApexValidationToken). ARM can\'t create the bare domain\'s custom domain (its token exists only once it is added), so it is added by hand before the apex stage.')
@allowed([
  'off'
  'subdomain'
  'apex'
])
param siteDomainStage string = 'off'

@description('The token Static Web Apps generated for the bare domain (az staticwebapp hostname show --hostname <zone> --query validationToken). It is published in public DNS, so it is not a secret. Empty: no TXT record.')
param siteApexValidationToken string = ''

@description('More values for the bare domain\'s TXT @ record set, besides siteApexValidationToken: domain verifications such as Google Search Console\'s (T131). Bicep owns the whole record set, so a value added by hand and not listed here is removed by the next deployment. Public in DNS, not secrets.')
param apexTxtValues array = []

@description('GitHub repository whose site workflow deploys the website, as owner/name.')
param githubRepository string = 'pierreofficial/mcp-giu'

@description('The same repository in GitHub\'s immutable-ID form, owner@<owner ID>/name@<repository ID>. GitHub\'s OIDC token can carry this subject instead of the name-based one (infra/README.md "Troubleshooting").')
param githubRepositoryIds string = 'pierreofficial@120118004/mcp-giu@1503193751'

// Name parts come from naming.bicep, which postgres-name.bicep shares, so the bootstrap
// script gets the same Postgres server name. The suffix is seeded with the location too
// (soft-deleted Key Vault and Log Analytics names stay reserved in the old region).
var suffix = nameSuffix(resourceGroup().id, location)

// Azure names are hard to change, so they use the generic product prefix, not the
// public GIU MCP branding (D15 "Naming"). Only the tenant tag names the university.
var prefix = namePrefix
var webAppName = '${prefix}-web'
var workerAppName = '${prefix}-worker'
var migrateJobName = '${prefix}-migrate'
var notifierAppName = '${prefix}-notifier'
var containerEnvironmentName = 'cae-${prefix}-${environmentName}'
var workspaceName = 'log-${prefix}-${environmentName}-${suffix}'
// The server's custom hostname (T068), for example connect.giu.unimcp.online, in
// stages: records, then the hostname with its certificate, then the binding and
// PUBLIC_URL. The certificate can only be created once the hostname is on the app, and
// bound only once it is issued, so each stage is its own Infra run.
var serverDomainSet = !empty(dnsZoneName) && !empty(serverHostLabel)
var serverHost = serverDomainSet ? '${serverHostLabel}.${dnsZoneName}' : ''
var serverDnsRecords = serverDomainSet && serverDomainStage != 'off'
var serverHostnameAdded = serverDomainSet && (serverDomainStage == 'hostname' || serverDomainStage == 'live')
var serverDomainLive = serverDomainSet && serverDomainStage == 'live'
var serverCertificateName = '${webAppName}-${replace(serverHostLabel, '.', '-')}'
// By ID, without a dependency: in the live stage the certificate exists already, and
// web must not wait on (or re-create) it.
var serverCertificateId = resourceId(
  'Microsoft.App/managedEnvironments/managedCertificates',
  containerEnvironmentName,
  serverCertificateName
)
var webCustomDomains = serverHostnameAdded
  ? [
      serverDomainLive
        ? { name: serverHost, bindingType: 'SniEnabled', certificateId: serverCertificateId }
        : { name: serverHost, bindingType: 'Disabled' }
    ]
  : []
var staticSiteName = 'swa-${prefix}-${environmentName}'
// The website's hostnames (T108): <siteHostLabel>.<zone>, then the bare zone, which
// redirects to the first, the Static Web App's default domain (siteSubdomain).
var siteDomainSet = !empty(dnsZoneName) && !empty(siteHostLabel)
var siteHost = siteDomainSet ? '${siteHostLabel}.${dnsZoneName}' : ''
var siteSubdomainOn = siteDomainSet && siteDomainStage != 'off'
var siteApexOn = siteDomainSet && siteDomainStage == 'apex'
var siteApexTokenOn = siteApexOn && !empty(siteApexValidationToken)
// TXT @: the Static Web Apps token first, then the other verifications (T131).
var apexTxtValueList = empty(dnsZoneName)
  ? []
  : concat(siteApexTokenOn ? [siteApexValidationToken] : [], apexTxtValues)
// The unimcp_notifier role's password, which migrate reads as NOTIFIER_DB_PASSWORD
// (store/notifier_role.py, T113). Same name in scripts/azure-bootstrap.sh.
var notifierDbPasswordSecretName = 'notifier-db-password'
// The notifier runs, and web offers notifications (NOTIFICATIONS_ENABLED), only
// together and only with the key settings: web refuses to start with notifications on
// and no key, and the notifier with no key (T114). Without the key, deployNotifier
// creates nothing.
var notifierKeySet = !empty(trim(notifierPublicKey)) && !empty(trim(notifierKeyVersion))
var notificationsLive = deployNotifier && notifierKeySet
var pgServerName = postgresServerName(prefix, environmentName, suffix, postgresServerNameRevision)
var tags = {
  app: prefix
  tenant: 'giu'
  environment: environmentName
}

module network 'modules/network.bicep' = {
  name: 'network'
  params: {
    location: location
    vnetName: 'vnet-${prefix}-${environmentName}'
    addressPrefix: vnetAddressPrefix
    acaSubnetPrefix: acaSubnetPrefix
    postgresSubnetPrefix: postgresSubnetPrefix
    postgresDnsZoneName: '${prefix}-${environmentName}.private.postgres.database.azure.com'
    tags: tags
  }
}

module postgres 'modules/postgres.bicep' = {
  name: 'postgres'
  params: {
    location: location
    serverName: pgServerName
    databaseName: databaseName
    administratorLogin: postgresAdminLogin
    administratorLoginPassword: postgresAdminPassword
    availabilityZone: postgresAvailabilityZone
    delegatedSubnetId: network.outputs.postgresSubnetId
    privateDnsZoneId: network.outputs.postgresDnsZoneId
    tags: tags
  }
}

module storage 'modules/storage.bicep' = {
  name: 'storage'
  params: {
    location: location
    accountName: 'st${prefix}${environmentName}${suffix}'
    shareName: 'files'
    shareQuotaGiB: fileShareQuotaGiB
    acaSubnetId: network.outputs.acaSubnetId
    tags: tags
  }
}

module backup 'modules/backup.bicep' = {
  name: 'backup'
  params: {
    location: location
    vaultName: 'rsv-${prefix}-${environmentName}'
    policyName: '${prefix}-files-daily'
    storageAccountName: storage.outputs.accountName
    shareName: storage.outputs.shareName
    tags: tags
  }
}

module keyVault 'modules/keyvault.bicep' = {
  name: 'keyvault'
  params: {
    location: location
    vaultName: 'kv-${prefix}-${environmentName}-${suffix}'
    webIdentityName: 'id-${prefix}-web-${environmentName}'
    workerIdentityName: 'id-${prefix}-worker-${environmentName}'
    migrateIdentityName: 'id-${prefix}-migrate-${environmentName}'
    notifierIdentityName: 'id-${prefix}-notifier-${environmentName}'
    notifierDbPasswordSecretName: notifierDbPasswordSecretName
    notifierSecretsReady: notifierSecretsReady || deployNotifier
    workspaceId: environment.outputs.workspaceId
    deployRoleAssignments: deployRoleAssignments
    grantSecretAccess: grantSecretAccess
    ownerPrincipalId: ownerPrincipalId
    tags: tags
  }
}

module environment 'modules/environment.bicep' = {
  name: 'environment'
  params: {
    location: location
    workspaceName: workspaceName
    environmentName: containerEnvironmentName
    acaSubnetId: network.outputs.acaSubnetId
    storageAccountName: storage.outputs.accountName
    shareName: storage.outputs.shareName
    tags: tags
  }
}

module alerts 'modules/alerts.bicep' = {
  name: 'alerts'
  params: {
    location: location
    workspaceId: environment.outputs.workspaceId
    actionGroupName: 'ag-${prefix}-${environmentName}'
    alertRuleName: 'alert-${prefix}-${environmentName}-alert-line'
    alertEmail: alertEmail
    alertPush: alertPush
    fileServicesId: storage.outputs.fileServicesId
    fileShareAlertGiB: fileShareAlertGiB
    // The notifier's rules (T126) exist only while it runs, so nothing changes or
    // costs until notifications are turned on.
    notifierAlerts: notificationsLive
    notifierAlertRuleName: 'alert-${prefix}-${environmentName}-notifier'
    notifierAppName: notifierAppName
    notifierPrincipalId: keyVault.outputs.notifierPrincipalId
    tags: tags
  }
}

// The owner's dashboard (T142). IDs are built from names, not taken from other modules'
// outputs, so the Infra run's what-if can show the workbook.
module dashboard 'modules/dashboard.bicep' = {
  name: 'dashboard'
  params: {
    location: location
    workspaceId: resourceId('Microsoft.OperationalInsights/workspaces', workspaceName)
    displayName: 'GIU MCP - Overview'
    containerAppIds: map(
      concat([webAppName, workerAppName], notificationsLive ? [notifierAppName] : []),
      name => resourceId('Microsoft.App/containerApps', name)
    )
    webAppName: webAppName
    postgresServerId: resourceId('Microsoft.DBforPostgreSQL/flexibleServers', pgServerName)
    tags: tags
  }
  dependsOn: [environment]
}

// The public website (D17, T103). Deployed by .github/workflows/site.yml in the GitHub
// environment `website`, which needs no approval (T103 Q2).
module site 'modules/site.bicep' = {
  name: 'site'
  params: {
    siteLocation: siteLocation
    identityLocation: location
    staticSiteName: staticSiteName
    identityName: 'id-${prefix}-site-deploy'
    federatedSubjects: {
      'github-website': 'repo:${githubRepository}:environment:website'
      'github-website-ids': 'repo:${githubRepositoryIds}:environment:website'
    }
    deployRoleAssignments: deployRoleAssignments
    tags: tags
  }
}

// The project's public DNS zone in Azure DNS (T068). It was created by hand on
// 2026-12-22, before the registrar's name servers were switched to it; this adopts it
// as it is (same name, location and tags), so a what-if shows no change to it. The
// domain is generic, one subdomain per university (owner, 2026-12-22), so the zone has
// only the app tag. These are top-level resources, not a module, so the Infra
// workflow's what-if shows them: it skips modules whose parameters come from outputs.
resource dnsZone 'Microsoft.Network/dnsZones@2018-05-01' = if (!empty(dnsZoneName)) {
  name: empty(dnsZoneName) ? 'unused.invalid' : dnsZoneName
  location: 'global'
  tags: {
    app: prefix
  }
  properties: {
    zoneType: 'Public'
  }
}

// ACA checks both records when the hostname is added, and the managed certificate
// renews itself only while the CNAME points at the app (operations "Hosting").
resource serverCname 'Microsoft.Network/dnsZones/CNAME@2018-05-01' = if (serverDnsRecords) {
  parent: dnsZone
  name: empty(serverHostLabel) ? 'unused' : serverHostLabel
  properties: {
    TTL: 3600
    CNAMERecord: {
      cname: '${webAppName}.${environment.outputs.defaultDomain}'
    }
  }
}

resource serverAsuid 'Microsoft.Network/dnsZones/TXT@2018-05-01' = if (serverDnsRecords) {
  parent: dnsZone
  name: 'asuid.${empty(serverHostLabel) ? 'unused' : serverHostLabel}'
  properties: {
    TTL: 3600
    TXTRecords: [
      {
        value: [
          environment.outputs.customDomainVerificationId
        ]
      }
    ]
  }
}

// The website's domains (T108). Top-level too, so the what-if shows them.
resource staticSite 'Microsoft.Web/staticSites@2024-11-01' existing = {
  name: staticSiteName
}

resource siteCname 'Microsoft.Network/dnsZones/CNAME@2018-05-01' = if (siteSubdomainOn) {
  parent: dnsZone
  name: empty(siteHostLabel) ? 'unused-site' : siteHostLabel
  properties: {
    TTL: 3600
    CNAMERecord: {
      cname: site.outputs.defaultHostname
    }
  }
}

// cname-delegation checks the CNAME when it is added, so the deployment completes; the
// certificate is issued afterwards and renewed while the CNAME stays. isDefault makes the
// bare domain and the free address redirect here; a deployment without it clears the
// setting (T152). Azure accepts it, but no published API version declares it.
resource siteSubdomain 'Microsoft.Web/staticSites/customDomains@2024-11-01' = if (siteSubdomainOn) {
  parent: staticSite
  name: empty(siteHost) ? 'unused.invalid' : siteHost
  properties: {
    validationMethod: 'cname-delegation'
    #disable-next-line BCP037
    isDefault: true
  }
  dependsOn: [
    siteCname
  ]
}

// The bare domain can't have a CNAME, so it is an alias to the Static Web App. Its
// custom domain (dns-txt-token) is added by hand: ARM waits for a validation that needs
// the token it hasn't returned yet (infra/README.md "Website domain").
resource siteApexAlias 'Microsoft.Network/dnsZones/A@2018-05-01' = if (siteApexOn) {
  parent: dnsZone
  name: '@'
  properties: {
    TTL: 3600
    targetResource: {
      id: staticSite.id
    }
  }
  dependsOn: [
    site
  ]
}

// The docs put the token at @, while Static Web Apps also reads _dnsauth.<domain>; both
// hold it so validation finds it either way. @ also holds apexTxtValues (T131).
resource siteApexTxt 'Microsoft.Network/dnsZones/TXT@2018-05-01' = [
  for name in ['@', '_dnsauth']: if (name == '@' ? !empty(apexTxtValueList) : siteApexTokenOn) {
    parent: dnsZone
    name: name
    properties: {
      TTL: 3600
      TXTRecords: map(name == '@' ? apexTxtValueList : [siteApexValidationToken], value => {
        value: [
          value
        ]
      })
    }
  }
]

var effectivePublicUrl = serverDomainLive
  ? 'https://${serverHost}'
  : empty(publicUrl) ? 'https://${webAppName}.${environment.outputs.defaultDomain}' : publicUrl

var effectiveSiteUrl = empty(siteUrl) ? 'https://${site.outputs.defaultHostname}' : siteUrl

module apps 'modules/apps.bicep' = if (deployApps) {
  name: 'apps'
  // ACA checks the hostname's CNAME and TXT asuid record when it is added.
  dependsOn: [
    serverCname
    serverAsuid
  ]
  params: {
    location: location
    webAppName: webAppName
    workerAppName: workerAppName
    migrateJobName: migrateJobName
    notifierAppName: notifierAppName
    environmentId: environment.outputs.environmentId
    storageName: environment.outputs.storageName
    webIdentityId: keyVault.outputs.webIdentityId
    workerIdentityId: keyVault.outputs.workerIdentityId
    migrateIdentityId: keyVault.outputs.migrateIdentityId
    notifierIdentityId: keyVault.outputs.notifierIdentityId
    notifierIdentityClientId: keyVault.outputs.notifierIdentityClientId
    notifierKeyUri: keyVault.outputs.notifierKeyUri
    notifierDbPasswordSecretName: notifierDbPasswordSecretName
    notifierSecretsReady: notifierSecretsReady || deployNotifier
    deployNotifier: notificationsLive
    notifierPublicKey: notificationsLive ? trim(notifierPublicKey) : ''
    notifierKeyVersion: notificationsLive ? trim(notifierKeyVersion) : ''
    notifyCmsRps: notifyCmsRps
    notifyPortalRps: notifyPortalRps
    vaultUri: keyVault.outputs.vaultUri
    image: '${imageRepository}:${imageTag}'
    publicUrl: effectivePublicUrl
    siteUrl: effectiveSiteUrl
    trustedProxies: acaSubnetPrefix
    customDomains: webCustomDomains
    cmsGlobalRps: cmsGlobalRps
    portalGlobalRps: portalGlobalRps
    telegramBotUsername: telegramBotUsername
    webMinReplicas: webMinReplicas
    webMaxReplicas: webMaxReplicas
    workerMinReplicas: workerMinReplicas
    workerMaxReplicas: workerMaxReplicas
    notifierMinReplicas: notifierMinReplicas
    notifierMaxReplicas: notifierMaxReplicas
    tags: tags
  }
}

// Only in the hostname stage, after web has the hostname. In the live stage it exists
// and is left alone (incremental mode keeps it).
module serverCertificate 'modules/managed-certificate.bicep' = if (deployApps && serverDomainSet && serverDomainStage == 'hostname') {
  name: 'server-certificate'
  dependsOn: [
    apps
  ]
  params: {
    location: location
    environmentName: containerEnvironmentName
    certificateName: serverCertificateName
    hostName: serverHost
    tags: tags
  }
}

output keyVaultName string = keyVault.outputs.vaultName
output postgresServerName string = postgres.outputs.serverName
output postgresFqdn string = postgres.outputs.fqdn
output postgresAdminLogin string = postgresAdminLogin
output databaseName string = postgres.outputs.databaseName
output storageAccountName string = storage.outputs.accountName
output backupVaultName string = backup.outputs.vaultName
output publicUrl string = effectivePublicUrl
output siteUrl string = effectiveSiteUrl
output webAppName string = webAppName
output workerAppName string = workerAppName
output migrateJobName string = migrateJobName
output notifierAppName string = notifierAppName
output notifierKeyUri string = keyVault.outputs.notifierKeyUri
@description('Whether the notifier is deployed and web has NOTIFICATIONS_ENABLED: deployNotifier with the key settings.')
output notificationsLive bool = notificationsLive
output siteHostname string = site.outputs.defaultHostname
output siteDeployClientId string = site.outputs.deployClientId
@description('The server\'s custom hostname (T068), whatever the stage. Empty: none configured.')
output serverHost string = serverHost
output serverDomainStage string = serverDomainSet ? serverDomainStage : 'off'
@description('Name of the managed certificate the hostname stage creates (Microsoft.App/managedEnvironments/managedCertificates).')
output serverCertificateName string = serverDomainSet ? serverCertificateName : ''
@description('The website\'s custom hostname (T108), whatever the stage. Empty: none configured.')
output siteHost string = siteHost
output siteDomainStage string = siteDomainSet ? siteDomainStage : 'off'
@description('The name servers the registrar must use for dnsZoneName.')
output dnsNameServers array = empty(dnsZoneName) ? [] : dnsZone!.properties.nameServers
