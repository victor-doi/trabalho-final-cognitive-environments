// ============================================================================
// Main Bicep - Infraestrutura RAG sobre LGPD
// Trabalho Final: Servicos Cognitivos em Cloud
//
// Recursos provisionados:
//   - Resource Group
//   - Storage Account (Blob: documents, chunks)
//   - Azure OpenAI (GPT-4o + text-embedding-3-small)
//   - Azure AI Search (indice vetorial HNSW)
//   - Azure Function App (Python 3.11 / Consumption Y1)
//
// Deploy (subscription-scoped):
//   az deployment sub create \
//     --location eastus2 \
//     --template-file infra/main.bicep \
//     --parameters infra/parameters.json
// ============================================================================

targetScope = 'subscription'

@description('Prefixo para nomes dos recursos (ex: ragdemo)')
param prefix string = 'ragdemo'

@description('Localizacao dos recursos')
param location string = 'eastus2'

@description('Nome do Resource Group (criado automaticamente)')
param resourceGroupName string = '${prefix}-rg'

@description('SKU do AI Search: free, basic, standard')
@allowed(['free', 'basic', 'standard'])
param searchSku string = 'basic'

// ---------- Resource Group ----------
resource rg 'Microsoft.Resources/resourceGroups@2024-03-01' = {
  name: resourceGroupName
  location: location
}

// ---------- Sufixo unico (baseado no RG) ----------
var uniqueSuffix = uniqueString(rg.id)

// ---------- Nomes dos Recursos ----------
var storageAccountName = '${prefix}st${uniqueSuffix}'
var functionAppName    = '${prefix}-func-${uniqueSuffix}'
var openaiName         = '${prefix}-openai-${uniqueSuffix}'
var searchName         = '${prefix}-search-${uniqueSuffix}'

// ---------- Modulo: Storage Account ----------
module storage 'modules/storage.bicep' = {
  scope: rg
  name: 'storage-deployment'
  params: {
    storageAccountName: storageAccountName
    location: location
  }
}

// ---------- Modulo: Azure OpenAI ----------
module openai 'modules/openai.bicep' = {
  scope: rg
  name: 'openai-deployment'
  params: {
    openaiName: openaiName
    location: location
  }
}

// ---------- Modulo: Azure AI Search ----------
module aiSearch 'modules/ai-search.bicep' = {
  scope: rg
  name: 'ai-search-deployment'
  params: {
    searchName: searchName
    location: location
    sku: searchSku
  }
}

// ---------- Modulo: Function App ----------
module functions 'modules/functions.bicep' = {
  scope: rg
  name: 'functions-deployment'
  params: {
    functionAppName: functionAppName
    location: location
    storageConnectionString: storage.outputs.connectionString
    additionalAppSettings: [
      // Azure OpenAI
      { name: 'AZURE_OPENAI_ENDPOINT',             value: openai.outputs.endpoint             }
      { name: 'AZURE_OPENAI_KEY',                  value: openai.outputs.apiKey               }
      { name: 'AZURE_OPENAI_API_VERSION',          value: '2024-10-21'                        }
      { name: 'AZURE_OPENAI_CHAT_DEPLOYMENT',      value: openai.outputs.chatDeploymentName   }
      { name: 'AZURE_OPENAI_EMBEDDING_DEPLOYMENT', value: openai.outputs.embeddingDeploymentName }
      // Azure AI Search
      { name: 'AZURE_SEARCH_ENDPOINT',             value: aiSearch.outputs.endpoint           }
      { name: 'AZURE_SEARCH_KEY',                  value: aiSearch.outputs.adminKey           }
      { name: 'AZURE_SEARCH_INDEX_NAME',           value: 'lgpd-index'                        }
      // RAG Config
      { name: 'RAG_TOP_N',                         value: '5'                                 }
    ]
  }
}

// ---------- Outputs ----------
output resourceGroupName string = rg.name
output storageAccountName string = storage.outputs.storageAccountName
output functionAppName string = functions.outputs.functionAppName
output functionAppUrl string = 'https://${functions.outputs.defaultHostName}'
output openaiEndpoint string = openai.outputs.endpoint
output searchEndpoint string = aiSearch.outputs.endpoint

// Outputs sensiveis — nao commitar os valores retornados
#disable-next-line outputs-should-not-contain-secrets
output openaiKey string = openai.outputs.apiKey
#disable-next-line outputs-should-not-contain-secrets
output searchKey string = aiSearch.outputs.adminKey
#disable-next-line outputs-should-not-contain-secrets
output storageConnectionString string = storage.outputs.connectionString
