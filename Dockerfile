# ClashMap: the web app and the API in one container, for Cloud Run.
#
#   docker build -t clashmap .
#   docker run -p 8080:8080 -e STORAGE_BACKEND=local clashmap   # try it locally
#
# Stage 1 builds the frontend; stage 2 runs FastAPI, which serves the built
# frontend at / and the API under /api from one origin.

# -- 1. web app -----------------------------------------------------------------
FROM node:22-slim AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# -- 2. API ---------------------------------------------------------------------
FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PORT=8080 \
    STORAGE_BACKEND=firestore \
    LOCAL_STORAGE_DIR=/tmp/clashmap-data \
    STATIC_DIR=/app/frontend/dist
WORKDIR /app

# Dependencies first (from pyproject.toml), so code edits don't reinstall them.
# The code itself runs from /app rather than being pip-installed: it reads its
# prompts, sample documents and recorded demo run from beside the source.
COPY pyproject.toml ./
RUN python -c "import tomllib; p = tomllib.load(open('pyproject.toml', 'rb'))['project']; \
print('\n'.join(p['dependencies'] + p['optional-dependencies']['gcp']))" > /tmp/requirements.txt \
 && pip install -r /tmp/requirements.txt \
 && rm /tmp/requirements.txt

COPY backend ./backend
COPY --from=web /web/dist ./frontend/dist

RUN useradd --uid 10001 --no-create-home clashmap
USER clashmap

EXPOSE 8080
# One worker: analyses run on a thread pool inside this process, and Cloud Run
# scales by adding instances. Cloud Run sets PORT.
CMD ["sh", "-c", "exec uvicorn backend.app.main:app --host 0.0.0.0 --port ${PORT} --proxy-headers --forwarded-allow-ips='*'"]
