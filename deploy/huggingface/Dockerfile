# ClashMap on Hugging Face Spaces (Docker SDK): a backup of the Cloud Run deploy.
#
# The Space holds only this file and README.md. The build downloads the public
# GitHub repository's tarball, so nothing else is uploaded to the Space. After main
# changes, use Settings -> Factory rebuild in the Space to pick it up.
#
# Storage is the local JSON store in /tmp, so saved analyses last until the
# Space restarts. The recorded run and "Check an AI answer" need no API key;
# live analyses need a GEMINI_API_KEY secret in the Space settings.

# -- 1. source and web app ------------------------------------------------------
FROM node:22-slim AS web
ARG REF=main
ADD https://github.com/shahzaibpanhwer-lgtm/clashmap/archive/refs/heads/${REF}.tar.gz /tmp/src.tar.gz
RUN mkdir /src && tar -xzf /tmp/src.tar.gz -C /src --strip-components=1 && rm /tmp/src.tar.gz
WORKDIR /src/frontend
RUN npm ci --no-audit --no-fund && npm run build

# -- 2. API ---------------------------------------------------------------------
FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PORT=7860 \
    STORAGE_BACKEND=local \
    JOB_QUEUE=thread \
    GEMINI_BACKEND=api_key \
    LOCAL_STORAGE_DIR=/tmp/clashmap-data \
    STATIC_DIR=/app/frontend/dist
WORKDIR /app

COPY --from=web /src/pyproject.toml ./
RUN python -c "import tomllib; print('\n'.join(tomllib.load(open('pyproject.toml', 'rb'))['project']['dependencies']))" \
    > /tmp/requirements.txt \
 && pip install -r /tmp/requirements.txt \
 && rm /tmp/requirements.txt

COPY --from=web /src/backend ./backend
COPY --from=web /src/frontend/dist ./frontend/dist

# Spaces run the container as user 1000.
RUN useradd --uid 1000 --create-home user
USER user

EXPOSE 7860
CMD ["sh", "-c", "exec uvicorn backend.app.main:app --host 0.0.0.0 --port ${PORT} --proxy-headers --forwarded-allow-ips='*'"]
