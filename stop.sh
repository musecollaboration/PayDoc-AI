#!/bin/bash

# PayDoc AI Stop Script
# Останавливает все сервисы PayDoc AI

echo "🛑 Остановка PayDoc AI..."
echo "========================"

# Остановка и удаление контейнеров
docker-compose down --remove-orphans

echo "🧹 Очистка (опционально):"
echo "   Volumes: docker-compose down -v"
echo "   Images:  docker system prune -a"

echo "✅ PayDoc AI остановлен!"