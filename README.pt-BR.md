<div align="center">

# Quantis Cloud

[English](README.md) · [Português (BR)](README.pt-BR.md)

**Detecção determinística de anomalias financeiras com relatórios generativos protegidos, no Google Cloud com escala a zero.**

[![CI](https://github.com/Jos3Vitor34/quantis-cloud/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Jos3Vitor34/quantis-cloud/actions/workflows/ci.yml)
[![CD](https://github.com/Jos3Vitor34/quantis-cloud/actions/workflows/cd.yml/badge.svg?branch=main)](https://github.com/Jos3Vitor34/quantis-cloud/actions/workflows/cd.yml)

![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-async-009688?logo=fastapi&logoColor=white)
![SQLAlchemy 2.0](https://img.shields.io/badge/SQLAlchemy-2.0-D71F00?logo=sqlalchemy&logoColor=white)
![React 18](https://img.shields.io/badge/React-18-61DAFB?logo=react&logoColor=black)
![TypeScript strict](https://img.shields.io/badge/TypeScript-strict-3178C6?logo=typescript&logoColor=white)
![Tailwind CSS v4](https://img.shields.io/badge/Tailwind_CSS-v4-06B6D4?logo=tailwindcss&logoColor=white)
![PostgreSQL 16](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)
![Cloud Run](https://img.shields.io/badge/Cloud_Run-scale--to--zero-4285F4?logo=googlecloud&logoColor=white)
![Vertex AI](https://img.shields.io/badge/Vertex_AI-Gemini-8E75B2?logo=googlegemini&logoColor=white)
[![License: Apache 2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](./LICENSE)

[Demonstração ao vivo](#demonstração-ao-vivo) ·
[Visão geral](#visão-geral) ·
[Interface](#interface-de-livro-razão-financeiro) ·
[Arquitetura](#arquitetura-do-sistema--pipeline-de-auditoria) ·
[Destaques](#destaques-de-engenharia) ·
[Desenvolvimento local](#desenvolvimento-local--gates-de-qualidade) ·
[API](#superfície-da-api) ·
[Estrutura](#estrutura-do-repositório) ·
[Licença](#licença)

</div>

---

## Demonstração ao vivo

> **URL no Cloud Run:** https://quantis-web-1025217367368.us-central1.run.app/
>
> Clique em **Explorar demonstração (1 clique)** para acesso imediato de recrutadores. Não é preciso criar conta; a sessão de demonstração dura uma hora e abre duas auditorias de planilhas e dois lotes de transações já carregados.
>
> **Internacionalização completa EN / PT-BR e temas:** A interface segue o idioma do navegador e pode ser alternada a qualquer momento pelo seletor **EN / PT** no cabeçalho (escolha salva localmente), traduzindo tanto a interface quanto a saída do motor determinístico de regras (tags de auditoria, severidades, categorias e narrativas do motor de regras; a prosa livre gerada pelo LLM permanece no idioma em que foi produzida). Alterne entre os temas **Claro**, **Escuro (Night Ledger)** e **Sistema** na mesma barra superior.
>
> **Aquecimento com escala a zero:** A API escala a zero quando fica ociosa. Ao abrir a página, uma chamada leve a `GET /api/v1/health` acorda a instância enquanto você lê, então o clique na demonstração costuma encontrar a API já ativa; após um longo período ocioso, o primeiro clique ainda pode levar alguns segundos.

## Visão geral

O Quantis Cloud audita planilhas financeiras (livros-razão em CSV / XLSX) e lotes de transações em busca das anomalias que um auditor procura primeiro: duplicidades, outliers estatísticos, desvios da Lei de Benford, pagamentos fracionados abaixo de limites de aprovação e injeção de fórmulas em planilhas.

O sistema se apoia em uma única regra: **todo número é calculado, nunca gerado.**

| Camada | Responsabilidade | Pode alterar um valor? |
| :--- | :--- | :--- |
| **Motor determinístico** (Python) | Faz o parsing e a validação do arquivo, executa a Lei de Benford (χ²) nas colunas monetárias elegíveis, cercas IQR de Tukey, Z-score modificado, detecção de duplicidades exatas e por chave, verificação de valores ausentes e injeção de fórmulas; nos lotes, aplica regras de outlier, duplicidade, números redondos, fracionamento abaixo de limite e descrição suspeita. Calcula contagens, severidades, exposição financeira e o score de risco do lote (0–100). | **Sim.** É a única fonte da verdade. |
| **Enriquecimento generativo** (Vertex AI Gemini) | Redige a narrativa executiva, os padrões de risco, o plano de remediação e as explicações por achado a partir da saída do motor. Opcional (`VERTEX_AI_ENABLED`), modelo padrão `gemini-4-hydrogen` (`GCP_LOCATION=global`, `thinking_level=LOW`), restrito por JSON Schema. Como o Gemini 4 fixa a temperatura de amostragem em 1,0, o determinismo vem da reconciliação em Python e do guard de numerais, não do modelo. | **Não.** Suas contagens são sobrescritas, e seu texto é rejeitado a menos que cada numeral passe pelo Numeric Consistency Guard. |

Se o Vertex AI estiver desativado, estourar o tempo limite, devolver uma saída malformada ou citar um valor que o motor não calculou, a API devolve o **relatório determinístico de fallback**. Nenhum relatório fica travado à espera do modelo, e a interface sempre informa qual motor o redigiu.

## Interface de Livro-Razão Financeiro

Exibida abaixo em **Modo Escuro (Night Ledger)** com o idioma **PT** ativo (os temas Claro e Sistema estão a um clique no cabeçalho):

| Tela inicial e razão de exemplo | Workspace de auditorias de planilhas |
| :---: | :---: |
| [![Tela inicial em modo escuro Night Ledger com hero equilibrado, botão de demonstração de 1 clique, razão de exemplo sinalizando o lançamento 4413 como possível duplicidade e os três pilares](docs/screenshots/01-landing-pt.png)](docs/screenshots/01-landing-pt.png) | [![Workspace de auditorias de planilhas exibindo KPIs da amostra de contas a pagar do Q3, chips de severidade, resumo executivo com exposição de US$ 283.900,00 sobre traço duplo e índice lateral fixo Nesta página](docs/screenshots/02-spreadsheet-audit-pt.png)](docs/screenshots/02-spreadsheet-audit-pt.png) |
| **Aba interna e gráfico da Lei de Benford** | **Aba interna de Achados e colunas** |
| [![Aba Lei de Benford em amount_usd na amostra do Q3: qui-quadrado de 329,93 contra limite de 15,51, destacando o pico no dígito inicial 4 causado por faturas fracionadas abaixo de US$ 5.000](docs/screenshots/03-benford-analysis-pt.png)](docs/screenshots/03-benford-analysis-pt.png) | [![Aba Achados e colunas exibindo filtros por tipo e severidade, payload de injeção de fórmula HYPERLINK neutralizado em fonte monoespaçada e tabela de achados](docs/screenshots/04-findings-columns-pt.png)](docs/screenshots/04-findings-columns-pt.png) |

| Workspace de lotes de transações |
| :---: |
| [![Workspace de lotes de transações exibindo transferências do Q4 com pontuação de risco crítico 92,55 em escala de 0 a 100 por faixas, exposição de US$ 202.556,80 e transações sinalizadas com tags traduzidas](docs/screenshots/05-transaction-batches-pt.png)](docs/screenshots/05-transaction-batches-pt.png) |

A interface foi desenhada como um **livro-razão financeiro moderno** (especificação completa em [`FRONTEND_DESIGN.md`](FRONTEND_DESIGN.md)):

- **Temas Claro, Escuro ("Night Ledger") e Sistema:** Tokens semânticos em Tailwind CSS v4 (`@theme`) alternam de forma limpa entre camadas de fundo (`ledger`), superfícies elevadas (`surface`) e campos rebaixados (`sunken`), com fios de 1px e profundidade contida.
- **Tipografia variável auto-hospedada** (zero requisições de fontes a terceiros): **Plus Jakarta Sans** para títulos e totais transportados (`lnum tnum`), **DM Sans** para a interface e o corpo do texto, e **Roboto Mono** estritamente para identificadores e payloads de fórmulas neutralizados.
- **O total transportado:** Um único valor tabular em destaque sobre um traço duplo de 3px por visão (exposição financeira ou pontuação de risco do lote), com os centavos em corpo menor como em um livro-razão de papel.
- **Workspaces por abas, modal/slide-over de envio e índice lateral fixo:** Abas de módulo no topo separam **Auditorias de planilhas** e **Lotes de transações**; abas internas organizam **Riscos e remediação**, **Lei de Benford** e **Achados e colunas**; novos envios e login/cadastro abrem em modais/slide-overs dedicados (`+ Nova auditoria`, `+ Novo lote`, `Entrar`); e o índice lateral fixo **Nesta página** acompanha a seção ativa com scroll-spy.
- **Internacionalização completa EN / PT-BR:** Tanto os textos da interface quanto a saída do motor determinístico (tags de auditoria, severidades, categorias e narrativas de regras) adaptam-se ao idioma selecionado.
- **Três gramáticas distintas de badges:** Ciclo de vida (glifo + palavra), julgamento (chips de severidade e faixa de risco com glifo de 4 barras) e procedência (`Exemplo`, `Motor de regras`, `Enriquecido por IA`). A cor nunca carrega significado sozinha.
- **Guardrails do design system no CI:** [`frontend/tests/designSystem.test.ts`](frontend/tests/designSystem.test.ts) fixa tokens de cor, escala tipográfica e carregamento auto-hospedado das fontes.

## Arquitetura do Sistema & Pipeline de Auditoria

### Topologia de produção (GCP, `us-central1`)

```mermaid
flowchart LR
    user(["Navegador"])

    subgraph gh["GitHub Actions"]
        ci["CI: gitleaks, ruff, mypy, pytest, eslint, tsc, vitest, Playwright E2E"]
        cd["CD: build, migração, candidata, smoke check, troca de tráfego"]
    end

    subgraph gcp["Google Cloud"]
        wif["Workload Identity Federation"]
        ar["Artifact Registry"]
        web["Cloud Run: quantis-web (nginx + SPA React)"]
        api["Cloud Run: quantis-api (FastAPI, 0-2 instâncias)"]
        tasks["Cloud Tasks"]
        sched["Cloud Scheduler (varredura horária)"]
        gcs[("Cloud Storage (uploads, exportações)")]
        sm["Secret Manager"]
        vertex["Vertex AI (Gemini)"]
    end

    neon[("Neon PostgreSQL 16")]

    user -->|HTTPS| web
    user -->|"API JSON + JWT Bearer"| api
    user -.->|"download por URL assinada V4"| gcs
    api -->|asyncpg| neon
    api -->|"gravar, ler, assinar"| gcs
    api -->|"enfileirar auditoria ou lote"| tasks
    tasks -->|"callback OIDC"| api
    sched -->|"varredura de manutenção OIDC"| api
    api -->|"síntese JSON estruturada"| vertex
    sm -->|segredos| api
    cd -->|"token OIDC, sem chaves"| wif
    wif --> ar
    cd -->|"alembic upgrade head"| neon
    sm -->|"URL de migração"| cd
    ar --> web
    ar --> api
```

Os dois serviços no Cloud Run escalam a zero (`min-instances=0`, `max-instances=2`). Não há Cloud SQL, Redis, Global HTTP Load Balancer nem Cloud Armor: a plataforma foi arquitetada para custar menos de US$ 10/mês. Localmente (`ENV=local`), o Cloud Storage é substituído por `LOCAL_UPLOAD_DIR` e o Cloud Tasks por `BackgroundTasks` do FastAPI, atrás das mesmas interfaces.

### O pipeline de auditoria em quatro etapas

```mermaid
flowchart TD
    S1["1. Ingestão e Validação"]
    S2["2. Motor Determinístico de Regras"]
    G1{"Vertex AI ativado<br/>e anomalias encontradas?"}
    S3["3. Enriquecimento com Vertex AI"]
    S4{"4. Numeric Consistency Guard<br/>todos os numerais verificados?"}
    AI["Relatório Enriquecido por IA<br/>prosa do modelo + valores do motor"]
    FB["Relatório Determinístico de Fallback<br/>prosa e valores do motor de regras"]
    DB[("PostgreSQL 16<br/>achados, relatório, avaliação")]

    S1 --> S2 --> G1
    G1 -->|Sim| S3 --> S4
    G1 -->|"Não, ou lote limpo"| FB
    S3 -.->|"timeout, erro, JSON inválido"| FB
    S4 -->|Aprovado| AI
    S4 -->|"Valor não verificado"| FB
    AI --> DB
    FB --> DB
```

| Etapa | O que acontece | Guardrail / Garantia |
| :--- | :--- | :--- |
| **1. Ingestão e Validação** | Aplica limites de tamanho, linhas e colunas por plano; valida magic bytes; protege arquivos XLSX contra zip bombs; sanitiza cabeçalhos e detecta o delimitador de CSVs; identifica gatilhos de fórmula (`=`, `+`, `-`, `@`). | Células perigosas são neutralizadas com `'` inicial e salvas como texto; payloads de fórmula nunca são enviados ao LLM. |
| **2. Motor Determinístico de Regras** | Executa Lei de Benford (χ²) nas colunas monetárias elegíveis, cercas IQR de Tukey, Z-score modificado, duplicidades exatas e por chave, valores ausentes e injeção de fórmulas; em lotes, executa outliers, duplicidades, números redondos, fracionamento de limite e descrições suspeitas. | **Única fonte da verdade.** Calcula cada achado, severidade, exposição financeira total e score de risco (0–100) de forma determinística em Python. |
| **3. Enriquecimento com Vertex AI** | Envia apenas o resumo dos principais achados (sem payloads de fórmula) ao `gemini-4-hydrogen` (`thinking_level=LOW`) com JSON Schema / Pydantic estrito para redigir a narrativa executiva, padrões de risco e plano de remediação. | Opcional (`VERTEX_AI_ENABLED`). Qualquer timeout, erro HTTP ou JSON malformado aciona o fallback automaticamente sem travar o relatório. |
| **4. Numeric Consistency Guard** | Reconcilia todas as contagens e severidades com a Etapa 2 e verifica cada numeral da prosa gerada, explicações por achado e tags de auditoria contra uma allow-list determinística (totais, proporções, estatísticas, constantes de regras e valores sinalizados). | Um único número não verificado rejeita a resposta do modelo e serve o fallback determinístico. O modelo pode elevar a faixa de risco do lote, mas nunca rebaixá-la nem autoautorizar seus próprios scores. |

## Destaques de Engenharia

- **Numeric Consistency Guard.** Antes de qualquer texto do modelo ser salvo, cada numeral da narrativa, das explicações por achado e das tags de auditoria é verificado na precisão em que foi escrito contra uma allow-list construída exclusivamente com resultados determinísticos. Um único número sem comprovação aciona o fallback para o motor de regras.
- **Neutralização de injeção de fórmulas em CSV / Excel.** Células iniciadas por `=`, `+`, `-` ou `@` são sinalizadas como `CRITICAL` e armazenadas com `'` inicial (enquanto valores com sinal como `-$1,200.00` e marcadores de saldo zero `-` ficam isentos). Fórmulas XLSX são lidas tanto como texto quanto como valor em cache para capturar vetores perigosos (DDE, `HYPERLINK`, `WEBSERVICE`) preservando resultados benignos. A exportação Excel destacada nunca grava células com fórmulas ativas.
- **Deploy sem chaves com GitHub OIDC e Workload Identity Federation.** Nenhuma chave estática de service account nem secret de longa duração do GCP é armazenada no GitHub. O CD gera ambas as imagens, executa migrações Alembic expand-only no endpoint direto do Neon (recusando `-pooler`), publica revisões candidatas com tag e 0% de tráfego, faz smoke check em `/api/v1/health` e só então transfere o tráfego.
- **Endurecimento operacional (Features 005 e 006).** Varredura horária via Cloud Scheduler autenticado por OIDC (`POST /api/v1/internal/maintenance/sweep`) recupera jobs presos e remove contas demo e refresh tokens expirados; exportações usam contrato JSON sem CORS com URL assinada V4; rate limiting resolve IPs da direita para a esquerda via `TRUSTED_PROXY_HOPS`; Cloud Tasks usa cache de certificados OIDC do Google, nomes determinísticos de tarefas e timeout/deadline de 600 s.
- **Sessões seguras e isolamento entre tenants.** Hash de senhas com Argon2id (concorrência limitada por semáforo + timeout), access JWTs `HS256` de 15 minutos e refresh tokens opacos de 384 bits salvos como digests SHA-256 e rotacionados em uso único sob `SELECT ... FOR UPDATE`. Sessões demo expiram em 1 hora; leituras entre tenants sempre respondem `404`.
- **API contract-first.** [`specs/openapi.yaml`](specs/openapi.yaml) é o contrato OpenAPI 3.1 canônico: testes de contrato validam respostas reais e exigem que `/openapi.json` coincida estruturalmente (**19 operações**, um único envelope `ErrorResponse` com **17 códigos de erro**).
- **Suíte automatizada de testes e qualidade (aplicada no CI):**
  - **Backend:** Suítes unitárias, de contrato e de integração contra PostgreSQL 16 real (piso de cobertura `>= 93%` no `pyproject.toml`), testes de segurança de migrações expand-only, além de `ruff check`, `ruff format --check` e `mypy` estrito.
  - **Frontend:** Suítes Vitest + React Testing Library (incluindo completude de i18n, alternância de temas e tokens do design system), `eslint --max-warnings 0`, `tsc --noEmit` estrito e testes **E2E com Playwright (Chromium)**.

### Stack tecnológica

| Camada | Tecnologia |
| :--- | :--- |
| Backend ([`backend/`](backend)) | Python 3.12, FastAPI, SQLAlchemy 2.0 (async + `asyncpg`), Alembic, Pydantic v2, PyJWT, `pwdlib[argon2]`, pandas, NumPy, openpyxl, `google-genai`, clientes do Google Cloud Storage e Cloud Tasks |
| Frontend ([`frontend/`](frontend)) | React 18, TypeScript 5 (strict), Vite 8, Tailwind CSS v4, React Router, Vitest + React Testing Library, Playwright E2E |
| Dados | PostgreSQL 16 (Docker Compose localmente, Neon Serverless em produção), migrações expand-only em [`backend/alembic/versions/`](backend/alembic/versions) |
| Nuvem (GCP) | Cloud Run (`us-central1`, escala a zero), Cloud Tasks, Cloud Scheduler, Cloud Storage (URLs assinadas V4), Secret Manager, Artifact Registry, Vertex AI (`gemini-4-hydrogen` em `global`) |
| Entrega e Segurança | GitHub Actions ([`ci.yml`](.github/workflows/ci.yml), [`cd.yml`](.github/workflows/cd.yml)), Workload Identity Federation (OIDC), pre-commit (`gitleaks`, `ruff`), Dependabot |
| Dependências | [`backend/pyproject.toml`](backend/pyproject.toml) + [`backend/uv.lock`](backend/uv.lock); [`frontend/package.json`](frontend/package.json) + [`frontend/package-lock.json`](frontend/package-lock.json) |

## Desenvolvimento Local & Gates de Qualidade

**Pré-requisitos:** Python 3.12, [uv](https://docs.astral.sh/uv/), Node.js ≥ 22.12 e Docker.

### 1. Banco de dados e variáveis de ambiente

```bash
# A partir da raiz do repositório
docker compose up -d postgres          # PostgreSQL 16 em 127.0.0.1:5432
cp .env.example .env                   # PowerShell: Copy-Item .env.example .env
```

Defina `JWT_SECRET_KEY` no `.env` com um valor aleatório (por exemplo com `python -c "import secrets; print(secrets.token_urlsafe(64))"`). O `.env` é ignorado pelo git e lido a partir da raiz do repositório. Use `127.0.0.1` em vez de `localhost` para o PostgreSQL no Windows para evitar atrasos de ~2 s na resolução IPv6.

Principais variáveis de ambiente (lista completa com padrões em [`.env.example`](.env.example)):

| Variável | Padrão local | Finalidade |
| :--- | :--- | :--- |
| `ENV` | `local` | `local` usa `LOCAL_UPLOAD_DIR` + `BackgroundTasks` do FastAPI; `production` usa GCS + Cloud Tasks |
| `DATABASE_URL` | `postgresql+asyncpg://quantis:quantis@127.0.0.1:5432/quantis` | String de conexão assíncrona do SQLAlchemy (`?ssl=require` no Neon em produção) |
| `JWT_SECRET_KEY` | *(gerar aleatória)* | Chave de assinatura HS256 dos JWTs e salt do rate limit demo (`>= 32` bytes em produção) |
| `CORS_ORIGINS` | `["http://localhost:5173"]` | Array JSON com as origens permitidas no navegador |
| `VERTEX_AI_ENABLED` | `false` | Com `false`, todo relatório usa o motor determinístico sem precisar de credenciais GCP |
| `VERTEX_MODEL_NAME` | `gemini-4-hydrogen` | Modelo Vertex AI (`GCP_LOCATION=global`) quando `VERTEX_AI_ENABLED=true` |
| `VITE_API_PROXY_TARGET` | *(não definida)* | Variável opcional de dev no frontend para redirecionar `/api` a uma API local ou remota |

> **Stack completa via Docker Compose:** Você também pode subir Postgres, `quantis-api` (`:8000`) e `quantis-web` (`:5173`) juntos com `docker compose up --build`.

### 2. API do backend

```bash
cd backend
uv sync --frozen --extra dev           # cria backend/.venv a partir do uv.lock
uv run alembic upgrade head            # aplica backend/alembic/versions/0001–0004
uv run uvicorn app.main:app --reload --port 8000
```

Health check: `curl http://127.0.0.1:8000/api/v1/health`. Documentação interativa OpenAPI: `http://127.0.0.1:8000/docs`.

### 3. Frontend

```bash
cd frontend
npm ci
npm run dev                            # http://localhost:5173
```

Abra `http://localhost:5173`. Com `VERTEX_AI_ENABLED=false` (padrão), todo relatório roda no motor determinístico e nenhuma credencial do Google Cloud é necessária.

### 4. Gates de qualidade

Estes são os comandos exatos que o CI executa a cada push e pull request:

```bash
# Backend (a partir de backend/; testes com banco precisam do contêiner Postgres rodando)
uv run ruff check .
uv run ruff format --check .
uv run mypy app tests
uv run pytest --cov=app --cov-report=term-missing

# Frontend (a partir de frontend/)
npm run lint
npx tsc --noEmit
npx vitest run
npm run build

# Ponta a ponta (a partir de frontend/; requer API em 127.0.0.1:8000 e web em localhost:5173)
npm run test:e2e
```

O harness de testes do backend cria e remove seu próprio banco `quantis_test` a cada execução, portanto evite rodar dois processos `pytest` ao mesmo tempo. Instale os git hooks uma vez por clone com `uvx pre-commit install`.

## Superfície da API

Todas as rotas ficam sob `/api/v1` (**19 operações** em [`specs/openapi.yaml`](specs/openapi.yaml)). Os erros sempre usam um único envelope: `{"detail": "...", "error_code": "..."}`.

| Área | Endpoints |
| :--- | :--- |
| Sistema | `GET /health` |
| Autenticação | `POST /auth/register` · `POST /auth/login` · `POST /auth/demo` · `POST /auth/refresh` · `POST /auth/logout` · `GET /auth/me` |
| Auditorias de planilhas | `POST /audits` · `GET /audits` · `GET /audits/{job_id}` · `GET /audits/{job_id}/report` · `GET /audits/{job_id}/executive-report` · `GET /audits/{job_id}/export` |
| Lotes de transações | `POST /batches` · `GET /batches` · `GET /batches/{batch_id}` |
| Workers (Cloud Tasks, apenas OIDC) | `POST /internal/tasks/audit-jobs/{job_id}` · `POST /internal/tasks/batch-evaluations/{batch_id}` |
| Manutenção (Cloud Scheduler, apenas OIDC) | `POST /internal/maintenance/sweep` |

## Estrutura do Repositório

```text
.github/workflows/   ci.yml, cd.yml
backend/             app FastAPI (app/), migrações Alembic, tests/{unit,contract,integration}, Dockerfile
frontend/            SPA React (src/), suítes Vitest (tests/), E2E Playwright (e2e/), Dockerfile + nginx.conf
specs/               openapi.yaml (contrato canônico), domain.md, especificações por feature (001–006)
sample_data/         demo_ledger_anomalies.csv, um livro-razão de referência com achados conhecidos
docs/screenshots/    screenshots em EN e PT-BR para os READMEs (modo escuro Night Ledger)
docs/superpowers/    documentos de design e plano de polimento, UI e internacionalização
FRONTEND_DESIGN.md   especificação do design system de livro-razão financeiro
```

O desenvolvimento é guiado por especificação e test-first: cada feature em `specs/` tem spec, plano, modelo de dados, contrato e lista de tarefas, e as tarefas são entregues em ciclos red-green-refactor com conventional commits que referenciam os IDs das tarefas.

## Licença

Licenciado sob a [Apache License 2.0](./LICENSE). Consulte o [NOTICE](./NOTICE) para a atribuição.
