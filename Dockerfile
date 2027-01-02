# Dockerfile: the recipe for OrderDesk's image (one container: Render online, or any PC).
#
# Two stages:
#   1. "frontend": a temporary computer with Node. It turns frontend/ (.tsx) into plain files (dist/),
#      then it is thrown away with node_modules and every build tool.
#   2. the final image: Python + Postgres 16 + pgvector + our code + dist/ copied from stage 1.
#      Only this stage is kept and run.
#
# Instructions run top to bottom. Docker caches the result of each one and reuses it while its inputs
# have not changed, so we go from "rarely changes" (system packages) to "often changes" (our code):
# a code change then rebuilds in seconds instead of reinstalling everything.
#
# Build and look inside (from the project folder):
#   docker build -t orderdesk .
#   docker run --rm -it orderdesk bash
# Starting the whole app (Postgres, migrations, worker, API) comes with docker/start.sh (step 4).


# ---------------------------------------------------------------------------------------------------------------
# Stage 1: build the page. Same Node major version as CI (.github/workflows/ci.yml).
# ---------------------------------------------------------------------------------------------------------------
FROM node:22-bookworm-slim AS frontend

WORKDIR /app/frontend

# The dependency list first, alone: `npm ci` (slow) is only re-run when these two files change.
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci

# Then the page's code, and the build: `tsc -b` checks the types, `vite build` writes dist/.
COPY frontend/ ./
RUN npm run build


# ---------------------------------------------------------------------------------------------------------------
# Stage 2: the image that runs. Same Python version as CI.
# ---------------------------------------------------------------------------------------------------------------
FROM python:3.12-slim-bookworm

# Python: print logs at once (no buffering, so they show in Render's log tab), no .pyc files written.
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# Postgres 16 + pgvector from the PostgreSQL project's own package repository (Debian's own repository has
# another version). Same major version as our local database and CI (pgvector/pgvector:pg16).
# - create_main_cluster = false: don't create a database at install time; the start script creates ours.
# - curl is only needed to fetch the repository's signing key, so it is removed in the same step
#   (a file deleted in a later step would still take space in the image).
RUN mkdir -p /etc/postgresql-common \
 && echo "create_main_cluster = false" > /etc/postgresql-common/createcluster.conf \
 && apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates curl \
 && install -d /usr/share/postgresql-common/pgdg \
 && curl -fsSL https://www.postgresql.org/media/keys/ACCC4CF8.asc \
      -o /usr/share/postgresql-common/pgdg/apt.postgresql.org.asc \
 && echo "deb [signed-by=/usr/share/postgresql-common/pgdg/apt.postgresql.org.asc] https://apt.postgresql.org/pub/repos/apt bookworm-pgdg main" \
      > /etc/apt/sources.list.d/pgdg.list \
 && apt-get update \
 && apt-get install -y --no-install-recommends postgresql-16 postgresql-16-pgvector \
 && apt-get purge -y curl \
 && apt-get autoremove -y \
 && rm -rf /var/lib/apt/lists/*

# Never run as root (a hole in the app would give root inside the container), and Postgres refuses to run as root
# anyway. So: a normal user "app" (uid 1000) owns everything the app writes.
RUN useradd --create-home --uid 1000 app

WORKDIR /app

# Python libraries, BEFORE our code (layer cache): only re-run when pyproject.toml or constraints.txt change.
# - The list comes from pyproject.toml's [project] dependencies: the runtime ones only. The dev group
#   (pytest, ruff, reportlab) is not installed.
# - -c constraints.txt: the exact versions tested in CI (our lock file).
COPY pyproject.toml constraints.txt ./
RUN python -c "import tomllib; print('\n'.join(tomllib.load(open('pyproject.toml', 'rb'))['project']['dependencies']))" \
      > /tmp/requirements.txt \
 && pip install -r /tmp/requirements.txt -c constraints.txt \
 && rm /tmp/requirements.txt

# Our code. Not pip-installed: PYTHONPATH lets `import orderdesk` find it (as pytest's pythonpath does).
COPY src/ ./src/
COPY scripts/ ./scripts/
COPY docker/ ./docker/

# The finished page from stage 1. Only dist/: Node and node_modules stay in the thrown-away stage.
COPY --from=frontend /app/frontend/dist ./frontend/dist

# Settings for the container. These are NOT secrets: LLM keys and other secrets are set in Render's
# settings and reach the app as env vars at run time; they are never written in this file.
#   API_HOST / PORT / FRONTEND_DIR: read by scripts/run_api.py. Render replaces PORT with its own value.
#   FORWARDED_ALLOW_IPS: read by uvicorn. The private networks of the host's proxies are trusted to say the
#     visitor's IP (X-Forwarded-For); uvicorn takes the last address added by a proxy outside them, which a
#     visitor cannot fake. To check after the first deploy (step 6): the per-IP limit must see real IPs.
#   LOG_FORMAT=json: one JSON object per log line, with the shared IDs (observability step A1).
#   PGDATA: where the start script creates the built-in database (PC and CI; wiped at each restart).
#     APP_DATABASE_URL points to it. Online, Render's settings replace it with the Supabase address, and the
#     start script then skips the built-in Postgres.
ENV PYTHONPATH=/app/src \
    PATH=/usr/lib/postgresql/16/bin:$PATH \
    API_HOST=0.0.0.0 \
    PORT=7860 \
    FRONTEND_DIR=/app/frontend/dist \
    FORWARDED_ALLOW_IPS=10.0.0.0/8,172.16.0.0/12,192.168.0.0/16 \
    ERP_BACKEND=demo \
    LOG_FORMAT=json \
    PGDATA=/home/app/pgdata \
    STORAGE_DIR=/home/app/storage \
    APP_DATABASE_URL=postgresql://app@127.0.0.1:5432/orderdesk

# From here on, nothing runs as root.
USER app

# Documentation only: the port the app listens on by default (PORT). Render sends visitors to its own PORT.
EXPOSE 7860

# What the container runs when it starts: Postgres → migrations → worker → API (see docker/start.sh).
# The exec form (a JSON list) makes bash process 1, so it receives the stop signal and passes it on.
CMD ["bash", "docker/start.sh"]
