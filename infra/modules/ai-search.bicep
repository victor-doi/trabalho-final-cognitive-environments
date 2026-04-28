// ============================================================================
// Modulo: Azure AI Search
// Provisiona Azure AI Search no tier Basic (recomendado para vetores HNSW).
//
// Nota: O tier Free nao suporta busca vetorial em todas as regioes.
// Para producao use Basic ou Standard. Para demo/desenvolvimento, Free pode
// funcionar dependendo da regiao (eastus2 suporta vetores no Free).
// ============================================================================

@description('Nome do servico AI Search')
param searchName string

@description('Localizacao do recurso')
param location string = resourceGroup().location

@description('SKU do AI Search: free, basic, standard')
@allowed(['free', 'basic', 'standard'])
param sku string = 'basic'

// ---------- AI Search Service ----------
resource searchService 'Microsoft.Search/searchServices@2024-03-01-preview' = {
  name: searchName
  location: location
  sku: {
    name: sku
  }
  properties: {
    replicaCount: 1
    partitionCount: 1
    hostingMode: 'default'
    publicNetworkAccess: 'enabled'
    semanticSearch: 'disabled'
  }
}

// ---------- Outputs ----------
output searchName string = searchService.name
output searchId string = searchService.id
output endpoint string = 'https://${searchService.name}.search.windows.net'
#disable-next-line outputs-should-not-contain-secrets
output adminKey string = searchService.listAdminKeys().primaryKey
