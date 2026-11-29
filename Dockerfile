FROM ghcr.io/astral-sh/uv:0.13.9 AS uv
FROM python:3.13-slim-bookworm

LABEL org.opencontainers.image.source="https://github.com/Songjag/Vidsight-YouTube-Analysis-Skill" \
      org.opencontainers.image.licenses="MIT" \
      io.modelcontextprotocol.server.name="io.github.Songjag/vidsight"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH"

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 vidsight \
    && install -d -o vidsight -g vidsight /home/vidsight/.cache/vidsight
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock README.md LICENSE ./
COPY src/ ./src/
RUN uv sync --locked --no-dev --no-editable && uv cache clean

USER vidsight
ENV HOME=/home/vidsight
ENTRYPOINT ["vidsight"]
CMD ["serve"]
