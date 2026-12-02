# Grasp API with the built dashboard and SDK. Build from the repository root:
#   docker build -f deploy/Dockerfile -t grasp .

FROM node:22-slim AS web
WORKDIR /src
COPY sdk/package.json sdk/package-lock.json sdk/
RUN cd sdk && npm ci
COPY dashboard/package.json dashboard/package-lock.json dashboard/
RUN cd dashboard && npm ci
COPY sdk sdk
COPY dashboard dashboard
RUN cd sdk && npm run build && cd ../dashboard && npm run build

FROM python:3.12-slim AS api
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    GRASP_DASHBOARD_DIST=/srv/static/dashboard GRASP_SDK_DIST=/srv/static/sdk
WORKDIR /srv
# CPU-only torch keeps the image a fraction of the CUDA build's size.
RUN pip install --index-url https://download.pytorch.org/whl/cpu "torch>=2.2"
COPY pyproject.toml README.md ./
COPY grasp grasp
RUN pip install ".[gbm,llm,postgres]" && useradd --system --uid 10001 grasp
COPY --from=web /src/dashboard/dist /srv/static/dashboard
COPY --from=web /src/sdk/dist /srv/static/sdk
USER grasp
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health')"
# GRASP_STAGE picks which services this container runs (all, ingest, detect, decide, deliver, prove).
CMD ["sh", "-c", "grasp serve --stage ${GRASP_STAGE:-all} --host 0.0.0.0 --port 8000"]
