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
[Licença](#licença)

</div>

---

## Demonstração ao vivo

> **URL no Cloud Run:** https://quantis-web-1025217367368.us-central1.run.app/
>
> Clique em **Iniciar a demonstração de 1 clique para recrutadores** (**Start the 1-click recruiter demo** com a interface em inglês). Não é preciso criar conta; a sessão de demonstração expira após uma hora e abre duas auditorias de planilhas e dois lotes de transações já carregados.
>
> A interface está disponível em português do Brasil e em inglês: segue o idioma do navegador, e o seletor **EN / PT** no topo de cada página troca o idioma (a escolha fica salva). O conteúdo gerado pelo backend, como as narrativas dos relatórios e os nomes dos exemplos, continua em inglês.
>
> A API escala a zero quando está ociosa. Ao abrir a página, uma checagem de saúde a acorda enquanto você lê, então o clique na demonstração costuma encontrar uma instância já ativa; logo depois de um longo período ocioso, o primeiro clique ainda pode levar alguns segundos.

## Visão geral

O Quantis Cloud audita planilhas financeiras (livros-razão em CSV / XLSX) e lotes de transações
em busca das anomalias que um auditor procura primeiro: duplicidades, outliers estatísticos,
desvios da Lei de Benford, pagamentos fracionados abaixo de limites de aprovação e injeção de
fórmulas em planilhas.

O sistema se apoia em uma única regra: **todo número é calculado, nunca gerado.**

| Camada | Responsabilidade | Pode alterar um valor? |
| :--- | :--- | :--- |
| **Motor determinístico** (Python) | Faz o parsing e a validação do arquivo, executa a Lei de Benford (χ²), as cercas IQR de Tukey, o Z-score modificado, a detecção de duplicidades exatas e por chave e as verificações de valores ausentes e de injeção de fórmulas; nos lotes, aplica as regras de outlier, duplicidade, números redondos, fracionamento abaixo de limite e descrição suspeita. Calcula contagens, severidades, exposição financeira e o score de risco do lote, de 0 a 100. | **Sim.** É a única fonte da verdade. |
| **Enriquecimento generativo** (Vertex AI Gemini) | Redige a narrativa executiva, os padrões de risco, o plano de remediação e as explicações de cada achado a partir da saída do motor. Opcional (`VERTEX_AI_ENABLED`), modelo padrão `gemini-4-hydrogen` (`thinking_level=LOW`), restrito por JSON Schema. O Gemini 4 fixa a temperatura de amostragem em 1,0, então o determinismo vem da reconciliação em Python e do guard de numerais, não do modelo. | **Não.** Suas contagens são sobrescritas, e seu texto é rejeitado a menos que cada numeral passe pelo Numeric Consistency Guard. |

Se o Vertex AI estiver desativado, estourar o tempo limite, devolver uma saída malformada ou
citar um valor que o motor não calculou, a API devolve o **relatório determinístico de
fallback**. Nenhum relatório fica travado à espera do modelo, e a interface sempre informa qual
motor o redigiu.

## Interface de Livro-Razão Financeiro

| Login e livro-razão de exemplo | Workspace de auditoria de planilhas |
| :---: | :---: |
| [![Página inicial com a demonstração em 1 clique e um livro-razão de exemplo sinalizando o lançamento 4413 como possível duplicidade](docs/screenshots/01-login-ledger.png)](docs/screenshots/01-login-ledger.png) | [![Visão mestre-detalhe das auditorias de planilhas com o exemplo de contas a pagar do Q3: chips de severidade e uma exposição financeira de $283,900.00 sobre traço duplo](docs/screenshots/02-spreadsheet-audit.png)](docs/screenshots/02-spreadsheet-audit.png) |
| **Workspace de lotes de transações** | **Análise pela Lei de Benford** |
| [![Visão de lotes de transações com o exemplo de transferências do Q4: score de risco crítico de 92.55 em uma escala de 0 a 100 dividida em faixas, exposição de $202,556.80 e transações sinalizadas](docs/screenshots/03-transaction-batches.png)](docs/screenshots/03-transaction-batches.png) | [![Teste do primeiro dígito pela Lei de Benford em amount_usd no exemplo do Q3: qui-quadrado de 329.93 contra um limite de 15.51, com um pico no dígito inicial 4 causado por faturas fracionadas abaixo de um limite de aprovação de $5,000](docs/screenshots/04-benford-analysis.png)](docs/screenshots/04-benford-analysis.png) |

A interface foi desenhada como um **livro-razão de auditoria**, não como um console SaaS escuro
(a especificação completa está em [`FRONTEND_DESIGN.md`](FRONTEND_DESIGN.md)):

- **Tipografia variável auto-hospedada**, sem nenhuma requisição de fonte a terceiros:
  **Source Serif 4** para títulos e totais transportados (algarismos alinhados e tabulares),
  **Source Sans 3** para a interface e o corpo do texto, e **Source Code Pro** apenas para
  identificadores e payloads de fórmulas neutralizados.
- **O total transportado**: um único valor em serifa sobre um traço duplo por tela (a
  exposição financeira, o score de risco do lote), com os centavos em corpo menor, como em um
  livro-razão de papel.
- **Workspaces mestre-detalhe**: auditorias de planilhas e lotes de transações têm, cada um,
  uma coluna lateral de 280px (lista e formulário de entrada) ao lado do detalhe do item
  selecionado; abaixo de 1024px elas se empilham, sem rolagem horizontal em 390px.
- **Três gramáticas de badges** que nunca compartilham estilo: ciclo de vida (glifo + palavra),
  julgamento (chips de severidade e de faixa de risco com glifo de nível) e procedência
  (Sample, Rules engine, AI-enriched). A cor nunca carrega significado sozinha.
- **Regras de zero poluição visual aplicadas no CI**: [`frontend/tests/designSystem.test.ts`](frontend/tests/designSystem.test.ts)
  fixa cada token de cor e cada degrau tipográfico, verifica que as fontes auto-hospedadas vêm
  primeiro e quebra o build se algum arquivo-fonte usar utilitários de sombra, gradiente, blur
  ou backdrop.

## Arquitetura do Sistema & Pipeline de Auditoria

### Topologia de produção (GCP, `us-central1`)

```mermaid
flowchart LR
    user(["Navegador"])

    subgraph gh["GitHub Actions"]
        ci["CI<br/>gitleaks · ruff · mypy · pytest<br/>eslint · tsc · vitest · build"]
        cd["CD<br/>build → migração → candidata<br/>→ smoke check → tráfego"]
    end

    subgraph gcp["Google Cloud"]
        wif["Workload Identity<br/>Federation"]
        ar["Artifact Registry"]
        web["Cloud Run<br/>quantis-web<br/>nginx + SPA React"]
        api["Cloud Run<br/>quantis-api<br/>FastAPI · 0–2 instâncias"]
        tasks["Cloud Tasks"]
        gcs[("Cloud Storage<br/>uploads · exportações")]
        sm["Secret Manager"]
        vertex["Vertex AI<br/>Gemini"]
    end

    neon[("Neon<br/>PostgreSQL 16")]

    user -->|HTTPS| web
    user -->|"API JSON · JWT Bearer"| api
    user -.->|"download por URL assinada V4"| gcs
    api -->|"asyncpg"| neon
    api -->|"gravar / ler / assinar"| gcs
    api -->|"enfileira job de auditoria / lote"| tasks
    tasks -->|"callback autenticado por OIDC"| api
    api -->|"síntese JSON estruturada"| vertex
    sm -->|segredos| api
    cd -->|"token OIDC, sem chaves"| wif
    wif --> ar
    cd -->|"alembic upgrade head"| neon
    sm -->|"URL de migração"| cd
    ar --> web
    ar --> api
```

Os dois serviços escalam a zero (`min-instances=0`, `max-instances=2`). Sem Cloud SQL, Redis,
load balancer ou Cloud Armor: a plataforma foi projetada para custar menos de $10 por mês.
Localmente (`ENV=local`), o Cloud Storage vira um diretório local de uploads e o Cloud Tasks
vira background tasks do FastAPI, por trás das mesmas interfaces.

### O pipeline de auditoria em quatro etapas

```mermaid
flowchart TD
    A["<b>1 · Ingestão e validação</b><br/>limites de tamanho por plano · magic bytes · proteção contra zip bomb no XLSX<br/>sanitização de cabeçalhos · detecção do delimitador do CSV<br/>gatilhos de fórmula = + - @ detectados e neutralizados"]
    B["<b>2 · Motor determinístico</b><br/>Lei de Benford χ² · IQR de Tukey · Z-score modificado<br/>duplicidades exatas e por chave · valores ausentes · injeção de fórmulas<br/>lotes: outliers · duplicidades · números redondos · fracionamento abaixo de limite<br/>→ achados, severidades, exposição, score de risco"]
    C{"Vertex AI<br/>ativado?"}
    D["<b>3 · Enriquecimento com Vertex AI</b><br/>gemini-4-hydrogen · response schema<br/>vê apenas os principais achados, payloads de fórmula retidos"]
    E{"<b>4 · Numeric Consistency Guard</b><br/>contagens e severidades reconciliadas<br/>todo numeral do texto<br/>confere com a verdade calculada?"}
    F["Relatório enriquecido por IA<br/>narrativa do modelo,<br/>valores do motor"]
    G["Relatório determinístico de fallback<br/>redigido pelo motor de regras"]
    H[("PostgreSQL<br/>achados · relatório · avaliação")]

    A --> B --> C
    C -->|sim| D --> E
    C -->|"não, ou lote limpo"| G
    D -.->|"timeout · erro · JSON inválido"| G
    E -->|aprovado| F
    E -->|"valor não verificado"| G
    F --> H
    G --> H
```

## Destaques de Engenharia

- **Numeric Consistency Guard.** Antes de qualquer texto do modelo ser armazenado, o serviço lê
  cada numeral da narrativa, das explicações de cada achado e das audit flags do modelo, e
  confere cada um, na precisão em que foi escrito, contra uma allow-list montada apenas a partir
  de resultados determinísticos: totais, contagens e proporções por severidade e categoria,
  estatísticas dos valores, constantes das regras e os valores das próprias linhas sinalizadas.
  Um único valor não verificado manda o relatório inteiro para o fallback determinístico. O
  modelo pode elevar a faixa de risco de um lote, mas nunca rebaixá-la, e os scores que ele
  próprio produz ficam fora da allow-list, de modo que ele não consegue autoautorizar um número.
- **Neutralização de injeção de fórmulas em CSV / Excel.** Células que começam com `=`, `+`, `-`
  ou `@` são sinalizadas como achados CRITICAL e armazenadas com um `'` à frente, enquanto
  valores com sinal, como `-$1,200.00`, e marcadores de saldo zero `-` ficam isentos. Fórmulas
  XLSX são lidas tanto como texto quanto como valor em cache, de modo que as perigosas (DDE,
  `HYPERLINK`, `WEBSERVICE`, vetores de comando) são detectadas e as benignas mantêm seu valor
  calculado. A exportação Excel destacada nunca grava uma célula com fórmula ativa, e os
  payloads de fórmula são retidos fora do prompt do LLM.
- **Deploy sem chaves com GitHub OIDC e Workload Identity Federation.** Nenhuma chave de service
  account nem secret do GitHub é usada. O CD gera as duas imagens, executa as migrações a partir
  de uma URL do Secret Manager (recusando o endpoint com pooling do Neon), faz o deploy de
  revisões candidatas com tag e sem tráfego, executa um smoke check em `/api/v1/health` e só
  então transfere o tráfego. Uma etapa que falha mantém a revisão anterior no ar.
- **Sessões seguras.** Hash de senhas com Argon2id, access JWTs HS256 de 15 minutos e refresh
  tokens opacos de 384 bits armazenados como digests SHA-256 e rotacionados em uso único sob
  lock de linha. Sessões de demonstração duram no máximo uma hora; o isolamento entre tenants
  responde 404 a toda leitura entre tenants.
- **API contract-first.** [`specs/openapi.yaml`](specs/openapi.yaml) é o contrato canônico: os
  testes de contrato validam as respostas reais contra ele e exigem que o `/openapi.json` gerado
  coincida estruturalmente com ele (18 operações, um único envelope `ErrorResponse` com 17
  códigos de erro).
- **Suíte de testes (verificada em 2026-11-17):**
  - **Backend: 2.196 testes passam** (1 skip exclusivo de POSIX) em 38 módulos (22 unitários,
    4 de contrato, 12 de integração) contra um PostgreSQL 16 real, além de `ruff`, `ruff format`
    e `mypy` estrito (88 arquivos-fonte).
  - **Frontend: 348 testes passam** em 17 arquivos Vitest, além de `eslint` (strict
    type-checked, zero warnings) e `tsc --noEmit` em modo estrito.

### Stack tecnológica

| Camada | Tecnologia |
| :--- | :--- |
| Backend ([`backend/`](backend)) | Python 3.12, FastAPI, SQLAlchemy 2.0 (async, asyncpg), Alembic, Pydantic v2, PyJWT, `pwdlib[argon2]`, pandas, NumPy, openpyxl, `google-genai`, clientes do Google Cloud Storage e do Cloud Tasks |
| Frontend ([`frontend/`](frontend)) | React 18, TypeScript (strict), Vite, Tailwind CSS v4, React Router, Vitest + React Testing Library |
| Dados | PostgreSQL 16 (Docker Compose localmente, Neon em produção), migrações em [`backend/alembic/versions/`](backend/alembic/versions) |
| Nuvem | Cloud Run, Cloud Tasks, Cloud Storage, Secret Manager, Artifact Registry, Vertex AI (modelo padrão `gemini-4-hydrogen` em `global`, definido por `VERTEX_MODEL_NAME`) |
| Entrega | GitHub Actions ([`ci.yml`](.github/workflows/ci.yml), [`cd.yml`](.github/workflows/cd.yml)), Workload Identity Federation, pre-commit (`gitleaks`, `ruff`) |
| Dependências | [`backend/pyproject.toml`](backend/pyproject.toml) + [`backend/uv.lock`](backend/uv.lock); [`frontend/package.json`](frontend/package.json) + [`frontend/package-lock.json`](frontend/package-lock.json) |

## Desenvolvimento Local & Gates de Qualidade

**Pré-requisitos:** Python 3.12, [uv](https://docs.astral.sh/uv/), Node.js ≥ 22.12 e Docker.

### 1. Banco de dados e configuração

```bash
# A partir da raiz do repositório
docker compose up -d postgres          # PostgreSQL 16 em 127.0.0.1:5432
cp .env.example .env                   # PowerShell: Copy-Item .env.example .env
```

Defina `JWT_SECRET_KEY` no `.env` com um valor aleatório, por exemplo a saída de
`python -c "import secrets; print(secrets.token_urlsafe(64))"`. O `.env` é ignorado pelo git e
lido a partir da raiz do repositório. Use `127.0.0.1` em vez de `localhost` para o banco: no
Windows, `localhost` tenta IPv6 primeiro e acrescenta cerca de 2 s a cada nova conexão.

### 2. API do backend

```bash
cd backend
uv sync --frozen --extra dev           # cria backend/.venv a partir do uv.lock
uv run alembic upgrade head            # aplica backend/alembic/versions/0001–0004
uv run uvicorn app.main:app --reload --port 8000
```

Health check: `curl http://127.0.0.1:8000/api/v1/health`. A documentação interativa da API fica
em `http://127.0.0.1:8000/docs`.

### 3. Frontend

```bash
cd frontend
npm ci
npm run dev                            # http://localhost:5173
```

Abra o app em `http://localhost:5173` (o `CORS_ORIGINS` padrão só permite essa origem). Com
`VERTEX_AI_ENABLED=false` (o padrão), todo relatório usa o motor determinístico e nenhuma
credencial do Google Cloud é necessária.

### 4. Gates de qualidade

Estes são os comandos que o CI executa a cada push e pull request.

```bash
# Backend (a partir de backend/; os testes com banco precisam do contêiner Postgres rodando)
uv run ruff check .
uv run ruff format --check .
uv run mypy app tests
uv run pytest --cov=app --cov-report=term-missing

# Frontend (a partir de frontend/)
npm run lint
npx tsc --noEmit
npx vitest run
npm run build

# Ponta a ponta (de frontend/; requer a API em 127.0.0.1:8000 e a imagem web em localhost:5173)
npm run test:e2e
```

O harness de testes cria e remove seu próprio banco `quantis_test` a cada execução, portanto
não rode dois processos `pytest` ao mesmo tempo. Instale os git hooks uma vez por clone com
`uvx pre-commit install`.

## Superfície da API

Todas as rotas ficam sob `/api/v1`. Os erros sempre usam um único envelope:
`{"detail": "...", "error_code": "..."}`.

| Área | Endpoints |
| :--- | :--- |
| Sistema | `GET /health` |
| Autenticação | `POST /auth/register` · `POST /auth/login` · `POST /auth/demo` · `POST /auth/refresh` · `POST /auth/logout` · `GET /auth/me` |
| Auditorias de planilhas | `POST /audits` · `GET /audits` · `GET /audits/{job_id}` · `GET /audits/{job_id}/report` · `GET /audits/{job_id}/executive-report` · `GET /audits/{job_id}/export` |
| Lotes de transações | `POST /batches` · `GET /batches` · `GET /batches/{batch_id}` |
| Workers (Cloud Tasks, apenas OIDC) | `POST /internal/tasks/audit-jobs/{job_id}` · `POST /internal/tasks/batch-evaluations/{batch_id}` |

## Estrutura do Repositório

```text
.github/workflows/   ci.yml, cd.yml
backend/             app FastAPI (app/), migrações Alembic, tests/{unit,contract,integration}, Dockerfile
frontend/            SPA React (src/), suítes Vitest (tests/), Dockerfile + nginx.conf
specs/               openapi.yaml (contrato canônico), domain.md, uma pasta por feature (001–004)
sample_data/         demo_ledger_anomalies.csv, um livro-razão de referência com achados conhecidos
docs/screenshots/    screenshots do README
FRONTEND_DESIGN.md   o design system de livro-razão
```

O desenvolvimento é guiado por especificação e test-first: cada feature em `specs/` tem spec,
plano, modelo de dados, contrato e lista de tarefas, e as tarefas são entregues em ciclos
red-green-refactor com conventional commits que referenciam os IDs das tarefas.

## Licença

Licenciado sob a [Apache License 2.0](./LICENSE). Consulte o [NOTICE](./NOTICE) para a atribuição.
