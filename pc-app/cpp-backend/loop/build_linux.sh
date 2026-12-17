#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKEND_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
PC_APP_DIR="$(cd "${BACKEND_DIR}/.." && pwd)"

echo "=== Building OSCAP Linux C++ Backend (liboscap_core.so + oscap_cli) ==="
cmake -S "${BACKEND_DIR}" -B "${BACKEND_DIR}/build" -DCMAKE_BUILD_TYPE=Release
cmake --build "${BACKEND_DIR}/build" -j"$(nproc)"

cp -f "${BACKEND_DIR}/build/liboscap_core.so" "${PC_APP_DIR}/liboscap_core.so"

echo ""
echo "=== Verifying Python ctypes load of ${PC_APP_DIR}/liboscap_core.so ==="
env -u LD_LIBRARY_PATH -u GTK_PATH -u GIO_MODULE_DIR python3 -c "
import ctypes
lib = ctypes.CDLL('${PC_APP_DIR}/liboscap_core.so')
lib.oscap_create.restype = ctypes.c_void_p
lib.oscap_destroy.argtypes = [ctypes.c_void_p]
lib.oscap_get_backend_name.argtypes = [ctypes.c_void_p]
lib.oscap_get_backend_name.restype = ctypes.c_char_p
h = lib.oscap_create()
print('[SUCCESS] Loaded C++ backend:', lib.oscap_get_backend_name(h).decode())
lib.oscap_destroy(h)
"
