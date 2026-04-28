// ============================================================================
// Modulo: Storage Account (Blob)
// Provisiona Storage Account com containers necessarios para a aplicacao RAG.
// ============================================================================

@description('Nome do Storage Account (3-24 chars, lowercase, sem hifens)')
param storageAccountName string

@description('Localizacao do recurso')
param location string = resourceGroup().location

// ---------- Storage Account ----------
resource storageAccount 'Microsoft.Storage/storageAccounts@2023-05-01' = {
  name: storageAccountName
  location: location
  kind: 'StorageV2'
  sku: {
    name: 'Standard_LRS'
  }
  properties: {
    accessTier: 'Hot'
    supportsHttpsTrafficOnly: true
    minimumTlsVersion: 'TLS1_2'
  }
}

// ---------- Blob Service + Containers ----------
resource blobService 'Microsoft.Storage/storageAccounts/blobServices@2023-05-01' = {
  parent: storageAccount
  name: 'default'
}

var containerNames = [
  'documents'   // Upload dos documentos originais (PDF, TXT, DOCX)
  'chunks'      // Chunks JSON gerados pelo pipeline de ingestao
]

resource containers 'Microsoft.Storage/storageAccounts/blobServices/containers@2023-05-01' = [
  for name in containerNames: {
    parent: blobService
    name: name
    properties: {
      publicAccess: 'None'
    }
  }
]

// ---------- Outputs ----------
output storageAccountName string = storageAccount.name
output storageAccountId string = storageAccount.id
output connectionString string = 'DefaultEndpointsProtocol=https;AccountName=${storageAccount.name};AccountKey=${storageAccount.listKeys().keys[0].value};EndpointSuffix=core.windows.net'
output blobEndpoint string = storageAccount.properties.primaryEndpoints.blob
