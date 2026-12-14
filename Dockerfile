# Используем официальный образ Python
FROM python:3.12-slim

# Устанавливаем переменные окружения, чтобы Python не создавал мусорные .pyc файлы и выводил логи сразу
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

# Устанавливаем рабочую директорию внутри контейнера
WORKDIR /app

# Копируем файл зависимостей и устанавливаем их
COPY requirements.txt /app/
RUN pip install --no-cache-dir -r requirements.txt

# Копируем весь остальной проект в контейнер
COPY . /app/

# Открываем порт 8000
EXPOSE 8000

# Команда для запуска сервера Django (0.0.0.0 обязательно для доступа снаружи контейнера)
CMD ["python", "manage.py", "runserver", "0.0.0.0:8000"]