#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

TARGET_FPS="${1:-60}"
CONFIG_PATH="${2:-${SCRIPT_DIR}/oscap_config.json}"
PIDFILE="/tmp/oscap_background.pid"
LOGFILE="/tmp/oscap_background.log"

# 1. Stop any existing OSCAP background instance cleanly
if [[ -f "${PIDFILE}" ]]; then
    OLD_PID="$(cat "${PIDFILE}" 2>/dev/null || true)"
    if [[ -n "${OLD_PID}" ]] && kill -0 "${OLD_PID}" 2>/dev/null; then
        kill -TERM "${OLD_PID}" 2>/dev/null || true
        for _ in {1..30}; do
            if ! kill -0 "${OLD_PID}" 2>/dev/null; then
                break
            fi
            sleep 0.05
        done
    fi
    rm -f "${PIDFILE}"
fi

# 2. Locate oscap_cli binary (or build automatically if missing)
CLI_BIN=""
for candidate in \
    "${SCRIPT_DIR}/cpp-backend/build/oscap_cli" \
    "${SCRIPT_DIR}/build/oscap_cli" \
    "${REPO_ROOT}/build/oscap_cli" \
    "${SCRIPT_DIR}/oscap_cli"; do
    if [[ -x "${candidate}" ]]; then
        CLI_BIN="${candidate}"
        break
    fi
done

if [[ -z "${CLI_BIN}" ]]; then
    bash "${SCRIPT_DIR}/cpp-backend/loop/build_linux.sh" >> "${LOGFILE}" 2>&1
    CLI_BIN="${SCRIPT_DIR}/cpp-backend/build/oscap_cli"
fi

if [[ ! -x "${CLI_BIN}" ]]; then
    echo "[ERROR] oscap_cli binary not found at ${CLI_BIN}" >> "${LOGFILE}"
    exit 1
fi

# 3. Launch detached headless background service with Studio's FPS cap & config
cd "${SCRIPT_DIR}"
nohup env -u LD_LIBRARY_PATH -u GTK_PATH -u GIO_MODULE_DIR \
    "${CLI_BIN}" \
    --fps "${TARGET_FPS}" \
    --config "${CONFIG_PATH}" \
    --pidfile "${PIDFILE}" \
    > "${LOGFILE}" 2>&1 < /dev/null &

exit 0
