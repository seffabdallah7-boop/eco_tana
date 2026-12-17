FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=5000

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

RUN useradd --create-home --uid 1000 ecotana \
    && mkdir -p /data \
    && chown -R ecotana:ecotana /app /data

USER ecotana

EXPOSE 5000
VOLUME ["/data"]

CMD ["python", "run.py"]
