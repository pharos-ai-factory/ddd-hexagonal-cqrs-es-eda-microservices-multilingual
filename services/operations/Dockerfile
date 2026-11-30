FROM python:3.14-slim
COPY --from=ghcr.io/astral-sh/uv:0.12.19 /uv /usr/local/bin/uv
WORKDIR /app
COPY services/operations/pyproject.toml services/operations/uv.lock ./
ARG CAFE_PYTHON_COVERAGE=0
RUN set --; \
    if [ "$CAFE_PYTHON_COVERAGE" = '1' ]; then set -- --group coverage; fi; \
    uv sync --frozen --no-default-groups --no-build --no-install-project "$@" && \
    useradd --uid 10001 --create-home reference
COPY services/operations/src ./src
ENV PYTHONPATH=/app/src
USER 10001:10001
CMD ["/app/.venv/bin/uvicorn", "operations.apps.service:create_app", "--factory", "--host", "0.0.0.0", "--port", "8080"]
