// ============================================================================
// Modulo: Azure OpenAI Service
// Provisiona Azure OpenAI com deployments de GPT-4o e text-embedding-3-small.
// ============================================================================

@description('Nome do recurso Azure OpenAI')
param openaiName string

@description('Localizacao do recurso')
param location string = resourceGroup().location

@description('Nome do deployment de chat')
param chatDeploymentName string = 'gpt-4o'

@description('Nome do deployment de embeddings')
param embeddingDeploymentName string = 'text-embedding-3-small'

@description('Capacidade (TPM x1000) do deployment de chat')
param chatDeploymentCapacity int = 10

@description('Capacidade (TPM x1000) do deployment de embeddings')
param embeddingDeploymentCapacity int = 10

// ---------- Azure OpenAI Account ----------
resource openai 'Microsoft.CognitiveServices/accounts@2024-10-01' = {
  name: openaiName
  location: location
  kind: 'OpenAI'
  sku: {
    name: 'S0'
  }
  properties: {
    publicNetworkAccess: 'Enabled'
    customSubDomainName: openaiName
  }
}

// ---------- Deployment: GPT-4o ----------
resource chatDeployment 'Microsoft.CognitiveServices/accounts/deployments@2024-10-01' = {
  parent: openai
  name: chatDeploymentName
  sku: {
    name: 'GlobalStandard'
    capacity: chatDeploymentCapacity
  }
  properties: {
    model: {
      format: 'OpenAI'
      name: 'gpt-4o'
      version: '2024-11-20'
    }
  }
}

// ---------- Deployment: text-embedding-3-small ----------
resource embeddingDeployment 'Microsoft.CognitiveServices/accounts/deployments@2024-10-01' = {
  parent: openai
  name: embeddingDeploymentName
  sku: {
    name: 'GlobalStandard'
    capacity: embeddingDeploymentCapacity
  }
  properties: {
    model: {
      format: 'OpenAI'
      name: 'text-embedding-3-small'
      version: '1'
    }
  }
  dependsOn: [chatDeployment]
}

// ---------- Outputs ----------
output openaiName string = openai.name
output openaiId string = openai.id
output endpoint string = openai.properties.endpoint
output chatDeploymentName string = chatDeployment.name
output embeddingDeploymentName string = embeddingDeployment.name
#disable-next-line outputs-should-not-contain-secrets
output apiKey string = openai.listKeys().key1
