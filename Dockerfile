FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /srv/hotel
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd --system --uid 10001 hotel && mkdir data && chown hotel data
COPY backend/ backend/
COPY assistant/ assistant/
COPY frontend/ frontend/
USER hotel
CMD ["python", "-m", "backend.app", "--host", "0.0.0.0", "--port", "8000"]
