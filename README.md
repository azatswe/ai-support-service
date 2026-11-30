# AI Support Service

FastAPI API для FAQ, клиентского чата, обращений и панели поддержки. PostgreSQL используется для хранения данных.

## Локальный запуск

Требуются Docker Compose и Python 3.

```sh
cp .env.example .env
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m app.generate_jwt_keys
```

Укажите значение `POSTGRES_PASSWORD` в локальном `.env`, затем запустите сервисы:

```sh
docker compose up --build -d
```

Проверить запуск API можно по адресу:

<http://localhost:8080/api/health>

При успешном запуске API возвращает `{"status":"ok"}`. Если адрес пока не открывается, проверьте состояние сервисов и последние сообщения:

```sh
docker compose ps
docker compose logs --tail=100 api nginx
```

После первого запуска создайте администратора интерактивно:

```sh
docker compose exec api python -m app.seed_admin
```

Откройте frontend, войдите с аккаунтом администратора и используйте панель для создания менеджеров, назначения прав, управления активностью пользователей и импорта CSV-статей Help Center. CSV должен содержать заголовки `question,answer,category`; `is_published` — необязательная колонка.

В этом репозитории поставляется API, а не веб-интерфейс. Для работы в браузере пользователя или менеджера нужен отдельный frontend; корневая страница не является UI.
