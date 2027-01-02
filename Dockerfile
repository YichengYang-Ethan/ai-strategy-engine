# The page and the worker in one image. See docs/deploy.md.
FROM ghcr.io/astral-sh/uv:0.9.27-trixie-slim@sha256:092677a252ebca5690c1c663c7354a8a44b7af0a71f93e3b3a4c210ba81e77fb AS python
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_NO_DEV=1 UV_PYTHON_INSTALL_DIR=/python UV_PYTHON_PREFERENCE=only-managed
WORKDIR /app
RUN uv python install 3.12
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --locked --no-install-project
COPY src src
RUN uv sync --locked

FROM node:22-trixie-slim@sha256:45721e27b64d8e502e2f73c1662ecc4ec1e21da6c750402cbff7b508b4e42298 AS page
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web .
RUN npm run build

FROM node:22-trixie-slim@sha256:45721e27b64d8e502e2f73c1662ecc4ec1e21da6c750402cbff7b508b4e42298
# ps tells whether the worker is alive. Codex is the language model, in the version the tests ran with.
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates procps && rm -rf /var/lib/apt/lists/* \
  && npm install -g @openai/codex@0.179.0 && npm cache clean --force \
  && mkdir /data && chown node:node /data
COPY --from=python /python /python
COPY --from=python /app /app
COPY --from=page /web/dist /app/web/dist
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1 SE_HOME=/data
USER node
VOLUME /data
EXPOSE 8321
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s \
  CMD ["node", "-e", "fetch(`http://127.0.0.1:${process.env.PORT || 8321}/healthz`).then(r => process.exit(r.ok ? 0 : 1), () => process.exit(1))"]
CMD ["se", "serve"]
