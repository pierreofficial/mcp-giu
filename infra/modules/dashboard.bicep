// The owner's dashboard (T142, operations.md#owner-dashboard): one shared Azure Monitor
// Workbook that reads the existing Log Analytics workspace and the platform's free
// metrics. A workbook costs nothing and collects nothing. It shows totals only: the
// queries are in dashboard/*.kql, and none may return a user, a chat, a connection, a
// client or an IP.
//
// Edit it here, not in the portal: the next Infra run overwrites portal changes.

param location string

@description('Log Analytics workspace whose console, system and Usage tables the queries read.')
param workspaceId string

@description('The title the owner looks for in the portal.')
param displayName string

@description('Container app resource IDs for the health charts: web, worker and, while it runs, the notifier.')
param containerAppIds string[]

@description('The web container app, whose failed health checks the status table counts.')
param webAppName string

param postgresServerId string

@description('The workspace\'s daily cap in MB (dailyQuotaGb in environment.bicep), named in the log data chart.')
param dailyCapMb int = 150

param tags object

var day = 86400000
var containerApps = 'microsoft.app/containerapps'
var postgresServers = 'microsoft.dbforpostgresql/flexibleservers'

// Item builders. `window` 0 follows the time range picker; anything else is fixed.
func textItem(name string, markdown string) object => {
  type: 1
  content: { json: markdown }
  name: name
}

func queryItem(name string, workspaceId string, window int, width string, settings object) object => {
  type: 3
  content: union(
    {
      version: 'KqlItem/1.0'
      size: 0
      queryType: 0
      resourceType: 'microsoft.operationalinsights/workspaces'
      crossComponentResources: [workspaceId]
      timeContext: { durationMs: window }
    },
    window == 0 ? { timeContextFromParameter: 'TimeRange' } : {},
    settings
  )
  customWidth: width
  name: name
}

func metricItem(name string, title string, type string, resourceIds string[], metrics object[]) object => {
  type: 10
  content: {
    chartId: 'workbook${guid(name)}'
    version: 'MetricsItem/2.0'
    size: 0
    chartType: 2
    resourceType: type
    metricScope: 0
    resourceIds: resourceIds
    timeContext: { durationMs: 0 }
    timeContextFromParameter: 'TimeRange'
    metrics: metrics
    title: title
    gridSettings: { rowLimit: 10000 }
  }
  customWidth: '50'
  name: name
}

// aggregation: 1 total, 3 maximum, 4 average.
func metric(type string, category string, name string, aggregation int) object => {
  namespace: type
  metric: '${type}-${category}-${name}'
  aggregation: aggregation
  splitBy: null
}

var numberTiles = {
  visualization: 'tiles'
  size: 4
  tileSettings: {
    titleContent: { columnMatch: 'Title', formatter: 1 }
    leftContent: {
      columnMatch: 'Value'
      formatter: 12
      formatOptions: { palette: 'auto' }
      numberFormat: { unit: 17, options: { style: 'decimal', maximumFractionDigits: 0 } }
    }
    subtitleContent: { columnMatch: 'Note', formatter: 1 }
    showBorder: true
    sortCriteriaField: 'Order'
    sortOrderField: 1
  }
}

var statusColumn = {
  gridSettings: {
    formatters: [
      {
        columnMatch: 'Status'
        formatter: 18
        formatOptions: {
          thresholdsOptions: 'icons'
          thresholdsGrid: [
            { operator: '==', thresholdValue: 'OK', representation: 'success', text: '{0}{1}' }
            { operator: '==', thresholdValue: 'Problem', representation: '4', text: '{0}{1}' }
            { operator: 'Default', representation: 'unknown', text: '{0}{1}' }
          ]
        }
      }
    ]
  }
}

func seriesColors(colors object) object => {
  chartSettings: {
    seriesLabelSettings: map(items(colors), entry => { seriesName: entry.key, color: entry.value })
  }
}

var workbook = {
  version: 'Notebook/1.0'
  items: [
    textItem('intro', loadTextContent('dashboard/intro.md'))
    queryItem(
      'status',
      workspaceId,
      day,
      '100',
      union(
        {
          title: 'Is everything working?'
          query: replace(loadTextContent('dashboard/status.kql'), '{web_app}', webAppName)
          visualization: 'table'
          size: 4
        },
        statusColumn
      )
    )
    queryItem(
      'students-now',
      workspaceId,
      day,
      '100',
      union(numberTiles, {
        title: 'Students now'
        query: loadTextContent('dashboard/students-now.kql')
        noDataMessage: 'No count in the last hour. The worker counts every 10 minutes: check the Worker and Database rows above.'
      })
    )
    queryItem(
      'last-24-hours',
      workspaceId,
      day,
      '100',
      union(numberTiles, {
        title: 'Last 24 hours'
        query: loadTextContent('dashboard/last-24-hours.kql')
      })
    )
    textItem('numbers-note', loadTextContent('dashboard/numbers-note.md'))
    {
      type: 9
      content: {
        version: 'KqlParameterItem/1.0'
        parameters: [
          {
            id: guid('dashboard-time-range')
            version: 'KqlParameterItem/1.0'
            name: 'TimeRange'
            label: 'Time range for everything below'
            type: 4
            isRequired: true
            value: { durationMs: 7 * day }
            typeSettings: {
              selectableValues: map([1, 3, 7, 14, 30], days => { durationMs: days * day })
              allowCustom: true
            }
          }
        ]
        style: 'pills'
        queryType: 0
        resourceType: 'microsoft.operationalinsights/workspaces'
      }
      name: 'time-range'
    }
    queryItem('students-trend', workspaceId, 0, '100', {
      title: 'Students over time'
      query: loadTextContent('dashboard/students-trend.kql')
      visualization: 'linechart'
      noDataMessage: 'No counts in this time range.'
    })

    textItem(
      'tools-heading',
      '## Tools\nEvery question an AI app asks the server is one tool call. **Not completed** is a clear answer such as "wrong password" or "the CMS is down". **Cancelled** means the AI app left before the answer. **Crashed** is a bug.'
    )
    queryItem(
      'tool-calls',
      workspaceId,
      0,
      '50',
      union(
        {
          title: 'Tool calls over time'
          query: loadTextContent('dashboard/tool-calls.kql')
          visualization: 'barchart'
          noDataMessage: 'No tool calls in this time range.'
        },
        seriesColors({ Worked: 'green', 'Not completed': 'orange', Cancelled: 'gray', Crashed: 'redBright' })
      )
    )
    queryItem('tool-results', workspaceId, 0, '50', {
      title: 'How tool calls ended'
      query: loadTextContent('dashboard/tool-results.kql')
      visualization: 'table'
      noDataMessage: 'No tool calls in this time range.'
    })
    queryItem('tools', workspaceId, 0, '50', {
      title: 'Most used tools and their speed'
      query: loadTextContent('dashboard/tools.kql')
      visualization: 'table'
      noDataMessage: 'No tool calls in this time range.'
    })
    queryItem('crashes', workspaceId, 0, '50', {
      title: 'Crashes'
      query: loadTextContent('dashboard/crashes.kql')
      visualization: 'table'
      noDataMessage: 'No crashes in this time range.'
      noDataMessageStyle: 3
    })
    textItem(
      'tools-note',
      'Half of the calls were faster than the **usual time** (p50). 95 of 100 were faster than the **slow time** (p95); with only a few calls it is just the slowest one. A time can include up to about 15 seconds of waiting for the limit on one student\'s requests, so a slow tool does not always mean a slow CMS or portal.'
    )

    textItem(
      'sign-ins-heading',
      '## Sign-ins\nTries on the connect page. One student can try many times, so these are not numbers of students.'
    )
    queryItem(
      'sign-ins',
      workspaceId,
      0,
      '50',
      union(
        {
          title: 'Sign-ins over time'
          query: loadTextContent('dashboard/sign-ins.kql')
          visualization: 'barchart'
          noDataMessage: 'No sign-ins in this time range.'
        },
        seriesColors({
          Succeeded: 'green'
          'Wrong password': 'orange'
          'Rate limited': 'redBright'
          'CMS not available': 'gray'
        })
      )
    )
    queryItem('sign-in-totals', workspaceId, 0, '50', {
      title: 'Sign-ins in total'
      query: loadTextContent('dashboard/sign-in-totals.kql')
      visualization: 'table'
    })

    textItem(
      'notifications-heading',
      '## Telegram notifications\n**Checks** are how often the bot looked for news. **Not delivered** are messages it gave up on, for example because the student blocked the bot.'
    )
    queryItem(
      'notifications-over-time',
      workspaceId,
      0,
      '50',
      union(
        {
          title: 'Notifications over time'
          query: loadTextContent('dashboard/notifications-over-time.kql')
          visualization: 'barchart'
          noDataMessage: 'No notifications in this time range.'
        },
        seriesColors({ Sent: 'green', 'Not delivered': 'redBright' })
      )
    )
    queryItem('notifications', workspaceId, 0, '50', {
      title: 'Notifications by kind'
      query: loadTextContent('dashboard/notifications.kql')
      visualization: 'table'
      noDataMessage: 'No checks or notifications in this time range.'
    })

    textItem(
      'servers-heading',
      '## Servers and database\nEach line is one part: web, worker or notifier (the bot). CPU and memory are a percentage of what the part may use; look into it if one stays above 80%.'
    )
    metricItem('replicas', 'Copies running (should be 1 or more)', containerApps, containerAppIds, [
      metric(containerApps, 'Basic', 'Replicas', 3)
    ])
    metricItem('restarts', 'Restarts (should stay flat)', containerApps, containerAppIds, [
      metric(containerApps, 'Basic', 'RestartCount', 3)
    ])
    metricItem('app-cpu', 'CPU used, %', containerApps, containerAppIds, [
      metric(containerApps, 'Basic', 'CpuPercentage', 4)
    ])
    metricItem('app-memory', 'Memory used, %', containerApps, containerAppIds, [
      metric(containerApps, 'Basic', 'MemoryPercentage', 4)
    ])
    metricItem('database-load', 'Database: CPU and storage used, %', postgresServers, [postgresServerId], [
      metric(postgresServers, 'Saturation', 'cpu_percent', 4)
      metric(postgresServers, 'Saturation', 'storage_percent', 4)
    ])
    metricItem('database-up', 'Database: running (1 = yes) and open connections', postgresServers, [postgresServerId], [
      metric(postgresServers, 'Availability', 'is_db_alive', 3)
      metric(postgresServers, 'Traffic', 'active_connections', 4)
    ])

    textItem(
      'alerts-heading',
      '## Alerts and errors\nAlerts also reach you by email and the Azure app. `notify_poll_conflict` is **normal for a few minutes after every update of the bot**, because the old and new copies run together. Act only if it goes on for 15 minutes.'
    )
    queryItem('alerts', workspaceId, 0, '100', {
      title: 'Latest alerts'
      query: loadTextContent('dashboard/alerts.kql')
      visualization: 'table'
      noDataMessage: 'No alerts in this time range.'
      noDataMessageStyle: 3
    })
    queryItem('problems', workspaceId, 0, '50', {
      title: 'Warnings and errors in the logs'
      query: loadTextContent('dashboard/problems.kql')
      visualization: 'table'
      noDataMessage: 'No warnings or errors in this time range.'
      noDataMessageStyle: 3
    })
    queryItem('log-volume', workspaceId, 14 * day, '50', {
      title: 'Log data per day, last 14 days (limit: ${dailyCapMb} MB a day)'
      query: loadTextContent('dashboard/log-volume.kql')
      visualization: 'barchart'
    })
  ]
  fallbackResourceIds: [workspaceId]
  '$schema': 'https://github.com/Microsoft/Application-Insights-Workbooks/blob/master/schema/workbook.json'
}

resource dashboard 'Microsoft.Insights/workbooks@2023-06-01' = {
  // A workbook's name must be a GUID; this one stays the same on every run.
  name: guid(resourceGroup().id, 'owner-dashboard')
  location: location
  // The portal shows this tag next to the GUID in lists of resources.
  tags: union(tags, { 'hidden-title': displayName })
  kind: 'shared'
  properties: {
    displayName: displayName
    description: 'How the service is doing, in totals only. Edit in infra/modules/dashboard.bicep.'
    category: 'workbook'
    sourceId: workspaceId
    version: '1.0'
    serializedData: string(workbook)
  }
}

output id string = dashboard.id
