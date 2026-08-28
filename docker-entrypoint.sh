#!/bin/sh
set -e

# Se o socket do Docker do host estiver montado (ver docker-compose.yml —
# necessário para coringa/models.py reiniciar o container radcoringa-radius
# quando a tabela `nas` muda, em trigger_nas_reload/_restart_container_background),
# alinha o grupo "radcoringa" ao GID real do dono do socket no host. Sem
# isso, o usuário sem privilégios "radcoringa" não consegue falar com o
# Docker do host mesmo com o socket montado.
if [ -S /var/run/docker.sock ]; then
    SOCK_GID=$(stat -c '%g' /var/run/docker.sock)
    HOST_GROUP=$(getent group "$SOCK_GID" | cut -d: -f1)
    if [ -z "$HOST_GROUP" ]; then
        addgroup -g "$SOCK_GID" docker-host
        HOST_GROUP=docker-host
    fi
    adduser radcoringa "$HOST_GROUP" 2>/dev/null || true
fi

echo "[entrypoint] Aplicando migrações..."
su-exec radcoringa uv run python manage.py migrate --noinput

echo "[entrypoint] Aplicando collectstatic..."
su-exec radcoringa uv run python manage.py collectstatic --noinput

echo "[entrypoint] Iniciando RADCoringa..."
exec su-exec radcoringa "$@"
