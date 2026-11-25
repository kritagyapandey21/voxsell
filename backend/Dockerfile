FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Dev image includes pytest. Production builds pass:
#   --build-arg REQUIREMENTS=requirements.txt
ARG REQUIREMENTS=requirements-dev.txt
COPY requirements*.txt ./
RUN pip install --no-cache-dir -r ${REQUIREMENTS}

COPY . .

EXPOSE 8000
# Migrations are a separate, explicit step (`make migrate`), never run on app boot:
# several replicas starting at once would race on the same migration.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
