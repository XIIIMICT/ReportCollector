set dotenv-load := true

[windows]
set shell := ["powershell.exe", "-Command"]

export UV_SYSTEM_CERTS := "1"
export NODE_OPTIONS := "--use-system-ca"

# One-off Docker contract shared by migrations and seeds: rebuild the prod
# image from the current tree, then run a single --no-deps container from it.
# There is no image version parameter. ALLOW_SEED=1 gates EVERY seed,
# ALLOW_DESTRUCTIVE_SEED=1 gates --reset/--renovation/seed_kppk, and a local
# target additionally needs ALLOW_LOCAL_DB=1. Exact rules — docs/RUNBOOKS.md.
GATE := "uv run --no-sync --directory back python -m src.scripts.check_docker_target"
DOCKER_ONE_OFF := "docker compose -f compose.yaml -f infra/compose.migrate.yaml --profile prod"
BUILD := "docker compose -f compose.yaml -f infra/compose.migrate.yaml --profile prod build back"
# Pass the resolved target/gates from the recipe environment (root .env or
# explicit shell overrides) into the container preflight. Values never appear
# on the command line; recipes below are @-prefixed so just echoes nothing.
TARGET_ENV := "-e POSTGRES_SCHEMA -e LOGISTICS_DICT_SCHEMA -e LOGISTICS_RAW_SCHEMA -e MAPPINGS_DICT_SCHEMA -e POSTGRES_PORT -e POSTGRES_DB -e POSTGRES_USER -e POSTGRES_PASSWORD -e ALLOW_LOCAL_DB"
SEED_E2E_ENV := "-e RC_SEED_E2E_FIXTURES -e E2E_TEST_PASSWORD -e KEYCLOAK_ENABLED"

# Запуск бэкенда и фронтенда в prod-режиме (только сервисы приложения)
prod:
    docker compose --profile prod up -d back front

# То же самое, но с пересборкой
prod-build:
    docker compose --profile prod up --build -d back front

# Запуск бэкенда и фронтенда в dev-режиме (всегда с пересборкой)
dev:
    docker compose --profile dev up --build --watch back-dev front-dev

# Локальные БД приложения (postgres + valkey)
db-stand:
    docker compose up -d postgres valkey

# Sidecar бекапов PostgreSQL (ежедневный pg_dump + еженедельный restore drill).
# Не входит в db-stand: запускается явно, без хост-портов.
backup-stand:
    docker compose up -d pgbackup

# Разовый полный бекап; код выхода = код упавшего pg_dump/pg_restore.
backup-now:
    docker compose run --rm pgbackup backup

# Разовый restore drill: восстановление в scratch-БД + проверка alembic_version.
backup-drill:
    docker compose run --rm pgbackup drill

# Логи sidecar'а бекапов.
backup-logs:
    docker compose logs -f pgbackup

# Локальный Keycloak вместо корпоративного (нужен db-stand)
auth-stand:
    docker compose up -d keycloak

# Только Alloy — когда Loki/Grafana/Prometheus уже есть снаружи
monitoring:
    docker compose up -d alloy

# Полный мониторинговый стек в этом compose (Loki, Grafana, Alloy, Prometheus, Alertmanager, SMTP relay)
monitoring-stand:
    docker compose up -d loki grafana alloy prometheus alertmanager smtp-relay

# Локальная проверка дрейфа общих конфигов между тремя стеками и DWH
drift-check:
    python ../infra/check-drift.py

# Nginx (fholzer/nginx-brotli) в этом compose
proxy-stand:
    docker compose up -d nginx

# Установка / обновление зависимостей (uv, bun)
deps:
    uv sync --directory back
    bun install --cwd front

# Линтинг проекта (ruff)
lint:
    uv run --directory back ruff check --fix
    uv run --directory back ruff format
    bun run --cwd front lint
    bun run --cwd front format

# Проверка типов (ty, bun check)
typecheck:
    uv run --directory back ty check --fix
    bun run --cwd front typecheck

# Тестирование (требует just db-stand, тесты используют TEST_DATABASE_URL)
test:
    uv run --directory back pytest
    bun run --cwd front test

# Интеграционное тестирование (требует just prod и заполненную БД).
e2e:
    bun run --cwd front test:e2e --project=smoke

# # Локальный запуск на хосте бэкенда и фронтенда
# # (пока не было необходимости)
# back:
#     uv run --directory back granian --interface asgi --reload --reload-ignore-dirs logs src.main:app --port {{ env_var("BACKEND_PORT") }}

# front:
#     bun run --cwd front dev --hostname 127.0.0.1 --port {{ env_var("FRONT_PORT") }}

# КОМАНДЫ, МОДИФИЦИРУЮЩИЕ БД. ЗАПУСКАТЬ КРАЙНЕ ОСТОРОЖНО!
# Полное пересоздание схемы и сидирование базовых данных (проекты, справочники, пользователи)
seed:
    uv run --directory back -m src.scripts.seed_database --reset

# Пересоздаёт только таблицы проекта «Ремонт» (без drop schema и без
# app_users) и пересидирует справочники и небольшой демонстрационный план.
# «Ремонт»: пересоздание и пересидирование таблиц проекта
seed-renovation:
    uv run --directory back -m src.scripts.seed_database --renovation

# Копирует исходные таблицы КППК (raw.kppk_*) в схему программы,
# пересобирает «Продуктовые позиции» из product_matrix.sql (пары продукт × ДЗО
# и их акцизы), ПЕРЕЗАПИСЫВАЕТ строки «Реализации»/«Себестоимости» за период
# с сентября 2023 по декабрь следующего года и пересчитывает себестоимость.
# Если исходных таблиц нет (чистая/CI-база), создаёт их из back/src/kppk/data/ и наполняет
# демо-строками. Временное решение — должно исчезнуть, когда данные в исходной БД нормализуются.
# КППК: источники, продуктовая матрица и периоды
seed-kppk:
    uv run --directory back -m src.scripts.seed_kppk

# Логистика: только данные, которые ведутся на нашей стороне — проект,
# справочник классов опасности (1..9) и администратор (Евтушенко).
# Внешняя схема dict не читается и не изменяется.
seed-logistics:
    uv run --directory back -m src.scripts.seed_logistics

# Мэппинги: только данные, которые ведутся на нашей стороне — проект и
# администратор. Внешняя схема dict не читается и не изменяется.
seed-mappings:
    uv run --directory back -m src.scripts.seed_mappings

# Логистика, ТОЛЬКО ДЛЯ ЛОКАЛЬНОЙ РАЗРАБОТКИ: создаёт недостающие таблицы
# внешней схемы dict (countries, orgs, transport_types, vehicle_types,
# transport_types_vehicle_types, product_groups, uom) и наполняет их
# демонстрационными строками. Без них «Ставки» и «Мэппинги» не работают:
# миграции 0035/0046 и каждый запрос читают эту схему. Ничего не удаляет и не
# изменяет; перед загрузкой настоящих дампов
# созданные таблицы нужно удалить вручную.
seed-dev-dict:
    uv run --directory back -m src.scripts.seed_dev_dict --yes

# Разовый пересчёт и сохранение расчётных полей
# (и идентификаторов) рабочего плана проекта Ремонт. Нужно после импорта/адопции
# данных и после изменения формул; на PostgreSQL 14 схему менять не нужно.
# «Ремонт»: пересчёт расчётных полей плана
recompute-renovation-plan:
    uv run --directory back -m src.scripts.recompute_renovation_plan

# LEGACY / host-deps path. Kept for developers: needs `uv` + a synced back/.venv
# on the host. Operators use `just migrate-docker` — freshly rebuilt prod image.
migrate:
    uv run --directory back -m migrations.upgrade

# Production one-off migration from a freshly built prod image (no separate
# migrate target). The host gate checks the target before compose is called;
# the container preflight repeats it and prints host/port/schema — never a password.
migrate-docker:
    {{GATE}} migrate
    {{BUILD}}
    {{DOCKER_ONE_OFF}} run --rm --no-deps {{TARGET_ENV}} back python -m src.scripts.migration_preflight
    {{DOCKER_ONE_OFF}} run --rm --no-deps {{TARGET_ENV}} back python -m migrations.upgrade

# Read-only revision check through the freshly built image and target contract.
migrate-docker-current:
    {{GATE}} migrate
    {{BUILD}}
    {{DOCKER_ONE_OFF}} run --rm --no-deps {{TARGET_ENV}} back python -m src.scripts.migration_preflight
    {{DOCKER_ONE_OFF}} run --rm --no-deps {{TARGET_ENV}} back python -m alembic current

# ── Docker seeds (freshly built image, same preflight, one --no-deps container) ──
# SAFE / IDEMPOTENT. ALLOW_SEED=1 is required for EVERY recipe here. Local or
# host-published targets also need ALLOW_LOCAL_DB=1. The destructive variants
# (--reset, --renovation, seed_kppk) are SEPARATE recipes requiring
# ALLOW_DESTRUCTIVE_SEED=1 as well; they are never reachable from these safe ones.
@seed-docker:
    {{GATE}} seed
    {{BUILD}}
    {{DOCKER_ONE_OFF}} run --rm --no-deps {{TARGET_ENV}} {{SEED_E2E_ENV}} back python -m src.scripts.migration_preflight
    {{DOCKER_ONE_OFF}} run --rm --no-deps {{TARGET_ENV}} {{SEED_E2E_ENV}} back python -m src.scripts.seed_database

@seed-docker-data:
    {{GATE}} seed
    {{BUILD}}
    {{DOCKER_ONE_OFF}} run --rm --no-deps {{TARGET_ENV}} {{SEED_E2E_ENV}} back python -m src.scripts.migration_preflight
    {{DOCKER_ONE_OFF}} run --rm --no-deps {{TARGET_ENV}} {{SEED_E2E_ENV}} back python -m src.scripts.seed_database --data-only

@seed-docker-dev-dict:
    {{GATE}} seed
    {{BUILD}}
    {{DOCKER_ONE_OFF}} run --rm --no-deps {{TARGET_ENV}} back python -m src.scripts.migration_preflight
    {{DOCKER_ONE_OFF}} run --rm --no-deps {{TARGET_ENV}} back python -m src.scripts.seed_dev_dict --yes

@seed-docker-logistics:
    {{GATE}} seed
    {{BUILD}}
    {{DOCKER_ONE_OFF}} run --rm --no-deps {{TARGET_ENV}} back python -m src.scripts.migration_preflight
    {{DOCKER_ONE_OFF}} run --rm --no-deps {{TARGET_ENV}} back python -m src.scripts.seed_logistics

@seed-docker-mappings:
    {{GATE}} seed
    {{BUILD}}
    {{DOCKER_ONE_OFF}} run --rm --no-deps {{TARGET_ENV}} back python -m src.scripts.migration_preflight
    {{DOCKER_ONE_OFF}} run --rm --no-deps {{TARGET_ENV}} back python -m src.scripts.seed_mappings

# Read-only: alembic current + a presence count of the seeded marker tables.
@seed-docker-current:
    {{GATE}} seed
    {{BUILD}}
    {{DOCKER_ONE_OFF}} run --rm --no-deps {{TARGET_ENV}} back python -m src.scripts.migration_preflight
    {{DOCKER_ONE_OFF}} run --rm --no-deps {{TARGET_ENV}} back python -m alembic current
    {{DOCKER_ONE_OFF}} run --rm --no-deps {{TARGET_ENV}} back python -m src.scripts.seed_presence

# ── DESTRUCTIVE Docker seeds — disposable stands ONLY ─────────────────────────
# Each requires ALLOW_SEED=1 AND ALLOW_DESTRUCTIVE_SEED=1 (and ALLOW_LOCAL_DB=1
# for local targets). --renovation TRUNCATEs 3 renovation tables; seed_kppk
# TRUNCATEs/rebuilds the KPPK-owned tables; --reset DROPS THE SCHEMA CASCADE.
# Never point any of these at a production or shared database.
@seed-docker-renovation:
    {{GATE}} seed --destructive
    {{BUILD}}
    {{DOCKER_ONE_OFF}} run --rm --no-deps {{TARGET_ENV}} {{SEED_E2E_ENV}} back python -m src.scripts.migration_preflight
    {{DOCKER_ONE_OFF}} run --rm --no-deps {{TARGET_ENV}} {{SEED_E2E_ENV}} back python -m src.scripts.seed_database --renovation

@seed-docker-kppk:
    {{GATE}} seed --destructive
    {{BUILD}}
    {{DOCKER_ONE_OFF}} run --rm --no-deps {{TARGET_ENV}} back python -m src.scripts.migration_preflight
    {{DOCKER_ONE_OFF}} run --rm --no-deps {{TARGET_ENV}} back python -m src.scripts.seed_kppk

@seed-docker-reset:
    {{GATE}} seed --destructive
    {{BUILD}}
    {{DOCKER_ONE_OFF}} run --rm --no-deps {{TARGET_ENV}} {{SEED_E2E_ENV}} back python -m src.scripts.migration_preflight
    {{DOCKER_ONE_OFF}} run --rm --no-deps {{TARGET_ENV}} {{SEED_E2E_ENV}} back python -m src.scripts.seed_database --reset

# Генерация черновика новой миграции от моделей (alembic)
revision message:
    uv run --directory back alembic revision --autogenerate -m "{{message}}"
