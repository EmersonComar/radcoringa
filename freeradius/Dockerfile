FROM freeradius/freeradius-server:3.2.6

RUN apt-get update && \
    apt-get install -y freeradius-mysql mariadb-client gettext-base vim && \
    rm -rf /var/lib/apt/lists/*

COPY mods-enabled/sql /etc/freeradius/sql.template

COPY sites-enabled/default /etc/freeradius/sites-enabled/default
COPY mods-config/sql/main/mysql/queries.conf /etc/freeradius/mods-config/sql/main/mysql/queries.conf
COPY clients.conf /etc/freeradius/clients.conf

COPY docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh
RUN chmod +x /usr/local/bin/docker-entrypoint.sh

# Não usamos EAP/802.1X (só PAP/CHAP via RadSec) — o módulo eap vem com o
# tls-config apontando pra ${certdir}/server.pem com uma senha fixa
# ("whatever", o cert de demonstração do FreeRADIUS), o que conflita com o
# nosso server.pem de verdade (sem senha, ver coringa/radsec.py). Mais
# simples desabilitar o módulo (e o site inner-tunnel, que só existe para
# EAP-TTLS/PEAP e depende dele) do que sincronizar senha nenhuma com ele.
RUN rm -f /etc/freeradius/mods-enabled/eap /etc/freeradius/mods-enabled/inner-eap \
          /etc/freeradius/sites-enabled/inner-tunnel

RUN chown -R freerad:freerad /etc/freeradius/

USER freerad

ENTRYPOINT ["docker-entrypoint.sh"]
CMD ["freeradius", "-f", "-l", "stdout"]