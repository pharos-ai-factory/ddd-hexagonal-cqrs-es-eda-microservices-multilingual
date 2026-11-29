#!/bin/sh
set -eu
. /reference/read-secret.sh
RABBITMQ_DEFAULT_PASS=$(read_secret BROKER_PASSWORD)
export RABBITMQ_DEFAULT_PASS
install -d -m 0700 -o rabbitmq -g rabbitmq /run/rabbitmq-tls
install -m 0400 -o rabbitmq -g rabbitmq /run/secrets/BROKER_TLS_CERT /run/rabbitmq-tls/server.pem
install -m 0400 -o rabbitmq -g rabbitmq /run/secrets/BROKER_TLS_KEY /run/rabbitmq-tls/server.key
exec docker-entrypoint.sh rabbitmq-server
