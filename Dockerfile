# One image for both processes; the command selects which: `mcp-giu web` (default) or `mcp-giu worker`.
# Base images are pinned by digest (T066 F10); the tag says which release the digest is.
FROM python:3.12-slim-trixie@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14

# Headless LibreOffice converts PPTX to PDF for slide images (D07).
# The Postgres connection verifies the server against only the roots Azure Database
# for PostgreSQL uses (sslmode=verify-full, T066 F9), taken from Debian's store.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates libreoffice-impress-nogui \
    && rm -rf /var/lib/apt/lists/* \
    && cat /etc/ssl/certs/DigiCert_Global_Root_G2.pem \
        /etc/ssl/certs/Microsoft_RSA_Root_Certificate_Authority_2017.pem \
        /etc/ssl/certs/Microsoft_ECC_Root_Certificate_Authority_2017.pem \
        >/etc/ssl/azure-postgres-roots.pem

COPY --from=ghcr.io/astral-sh/uv:0.13.15@sha256:9e1afff0fa28872489c48436636abdb8b81f1a7cb4ad2052e73cb28b834f0027 /uv /uvx /usr/local/bin/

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

# Fails the build if an OCR model is missing or has the wrong SHA-256 (T155).
RUN /app/.venv/bin/python -c "from giu_cms_mcp.extract.ocr_models import check_models; check_models()"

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
