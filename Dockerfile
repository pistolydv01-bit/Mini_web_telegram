FROM python:3.12-slim
WORKDIR /app
COPY server.py index.html ./
RUN pip install --no-cache-dir flask requests gunicorn
CMD ["sh", "-c", "gunicorn --workers 1 --threads 8 --bind 0.0.0.0:${PORT:-10000} server:app"]
