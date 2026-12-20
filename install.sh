#!/usr/bin/env bash
set -euo pipefail

if [[ ${EUID} -ne 0 ]]; then
  echo "需要 root 权限" >&2
  exit 1
fi

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PYTHON="/usr/bin/python3"
PROJECT_NAME="tyut-vpn4openconnect"
HELPER_NAME="tyut_vpn4openconnect_helper.py"
SERVICE_NAME="${PROJECT_NAME}-helper.service"
SHARE_DIR="/usr/local/share/${PROJECT_NAME}"
LIB_DIR="/usr/local/lib/${PROJECT_NAME}"
ETC_DIR="/etc/${PROJECT_NAME}"

need_file() {
  if [[ ! -f "$1" ]]; then
    echo "缺少文件：$1" >&2
    exit 1
  fi
}

need_file "${SCRIPT_DIR}/${HELPER_NAME}"
need_file "${SCRIPT_DIR}/${SERVICE_NAME}"
need_file "${SCRIPT_DIR}/certs/gsrsaovsslca2018.pem"
need_file "${SCRIPT_DIR}/userscript/${PROJECT_NAME}.user.js"

if [[ ! -x "${PYTHON}" ]]; then
  echo "未找到 /usr/bin/python3" >&2
  exit 1
fi

if ! "${PYTHON}" -c \
  'import sys; raise SystemExit(0 if sys.version_info >= (3, 7) else 1)' \
  >/dev/null 2>&1; then
  echo "python3 版本过低" >&2
  exit 1
fi

if ! command -v openconnect >/dev/null 2>&1; then
  echo "未找到 openconnect" >&2
  exit 1
fi

if ! openconnect --version 2>&1 | grep -q 'array'; then
  echo "openconnect 不支持 array 协议" >&2
  exit 1
fi

install -d -m 0755 "${LIB_DIR}" "${SHARE_DIR}" "${ETC_DIR}"

install -m 0755 "${SCRIPT_DIR}/${HELPER_NAME}" "${LIB_DIR}/${HELPER_NAME}"
install -m 0644 "${SCRIPT_DIR}/certs/gsrsaovsslca2018.pem" "${ETC_DIR}/gsrsaovsslca2018.pem"
install -m 0644 "${SCRIPT_DIR}/${SERVICE_NAME}" "/etc/systemd/system/${SERVICE_NAME}"

TOKEN_FILE="${ETC_DIR}/token"
if [[ ! -s "${TOKEN_FILE}" ]] || [[ "$(wc -c < "${TOKEN_FILE}")" -lt 24 ]]; then
  TOKEN="$("${PYTHON}" -c 'import secrets; print(secrets.token_urlsafe(32))')"
  printf '%s\n' "${TOKEN}" > "${TOKEN_FILE}"
fi
chmod 0600 "${TOKEN_FILE}"
TOKEN="$(tr -d '\r\n' < "${TOKEN_FILE}")"

install -d -m 0755 "${SHARE_DIR}/userscript"
"${PYTHON}" - "${SCRIPT_DIR}/userscript/${PROJECT_NAME}.user.js" \
  "${SHARE_DIR}/userscript/${PROJECT_NAME}.user.js" "${TOKEN}" <<'PY'
import sys

src, dst, token = sys.argv[1:4]
with open(src, encoding="utf-8") as handle:
    data = handle.read()
with open(dst, "w", encoding="utf-8") as handle:
    handle.write(data.replace("__TYUT_VPN4OPENCONNECT_TOKEN__", token))
PY
chmod 0644 "${SHARE_DIR}/userscript/${PROJECT_NAME}.user.js"

if command -v systemctl >/dev/null 2>&1 && [[ -d /run/systemd/system ]]; then
  systemctl daemon-reload
  if ! systemctl enable "${SERVICE_NAME}" >/dev/null; then
    echo "无法启用 ${SERVICE_NAME}" >&2
    exit 1
  fi
  if ! systemctl restart "${SERVICE_NAME}"; then
    echo "${SERVICE_NAME} 启动失败" >&2
    exit 1
  fi
  sleep 0.5
  if ! systemctl is-active --quiet "${SERVICE_NAME}"; then
    echo "${SERVICE_NAME} 启动失败" >&2
    exit 1
  fi
else
  echo "未检测到 systemd" >&2
  exit 1
fi

echo "安装完成"
