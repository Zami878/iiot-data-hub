# One Dockerfile for every Python service in the uv workspace (ADR-001).
# Build with: --build-arg SERVICE=<workspace package name>, e.g. simulator.
#
# Two stages: the "build" stage has uv and installs dependencies; the final stage copies
# only the finished virtual environment, so no build tools end up in the running image.

FROM ghcr.io/astral-sh/uv:0.13.10@sha256:a3ea1357342c1a4bf9a0c53a3deb1b55379aefa037338d8113d5771efa01774f AS uv

FROM python:3.14-slim@sha256:f57c4c23b985d95deea5bc5249e2f9c8a512b4cc9d5d3fd31900cbd2f5f0a604 AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
ARG SERVICE
COPY pyproject.toml uv.lock ./
COPY libs libs
COPY services services
# The training package is a workspace member, so uv needs its code to resolve the workspace;
# model files are excluded (.dockerignore) and mounted at runtime instead.
COPY ml ml
# --package: only this service's dependencies. --no-editable: copy our code into the venv,
# so the final image needs nothing but /app/.venv.
RUN uv sync --locked --no-dev --no-editable --package "${SERVICE}"

FROM python:3.14-slim@sha256:f57c4c23b985d95deea5bc5249e2f9c8a512b4cc9d5d3fd31900cbd2f5f0a604
ARG SERVICE
# Extra Debian packages a service needs at runtime, e.g. libgomp1 (OpenMP) for LightGBM.
ARG APT_PACKAGES=""
LABEL org.opencontainers.image.source="https://github.com/Zami878/iiot-data-hub" \
      org.opencontainers.image.title="${SERVICE}"
# 1. Apply Debian security updates: the official base image can lag behind fixes
#    (found by the Trivy scan in CI, e.g. CVE-2026-124851 in libzstd1).
# 2. Remove pip: a running service never installs packages, and pip's bundled copies of
#    urllib3/msgpack/setuptools were flagged by the scan despite our code not using them.
# 3. Run as an unprivileged user, never as root.
RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && if [ -n "${APT_PACKAGES}" ]; then apt-get install -y --no-install-recommends ${APT_PACKAGES}; fi \
    && rm -rf /var/lib/apt/lists/* \
    && python -m pip uninstall -y pip \
    && rm -rf /usr/local/lib/python3.14/ensurepip \
    && useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin app \
    && mkdir -p /data && chown 10001:10001 /data # writable spot for volumes (e.g. the audit log)
COPY --from=build /app/.venv /app/.venv
ENV PATH="/app/.venv/bin:${PATH}" PYTHONUNBUFFERED=1
USER 10001
