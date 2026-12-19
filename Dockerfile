# One image for both processes; the command selects which: `mcp-giu web` (default) or `mcp-giu worker`.
FROM python:3.12-slim-trixie

# Headless LibreOffice converts PPTX to PDF for slide images (D07).
RUN apt-get update \
    && apt-get install -y --no-install-recommends libreoffice-impress-nogui \
    && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:0.13.15 /uv /uvx /usr/local/bin/

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Dependencies first, so a code change doesn't reinstall them.
COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --locked --no-install-project

# Tests are included so they can run inside the image (LibreOffice present).
COPY src ./src
COPY tests ./tests
RUN uv sync --locked

RUN useradd --create-home --uid 10001 app
# The shared file store (T028). A new named volume mounted here copies this owner,
# so uid 10001 can write to it in both the web and the worker container.
RUN mkdir -p /data/files && chown app:app /data/files
USER app

# The environment is fixed at build time: `uv run` must not try to sync it again,
# and pytest can't write its cache into the root-owned /app.
ENV PATH="/app/.venv/bin:$PATH" \
    UV_NO_SYNC=1 \
    PYTEST_ADDOPTS="-p no:cacheprovider"
# The web process listens on every interface inside the container (T051); publish
# the port on the host's loopback only, as docker-compose.yml does.
ENV WEB_HOST=0.0.0.0
EXPOSE 8000
CMD ["mcp-giu", "web"]
