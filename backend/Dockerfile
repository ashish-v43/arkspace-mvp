FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Apply current Debian repository updates in the same layer, then discard apt metadata.
RUN apt-get update \
    && DEBIAN_FRONTEND=noninteractive apt-get upgrade -y \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

COPY backend/requirements.txt ./requirements.txt
RUN python -m pip install --no-cache-dir -r requirements.txt

COPY backend/app ./app

RUN groupadd --gid 10001 arkspace \
    && useradd --uid 10001 --gid arkspace --create-home --shell /usr/sbin/nologin arkspace \
    && mkdir -p /app/data /app/uploads /app/cache/fastembed \
    && chown -R arkspace:arkspace /app

USER arkspace:arkspace

EXPOSE 8000

CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --no-access-log"]
