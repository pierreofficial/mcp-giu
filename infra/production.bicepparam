// Production: resource group rg-unimcp-prod, Switzerland North (D15 "Region", T064).
// The owner chose on 2026-12-21 to deploy production directly, without a separate
// staging environment. A staging file can be added later with environmentName 'stg'.
using 'main.bicep'

param environmentName = 'prod'
// Moved from germanywestcentral, then francecentral, on 2026-12-21: the owner's
// subscription couldn't create Postgres Flexible Server B1ms in either (D15 "Region").
// Must match the resource group's location.
param location = 'switzerlandnorth'

// Postgres B1ms is only created with an explicit zone here (SkuNotAvailable without
// one, 2026-12-21; D15 "Region").
param postgresAvailabilityZone = '1'

// The server is psql-unimcp-prod-<suffix>-r3. On 2026-12-21, Azure refused B1ms
// (SkuNotAvailable) for psql-unimcp-prod-kdjza and psql-unimcp-prod-kdjza-r2 every time
// (7 of 7, through foundation and with the postgres module alone, with the same
// parameters, password and zone), while -r3, -r4, -r5 and random test names succeeded
// with the same request (D15 "Region"). The owner created -r3 with the postgres module
// and the Key Vault password. Change it only when no Postgres server of this template
// exists: a new value means a new, empty server.
param postgresServerNameRevision = 'r3'

// The deploy workflow and the bootstrap script pass the image tag (commit SHA).
param imageTag = readEnvironmentVariable('IMAGE_TAG', '')

// Empty: the free *.azurecontainerapps.io address until serverDomainStage is live,
// which makes PUBLIC_URL https://connect.giu.unimcp.online and ignores this (T068).
param publicUrl = ''

// The project's domain, bought by the owner on 2026-12-22, its DNS in Azure DNS (T068).
// It is generic, one subdomain per university (owner, 2026-12-22): for GIU the server
// is connect.giu.unimcp.online and the website giu.unimcp.online (T108).
param dnsZoneName = 'unimcp.online'
param serverHostLabel = 'connect.giu'
// off, dns, hostname, live: one stage per Infra run (infra/README.md "Custom domain").
// live switches PUBLIC_URL, the OAuth issuer, so the owner re-adds his connector.
param serverDomainStage = 'live'
// The website's host in the zone (T108): giu.unimcp.online; the bare domain redirects to
// it. off, subdomain, apex: one stage per Infra run (infra/README.md "Website domain").
// apex needs the bare domain added by hand first and its token below.
param siteHostLabel = 'giu'
param siteDomainStage = 'apex'
// From az staticwebapp hostname show --hostname unimcp.online (added by hand on
// 2026-12-23). Public in DNS, not a secret.
param siteApexValidationToken = '_a4o2wo4vfjyk49laj40lbljngohc8pz'
// The bare domain's other TXT @ values (T131), next to the token above. Google Search
// Console's Domain verification for unimcp.online (owner, 2026-12-23). Public in DNS.
param apexTxtValues = [
  'google-site-verification=371rZZiIt1x2VjAJTFDrPcGfYIqMyfztBrJLdMhbT7A'
]

// The website the sign-in pages link to and / and /privacy redirect to (T107), on its
// domain since T108 (the Static Web App's default address before).
param siteUrl = 'https://giu.unimcp.online'

param alertEmail = readEnvironmentVariable('ALERT_EMAIL', '')
// Alerts also go to the Azure mobile app as a push (free; T069). ALERT_EMAIL is the
// owner's Azure sign-in, checked 2026-12-23. The owner installs the app and signs in.
param alertPush = true
param ownerPrincipalId = readEnvironmentVariable('OWNER_PRINCIPAL_ID', '')

// Only when the server is created (scripts/azure-bootstrap.sh); never committed.
param postgresAdminPassword = readEnvironmentVariable('POSTGRES_ADMIN_PASSWORD', '')

param webMinReplicas = 1
param webMaxReplicas = 1

// Owner decision 2026-12-21: the worker stays on, so queued file jobs start at once
// and the hourly retention sweep runs. Scaling to zero would need a wake-up rule.
param workerMinReplicas = 1
param workerMaxReplicas = 1

// The notifications bot (T112). Its token is the Key Vault secret telegram-bot-token,
// stored by hand; never here.
param telegramBotUsername = 'mcpuni_bot'

// The notifier (D18, T124) stays off until its secrets exist (set
// notifierSecretsReady), then deployNotifier with the key settings below runs it and
// turns notifications on in web (T117). The identity, the key notifier-vault-key and
// the key's role assignment exist already (infra/README.md "Notifier"). The owner ran
// `scripts/azure-bootstrap.sh secrets` with all four notifier secrets on 2026-12-22.
param notifierSecretsReady = true
param deployNotifier = true
// The public part of notifier-vault-key and its version, from
// `scripts/azure-bootstrap.sh notifier-key` (T114), read by the owner on 2026-12-22.
// Not secrets. Empty: nothing runs. After rotating the key, run notifier-key again.
param notifierPublicKey = 'MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEAsFcPu1ESPd0ReFUIDTKJHRa+FC8GIgvSCZgpUIxosJYibYE1gGBo7Aw6fhFTCg8StM1ahvqKv0+2KcctdPfiNZtViEnhHbm71Bf0Ljf1E1ke0c1e+qMuPPuG5O6GZNKMKmxKKmrA2rqcJCI6d7K62u15GVDyABRRm1U3OJYxu2uL9PZgT7Z2BNCSGesQFaeg3XWmTpbimkHfBlhgkj0/Eg0nR7j8frz+FVjuVWbuGIK56eClojErj8Xl1mL9q+SefMvXX6ds5QCvEmRXxZFCxXYENWoAt4OKyrPJUC2RLHrt9gAdiSMrqHin3oIqp2nOSEdL+Psd6TDwSp2/YlVRFQIDAQAB'
param notifierKeyVersion = '92163b6b345047a2a0ea0160e20e18c3'
param notifierMinReplicas = 1
param notifierMaxReplicas = 1

param cmsGlobalRps = 5
param portalGlobalRps = 5

param fileShareQuotaGiB = 100
param fileShareAlertGiB = 50
