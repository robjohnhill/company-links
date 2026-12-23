# Owned by docs/deployment/deployment.md. Features don't change this file.
FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt /app/
RUN pip install --no-cache-dir -r requirements.txt
COPY src/ /app/src/
ENV PYTHONPATH=/app/src PYTHONUNBUFFERED=1
WORKDIR /work
USER nobody
ENTRYPOINT ["python", "-m", "links"]
