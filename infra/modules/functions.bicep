// ============================================================================
// Modulo: Azure Functions (Consumption Plan Y1 + Function App Python 3.11)
// ============================================================================

@description('Nome do Function App')
param functionAppName string

@description('Localizacao do recurso')
param location string = resourceGroup().location

@description('Connection string do Storage Account')
@secure()
param storageConnectionString string

@description('Configuracoes adicionais do app (array de {name, value})')
param additionalAppSettings array = []

// ---------- App Service Plan (Consumption Y1) ----------
resource hostingPlan 'Microsoft.Web/serverfarms@2023-12-01' = {
  name: '${functionAppName}-plan'
  location: location
  kind: 'functionapp'
  sku: {
    name: 'Y1'
    tier: 'Dynamic'
  }
  properties: {
    reserved: true // Obrigatorio para Linux/Python
  }
}

// ---------- Function App ----------
var baseAppSettings = [
  { name: 'FUNCTIONS_WORKER_RUNTIME',               value: 'python'                  }
  { name: 'FUNCTIONS_EXTENSION_VERSION',            value: '~4'                      }
  { name: 'AzureWebJobsStorage',                    value: storageConnectionString   }
  { name: 'AzureWebJobsFeatureFlags',               value: 'EnableWorkerIndexing'    }
  { name: 'WEBSITE_CONTENTAZUREFILECONNECTIONSTRING', value: storageConnectionString }
  { name: 'WEBSITE_CONTENTSHARE',                   value: toLower(functionAppName)  }
]

resource functionApp 'Microsoft.Web/sites@2023-12-01' = {
  name: functionAppName
  location: location
  kind: 'functionapp,linux'
  properties: {
    serverFarmId: hostingPlan.id
    httpsOnly: true
    siteConfig: {
      linuxFxVersion: 'PYTHON|3.11'
      pythonVersion: '3.11'
      appSettings: concat(baseAppSettings, additionalAppSettings)
      ftpsState: 'Disabled'
      minTlsVersion: '1.2'
    }
  }
}

// ---------- Outputs ----------
output functionAppName string = functionApp.name
output functionAppId string = functionApp.id
output defaultHostName string = functionApp.properties.defaultHostName
