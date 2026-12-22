// ACA's free managed certificate for the server's custom hostname (T068, D15 "TLS and
// domain"), validated through the CNAME. The hostname must already be on the app
// (bindingType Disabled) when this is created, so main.bicep deploys it after the apps
// in the `hostname` stage only. It renews itself while the CNAME points at the app.

param location string
param environmentName string
param certificateName string
param hostName string
param tags object

resource environment 'Microsoft.App/managedEnvironments@2024-03-01' existing = {
  name: environmentName
}

resource certificate 'Microsoft.App/managedEnvironments/managedCertificates@2024-03-01' = {
  parent: environment
  name: certificateName
  location: location
  tags: tags
  properties: {
    subjectName: hostName
    domainControlValidation: 'CNAME'
  }
}

output id string = certificate.id
