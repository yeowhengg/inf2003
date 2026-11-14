FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY backend/requirements.txt /app/backend/requirements.txt
RUN pip install --no-cache-dir -r /app/backend/requirements.txt

RUN useradd --create-home appuser

COPY backend/ /app/backend/
COPY frontend/ /app/frontend/
COPY ETL/ /app/ETL/

USER appuser
WORKDIR /app/backend

EXPOSE 7777

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "7777"]
