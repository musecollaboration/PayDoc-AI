#!/bin/bash

# PayDoc AI Startup Script
# Этот скрипт запускает весь стек PayDoc AI

set -e

echo "🚀 Запуск PayDoc AI..."
echo "===================="

# Проверка Docker
if ! command -v docker &> /dev/null; then
    echo "❌ Docker не установлен!"
    exit 1
fi

if ! command -v docker-compose &> /dev/null; then
    echo "❌ Docker Compose не установлен!"
    exit 1
fi

# Создание .env файла если не существует
if [ ! -f .env ]; then
    echo "📝 Создание .env файла..."
    cat > .env << EOF
# Database
DATABASE_URL=postgresql+asyncpg://paydoc_user:paydoc_password@postgres:5432/paydoc_ai
POSTGRES_DB=paydoc_ai
POSTGRES_USER=postgres
POSTGRES_PASSWORD=postgres

# Redis
REDIS_URL=redis://redis:6379/0
CELERY_BROKER_URL=redis://redis:6379/0

# Security
SECRET_KEY=your-super-secret-key-change-in-production

# Environment
ENVIRONMENT=development
LOG_LEVEL=INFO

# External APIs
SLACK_WEBHOOK_URL=https://hooks.slack.com/services/YOUR/SLACK/WEBHOOK
ACCOUNTING_API_URL=http://accounting-service:8080
ACCOUNTING_API_KEY=your-accounting-api-key

# OCR Settings
OCR_CACHE_TTL=3600

# File Upload
MAX_FILE_SIZE=10485760
ALLOWED_FILE_TYPES=application/pdf,image/jpeg,image/png

# Rate Limiting
RATE_LIMIT_PER_MINUTE=60

# Monitoring
PROMETHEUS_PORT=9090
EOF
    echo "✅ .env файл создан. Настройте переменные окружения!"
fi

# Загрузка переменных окружения
set -a
source .env
set +a

echo "🐳 Запуск Docker контейнеров..."

# Остановка существующих контейнеров
docker-compose down --remove-orphans

# Сборка и запуск
docker-compose --profile full up --build -d

echo "⏳ Ожидание готовности сервисов..."

# Ждем готовности PostgreSQL
echo "📊 Проверка PostgreSQL..."
timeout 60 bash -c 'until docker-compose exec postgres pg_isready -U postgres -d paydoc_ai; do sleep 1; done'

# Ждем готовности Redis
echo "📦 Проверка Redis..."
timeout 30 bash -c 'until docker-compose exec redis redis-cli ping; do sleep 1; done'

echo "🔄 Запуск миграций базы данных..."
docker-compose exec app alembic upgrade head

echo "✅ PayDoc AI успешно запущен!"
echo ""
echo "🌐 Сервисы доступны по адресам:"
echo "   API:        http://localhost:8000"
echo "   Docs:       http://localhost:8000/docs"
echo "   Monitoring: http://localhost:3000"
echo "   Metrics:    http://localhost:8000/metrics"
echo ""
echo "📊 Мониторинг:"
echo "   Grafana:    http://localhost:3000 (admin/admin)"
echo "   Prometheus: http://localhost:9090"
echo ""
echo "💾 Базы данных:"
echo "   PostgreSQL: localhost:5432"
echo "   Redis:      localhost:6379"
echo ""
echo "📝 Логи контейнеров:"
echo "   docker-compose logs -f [app|worker|postgres|redis|prometheus|grafana]"
echo ""
echo "🛑 Остановка:"
echo "   ./stop.sh или docker-compose down"