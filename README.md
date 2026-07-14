# Naru Sales — Backend

API Django + DRF com pipeline assíncrono (Celery + Redis) para ingestão de
planilhas de pedidos, engines de insight determinísticos (pandas/DuckDB),
camada de IA (LangChain + Google GenAI) e ativação (gatilhos, exportações,
webhooks). Persistência em PostgreSQL.

## Subindo com Docker (app completo)

O `docker-compose.yml` deste diretório orquestra tudo — inclusive o frontend:

```bash
cp .env.example .env      # edite os valores (veja abaixo)
docker compose up --build
```

| Serviço    | Porta | O que faz                                          |
|------------|-------|----------------------------------------------------|
| `api`      | 8000  | Django REST API (roda `migrate` ao subir)          |
| `worker`   | —     | Celery: pipeline de ingestão, engines, IA          |
| `beat`     | —     | Agenda diária: gatilhos, alertas, anomalias        |
| `db`       | 5432  | PostgreSQL 16                                      |
| `redis`    | 6379  | Broker/result backend do Celery                    |
| `frontend` | 3000  | Dashboard Next.js (build em `../frontend`)         |

Depois do primeiro `up`, crie o papel read-only usado pelo agente de
text-to-SQL (ele só enxerga views agregadas filtradas por loja — nunca dados
brutos de clientes):

```bash
docker compose exec api python manage.py setup_analytics_role
```

## Rodando sem Docker

Requer Python 3.12+, Postgres e Redis acessíveis:

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt -r requirements-dev.txt
cp .env.example .env                                # ajuste POSTGRES_HOST/REDIS_URL
python manage.py migrate && python manage.py runserver
celery -A naru worker -l info                       # em outro terminal
celery -A naru beat -l info                         # em outro terminal
```

## Variáveis de ambiente

Copie `.env.example` para `.env`. As principais:

| Variável | Descrição |
|----------|-----------|
| `DJANGO_SECRET_KEY` | Chave secreta do Django — troque em produção. |
| `POSTGRES_DB/USER/PASSWORD/HOST/PORT` | Conexão com o Postgres (o compose já aponta `HOST=db`). |
| `ANALYTICS_DB_USER/PASSWORD` | Papel read-only criado por `setup_analytics_role`, usado só pelo text-to-SQL. |
| `REDIS_URL` | Broker do Celery (`redis://redis:6379/0` no compose). |
| `GOOGLE_GENAI_API_KEY` | Chave da API Google GenAI. Sem ela o app funciona normalmente, mas os recursos de IA respondem `503 (llm_not_configured)`. |
| `GENAI_MODEL_FAST` / `GENAI_MODEL_SQL` | Modelos usados para copy/explicações e para geração de SQL. |
| `CORS_ALLOWED_ORIGINS` / `FRONTEND_BASE_URL` | Origem do frontend e base dos links de verificação de e-mail. |
| `TELEGRAM_BOT_TOKEN` / `TELEGRAM_WEBHOOK_SECRET` / `TELEGRAM_BOT_USERNAME` | Bot do Telegram (veja abaixo). Sem eles a integração fica inerte. |

## Bot do Telegram

Merchants em plano pago podem perguntar sobre seus dados via Telegram
(mesmo pipeline text-to-SQL, com o mesmo gating de plano, escopo por loja e
quota diária). Setup:

1. Crie o bot no [@BotFather](https://t.me/BotFather) (`/newbot`) e anote o
   token e o username.
2. Configure no `.env`: `TELEGRAM_BOT_TOKEN`, `TELEGRAM_BOT_USERNAME` e um
   `TELEGRAM_WEBHOOK_SECRET` aleatório (ex.: `openssl rand -hex 32`).
3. Registre o webhook (exige URL pública https):

   ```bash
   python manage.py set_telegram_webhook --base-url https://api.seudominio.com
   ```

O vínculo de contas é feito no dashboard (Configurações → Telegram): o
merchant gera um código de uso único (10 min) e envia ao bot. Revogação
também pelo dashboard.

Rollback: `python manage.py set_telegram_webhook --delete` e remova as
variáveis de ambiente — o app volta a ficar inerte (webhook responde 403).

## Testes

```bash
python -m pytest
```

SQLite em memória e Celery eager — não precisa de Postgres/Redis rodando.

## Estrutura

| App | Responsabilidade |
|-----|------------------|
| `accounts` | Usuários, organizações/lojas, planos e gating de features (`features.py` é a fonte única; DRF e Celery bloqueiam server-side). |
| `ingestion` | Upload → staging → mapeamento fuzzy (sempre confirmado pelo usuário) → validação → resolução de identidade (CPF > e-mail > telefone) → canônico, com `DatasetVersion` ativada atomicamente. |
| `insights` | Engines determinísticos: RFM, coortes, ciclos de recompra, cesta (FP-Growth), LTV, churn por regras. |
| `ai` | Text-to-SQL com validação (`sql_guard.py`) e papel read-only, copy de campanha, recomendações (CF rankeia, LLM só explica), anomalias, churn preditivo. Toda chamada de LLM passa por `llm.py` e consome quota diária (`quota.py`). |
| `activation` | Próximas melhores ações (risco × LTV), gatilhos de recompra/churn deduplicados, segmentação de descontos, exportações WhatsApp/e-mail/CSV, webhooks assinados (HMAC). |
| `alerts` | Regras de alerta configuráveis (KPIs, em risco, anomalias) avaliadas diariamente. |
| `telegram_bot` | Canal Telegram: vínculo de conta por código de uso único, webhook com secret, Q&A sobre dados via text-to-SQL (mesmo gating/quota), troca de loja ativa no chat. |
