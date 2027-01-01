#!/usr/bin/env bash
set -euo pipefail

# AetherOS Masaüstü Düzeni Değiştirici (Windows / macOS)
# Ekstra ağır dock yazılımı olmadan Xfce4-panel ve xfwm4 ayarlarını günceller.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"

DRY_RUN=false
if [[ "${AETHEROS_DRY_RUN:-0}" == "1" ]]; then
    DRY_RUN=true
fi

usage() {
    printf 'Kullanım: %s [--dry-run] <windows|macos>\n' "$0" >&2
    exit 1
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --dry-run)
            DRY_RUN=true
            shift
            ;;
        windows|macos)
            LAYOUT="$1"
            shift
            ;;
        *)
            usage
            ;;
    esac
done

if [[ -z "${LAYOUT:-}" ]]; then
    usage
fi

resolve_profile_dir() {
    local candidate
    for candidate in \
        "${REPO_ROOT}/config/desktop/profiles/${LAYOUT}" \
        "/opt/aetheros/profiles/${LAYOUT}" \
        "${HOME}/profiles/${LAYOUT}" \
        "/etc/skel/profiles/${LAYOUT}"
    do
        if [[ -d "${candidate}" ]]; then
            printf '%s\n' "${candidate}"
            return 0
        fi
    done
    printf 'HATA: %s profili bulunamadı.\n' "${LAYOUT}" >&2
    exit 1
}

PROFILE_DIR="$(resolve_profile_dir)"
XFCONF_DIR="${HOME}/.config/xfce4/xfconf/xfce-perchannel-xml"
STATE_FILE="${HOME}/.config/aetheros/layout.conf"

run_step() {
    if [[ "${DRY_RUN}" == "true" ]]; then
        printf '[DRY-RUN] %s\n' "$*"
    else
        "$@"
    fi
}

apply_windows_xfconf() {
    run_step xfconf-query -c xfwm4 -p /general/button_layout -n -t string -s "O|HMC"
    run_step xfconf-query -c xfwm4 -p /general/title_alignment -n -t string -s "left"
    run_step xfconf-query -c xfce4-panel -p /panels -n -a -t int -s 1
    run_step xfconf-query -c xfce4-panel -p /panels/panel-1/position -n -t string -s "p=8;x=0;y=0"
    run_step xfconf-query -c xfce4-panel -p /panels/panel-1/size -n -t uint -s 42
    run_step xfconf-query -c xfce4-panel -p /panels/panel-1/length -n -t uint -s 100
}

apply_macos_xfconf() {
    run_step xfconf-query -c xfwm4 -p /general/button_layout -n -t string -s "CHM|"
    run_step xfconf-query -c xfwm4 -p /general/title_alignment -n -t string -s "center"
    run_step xfconf-query -c xfce4-panel -p /panels -n -a -t int -s 1 -t int -s 2
    run_step xfconf-query -c xfce4-panel -p /panels/panel-1/position -n -t string -s "p=6;x=0;y=0"
    run_step xfconf-query -c xfce4-panel -p /panels/panel-1/size -n -t uint -s 28
    run_step xfconf-query -c xfce4-panel -p /panels/panel-2/position -n -t string -s "p=10;x=0;y=0"
    run_step xfconf-query -c xfce4-panel -p /panels/panel-2/size -n -t uint -s 52
    run_step xfconf-query -c xfce4-panel -p /panels/panel-2/length -n -t uint -s 1
    run_step xfconf-query -c xfce4-panel -p /panels/panel-2/length-adjust -n -t bool -s true
}

main() {
    if [[ "${DRY_RUN}" == "false" ]] && ! command -v xfconf-query >/dev/null 2>&1; then
        printf 'HATA: xfconf-query bulunamadı. Önizleme için --dry-run kullanın.\n' >&2
        exit 1
    fi

    run_step mkdir -p "${XFCONF_DIR}" "${HOME}/.config/aetheros"
    if [[ "${DRY_RUN}" == "false" ]]; then
        pkill xfconfd 2>/dev/null || true
    else
        printf '[DRY-RUN] pkill xfconfd || true\n'
    fi

    run_step cp -f "${PROFILE_DIR}/xfce4-panel.xml" "${XFCONF_DIR}/xfce4-panel.xml"
    run_step cp -f "${PROFILE_DIR}/xfwm4.xml" "${XFCONF_DIR}/xfwm4.xml"

    if [[ "${LAYOUT}" == "windows" ]]; then
        apply_windows_xfconf
    else
        apply_macos_xfconf
    fi

    if [[ "${DRY_RUN}" == "true" ]]; then
        printf '[DRY-RUN] printf "%s\\n" > "%s"\n' "${LAYOUT}" "${STATE_FILE}"
        printf '[DRY-RUN] xfce4-panel --restart\n'
    else
        printf '%s\n' "${LAYOUT}" > "${STATE_FILE}"
        xfce4-panel --restart >/dev/null 2>&1 &
    fi

    printf 'Masaüstü düzeni hazır: %s\n' "${LAYOUT}"
}

main
