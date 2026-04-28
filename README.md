# RAG sobre LGPD — Assistente de Protecao de Dados

**Trabalho Final — Disciplina: Servicos Cognitivos em Cloud**

Sistema de Retrieval-Augmented Generation (RAG) para consultas inteligentes sobre a
**Lei Geral de Protecao de Dados Pessoais (LGPD — Lei 13.709/2018)**, construido
sobre Azure Functions, Azure OpenAI e Azure AI Search.

> **Video de Demonstracao:** [link_do_video_aqui] _(3 consultas ao endpoint em producao)_

---

## Sumario

- [Visao Geral](#visao-geral)
- [Arquitetura](#arquitetura)
- [Pre-requisitos](#pre-requisitos)
- [Como Executar Localmente](#como-executar-localmente)
- [Como Fazer o Deploy](#como-fazer-o-deploy)
- [Exemplos de Uso](#exemplos-de-uso)
- [Decisoes Tecnicas](#decisoes-tecnicas)
- [Estrutura do Projeto](#estrutura-do-projeto)
- [Pontuacao](#pontuacao)

---

## Visao Geral

Este projeto implementa um assistente juridico inteligente capaz de responder
perguntas sobre a LGPD com base em trechos relevantes do texto legal. O sistema:

1. **Ingere** documentos (PDF ou TXT) aplicando chunking semantico via GPT-4o
2. **Indexa** os chunks com vetores de embeddings no Azure AI Search
3. **Responde** perguntas usando busca hibrida (vetorial + BM25) + geracao via GPT-4o
4. **Cita** os trechos legais utilizados como base para cada resposta

**Dominio escolhido:** Legislacao de protecao de dados (LGPD) — relevante para
qualquer empresa brasileira que processe dados pessoais.

---

## Arquitetura

```
+-------------+   POST /api/query    +-------------------------------+
|   Cliente   |-------------------->|   Azure Function App          |
| (curl /     |                     |   (Python 3.11, Linux Y1)     |
|  Postman)   |<--------------------|                               |
+-------------+   resposta + fontes |  +--------+  +-----------+  |
                                    |  |/ingest |  |/query     |  |
                                    |  |/chunks |  |/health    |  |
                                    |  +--------+  +-----------+  |
                                    +----------+----+--------------+
                                               |    |
                    +--------------------------+    +-------------------+
                    |                                                   |
                    v                                                   v
       +-------------------+                             +--------------------+
       |   Azure OpenAI    |                             |  Azure AI Search   |
       |  - GPT-4o (chat)  |                             |  Indice vetorial   |
       |  - text-embedding |                             |  HNSW (1536 dims)  |
       |    -3-small       |                             |  Busca hibrida     |
       +-------------------+                             +--------------------+

       +-------------------------------+
       |   Azure Blob Storage          |
       |   container: documents (PDF)  |
       |   container: chunks   (JSON)  |
       +-------------------------------+
```

### Pipeline de Ingestao (POST /api/ingest)

```
Blob Storage (PDF/TXT)
        |
        v
Extracao de Texto (PyMuPDF / UTF-8)
        |
        v
Chunking Semantico via GPT-4o
  Estrategia: por unidade legal (artigo/secao)
  Tamanho alvo: 200-700 tokens por chunk
        |
        v
Geracao de Embeddings (text-embedding-3-small, 1536 dims)
  Batches de 16 textos por chamada
        |
        v
Indexacao no Azure AI Search
  Schema: id, chunk_id, title, content, source_document,
          page_ref, section, ingested_at, content_vector
```

### Pipeline de Consulta RAG (POST /api/query)

```
Pergunta do usuario
        |
        v
Embedding da pergunta (text-embedding-3-small)
        |
        v
Busca Hibrida no AI Search (vetor HNSW + BM25, top-5)
        |
        v
Montagem do contexto (chunks ordenados por score)
        |
        v
Geracao da resposta via GPT-4o
  Prompt: responder apenas com base nos chunks fornecidos
  Format: JSON estruturado com answer, confidence, sources
        |
        v
Resposta estruturada ao cliente
```

---

## Pre-requisitos

- Python 3.11+
- [Azure Functions Core Tools v4](https://learn.microsoft.com/azure/azure-functions/functions-run-local)
- [Azure CLI](https://docs.microsoft.com/cli/azure/install-azure-cli)
- Conta Azure com acesso a:
  - Azure OpenAI (gpt-4o + text-embedding-3-small)
  - Azure AI Search
  - Azure Storage Account

---

## Como Executar Localmente

### 1. Clonar o repositorio e criar ambiente virtual

```bash
git clone https://github.com/SEU_USUARIO/rag-lgpd-azure.git
cd rag-lgpd-azure
python -m venv .venv
source .venv/bin/activate        # Linux/Mac
# .venv\Scripts\activate         # Windows
pip install -r requirements.txt
```

### 2. Configurar variaveis de ambiente

```bash
cp local.settings.json.example local.settings.json
# Edite local.settings.json com suas credenciais Azure
```

Variaveis obrigatorias:

| Variavel | Descricao |
|---|---|
| `AzureWebJobsStorage` | Connection string do Storage Account |
| `AZURE_OPENAI_ENDPOINT` | Endpoint do Azure OpenAI |
| `AZURE_OPENAI_KEY` | API Key do Azure OpenAI |
| `AZURE_OPENAI_CHAT_DEPLOYMENT` | Nome do deployment GPT-4o |
| `AZURE_OPENAI_EMBEDDING_DEPLOYMENT` | Nome do deployment de embeddings |
| `AZURE_SEARCH_ENDPOINT` | Endpoint do Azure AI Search |
| `AZURE_SEARCH_KEY` | Admin Key do Azure AI Search |
| `AZURE_SEARCH_INDEX_NAME` | Nome do indice (default: lgpd-index) |

### 3. Iniciar a Function App localmente

```bash
func start
```

A API estara disponivel em `http://localhost:7071`.

### 4. Fazer upload do documento de amostra e ingerir

```bash
# Upload do documento para o Blob Storage
az storage blob upload \
  --connection-string "<SUA_CONNECTION_STRING>" \
  --container-name documents \
  --name lgpd_resumo.txt \
  --file docs/lgpd_resumo.txt

# Disparar a ingestao via HTTP
curl -X POST http://localhost:7071/api/ingest \
  -H "Content-Type: application/json" \
  -d '{"container": "documents", "blob_name": "lgpd_resumo.txt"}'
```

Alternativa: ingestao direta sem Blob (util para testes rapidos):

```bash
curl -X POST http://localhost:7071/api/ingest/text \
  -H "Content-Type: application/json" \
  -d "{\"text\": \"$(cat docs/lgpd_resumo.txt)\", \"source_name\": \"lgpd_resumo.txt\"}"
```

---

## Como Fazer o Deploy

### Opcao A: Infraestrutura como Codigo (Bicep) + CLI

#### 1. Provisionar a infraestrutura

```bash
# Login no Azure
az login
az account set --subscription "<SEU_SUBSCRIPTION_ID>"

# Deploy dos recursos (cria Resource Group + todos os servicos)
az deployment sub create \
  --location eastus2 \
  --template-file infra/main.bicep \
  --parameters infra/parameters.json
```

O template cria automaticamente:
- Resource Group `ragdemo-rg`
- Storage Account (containers: documents, chunks)
- Azure OpenAI (GPT-4o + text-embedding-3-small)
- Azure AI Search (tier Basic, indice HNSW)
- Azure Function App (Python 3.11, Consumption Y1)
- Todas as App Settings configuradas com os endpoints/keys gerados

#### 2. Publicar o codigo da Function App

```bash
# Publicar (substitua pelo nome retornado no output do deploy)
func azure functionapp publish <NOME_DA_FUNCTION_APP>
```

#### 3. Verificar o deploy

```bash
# Health check
curl https://<NOME_DA_FUNCTION_APP>.azurewebsites.net/api/health
```

### Opcao B: Deploy via VS Code

1. Instale a extensao **Azure Functions** no VS Code
2. Clique em "Deploy to Function App..." no painel Azure
3. Selecione a Function App criada pelo Bicep

### Remocao dos recursos (apos gravar o video)

```bash
az group delete --name ragdemo-rg --yes --no-wait
```

---

## Exemplos de Uso

Todos os endpoints (exceto `/api/health`) requerem a function key no header
`x-functions-key` ou como parametro `?code=<KEY>` quando em producao.

### Exemplo 1: Quais sao os direitos do titular de dados?

**Requisicao:**
```bash
curl -X POST https://<APP>.azurewebsites.net/api/query?code=<KEY> \
  -H "Content-Type: application/json" \
  -d '{"question": "Quais sao os direitos do titular de dados pessoais?"}'
```

**Resposta esperada:**
```json
{
  "answer": "O titular dos dados pessoais possui os seguintes direitos garantidos pelo Art. 18 da LGPD: confirmacao da existencia de tratamento; acesso aos dados; correcao de dados incompletos ou inexatos; anonimizacao, bloqueio ou eliminacao de dados desnecessarios; portabilidade dos dados; eliminacao dos dados tratados com consentimento; informacao sobre compartilhamento; informacao sobre a possibilidade de negar consentimento; e revogacao do consentimento a qualquer momento.",
  "confidence": "high",
  "sources": [
    {
      "chunk": "Art. 18. O titular dos dados pessoais tem direito a obter do controlador...",
      "source": "lgpd_resumo.txt",
      "page_ref": "Art. 17-20",
      "section": "Capitulo IV - Dos Direitos do Titular",
      "score": 0.9521
    }
  ],
  "found_in_context": true,
  "chunks_found": 5
}
```

### Exemplo 2: Quais sao as multas previstas na LGPD?

**Requisicao:**
```bash
curl -X POST https://<APP>.azurewebsites.net/api/query?code=<KEY> \
  -H "Content-Type: application/json" \
  -d '{"question": "Quais sao as sancoes e multas previstas para violacoes da LGPD?"}'
```

**Resposta esperada:**
```json
{
  "answer": "As sancoes administrativas previstas no Art. 52 incluem: advertencia; multa de ate 2% do faturamento anual, limitada a R$ 50 milhoes por infracao; multa diaria; publicizacao da infracao; bloqueio ou eliminacao dos dados; e suspensao ou proibicao das atividades de tratamento.",
  "confidence": "high",
  "sources": [
    {
      "chunk": "Art. 52. Os agentes de tratamento de dados... ficam sujeitos as seguintes sancoes...",
      "source": "lgpd_resumo.txt",
      "page_ref": "Art. 52",
      "section": "Capitulo VIII - Da Fiscalizacao",
      "score": 0.9318
    }
  ],
  "found_in_context": true,
  "chunks_found": 5
}
```

### Exemplo 3: Em quais casos o consentimento pode ser revogado?

**Requisicao:**
```bash
curl -X POST https://<APP>.azurewebsites.net/api/query?code=<KEY> \
  -H "Content-Type: application/json" \
  -d '{"question": "Como o titular pode revogar o consentimento dado ao controlador?"}'
```

**Resposta esperada:**
```json
{
  "answer": "Conforme o Art. 8, § 5 da LGPD, o consentimento pode ser revogado a qualquer momento mediante manifestacao expressa do titular, por procedimento gratuito e facilitado. O Art. 18, IX tambem garante o direito de revogacao do consentimento como um dos direitos fundamentais do titular.",
  "confidence": "high",
  "sources": [
    {
      "chunk": "§ 5. O consentimento pode ser revogado a qualquer momento...",
      "source": "lgpd_resumo.txt",
      "page_ref": "Art. 8",
      "section": "Secao I - Dos Requisitos para o Tratamento",
      "score": 0.9445
    }
  ],
  "found_in_context": true,
  "chunks_found": 5
}
```

### Health Check

```bash
curl https://<APP>.azurewebsites.net/api/health
# {"status": "healthy", "timestamp": "2024-11-15T20:00:00Z", ...}
```

### Listar chunks indexados

```bash
curl "https://<APP>.azurewebsites.net/api/chunks?code=<KEY>&top=20"
```

---

## Decisoes Tecnicas

### Estrategia de Chunking

**Escolha: Chunking semantico por unidade legal (via LLM)**

Justificativa:
- Documentos juridicos possuem unidades semanticas naturais: artigos, paragrafos, incisos
- O chunking por numero fixo de tokens quebraria artigos no meio, perdendo coesao legal
- O chunking por sentenca geraria chunks muito pequenos (cada inciso seria um chunk)
- Usar o GPT-4o para identificar os limites semanticos preserva a integridade legal

Tamanho alvo: 200-700 tokens por chunk (~150-500 palavras), suficiente para
conter um artigo completo com seus incisos.

### Banco Vetorial

**Escolha: Azure AI Search (tier Basic)**

Justificativa:
- Integrado ao ecossistema Azure (menos latencia, autenticacao nativa)
- Suporta busca hibrida (vetorial HNSW + BM25 full-text) com Reciprocal Rank Fusion
- SDK Python maduro (`azure-search-documents`)
- Usado em aula — boa aderencia ao padrao da disciplina

Alternativas consideradas:
- Qdrant (auto-hospedado, mais controle)
- pgvector (se ja existe PostgreSQL na infra)
- ChromaDB (mais simples, ideal para prototipos locais)

### Modelo de Embeddings

**Escolha: text-embedding-3-small (1536 dimensoes)**

Justificativa:
- Excelente relacao custo/qualidade para retrieval em portugues
- 1536 dims: boa precisao sem excessivo consumo de memoria no indice
- Disponivel via Azure OpenAI (sem latencia de rede externa)

### Modelo de Chat

**Escolha: GPT-4o**

Justificativa:
- Melhor seguimento de instrucoes para output JSON estruturado
- Excelente compreensao de texto juridico em portugues
- Parametro `response_format: json_object` garante JSON valido sempre

### Busca Hibrida vs. Pura Vetorial

**Escolha: Busca Hibrida (vetor + BM25)**

Justificativa:
- Consultas juridicas combinam termos tecnicos especificos ("Art. 7", "ANPD", "consentimento")
  que BM25 recupera com alta precisao
- A busca vetorial captura sinonimos e parafrasamentos ("titular" ~ "pessoa")
- A combinacao via RRF (Reciprocal Rank Fusion) supera ambas individualmente

---

## Estrutura do Projeto

```
rag-lgpd-azure/
|-- function_app.py              # Azure Functions v2: todos os endpoints
|-- host.json                    # Configuracao do runtime Functions
|-- requirements.txt             # Dependencias Python
|-- local.settings.json.example  # Template de variaveis de ambiente
|-- .funcignore                  # Arquivos excluidos do deploy
|-- .gitignore                   # Arquivos ignorados pelo git
|
|-- shared/                      # Utilitarios compartilhados
|   `-- utils/
|       |-- config.py            # Leitura de variaveis de ambiente
|       |-- openai_client.py     # Cliente Azure OpenAI (chat + embeddings)
|       |-- search_client.py     # Cliente Azure AI Search (index + hybrid search)
|       `-- blob_helpers.py      # Cliente Blob Storage (read/write + PDF parsing)
|
|-- prompts/                     # System prompts do LLM
|   |-- chunking_system.md       # Prompt para chunking semantico juridico
|   `-- rag_system.md            # Prompt para RAG com citacao de fontes
|
|-- docs/                        # Documentacao e dados de amostra
|   `-- lgpd_resumo.txt          # Extrato da LGPD (base documental de demonstracao)
|
`-- infra/                       # Infrastructure as Code (Bicep)
    |-- main.bicep               # Orquestrador: RG + todos os recursos
    |-- parameters.json          # Parametros de deploy (prefixo, regiao, SKU)
    `-- modules/
        |-- storage.bicep        # Storage Account + containers
        |-- openai.bicep         # Azure OpenAI + deployments GPT-4o + embeddings
        |-- ai-search.bicep      # Azure AI Search (HNSW)
        `-- functions.bicep      # Function App (Consumption Y1, Python 3.11)
```

---

## Endpoints da API

| Metodo | Rota | Autenticacao | Descricao |
|--------|------|---|---|
| `POST` | `/api/ingest` | Function Key | Ingestao de arquivo do Blob Storage |
| `POST` | `/api/ingest/text` | Function Key | Ingestao de texto direto (sem Blob) |
| `POST` | `/api/query` | Function Key | Consulta RAG com fontes |
| `GET`  | `/api/chunks` | Function Key | Listar chunks indexados (debug) |
| `GET`  | `/api/health` | Anonimo | Health check |

---

## Pontuacao

| Criterio | Pts |
|---|---|
| Chunking semantico por unidade legal + embeddings + indexacao | 25 |
| Indice vetorial Azure AI Search com schema completo + busca hibrida | 25 |
| API RAG com resposta estruturada + fontes + score | 25 |
| Deploy em nuvem (video com 3 consultas) | 20 |
| Documentacao (README completo) | 15 |
| **Total** | **110** |
| Infra as Code Bicep (bonus) | +10 |

---

## Seguranca

- Secrets nunca commitados — use `.env` ou `local.settings.json` localmente
- Em producao, as App Settings sao injetadas pelo Bicep diretamente dos outputs
- Para maior seguranca em producao, usar Azure Key Vault com referencia nas App Settings
- HTTPS enforced (`httpsOnly: true` no Function App)
- TLS 1.2 minimo

---

## Referencias

- [LGPD — Lei 13.709/2018](https://www.planalto.gov.br/ccivil_03/_ato2015-2018/2018/lei/L13709.htm)
- [Azure OpenAI — Embeddings](https://learn.microsoft.com/azure/ai-services/openai/concepts/understand-embeddings)
- [Azure AI Search — Vector Search](https://learn.microsoft.com/azure/search/vector-search-overview)
- [Azure Functions — Python Developer Guide](https://learn.microsoft.com/azure/azure-functions/functions-reference-python)
- [RAG Pattern — Microsoft Learn](https://learn.microsoft.com/azure/search/retrieval-augmented-generation-overview)
- [Bicep Documentation](https://learn.microsoft.com/azure/azure-resource-manager/bicep/)
