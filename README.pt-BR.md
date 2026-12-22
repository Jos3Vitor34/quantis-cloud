<div align="center">

# Quantis Cloud

[English](README.md) · [Português (BR)](README.pt-BR.md)

**Detecção de anomalias financeiras em que todo número é calculado, nunca gerado.**

Envie um livro-razão ou um lote de pagamentos. Um motor determinístico em Python encontra as duplicidades, os valores atípicos, os desvios da Lei de Benford, os pagamentos fracionados e a injeção de fórmulas em planilhas que um auditor procura primeiro. Em seguida, o Gemini redige o resumo executivo, sem que se confie a ele um único número.

### [▶ Experimente a demonstração ao vivo](https://quantis-web-1025217367368.us-central1.run.app/) · um clique, sem cadastro

[![CI](https://github.com/Jos3Vitor34/quantis-cloud/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Jos3Vitor34/quantis-cloud/actions/workflows/ci.yml)
[![CD](https://github.com/Jos3Vitor34/quantis-cloud/actions/workflows/cd.yml/badge.svg?branch=main)](https://github.com/Jos3Vitor34/quantis-cloud/actions/workflows/cd.yml)
[![Licença: Apache 2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](./LICENSE)

<img src="docs/screenshots/demo-tour.gif" alt="Um tour pela demonstração: a tela inicial, a auditoria de contas a pagar do Q3 com o resumo executivo e a exposição de $283,900.00, o gráfico da Lei de Benford, a tabela de achados com uma fórmula HYPERLINK neutralizada e o lote de transferências com pontuação de risco 92.55 de 100" width="880">

**Python 3.12 · FastAPI · PostgreSQL 16 · React 18 + TypeScript · Tailwind CSS v4 · Google Cloud Run · Vertex AI (Gemini)**

[Por que importa](#por-que-importa) ·
[Em números](#em-números) ·
[Demonstração](#demonstração-ao-vivo) ·
[Interface](#interface) ·
[Arquitetura](#arquitetura-e-pipeline-de-auditoria) ·
[Engenharia](#destaques-de-engenharia) ·
[Rodar localmente](#rodar-localmente) ·
[API](#superfície-da-api) ·
[Autor](#autor)

</div>

---

## Por que importa

- **IA que não consegue inventar um número.** Modelos de linguagem explicam bem e fazem contas mal. Aqui o Python calcula cada contagem, total e pontuação; o Gemini só escreve o texto em volta, e qualquer resposta que cite um número que o motor não calculou é descartada e substituída por um relatório do motor de regras.
- **Técnicas reais de auditoria, de ponta a ponta.** Lei de Benford, cercas IQR de Tukey, Z-score modificado, detecção de duplicidades e de pagamentos fracionados, e defesa contra injeção de fórmulas, do envio do arquivo até um papel de trabalho em Excel com as células destacadas.
- **Nível de produção com orçamento de projeto pessoal.** No ar no Google Cloud com CI/CD sem chaves, releases sem indisponibilidade e serviços com escala a zero, por menos de US$ 10 por mês.

## Em números

| 2.895 | 555 | ≥ 93% | 19 | 0 | < US$ 10 |
| :---: | :---: | :---: | :---: | :---: | :---: |
| testes no backend (unitários, de contrato e de integração em PostgreSQL real) | testes no frontend (Vitest + React Testing Library), mais um tour E2E com Playwright | cobertura mínima do backend exigida no CI | operações da API, cada uma validada contra um contrato OpenAPI 3.1 | chaves estáticas de nuvem (GitHub OIDC + Workload Identity Federation) | orçamento mensal de nuvem (o Cloud Run escala a zero) |

## Demonstração ao vivo

> **https://quantis-web-1025217367368.us-central1.run.app/**
>
> Clique em **Explorar demonstração (1 clique)**. Não é preciso criar conta: uma sessão de demonstração de uma hora abre duas auditorias de planilhas e dois lotes de transações já carregados, e você pode enviar seu próprio arquivo CSV ou XLSX.
>
> **Português e inglês, claro e escuro.** A interface segue o idioma do navegador; troque quando quiser pelo seletor **EN / PT** no cabeçalho. Os textos da interface e a saída do motor de regras (relatórios, tags, severidades, limites) são traduzidos; o texto escrito pelo Gemini aparece como o modelo o escreveu. Os temas **Claro**, **Escuro (Night Ledger)** e **Sistema** ficam no mesmo cabeçalho.
>
> **Aquecimento com escala a zero.** A API escala a zero quando fica ociosa (uma partida a frio leva cerca de 15 s). Ao abrir a página, uma chamada leve a `GET /api/v1/health` liga a instância enquanto você lê; logo após um longo período ocioso, o primeiro clique ainda pode levar alguns segundos.

## Visão geral

O Quantis Cloud audita planilhas financeiras (livros-razão em CSV / XLSX) e lotes de transações em busca das anomalias que um auditor procura primeiro: duplicidades, outliers estatísticos, desvios da Lei de Benford, pagamentos fracionados abaixo de limites de aprovação e injeção de fórmulas em planilhas.

O sistema se apoia em uma única regra: **todo número é calculado, nunca gerado.**

| Camada | Responsabilidade | Pode alterar um valor? |
| :--- | :--- | :--- |
| **Motor determinístico** (Python) | Faz o parsing e a validação do arquivo, executa a Lei de Benford (χ²) nas colunas monetárias elegíveis, cercas IQR de Tukey, Z-score modificado, detecção de duplicidades exatas e por chave, verificação de valores ausentes e injeção de fórmulas; nos lotes, aplica regras de outlier, duplicidade, números redondos, fracionamento abaixo de limite e descrição suspeita. Calcula contagens, severidades, exposição financeira e o score de risco do lote (0–100). | **Sim.** É a única fonte da verdade. |
| **Enriquecimento generativo** (Vertex AI Gemini) | Redige a narrativa executiva, os padrões de risco, o plano de remediação e as explicações por achado a partir da saída do motor. Opcional (`VERTEX_AI_ENABLED`), modelo padrão `gemini-4-hydrogen` (`GCP_LOCATION=global`, `thinking_level=LOW`), restrito por JSON Schema. Como o Gemini 4 fixa a temperatura de amostragem em 1,0, o determinismo vem da reconciliação em Python e do guard de numerais, não do modelo. | **Não.** Suas contagens são sobrescritas, e seu texto é rejeitado a menos que cada numeral passe pelo Numeric Consistency Guard. |

Se o Vertex AI estiver desativado, estourar o tempo limite, devolver uma saída malformada ou citar um valor que o motor não calculou, a API devolve o **relatório determinístico de fallback**. Nenhum relatório fica travado à espera do modelo, e a interface sempre informa qual motor o redigiu.

## Interface

Exibida abaixo em **Modo Escuro (Night Ledger)** com o idioma **PT** ativo e um relatório escrito pelo motor de regras (os temas Claro e Sistema estão a um clique no cabeçalho):

| Tela inicial e razão de exemplo | Resumo executivo e total transportado |
| :---: | :---: |
| [![Tela inicial no modo escuro Night Ledger: o título, o botão de demonstração de 1 clique, um razão de exemplo sinalizando o lançamento 4413 como possível duplicidade do 4411 e os três recursos principais](docs/screenshots/01-landing-pt.png)](docs/screenshots/01-landing-pt.png) | [![Resumo executivo da auditoria de contas a pagar do Q3: quatro tópicos do motor de regras, a exposição calculada de US$ 283.900,00 sobre traço duplo, as contagens por severidade e o índice Nesta página acompanhando a seção](docs/screenshots/02-spreadsheet-audit-pt.png)](docs/screenshots/02-spreadsheet-audit-pt.png) |
| **Aba interna e gráfico da Lei de Benford** | **Aba interna de Achados e colunas** |
| [![Aba Lei de Benford em amount_usd na amostra do Q3: qui-quadrado de 329,93 contra limite de 15,51, destacando o pico no dígito inicial 4 causado por faturas fracionadas abaixo de US$ 5.000](docs/screenshots/03-benford-analysis-pt.png)](docs/screenshots/03-benford-analysis-pt.png) | [![Tabela de achados com filtros por tipo e severidade, o payload de injeção de fórmula HYPERLINK neutralizado em fonte monoespaçada, valores atípicos, duplicidades e aprovadores ausentes](docs/screenshots/04-findings-columns-pt.png)](docs/screenshots/04-findings-columns-pt.png) |

| Workspace de lotes de transações |
| :---: |
| [![Lote de transferências do Q4: pontuação de risco crítico 92,55 em escala de 0 a 100 por faixas, exposição de US$ 202.556,80 nos pagamentos sinalizados e o parecer do motor de regras](docs/screenshots/05-transaction-batches-pt.png)](docs/screenshots/05-transaction-batches-pt.png) |

A interface foi desenhada como um **livro-razão financeiro moderno** (especificação completa em [`FRONTEND_DESIGN.md`](FRONTEND_DESIGN.md)):

- **Temas Claro, Escuro ("Night Ledger") e Sistema:** Tokens semânticos em Tailwind CSS v4 (`@theme`) alternam de forma limpa entre camadas de fundo (`ledger`), superfícies elevadas (`surface`) e campos rebaixados (`sunken`), com fios de 1px e profundidade contida.
- **Tipografia variável auto-hospedada** (zero requisições de fontes a terceiros): **Plus Jakarta Sans** para títulos e totais transportados (`lnum tnum`), **DM Sans** para a interface e o corpo do texto, e **Roboto Mono** estritamente para identificadores e payloads de fórmulas neutralizados.
- **O total transportado:** Um único valor tabular em destaque sobre um traço duplo de 3px por visão (exposição financeira ou pontuação de risco do lote), com os centavos em corpo menor como em um livro-razão de papel.
- **Workspaces por abas, modal/slide-over de envio e índice lateral fixo:** Abas de módulo no topo separam **Auditorias de planilhas** e **Lotes de transações**; abas internas organizam **Riscos e remediação**, **Lei de Benford** e **Achados e colunas**; novos envios e login/cadastro abrem em modais/slide-overs dedicados (`+ Nova auditoria`, `+ Novo lote`, `Entrar`); e o índice lateral fixo **Nesta página** acompanha a seção ativa com scroll-spy.
- **Internacionalização completa EN / PT-BR:** Os textos da interface e a saída do motor de regras (relatórios, tags de auditoria, severidades, categorias e limites) seguem o idioma selecionado; o texto escrito pelo Gemini aparece como o modelo o escreveu.
- **Três gramáticas distintas de badges:** Ciclo de vida (glifo + palavra), julgamento (chips de severidade e faixa de risco com glifo de 4 barras) e procedência (`Exemplo`, `Motor de regras`, `Enriquecido por IA`). A cor nunca carrega significado sozinha.
- **Guardrails do design system no CI:** [`frontend/tests/designSystem.test.ts`](frontend/tests/designSystem.test.ts) fixa tokens de cor, escala tipográfica e carregamento auto-hospedado das fontes.

## Arquitetura e pipeline de auditoria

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

## Destaques de engenharia

- **Numeric Consistency Guard.** Antes de qualquer texto do modelo ser salvo, cada numeral da narrativa, das explicações por achado e das tags de auditoria é conferido, na precisão em que foi escrito, contra uma lista de valores permitidos montada só a partir dos resultados determinísticos. Um único número não verificado descarta a resposta do modelo e entrega o relatório do motor de regras.
- **Defesa contra injeção de fórmulas.** Células iniciadas por `=`, `+`, `-` ou `@` são sinalizadas como `CRITICAL` e salvas como texto atrás de um `'` inicial (valores com sinal, como `-$1,200.00`, ficam de fora). Fórmulas de XLSX são inspecionadas como escritas e pelo valor em cache, então payloads DDE, `HYPERLINK` e `WEBSERVICE` são detectados, e a exportação em Excel nunca grava uma fórmula ativa. Payloads de fórmula nunca são enviados ao modelo.
- **Entrega sem chaves e sem indisponibilidade.** O GitHub Actions se autentica no Google Cloud por OIDC e Workload Identity Federation, então não existe chave de service account em lugar nenhum. Cada release roda migrações expand-only, publica uma revisão candidata com 0% do tráfego, faz um smoke check e só então move o tráfego.
- **Jobs assíncronos que se recuperam sozinhos.** Auditorias e avaliações de lotes rodam no Cloud Tasks com tarefas nomeadas e idempotentes e callbacks verificados por OIDC; uma varredura horária do Cloud Scheduler recupera jobs travados, apaga contas de demonstração e refresh tokens expirados e limita o que as contas registradas guardam (30 dias, as 25 auditorias e os 25 lotes mais recentes de cada uma).
- **Sessões seguras e isolamento entre tenants.** Hash de senhas com Argon2id, access JWTs de 15 minutos, refresh tokens de uso único com rotação e guardados só como digest SHA-256, limites por IP que um `X-Forwarded-For` falsificado não zera, e `404` para dados de outro tenant.
- **API contract-first.** [`specs/openapi.yaml`](specs/openapi.yaml) é o contrato OpenAPI 3.1 canônico: os testes conferem as respostas reais contra ele e exigem que o `/openapi.json` gerado seja igual a ele (19 operações, um envelope `ErrorResponse`, 18 códigos de erro).
- **Bilíngue por projeto, testado contra a saída real.** A tradução para pt-BR do texto do motor de regras é testada contra o texto que o backend gera a partir das amostras da demonstração; se o servidor mudar uma frase, o build falha em vez de mostrar inglês sem aviso.
- **Testada sob carga no tamanho de produção.** O CI roda k6 contra um contêiner da API limitado a 1 GiB e 1 CPU: 20 usuários trabalhando, uma auditoria com exportação de 100.000 linhas e, por fim, 80 usuários ao mesmo tempo. Um erro do servidor, um job perdido, um encerramento por falta de memória ou uma resposta muito acima da meta reprova o build; um 429 intencional, não.
- **Gates de qualidade em todo pull request:** `ruff`, `mypy` estrito e `pytest` com cobertura mínima de 93% no backend; `eslint --max-warnings 0`, `tsc` estrito, Vitest e um tour end-to-end com Playwright no frontend; `gitleaks` no pre-commit.

### Stack tecnológica

| Camada | Tecnologia |
| :--- | :--- |
| Backend ([`backend/`](backend)) | Python 3.12, FastAPI, SQLAlchemy 2.0 (async + `asyncpg`), Alembic, Pydantic v2, PyJWT, `pwdlib[argon2]`, pandas, NumPy, openpyxl, `google-genai`, clientes do Google Cloud Storage e Cloud Tasks |
| Frontend ([`frontend/`](frontend)) | React 18, TypeScript 5 (strict), Vite 8, Tailwind CSS v4, React Router, Vitest + React Testing Library, Playwright E2E |
| Dados | PostgreSQL 16 (Docker Compose localmente, Neon Serverless em produção), migrações expand-only em [`backend/alembic/versions/`](backend/alembic/versions) |
| Nuvem (GCP) | Cloud Run (`us-central1`, escala a zero), Cloud Tasks, Cloud Scheduler, Cloud Storage (URLs assinadas V4), Secret Manager, Artifact Registry, Vertex AI (`gemini-4-hydrogen` em `global`) |
| Entrega e Segurança | GitHub Actions ([`ci.yml`](.github/workflows/ci.yml), [`cd.yml`](.github/workflows/cd.yml)), Workload Identity Federation (OIDC), pre-commit (`gitleaks`, `ruff`), Dependabot |
| Dependências | [`backend/pyproject.toml`](backend/pyproject.toml) + [`backend/uv.lock`](backend/uv.lock); [`frontend/package.json`](frontend/package.json) + [`frontend/package-lock.json`](frontend/package-lock.json) |

## Rodar localmente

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

Estes são os comandos que o CI executa a cada pull request para a `main` e a cada push na `main`:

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

# Carga (a partir de backend/; requer apenas Docker e Python 3.12; cerca de 3 minutos)
docker build -t quantis-api .
python -m scripts.load_test --image quantis-api
```

Em um pull request, o teste de carga só roda quando `backend/`, `sample_data/` ou `ci.yml` mudam; na `main` ele sempre roda.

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
backend/             app FastAPI (app/), migrações Alembic, tests/{unit,contract,integration}, cenários k6 (load/), Dockerfile
frontend/            SPA React (src/), suítes Vitest (tests/), E2E Playwright (e2e/), Dockerfile + nginx.conf.template
specs/               openapi.yaml (contrato canônico), domain.md, especificações por feature (001–006)
sample_data/         demo_ledger_anomalies.csv, um livro-razão de referência com achados conhecidos
docs/screenshots/    o GIF do tour e as screenshots em EN e PT-BR (modo escuro Night Ledger)
docs/superpowers/    documentos de design e plano de polimento, UI e internacionalização
FRONTEND_DESIGN.md   especificação do design system de livro-razão financeiro
```

O desenvolvimento é guiado por especificação e test-first: cada feature em `specs/` tem spec, plano, modelo de dados, contrato e lista de tarefas, e as tarefas são entregues em ciclos red-green-refactor com conventional commits que referenciam os IDs das tarefas.

## Autor

Desenvolvido por **Jose Vitor** · [GitHub @Jos3Vitor34](https://github.com/Jos3Vitor34)

## Licença

Licenciado sob a [Apache License 2.0](./LICENSE). Consulte o [NOTICE](./NOTICE) para a atribuição.
