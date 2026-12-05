FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml .
COPY common ./common
COPY payment_service ./payment_service
COPY order_service ./order_service
COPY notification_service ./notification_service
COPY traffic_generator.py .
RUN pip install --no-cache-dir .
EXPOSE 8001 8002 8003
CMD ["uvicorn", "payment_service.main:app", "--host", "0.0.0.0", "--port", "8001"]
