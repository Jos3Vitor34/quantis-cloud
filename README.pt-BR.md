<div align="center">

# Quantis Cloud

[English](README.md) · [Português (BR)](README.pt-BR.md)

**Detecção de anomalias financeiras em que todo número é calculado, nunca gerado.**

Um motor em Python audita planilhas e lotes de pagamentos em busca das duplicidades, dos valores atípicos, dos pagamentos fracionados e das fórmulas escondidas que um auditor procura primeiro. O Gemini só escreve o resumo, e qualquer resposta com um valor que o motor não calculou é descartada.

### [▶ Experimente a demonstração ao vivo](https://quantis-web-1025217367368.us-central1.run.app/) · um clique, sem cadastro

[![CI](https://github.com/Jos3Vitor34/quantis-cloud/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Jos3Vitor34/quantis-cloud/actions/workflows/ci.yml)
[![CD](https://github.com/Jos3Vitor34/quantis-cloud/actions/workflows/cd.yml/badge.svg?branch=main)](https://github.com/Jos3Vitor34/quantis-cloud/actions/workflows/cd.yml)
[![Cobertura mínima do backend](https://img.shields.io/badge/dynamic/toml?url=https%3A%2F%2Fraw.githubusercontent.com%2FJos3Vitor34%2Fquantis-cloud%2Fmain%2Fbackend%2Fpyproject.toml&query=%24.tool.coverage.report.fail_under&prefix=%E2%89%A5%20&suffix=%25&label=cobertura&color=brightgreen)](#testes-qualidade-e-cicd)
[![Python](https://img.shields.io/python/required-version-toml?tomlFilePath=https%3A%2F%2Fraw.githubusercontent.com%2FJos3Vitor34%2Fquantis-cloud%2Fmain%2Fbackend%2Fpyproject.toml&label=python)](backend/pyproject.toml)
[![Licença: Apache 2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](./LICENSE)

<img src="docs/screenshots/demo-tour.gif" alt="Um tour pela demonstração: a tela inicial, a auditoria de contas a pagar do Q3 com o resumo executivo e a exposição de US$ 283.900,00, o gráfico da Lei de Benford, a tabela de achados com uma fórmula HYPERLINK neutralizada e o lote de transferências com pontuação de risco 92,55 de 100" width="880">

[Problema e solução](#o-problema-e-a-solução) ·
[Telas](#telas) ·
[Arquitetura](#arquitetura-e-fluxo-de-dados) ·
[Trade-offs](#decisões-técnicas-e-trade-offs) ·
[Rodar localmente](#como-rodar-localmente) ·
[Testes e CI/CD](#testes-qualidade-e-cicd) ·
[Roadmap](#roadmap)

</div>

---

## O problema e a solução

**O problema.** Os lançamentos que um auditor precisa encontrar parecem normais quando vistos um a um: uma nota paga duas vezes, uma compra dividida para ficar abaixo do limite de aprovação, uma fórmula escondida no campo de observação. Um modelo de linguagem explica bem esses achados, mas faz contas mal, e um resumo de auditoria com um total errado é pior do que nenhum resumo.

**A solução.** O Quantis Cloud recebe um livro-razão (CSV ou XLSX) ou um lote de pagamentos e divide o trabalho em dois:

| Parte | O que faz | Pode mudar um número? |
| :--- | :--- | :--- |
| **Motor de regras** (Python) | Lei de Benford, cercas IQR de Tukey, Z-score modificado, duplicidades exatas e parciais, valores ausentes e injeção de fórmulas. Nos lotes de pagamentos, também valores redondos, pagamentos divididos abaixo de um limite e descrições suspeitas. Calcula cada contagem, severidade, total e pontuação de risco. | Sim. Contagens e totais só saem daqui. |
| **Gemini** (Vertex AI, opcional) | Escreve o resumo executivo, os padrões de risco e o plano de ação a partir do que o motor encontrou. | Nenhuma contagem ou total. Pode aumentar a pontuação de risco de um lote, nunca diminuir, e cada valor do texto é conferido com os resultados do motor. |

O razão pode vir em qualquer um dos dois formatos de número, `1.234,56` ou `1,234.56`, com nomes de coluna em português ou inglês: cada coluna é lida no formato que os próprios valores mostram.

Se o modelo estiver desligado, demorar ou citar um valor que o motor não calculou, o usuário recebe um relatório escrito pelo motor de regras. A tela sempre informa quem escreveu.

## Telas

A demonstração abre duas planilhas já auditadas e dois lotes de pagamentos. Para testar um envio, use o [`demo_ledger_anomalies.csv`](sample_data/demo_ledger_anomalies.csv), e não envie dados financeiros reais ([política de segurança](SECURITY.md)). A demonstração está disponível em português e inglês, nos temas claro e escuro. Depois de um longo período ociosa, o primeiro clique pode levar alguns segundos, porque a API escala a zero.

| Tela inicial e razão de exemplo | Resumo executivo e total transportado |
| :---: | :---: |
| [![Tela inicial no modo escuro Night Ledger: o título, o botão de demonstração de 1 clique, um razão de exemplo sinalizando o lançamento 4413 como possível duplicidade do 4411 e os três recursos principais](docs/screenshots/01-landing-pt.png)](docs/screenshots/01-landing-pt.png) | [![Resumo executivo da auditoria de contas a pagar do Q3: quatro tópicos do motor de regras, a exposição calculada de US$ 283.900,00 sobre traço duplo, as contagens por severidade e o índice Nesta página acompanhando a seção](docs/screenshots/02-spreadsheet-audit-pt.png)](docs/screenshots/02-spreadsheet-audit-pt.png) |
| **Aba interna e gráfico da Lei de Benford** | **Aba interna de Achados e colunas** |
| [![Aba Lei de Benford em amount_usd na amostra do Q3: qui-quadrado de 329,93 contra limite de 15,51, destacando o pico no dígito inicial 4 causado por faturas fracionadas abaixo de US$ 5.000](docs/screenshots/03-benford-analysis-pt.png)](docs/screenshots/03-benford-analysis-pt.png) | [![Tabela de achados com filtros por tipo e severidade, o payload de injeção de fórmula HYPERLINK neutralizado em fonte monoespaçada, valores atípicos, duplicidades e aprovadores ausentes](docs/screenshots/04-findings-columns-pt.png)](docs/screenshots/04-findings-columns-pt.png) |

| Workspace de lotes de transações |
| :---: |
| [![Lote de transferências do Q4: pontuação de risco crítico 92,55 em escala de 0 a 100 por faixas, exposição de US$ 202.556,80 nos pagamentos sinalizados e o parecer do motor de regras](docs/screenshots/05-transaction-batches-pt.png)](docs/screenshots/05-transaction-batches-pt.png) |

A interface segue um design system inspirado em livros-razão, descrito em [`FRONTEND_DESIGN.md`](FRONTEND_DESIGN.md) e garantido por [um teste](frontend/tests/designSystem.test.ts).

## Arquitetura e fluxo de dados

```mermaid
flowchart LR
    user(["Navegador"])

    subgraph gh["GitHub Actions"]
        ci["CI: gitleaks, ruff, mypy, pytest, eslint, tsc, vitest, Playwright, k6"]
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

O que acontece com uma planilha, do envio ao relatório:

```mermaid
flowchart TD
    S1["1. Ingestão e Validação"]
    S2["2. Motor Determinístico de Regras"]
    G1{"Vertex AI ativado?"}
    S3["3. Enriquecimento com Vertex AI"]
    S4{"4. Numeric Consistency Guard<br/>todos os numerais verificados?"}
    AI["Relatório Enriquecido por IA<br/>prosa do modelo + valores do motor"]
    FB["Relatório Determinístico de Fallback<br/>prosa e valores do motor de regras"]
    DB[("PostgreSQL 16<br/>achados, relatório")]

    S1 --> S2 --> G1
    G1 -->|Sim| S3 --> S4
    G1 -->|Não| FB
    S3 -.->|"timeout, erro, JSON inválido"| FB
    S4 -->|Aprovado| AI
    S4 -->|"Valor não verificado"| FB
    AI --> DB
    FB --> DB
```

1. **Validação.** Tamanho e tipo real do arquivo são conferidos antes de qualquer gravação, e arquivos XLSX que passariam do limite de memória ao abrir são recusados. Os limites de linhas e colunas valem durante a leitura.
2. **Motor de regras.** Roda em um job em segundo plano. Os achados e totais vão para o PostgreSQL.
3. **Gemini.** Recebe um resumo dos principais achados, nunca o arquivo, e precisa responder em um esquema JSON fixo.
4. **Conferência dos números.** Um único valor que não bata com os resultados do motor descarta a resposta inteira.

Lotes de pagamentos passam pelas mesmas três etapas (regras, modelo e conferência dos números), com regras próprias. Um lote sem achados não passa pelo modelo.

### Principais tecnologias

| Tecnologia | Por que está aqui |
| :--- | :--- |
| **Python 3.12 + FastAPI + Pydantic v2** | Os tipos que validam as requisições também geram o documento OpenAPI, então os testes conseguem compará-lo com o contrato. |
| **NumPy + openpyxl** | Estatística rápida e acesso à fórmula de cada célula, além do valor, o que a detecção de injeção de fórmulas exige. |
| **PostgreSQL 16 + SQLAlchemy 2.0 (async)** | Transações e bloqueio de linhas: um refresh token só pode ser usado uma vez, e um job terminado não pode ser sobrescrito. |
| **React 18 + TypeScript (strict) + Tailwind CSS v4** | Os tipos da API são explícitos, e uma tradução faltando reprova a checagem de tipos. |
| **Cloud Run, Cloud Tasks, Cloud Storage, Cloud Scheduler** | São cobrados por uso e custam quase nada parados, o que mantém o projeto abaixo de US$ 10 por mês. |
| **Vertex AI (Gemini)** | Responde em um esquema JSON e usa a identidade da service account, então não há chave de API para vazar. |
| **GitHub Actions + Workload Identity Federation** | Faz deploy sem nenhuma chave de nuvem armazenada. |

## Decisões técnicas e trade-offs

| Decisão | Por quê | O que custa |
| :--- | :--- | :--- |
| **Um valor errado descarta a resposta inteira do modelo** | Quem lê não consegue saber qual número de um parágrafo bem escrito foi inventado. | Perde-se algum texto bom, e o usuário recebe o relatório mais simples do motor de regras. |
| **Cloud Tasks**, e não Pub/Sub ou Celery + Redis | Cada job tem exatamente um worker, então não há o que distribuir. Dar à tarefa o nome do job evita duplicatas, e não há um Redis parado para pagar. | Localmente rodam as background tasks do FastAPI, então a fila real só é exercitada em produção. |
| **Escala a zero, no máximo 2 instâncias** | O tráfego é raro, e o teto também limita quanto um abuso pode custar. | Uma partida a frio leva cerca de 15 s. A página acorda a API assim que carrega. |
| **Neon**, e não Cloud SQL | O Cloud SQL cobra por hora mesmo parado. | Limites do plano gratuito. O health check não toca no banco para que o Neon possa dormir. |
| **Rate limit em memória**, e não em Redis | Nenhum serviço a mais e nenhuma consulta ao banco por requisição. | Com duas instâncias, um cliente pode chegar ao dobro do limite, e um reinício zera os contadores. |
| **Tokens na memória do navegador**, e não em cookies | O site e a API ficam em domínios `run.app` diferentes, onde os navegadores restringem cookies. Nenhum token fica no `localStorage` para um script roubar. | Recarregar a página encerra a sessão. |
| **Migrações só adicionam** | Elas rodam antes de a versão nova receber tráfego, então a antiga precisa continuar funcionando. | Remover uma coluna exige duas releases. |
| **Contrato OpenAPI escrito à mão, antes do código** | A API é desenhada antes de ser construída, e os testes falham quando os dois divergem. | Cada mudança na API é escrita duas vezes. |

### Segurança

- **Injeção de fórmulas:** células que começam com `=`, `+`, `-` ou `@` são sinalizadas e salvas como texto (números com sinal e fórmulas comuns em XLSX, como `=SUM(...)`, não são sinalizados), e a exportação em Excel nunca contém uma fórmula ativa. O conteúdo das fórmulas não é enviado ao modelo.
- **Sessões:** senhas com Argon2id, access tokens de 15 minutos e refresh tokens de uso único, guardados só como hash. Reusar um refresh token já gasto encerra todas as sessões que vieram dele, e nenhuma sessão passa de 30 dias sem um novo login. O usuário pode sair de todos os dispositivos de uma vez, e trocar a senha encerra as sessões em todos os outros.
- **Isolamento:** dados de outro usuário retornam `404`, e há limites de requisições por endereço IP (por rede `/64` no IPv6). Dez logins errados em 15 minutos bloqueiam novas tentativas naquela conta, venham de onde vierem.
- **Custo de IA:** o projeto inteiro tem um teto diário de chamadas ao modelo, contado no PostgreSQL para valer entre as instâncias. Uma chamada que não pode ser contada não é feita, e o motor de regras escreve o relatório.
- **Memória:** todo corpo de requisição tem um limite de tamanho aplicado antes da leitura do conteúdo, e arquivos XLSX também são limitados enquanto são lidos, porque um arquivo pequeno pode se expandir a ponto de derrubar o servidor.

Para relatar uma vulnerabilidade, consulte o [`SECURITY.md`](SECURITY.md).

## Como rodar localmente

Não é preciso ter conta em nuvem: com os valores padrão, os arquivos ficam no disco e o motor de regras escreve todos os relatórios.

### Só com Docker

```bash
git clone https://github.com/Jos3Vitor34/quantis-cloud.git
cd quantis-cloud
cp .env.example .env                                         # PowerShell: Copy-Item .env.example .env
docker compose build
docker compose run --rm quantis-api alembic upgrade head     # cria as tabelas
docker compose up -d
```

- App: **http://localhost:5173**
- Swagger: **http://localhost:8000/docs**

`docker compose down` para tudo e mantém o banco.

### Para desenvolver

Exige Python 3.12, [uv](https://docs.astral.sh/uv/), Node.js 22.12 ou superior e Docker para o PostgreSQL. Depois do clone e do `.env` acima:

```bash
docker compose up -d postgres

# Terminal 1: API em http://127.0.0.1:8000
cd backend
uv sync --frozen --extra dev
uv run alembic upgrade head
uv run uvicorn app.main:app --reload --port 8000

# Terminal 2: app em http://localhost:5173
cd frontend
npm ci
npm run dev
```

O [`.env.example`](.env.example) explica cada variável. Para usar o Gemini, defina `VERTEX_AI_ENABLED=true` e `GCP_PROJECT_ID` e rode `gcloud auth application-default login`.

## Testes, qualidade e CI/CD

| ~3.100 | ~600 | ≥ 93% | 21 |
| :---: | :---: | :---: | :---: |
| testes no backend, com um PostgreSQL real | testes no frontend, mais um tour de ponta a ponta no navegador | de cobertura no backend, ou o build falha | operações da API conferidas com o contrato OpenAPI |

```bash
# Backend, a partir de backend/ (precisa do contêiner postgres)
uv run pytest --cov=app
uv run ruff check . && uv run ruff format --check . && uv run mypy app tests

# Frontend, a partir de frontend/
npx vitest run
npm run lint && npx tsc --noEmit && npm run build

# Teste de carga, a partir de backend/ (cerca de 3 minutos)
docker build -t quantis-api . && python -m scripts.load_test --image quantis-api
```

**CI**, em todo pull request:

- lint, tipos estritos, testes, build de produção e varredura de segredos (`gitleaks`);
- um tour da demonstração com Playwright, que falha com qualquer erro no console do navegador;
- um teste de carga com k6 contra um contêiner com 1 GiB e 1 CPU, como em produção: 20 usuários trabalhando, uma auditoria de 100.000 linhas e depois 80 usuários ao mesmo tempo. Em pull requests, só roda quando o backend muda.

**CD**, depois que o CI passa na `main`:

1. Monta as imagens e roda as migrações.
2. Publica a versão nova sem tráfego e confere se ela responde.
3. Move o tráfego para ela. Se a conferência falhar, os usuários continuam na versão antiga.

## Roadmap

- **Lei de Benford nos dois primeiros dígitos**, para apontar valores logo abaixo de um limite de aprovação (4.600 a 4.999), e não só "4 demais".
- **Relatórios no idioma de quem lê.** O texto escrito pelo Gemini sai em inglês mesmo com a interface em português.

## API e repositório

Todas as rotas ficam em `/api/v1`, e todo erro tem o mesmo formato: `{"detail": "...", "error_code": "..."}`. O contrato completo é o [`specs/openapi.yaml`](specs/openapi.yaml).

| Área | Endpoints |
| :--- | :--- |
| Sistema | `GET /health` |
| Autenticação | `POST /auth/register` · `POST /auth/login` · `POST /auth/demo` · `POST /auth/refresh` · `POST /auth/logout` · `POST /auth/logout-all` · `POST /auth/change-password` · `GET /auth/me` |
| Auditorias de planilhas | `POST /audits` · `GET /audits` · `GET /audits/{job_id}` · `GET /audits/{job_id}/report` · `GET /audits/{job_id}/executive-report` · `GET /audits/{job_id}/export` |
| Lotes de transações | `POST /batches` · `GET /batches` · `GET /batches/{batch_id}` |
| Workers (Cloud Tasks, apenas OIDC) | `POST /internal/tasks/audit-jobs/{job_id}` · `POST /internal/tasks/batch-evaluations/{batch_id}` |
| Manutenção (Cloud Scheduler, apenas OIDC) | `POST /internal/maintenance/sweep` |

```text
.github/workflows/   ci.yml, cd.yml
backend/             app FastAPI (app/), migrações Alembic, tests/{unit,contract,integration}, cenários k6 (load/), Dockerfile
frontend/            SPA React (src/), suítes Vitest (tests/), E2E Playwright (e2e/), Dockerfile + nginx.conf.template
specs/               openapi.yaml (contrato canônico), domain.md, especificações por feature (001–006)
sample_data/         demo_ledger_anomalies.csv, um livro-razão de referência com achados conhecidos
docs/screenshots/    o GIF do tour e as screenshots em EN e PT-BR (modo escuro Night Ledger)
docs/superpowers/    notas de design e planos do trabalho fora das features numeradas
SECURITY.md          como relatar uma vulnerabilidade e as regras para testar a demonstração
FRONTEND_DESIGN.md   especificação do design system de livro-razão financeiro
```

Cada funcionalidade começa como uma especificação em `specs/` e é construída com os testes primeiro.

## Autor

Desenvolvido por **Jose Vitor** · [LinkedIn](https://www.linkedin.com/in/jose-vitor-ferreira/) · [josevitorferreir@gmail.com](mailto:josevitorferreir@gmail.com) · [GitHub](https://github.com/Jos3Vitor34)

## Licença

[Apache License 2.0](./LICENSE). Consulte o [NOTICE](./NOTICE) para a atribuição.
