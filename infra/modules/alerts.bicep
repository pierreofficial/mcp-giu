// The one log alert and its action group (operations.md "Wiring the channels at
// deploy time"): any console line whose event is "alert", every 5 minutes, firing on
// one result or more, by email. Telegram, SMS and WhatsApp relays are added later.
// Also a metric alert on the size of the shared file cache, which is never evicted.

param location string
param workspaceId string
param actionGroupName string
param alertRuleName string
param alertEmail string
param fileServicesId string
param fileShareAlertGiB int
param tags object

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
