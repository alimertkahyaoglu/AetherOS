#!/usr/bin/env bash
set -euo pipefail

# AetherOS ISO Build Script
# Debian Stable (Bookworm) + Xfce tabanlı ultra hafif canlı/kurulabilir ISO üretici.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
BUILD_DIR="${SCRIPT_DIR}"
OUTPUT_DIR="${REPO_ROOT}/dist"

log() {
    printf '[AetherOS Build] %s\n' "$*"
}

require_cmd() {
    if ! command -v "$1" >/dev/null 2>&1; then
        printf 'HATA: Gerekli araç bulunamadı: %s\n' "$1" >&2
        printf 'Kurulum (Debian/Ubuntu): sudo apt-get install -y live-build debootstrap squashfs-tools xorriso\n' >&2
        exit 1
    fi
}

check_root() {
    if [[ "${EUID}" -ne 0 ]]; then
        printf 'HATA: live-build chroot işlemleri için root yetkisi gerekir. Lütfen sudo ile çalıştırın.\n' >&2
        exit 1
    fi
}

stage_rootfs_overlay() {
    local includes_dir="${BUILD_DIR}/config/includes.chroot"
    log "Desktop, MIME ve AetherOS uygulamaları chroot katmanına hazırlanıyor..."

    rm -rf \
        "${includes_dir}/etc/skel" \
        "${includes_dir}/opt/aetheros" \
        "${includes_dir}/usr/local/bin/aetheros-"* \
        "${includes_dir}/usr/share/applications/aetheros-"* \
        "${includes_dir}/usr/share/mime/packages/aetheros-"*

    mkdir -p \
        "${includes_dir}/etc/skel" \
        "${includes_dir}/etc/aetheros" \
        "${includes_dir}/opt/aetheros/apps" \
        "${includes_dir}/opt/aetheros/profiles" \
        "${includes_dir}/usr/local/bin" \
        "${includes_dir}/usr/share/applications" \
        "${includes_dir}/usr/share/mime/packages"

    # Varsayılan kullanıcı dotfiles (/etc/skel) ve masaüstü profilleri
    cp -a "${REPO_ROOT}/config/desktop/." "${includes_dir}/etc/skel/"
    cp -a "${REPO_ROOT}/config/desktop/profiles/." "${includes_dir}/opt/aetheros/profiles/"

    # MIME ve .desktop tanımları
    cp -a "${REPO_ROOT}/config/mime/aetheros-exe.xml" "${includes_dir}/usr/share/mime/packages/"
    cp -a "${REPO_ROOT}/config/mime/"*.desktop "${includes_dir}/usr/share/applications/"

    # Varsayılan MIME eşleşmeleri (/etc/skel/.config/mimeapps.list)
    mkdir -p "${includes_dir}/etc/skel/.config"
    cp -a "${REPO_ROOT}/config/mime/mimeapps.list" "${includes_dir}/etc/skel/.config/mimeapps.list"

    # Python GTK 3 uygulamaları
    cp -a "${REPO_ROOT}/apps/." "${includes_dir}/opt/aetheros/apps/"
    cp -a "${REPO_ROOT}/VERSION" "${includes_dir}/etc/aetheros/version"

    # Başlatıcı wrapper scriptleri (/usr/local/bin)
    local bin_dir="${includes_dir}/usr/local/bin"
    cat > "${bin_dir}/aetheros-exe-runner" <<'EOF'
#!/usr/bin/env bash
set -e
exec python3 /opt/aetheros/apps/exe-runner/aetheros_exe_runner.py "$@"
EOF
    cat > "${bin_dir}/aetheros-settings" <<'EOF'
#!/usr/bin/env bash
set -e
exec python3 /opt/aetheros/apps/settings-center/aetheros_settings.py "$@"
EOF
    cat > "${bin_dir}/aetheros-driver-manager" <<'EOF'
#!/usr/bin/env bash
set -e
exec python3 /opt/aetheros/apps/driver-manager/aetheros_driver_manager.py "$@"
EOF
    cat > "${bin_dir}/aetheros-updater" <<'EOF'
#!/usr/bin/env bash
set -e
exec python3 /opt/aetheros/apps/updater/aetheros_updater.py "$@"
EOF

    chmod +x "${bin_dir}/aetheros-"*
}

main() {
    local clean_only=false
    if [[ "${1:-}" == "--clean" ]]; then
        clean_only=true
    fi

    require_cmd lb
    check_root

    cd "${BUILD_DIR}"

    if [[ "${clean_only}" == "true" ]]; then
        log "Önceki live-build artıkları temizleniyor..."
        lb clean --purge
        exit 0
    fi

    stage_rootfs_overlay

    log "live-build yapılandırması uygulanıyor..."
    lb clean --binary || true
    lb config

    log "AetherOS ISO derlemesi başlatılıyor..."
    lb build

    mkdir -p "${OUTPUT_DIR}"
    local iso_file
    iso_file="$(find "${BUILD_DIR}" -maxdepth 1 -type f -name '*.iso' | head -n 1 || true)"
    if [[ -z "${iso_file}" ]]; then
        printf 'HATA: ISO dosyası üretilemedi.\n' >&2
        exit 1
    fi

    local target_iso="${OUTPUT_DIR}/aetheros-$(cat "${REPO_ROOT}/VERSION")-amd64.iso"
    mv -f "${iso_file}" "${target_iso}"
    log "Tamamlandı! ISO konumu: ${target_iso}"
}

main "$@"
