#!/usr/bin/env bash
# Общие функции скриптов проекта. Подключается через `source`; не запускается отдельно.

ROOT_DIR="${ROOT_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)}"
ENV_FILE="${ENV_FILE:-$ROOT_DIR/.env}"
COMPOSE_FILE="${COMPOSE_FILE:-$ROOT_DIR/infra/compose.yaml}"
LOCAL_DIR="${LOCAL_DIR:-$ROOT_DIR/.local}"
TLS_DIR="${TLS_DIR:-$LOCAL_DIR/tls}"
RUN_DIR="${RUN_DIR:-$LOCAL_DIR/run}"
PROJECT_NAME="aiinterview"
DOCKER_CONTEXT="${AIINTERVIEW_DOCKER_CONTEXT:-orbstack}"

log() { printf '%s\n' "$*"; }
warn() { printf 'WARN: %s\n' "$*" >&2; }
die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

require_cmd() {
    command -v "$1" >/dev/null 2>&1 || die "не найдена команда '$1'"
}

require_docker_context() {
    require_cmd docker
    docker --context "$DOCKER_CONTEXT" info >/dev/null 2>&1 \
        || die "Docker context '$DOCKER_CONTEXT' недоступен; проверьте OrbStack/Docker, не меняя глобальные настройки"
}

load_env() {
    [ -f "$ENV_FILE" ] || die "нет $ENV_FILE; выполните ./scripts/setup"
    set -a
    # shellcheck disable=SC1090
    . "$ENV_FILE"
    set +a
    DOCKER_CONTEXT="${AIINTERVIEW_DOCKER_CONTEXT:-orbstack}"
}

require_project_env() {
    load_env
    [ -n "${AIINTERVIEW_API_PORT:-}" ] || die "AIINTERVIEW_API_PORT не задан; выполните ./scripts/setup"
    [ -n "${AIINTERVIEW_TLS_PORT:-}" ] || die "AIINTERVIEW_TLS_PORT не задан; выполните ./scripts/setup"
    for name in DJANGO_SECRET_KEY POSTGRES_PASSWORD REDIS_PASSWORD; do
        eval "value=\${$name:-}"
        [ -n "$value" ] || die "$name не заполнен; выполните ./scripts/setup"
    done
}

compose() {
    docker --context "$DOCKER_CONTEXT" compose \
        --env-file "$ENV_FILE" \
        -p "$PROJECT_NAME" \
        -f "$COMPOSE_FILE" \
        "$@"
}

port_listener_pids() {
    local port="$1"
    lsof -nP -iTCP:"$port" -sTCP:LISTEN -t 2>/dev/null | tr '\n' ' ' || true
}

port_is_project() {
    local port="$1"
    docker --context "$DOCKER_CONTEXT" ps \
        --filter "label=com.docker.compose.project=$PROJECT_NAME" \
        --filter "publish=$port" \
        --format '{{.Names}}' 2>/dev/null | grep -q .
}

# Не завершает чужие процессы: сообщает PID и предлагает изменить порт.
check_port_available() {
    local port="$1" label="$2" env_name="$3"
    local pids
    pids="$(port_listener_pids "$port")"
    if [ -z "$pids" ]; then
        return 0
    fi
    if port_is_project "$port"; then
        log "порт $port уже обслуживается контейнером проекта $PROJECT_NAME"
        return 0
    fi
    local pid_list=""
    local pid
    for pid in $pids; do
        pid_list="$pid_list PID=$pid($(ps -p "$pid" -o comm= 2>/dev/null || echo unknown))"
    done
    die "порт $label ($port) занят:$pid_list. Завершение чужих процессов запрещено; измените $env_name в $ENV_FILE или освободите порт самостоятельно"
}

project_volume_names() {
    docker --context "$DOCKER_CONTEXT" volume ls \
        --filter "label=com.docker.compose.project=$PROJECT_NAME" \
        --format '{{.Name}}'
}
