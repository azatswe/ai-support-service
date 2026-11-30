# AI Support Service

FastAPI API для FAQ, клиентского чата, обращений и панели поддержки. PostgreSQL используется для хранения данных.

## Запуск

```sh
cp .env.example .env
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m app.generate_jwt_keys
```

Заполните `.env`, затем выполните:

```sh
docker compose up --build -d
```

Для первой учётной записи менеджера:

```sh
docker compose exec -e MANAGER_EMAIL=manager@example.com -e MANAGER_NAME='Support Manager' -e MANAGER_PASSWORD='your-long-password' api python -m app.seed_manager
```

API доступно через `/api`.
