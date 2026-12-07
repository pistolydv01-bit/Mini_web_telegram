FROM python:3.12-slim
WORKDIR /app
COPY server.py index.html analytics.py ./
RUN pip install --no-cache-dir flask requests gunicorn firebase-admin
CMD ["sh","-c","gunicorn -w 1 --threads 8 --timeout 120 -b 0.0.0.0:${PORT:-10000} server:app"]
