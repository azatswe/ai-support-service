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

Перед первым входом администратора задайте отдельный `MFA_ENCRYPTION_KEY` в локальном `.env`. Сгенерируйте значение командой:

```sh
.venv/bin/python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'
```

Сохраните результат как `MFA_ENCRYPTION_KEY`. Не добавляйте секрет в Git; сохраните его в надёжном месте и используйте тот же ключ при последующих запусках.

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

При первом входе администратор должен настроить приложение-аутентификатор и сохранить одноразовые резервные коды. Обычные пользователи и менеджеры входят без MFA; администраторская сессия выдаётся только после подтверждения TOTP-кода или резервного кода.

В этом репозитории поставляется API, а не веб-интерфейс. Для работы в браузере пользователя или менеджера нужен отдельный frontend; корневая страница не является UI.

## Разработка

Структура слоёв и рекомендации по изменениям: [архитектура поддержки](docs/architecture.md).

```sh
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q
```

Обычные тесты используют SQLite в памяти, временные тестовые ключи и подменённый AI-клиент; Docker и внешний AI API не нужны. Дополнительная PostgreSQL-проверка описана в документе по архитектуре.
