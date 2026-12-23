// The one log alert and its action group (operations.md "Wiring the channels at
// deploy time"): any console line whose event is "alert", every 5 minutes, firing on
// one result or more, by email and, with alertPush, by Azure mobile app push to the
// same account (free). Telegram (T128), SMS and WhatsApp relays are added later.
// Also a metric alert on the size of the shared file cache, which is never evicted.
//
// While the notifier runs (notifierAlerts, main.bicep's notificationsLive) four more
// log alerts watch it (T126, operations.md#notifier-alerts): notifier down, its
// background budget at the cap for an hour, an unwrap on notifier-vault-key by
// anyone else or refused, and more unwraps than its rounds explain. The queries are
// in notifier-alerts/*.kql, which tests/integration/test_notifier_alert_queries.py
// runs against sample lines. The notifier's own events (webhook set, 409, 429s,
// auth stops, unwrap failures) reach the owner as "alert" lines through the rule
// above (src/giu_cms_mcp/alerts.py).

param location string
param workspaceId string
param actionGroupName string
param alertRuleName string
param alertEmail string

@description('Also push alerts to the Azure mobile app signed in as alertEmail (must be an Azure account).')
param alertPush bool = false

param fileServicesId string
param fileShareAlertGiB int
param tags object

@description('Create the notifier\'s alert rules (T126). Off until the notifier runs.')
param notifierAlerts bool = false

@description('Name prefix of the notifier\'s alert rules.')
param notifierAlertRuleName string = ''

@description('The notifier container app, whose console lines the rules read.')
param notifierAppName string = ''

@description('Object ID of the notifier identity, the only expected caller of unwrap on notifier-vault-key.')
param notifierPrincipalId string = ''

resource actionGroup 'Microsoft.Insights/actionGroups@2023-01-01' = {
  name: actionGroupName
  location: 'global'
  tags: tags
  properties: {
    groupShortName: 'unimcp'
    enabled: true
    emailReceivers: [
      {
        name: 'owner'
        emailAddress: alertEmail
        useCommonAlertSchema: true
      }
    ]
    azureAppPushReceivers: alertPush
      ? [
          {
            name: 'owner-app'
            emailAddress: alertEmail
          }
        ]
      : []
  }
}

resource alertRule 'Microsoft.Insights/scheduledQueryRules@2023-03-15-preview' = {
  name: alertRuleName
  location: location
  tags: tags
  properties: {
    displayName: 'unimcp alert log line'
    description: 'A process wrote an "alert" log line (operations.md#alerts).'
    severity: 1
    enabled: true
    scopes: [
      workspaceId
    ]
    evaluationFrequency: 'PT5M'
    windowSize: 'PT5M'
    criteria: {
      allOf: [
        {
          query: '''
ContainerAppConsoleLogs_CL
| where Log_s has '"event": "alert"'
| extend entry = parse_json(Log_s)
| where entry.event == "alert"
| project TimeGenerated, ContainerAppName_s, rule = tostring(entry.rule), count_ = toint(entry["count"]), entry
'''
          timeAggregation: 'Count'
          operator: 'GreaterThanOrEqual'
          threshold: 1
          failingPeriods: {
            numberOfEvaluationPeriods: 1
            minFailingPeriodsToAlert: 1
          }
        }
      ]
    }
    autoMitigate: false
    // ContainerAppConsoleLogs_CL only exists once the environment has sent its first
    // log line, so validating the query would fail on a brand-new workspace.
    skipQueryValidation: true
    actions: {
      actionGroups: [
        actionGroup.id
      ]
    }
  }
}

// FileCapacity is reported about once an hour, in bytes.
resource fileShareAlert 'Microsoft.Insights/metricAlerts@2018-03-01' = {
  name: '${actionGroupName}-file-share-size'
  location: 'global'
  tags: tags
  properties: {
    description: 'The shared file cache uses more than ${fileShareAlertGiB} GiB (operations.md "File cache size").'
    severity: 3
    enabled: true
    scopes: [
      fileServicesId
    ]
    evaluationFrequency: 'PT1H'
    windowSize: 'PT6H'
    criteria: {
      'odata.type': 'Microsoft.Azure.Monitor.SingleResourceMultipleMetricCriteria'
      allOf: [
        {
          criterionType: 'StaticThresholdCriterion'
          name: 'file-capacity'
          metricNamespace: 'Microsoft.Storage/storageAccounts/fileServices'
          metricName: 'FileCapacity'
          operator: 'GreaterThan'
          threshold: fileShareAlertGiB * 1073741824
          timeAggregation: 'Average'
        }
      ]
    }
    autoMitigate: true
    actions: [
      {
        actionGroupId: actionGroup.id
      }
    ]
  }
}

// The notifier's rules (T126). autoMitigate on the two that describe a state (down,
// at the cap): one email when it starts and one when it ends, not one per check.
var notifierRules = [
  {
    name: 'down'
    displayName: 'unimcp notifier down'
    description: 'No notify_budget line from the notifier for 10 minutes (operations.md#notifier-alerts).'
    severity: 1
    evaluationFrequency: 'PT5M'
    windowSize: 'PT10M'
    autoMitigate: true
    query: loadTextContent('notifier-alerts/notifier-down.kql')
  }
  {
    name: 'budget-at-cap'
    displayName: 'unimcp notifier budget at its cap'
    description: 'The notifier\'s background budget was at its cap for an hour (operations.md#notifier-alerts).'
    severity: 3
    evaluationFrequency: 'PT15M'
    windowSize: 'PT1H'
    autoMitigate: true
    query: loadTextContent('notifier-alerts/budget-at-cap.kql')
  }
  {
    name: 'unwrap-by-other'
    displayName: 'unimcp notifier-vault-key unwrap by another identity or refused'
    description: 'Key Vault unwrapped or refused to unwrap with notifier-vault-key for a caller other than the notifier, or failed (operations.md#notifier-alerts).'
    severity: 0
    evaluationFrequency: 'PT5M'
    windowSize: 'PT5M'
    autoMitigate: false
    query: loadTextContent('notifier-alerts/unwrap-by-other.kql')
  }
  {
    name: 'unwraps-above-expected'
    displayName: 'unimcp notifier unwraps above the expected rate'
    description: 'More unwraps with notifier-vault-key in an hour than the notifier\'s rounds and re-wraps explain (operations.md#notifier-alerts).'
    severity: 1
    evaluationFrequency: 'PT15M'
    windowSize: 'PT1H'
    autoMitigate: false
    query: loadTextContent('notifier-alerts/unwraps-above-expected.kql')
  }
]

resource notifierRule 'Microsoft.Insights/scheduledQueryRules@2023-03-15-preview' = [
  for rule in notifierRules: if (notifierAlerts) {
    name: '${notifierAlertRuleName}-${rule.name}'
    location: location
    tags: tags
    properties: {
      displayName: rule.displayName
      description: rule.description
      severity: rule.severity
      enabled: true
      scopes: [
        workspaceId
      ]
      evaluationFrequency: rule.evaluationFrequency
      windowSize: rule.windowSize
      criteria: {
        allOf: [
          {
            query: replace(
              replace(rule.query, '{notifier_app}', notifierAppName),
              '{notifier_principal}',
              notifierPrincipalId
            )
            timeAggregation: 'Count'
            operator: 'GreaterThanOrEqual'
            threshold: 1
            failingPeriods: {
              numberOfEvaluationPeriods: 1
              minFailingPeriodsToAlert: 1
            }
          }
        ]
      }
      autoMitigate: rule.autoMitigate
      // As above: the tables appear only with their first line.
      skipQueryValidation: true
      actions: {
        actionGroups: [
          actionGroup.id
        ]
      }
    }
  }
]
