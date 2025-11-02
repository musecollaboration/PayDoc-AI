#!/bin/bash

# Быстрый запуск только основных сервисов для тестирования
echo "⚡ Быстрый запуск PayDoc AI (только основные сервисы)..."

# Создание .env если не существует
if [ ! -f .env ]; then
    echo "📝 Создание .env файла..."
    cat > .env << EOF
DATABASE_URL=postgresql+asyncpg://postgres:postgres@postgres:5432/paydoc_ai
REDIS_URL=redis://redis:6379/0
CELERY_BROKER_URL=redis://redis:6379/0
SECRET_KEY=dev-secret-key-change-in-production
ENVIRONMENT=development
LOG_LEVEL=INFO
SLACK_WEBHOOK_URL=https://hooks.slack.com/test
ACCOUNTING_API_URL=http://test-accounting:8080
ACCOUNTING_API_KEY=test-key
OCR_CACHE_TTL=3600
MAX_FILE_SIZE=10485760
ALLOWED_FILE_TYPES=application/pdf,image/jpeg,image/png
RATE_LIMIT_PER_MINUTE=60
PROMETHEUS_PORT=9090
EOF
fi

# Запуск только PostgreSQL и Redis
echo "🚀 Запуск базовых сервисов..."
docker-compose up -d postgres redis

echo "⏳ Ожидание готовности сервисов..."
sleep 10

echo "✅ Базовые сервисы запущены!"
echo "🌐 Доступ:"
echo "   PostgreSQL: localhost:5432"
echo "   Redis:      localhost:6379"
echo ""
echo "📝 Для запуска приложения локально:"
echo "   poetry install"
echo "   poetry run alembic upgrade head"
echo "   poetry run uvicorn app.main:app --reload"