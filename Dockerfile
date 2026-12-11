FROM python:3.12-slim
WORKDIR /app
COPY admin.html admin-banner.png server.py index.html design2.html analytics.py rewards.py premium.py ./
RUN pip install --no-cache-dir flask requests gunicorn
CMD ["sh","-c","gunicorn -w 1 --threads 8 --timeout 120 -b 0.0.0.0:${PORT:-10000} server:app"]
