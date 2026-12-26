FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY main.py demo.py ./
COPY static/ ./static/
# Cloud Run indica el puerto en la variable PORT (por defecto 8080)
CMD exec uvicorn main:app --host 0.0.0.0 --port ${PORT:-8080}
