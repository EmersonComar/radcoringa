FROM python:3.14-alpine AS builder

RUN apk update && apk upgrade --no-cache \
    && apk add --no-cache build-base mariadb-connector-c-dev pkgconfig

COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /usr/local/bin/

WORKDIR /app

ENV UV_NO_DEV=1

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-install-project

COPY . .
RUN uv sync --frozen

FROM python:3.14-alpine

# docker-cli: usado por coringa/models.py (trigger_nas_reload) para reiniciar
# o container radcoringa-radius quando a tabela `nas` muda (ver
# docker-compose.yml, que monta /var/run/docker.sock aqui dentro).
# su-exec: deixa a imagem iniciar como root só o suficiente para o
# entrypoint ajustar o grupo do socket do Docker, depois soltando privilégio
# para o usuário "radcoringa" antes de rodar qualquer coisa da aplicação.
# openssl: coringa/radsec.py chama o binário `openssl` via subprocess para
# gerar/assinar/revogar a CA e os certificados de cliente do RadSec — a
# imagem python:3.14-alpine só traz a libcrypto/libssl usada pelo próprio
# Python, não o CLI.
RUN apk update && apk upgrade --no-cache \
    && apk add --no-cache mariadb-connector-c docker-cli su-exec openssl

COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /usr/local/bin/

WORKDIR /app

COPY --from=builder /app /app

RUN chmod +x docker-entrypoint.sh

RUN rm -rf /usr/local/lib/python3.14/site-packages/pip /usr/local/lib/python3.14/site-packages/pip-*.dist-info \
    /usr/local/bin/pip /usr/local/bin/pip3

RUN addgroup -S radcoringa && adduser -S -G radcoringa -h /app radcoringa \
    && chown -R radcoringa:radcoringa /app

# Fica como root de propósito — docker-entrypoint.sh ajusta o grupo do
# socket do Docker montado e solta privilégio (via su-exec) antes de
# executar qualquer coisa da aplicação. Ver comentários no entrypoint.
EXPOSE 8000
ENTRYPOINT ["./docker-entrypoint.sh"]
CMD ["uv", "run", "gunicorn", "core.wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "3", "--timeout", "60"]
