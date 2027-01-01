#!/usr/bin/env python3
"""AetherOS Sürücü Yöneticisi (GTK 3).

lspci ve lsusb çıktılarını tarayarak ekran kartı (NVIDIA / AMD / Intel) ve
nadir Wi-Fi / ağ yongaları için eksik veya kapalı kaynak sürücü önerilerini
listeler; güvenli dry-run moduyla kurulum komutu üretir.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import threading
from dataclasses import dataclass, field
from pathlib import Path

APPS_DIR = Path(__file__).resolve().parents[1]
if str(APPS_DIR) not in sys.path:
    sys.path.insert(0, str(APPS_DIR))

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk  # noqa: E402

from common.aetheros_core import (  # noqa: E402
    apply_aetheros_css,
    command_exists,
    run_command_safe,
)

SAMPLE_LSPCI_NVIDIA_BROADCOM = """\
00:02.0 VGA compatible controller [0300]: Intel Corporation Alder Lake-P Integrated Graphics Controller [8086:46a6] (rev 0c)
\tSubsystem: Lenovo Device [17aa:22f1]
\tKernel driver in use: i915
01:00.0 VGA compatible controller [0300]: NVIDIA Corporation GA106 [GeForce RTX 3060 Mobile] [10de:2520] (rev a1)
\tSubsystem: Lenovo Device [17aa:22f1]
\tKernel driver in use: nouveau
02:00.0 Network controller [0280]: Broadcom Inc. and subsidiaries BCM4360 802.11ac Wireless Network Adapter [14e4:43a0] (rev 03)
\tSubsystem: Apple Inc. Device [106b:0117]
"""

SAMPLE_LSUSB_REALTEK = """\
Bus 001 Device 003: ID 0bda:b812 Realtek Semiconductor Corp. RTL88x2bu [AC1200 Techkey]
Bus 001 Device 001: ID 1d6b:0002 Linux Foundation 2.0 root hub
"""


@dataclass
class DriverRule:
    name: str
    category: str  # "GPU" | "Wi-Fi / Ağ"
    vendor_ids: tuple[str, ...]
    keywords: tuple[str, ...]
    packages: tuple[str, ...]
    proprietary: bool
    description: str


DRIVER_CATALOG: tuple[DriverRule, ...] = (
    DriverRule(
        name="NVIDIA Kapalı Kaynak Sürücü",
        category="GPU",
        vendor_ids=("10de",),
        keywords=("nvidia", "geforce", "quadro", "rtx", "gtx"),
        packages=("nvidia-driver", "firmware-misc-nonfree"),
        proprietary=True,
        description="Yüksek 3D/oyun performansı ve donanım hızlandırma için resmi NVIDIA sürücüsü.",
    ),
    DriverRule(
        name="AMD Radeon Firmware & AMDGPU",
        category="GPU",
        vendor_ids=("1002",),
        keywords=("amd", "ati", "radeon", "amdgpu"),
        packages=("firmware-amd-graphics", "xserver-xorg-video-amdgpu"),
        proprietary=False,
        description="AMD GPU'lar için gerekli mikro kod (firmware) ve Xorg sürücü paketi.",
    ),
    DriverRule(
        name="Intel Grafik Hızlandırma",
        category="GPU",
        vendor_ids=("8086",),
        keywords=("intel", "uhd graphics", "iris", "alder lake"),
        packages=("intel-media-va-driver",),
        proprietary=False,
        description="Intel i915 çekirdek sürücüsü için donanımsal video hızlandırma bileşeni.",
    ),
    DriverRule(
        name="Broadcom Wi-Fi (STA / brcm80211)",
        category="Wi-Fi / Ağ",
        vendor_ids=("14e4",),
        keywords=("broadcom", "bcm43", "bcm4360", "bcm43142"),
        packages=("broadcom-sta-dkms", "firmware-brcm80211"),
        proprietary=True,
        description="Debian kurulumunda varsayılan olarak eksik gelen Broadcom kablosuz ağ sürücüsü.",
    ),
    DriverRule(
        name="Realtek Wi-Fi / LAN Firmware",
        category="Wi-Fi / Ağ",
        vendor_ids=("10ec", "0bda"),
        keywords=("realtek", "rtl8", "rtl88"),
        packages=("firmware-realtek",),
        proprietary=True,
        description="Realtek PCIe ve USB Wi-Fi adaptörleri için kapalı kaynak firmware paketi.",
    ),
    DriverRule(
        name="Intel Wi-Fi (iwlwifi)",
        category="Wi-Fi / Ağ",
        vendor_ids=("8086",),
        keywords=("wi-fi", "wireless", "centrino", "ax200", "ax210"),
        packages=("firmware-iwlwifi",),
        proprietary=True,
        description="Intel kablosuz ağ yongaları için resmi iwlwifi firmware paketi.",
    ),
    DriverRule(
        name="Qualcomm / Atheros Wi-Fi",
        category="Wi-Fi / Ağ",
        vendor_ids=("168c", "17cb", "0cf3"),
        keywords=("atheros", "qualcomm", "qca", "ath9k", "ath10k", "ath11k"),
        packages=("firmware-atheros",),
        proprietary=True,
        description="Atheros ve Qualcomm kablosuz ağ yongaları için firmware paketi.",
    ),
    DriverRule(
        name="MediaTek / Ralink Wi-Fi",
        category="Wi-Fi / Ağ",
        vendor_ids=("14c3", "0e8d", "1814"),
        keywords=("mediatek", "ralink", "mt79", "mt76"),
        packages=("firmware-misc-nonfree",),
        proprietary=True,
        description="MediaTek ve Ralink USB/PCIe Wi-Fi adaptörleri için firmware paketi.",
    ),
)


@dataclass
class DetectedDevice:
    bus: str
    category: str
    device_name: str
    vendor_device_id: str
    active_driver: str
    recommended_packages: list[str] = field(default_factory=list)
    installed_packages: set[str] = field(default_factory=set)
    rule_name: str = ""
    description: str = ""
    proprietary: bool = False
    selected: bool = True

    @property
    def missing_packages(self) -> list[str]:
        return [pkg for pkg in self.recommended_packages if pkg not in self.installed_packages]

    @property
    def status_label(self) -> str:
        if not self.recommended_packages:
            return "Ek Sürücü Gerekmiyor"
        if not self.missing_packages:
            return "Kurulu"
        if self.active_driver in ("", "nouveau"):
            return "Eksik / Önerilen"
        return "Ek Firmware Mevcut"


def check_dpkg_installed(packages: list[str]) -> set[str]:
    """Debian tabanlı sistemde verilen paketlerin kurulu olup olmadığını sorgular."""
    installed: set[str] = set()
    if not packages or not command_exists("dpkg-query"):
        return installed
    for pkg in packages:
        proc = subprocess.run(
            ["dpkg-query", "-W", "-f=${Status}", pkg],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode == 0 and "install ok installed" in proc.stdout:
            installed.add(pkg)
    return installed


def _match_rule(category: str, line_lower: str, vendor_id: str) -> DriverRule | None:
    for rule in DRIVER_CATALOG:
        if rule.category != category:
            continue
        if vendor_id and vendor_id.lower() in rule.vendor_ids:
            if category == "GPU" or any(kw in line_lower for kw in rule.keywords) or vendor_id != "8086":
                return rule
        if any(kw in line_lower for kw in rule.keywords):
            return rule
    return None


def parse_lspci_output(text: str) -> list[DetectedDevice]:
    """`lspci -nnk` çıktısından GPU ve ağ denetleyicilerini ayıklar."""
    devices: list[DetectedDevice] = []
    current_header = ""
    current_driver = ""

    def flush() -> None:
        nonlocal current_header, current_driver
        if not current_header:
            return
        lower = current_header.lower()
        is_gpu = any(tag in lower for tag in ("vga compatible", "3d controller", "display controller"))
        is_net = any(tag in lower for tag in ("network controller", "wireless", "ethernet controller"))
        if not (is_gpu or is_net):
            current_header = ""
            current_driver = ""
            return

        category = "GPU" if is_gpu else "Wi-Fi / Ağ"
        id_match = re.findall(r"\[([0-9a-fA-F]{4}:[0-9a-fA-F]{4})\]", current_header)
        vendor_device = id_match[-1].lower() if id_match else ""
        vendor_id = vendor_device.split(":")[0] if ":" in vendor_device else ""

        clean_name = re.sub(r"^[0-9a-fA-F:.]+\s+[^:]+:\s*", "", current_header).strip()
        rule = _match_rule(category, lower, vendor_id)

        if rule is not None:
            devs = DetectedDevice(
                bus="PCI",
                category=category,
                device_name=clean_name,
                vendor_device_id=vendor_device or "-",
                active_driver=current_driver or "yok",
                recommended_packages=list(rule.packages),
                rule_name=rule.name,
                description=rule.description,
                proprietary=rule.proprietary,
                selected=True,
            )
            devs.installed_packages = check_dpkg_installed(devs.recommended_packages)
            if not devs.missing_packages:
                devs.selected = False
            devices.append(devs)

        current_header = ""
        current_driver = ""

    for raw_line in text.splitlines():
        if not raw_line.strip():
            continue
        if not raw_line.startswith(("\t", " ")):
            flush()
            current_header = raw_line.strip()
        elif "Kernel driver in use:" in raw_line:
            current_driver = raw_line.split(":", 1)[1].strip()
    flush()
    return devices


def parse_lsusb_output(text: str) -> list[DetectedDevice]:
    """`lsusb` çıktısından harici USB Wi-Fi / ağ donanımlarını ayıklar."""
    devices: list[DetectedDevice] = []
    for line in text.splitlines():
        match = re.search(r"ID\s+([0-9a-fA-F]{4}:[0-9a-fA-F]{4})\s+(.*)", line)
        if not match:
            continue
        vendor_device = match.group(1).lower()
        vendor_id = vendor_device.split(":")[0]
        desc = match.group(2).strip()
        lower = desc.lower()
        if "root hub" in lower:
            continue

        rule = _match_rule("Wi-Fi / Ağ", lower, vendor_id)
        if rule is not None:
            dev = DetectedDevice(
                bus="USB",
                category="Wi-Fi / Ağ",
                device_name=desc,
                vendor_device_id=vendor_device,
                active_driver="usb",
                recommended_packages=list(rule.packages),
                rule_name=rule.name,
                description=rule.description,
                proprietary=rule.proprietary,
                selected=True,
            )
            dev.installed_packages = check_dpkg_installed(dev.recommended_packages)
            if not dev.missing_packages:
                dev.selected = False
            devices.append(dev)
    return devices


def scan_hardware(simulate: bool = False) -> tuple[list[DetectedDevice], bool]:
    """Sistemdeki PCI ve USB donanımlarını tarar."""
    used_simulation = simulate or not (command_exists("lspci") or command_exists("lsusb"))
    if used_simulation:
        pci_out = SAMPLE_LSPCI_NVIDIA_BROADCOM
        usb_out = SAMPLE_LSUSB_REALTEK
    else:
        pci_out = ""
        usb_out = ""
        if command_exists("lspci"):
            pci_out = subprocess.run(
                ["lspci", "-nnk"],
                capture_output=True,
                text=True,
                check=False,
            ).stdout
        if command_exists("lsusb"):
            usb_out = subprocess.run(
                ["lsusb"],
                capture_output=True,
                text=True,
                check=False,
            ).stdout

    results = parse_lspci_output(pci_out) + parse_lsusb_output(usb_out)
    return results, used_simulation


class DriverManagerWindow(Gtk.Window):
    """AetherOS Sürücü Yöneticisi ana penceresi."""

    def __init__(self, simulate: bool = False, dry_run: bool = True) -> None:
        super().__init__(title="AetherOS Sürücü Yöneticisi")
        self.set_default_size(840, 560)
        self.set_position(Gtk.WindowPosition.CENTER)

        self.simulate_mode = simulate
        self.dry_run = dry_run
        self.devices: list[DetectedDevice] = []
        self._checkbox_map: list[tuple[Gtk.CheckButton, DetectedDevice]] = []

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.add(root)

        # Üst Başlık
        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        header.get_style_context().add_class("aether-header")
        title_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        title_lbl = Gtk.Label(xalign=0)
        title_lbl.set_markup("<span size='large' weight='bold'>Donanım ve Sürücü Yöneticisi</span>")
        sub_lbl = Gtk.Label(
            label="Ekran kartı (NVIDIA/AMD/Intel) ve nadir Wi-Fi çipleri için otomatik tarama",
            xalign=0,
        )
        sub_lbl.get_style_context().add_class("aether-subtitle")
        title_box.pack_start(title_lbl, False, False, 0)
        title_box.pack_start(sub_lbl, False, False, 0)
        header.pack_start(title_box, True, True, 0)

        # Simülasyon ve Dry-Run kontrolleri
        ctrl_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.sim_check = Gtk.CheckButton(label="Örnek Donanım Simülasyonu")
        self.sim_check.set_active(self.simulate_mode)
        self.sim_check.connect("toggled", self._on_sim_toggled)
        ctrl_box.pack_start(self.sim_check, False, False, 0)

        dry_lbl = Gtk.Label(label="Dry-Run:")
        ctrl_box.pack_start(dry_lbl, False, False, 4)
        self.dry_switch = Gtk.Switch()
        self.dry_switch.set_active(self.dry_run)
        self.dry_switch.set_valign(Gtk.Align.CENTER)
        self.dry_switch.connect("notify::active", self._on_dry_toggled)
        ctrl_box.pack_start(self.dry_switch, False, False, 0)

        scan_btn = Gtk.Button(label="Yeniden Tara")
        scan_btn.connect("clicked", lambda _b: self.refresh_scan())
        ctrl_box.pack_start(scan_btn, False, False, 4)

        header.pack_end(ctrl_box, False, False, 0)
        root.pack_start(header, False, False, 0)

        # Bilgi şeridi
        self.banner_label = Gtk.Label(xalign=0)
        self.banner_label.set_margin_top(8)
        self.banner_label.set_margin_start(16)
        self.banner_label.set_margin_end(16)
        root.pack_start(self.banner_label, False, False, 0)

        # Cihaz listesi
        scrolled = Gtk.ScrolledWindow()
        scrolled.set_margin_top(8)
        scrolled.set_margin_start(16)
        scrolled.set_margin_end(16)
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

        self.list_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        scrolled.add(self.list_box)
        root.pack_start(scrolled, True, True, 0)

        # Alt komut önizleme ve kurulum alanı
        footer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        footer.set_margin_top(10)
        footer.set_margin_bottom(14)
        footer.set_margin_start(16)
        footer.set_margin_end(16)

        cmd_label = Gtk.Label(label="Üretilen Kurulum Komutu:", xalign=0)
        footer.pack_start(cmd_label, False, False, 0)

        self.cmd_entry = Gtk.Entry()
        self.cmd_entry.set_editable(False)
        footer.pack_start(self.cmd_entry, False, False, 0)

        action_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.status_out = Gtk.Label(label="Hazır.", xalign=0)
        self.status_out.set_ellipsize(3)
        action_row.pack_start(self.status_out, True, True, 0)

        self.install_btn = Gtk.Button(label="Seçili Sürücüleri Kur")
        self.install_btn.get_style_context().add_class("suggested-action")
        self.install_btn.connect("clicked", self._on_install_clicked)
        action_row.pack_end(self.install_btn, False, False, 0)

        footer.pack_start(action_row, False, False, 0)
        root.pack_start(footer, False, False, 0)

        self.refresh_scan()

    def _on_sim_toggled(self, check: Gtk.CheckButton) -> None:
        self.simulate_mode = check.get_active()
        self.refresh_scan()

    def _on_dry_toggled(self, switch: Gtk.Switch, _pspec: object) -> None:
        self.dry_run = switch.get_active()
        self._update_command_preview()

    def refresh_scan(self) -> None:
        for child in self.list_box.get_children():
            self.list_box.remove(child)
        self._checkbox_map.clear()

        self.devices, used_sim = scan_hardware(simulate=self.simulate_mode)
        if used_sim:
            self.banner_label.set_markup(
                "<i>Not: Örnek donanım profili (NVIDIA RTX + Broadcom Wi-Fi + Realtek USB) gösteriliyor.</i>"
            )
        else:
            self.banner_label.set_markup(
                f"<i>Sistemdeki donanımlar tarandı: {len(self.devices)} uyumlu aygıt bulundu.</i>"
            )

        if not self.devices:
            empty = Gtk.Label(
                label="Ek sürücü gerektiren GPU veya kablosuz ağ aygıtı tespit edilmedi."
            )
            empty.set_margin_top(24)
            self.list_box.pack_start(empty, False, False, 0)

        for dev in self.devices:
            card = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
            card.get_style_context().add_class("aether-card")

            check = Gtk.CheckButton()
            check.set_active(dev.selected and bool(dev.missing_packages))
            check.set_sensitive(bool(dev.missing_packages))
            check.connect("toggled", lambda _c: self._update_command_preview())
            card.pack_start(check, False, False, 0)
            self._checkbox_map.append((check, dev))

            info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            top_line = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            name_lbl = Gtk.Label(xalign=0)
            name_lbl.set_markup(f"<b>[{dev.category} • {dev.bus}] {GLib.markup_escape_text(dev.device_name)}</b>")
            top_line.pack_start(name_lbl, True, True, 0)

            badge = Gtk.Label(label=dev.status_label)
            badge_cls = "aether-badge-ok" if not dev.missing_packages else "aether-badge-warn"
            badge.get_style_context().add_class(badge_cls)
            top_line.pack_end(badge, False, False, 0)
            info.pack_start(top_line, False, False, 0)

            meta = Gtk.Label(
                label=(
                    f"Kimlik: {dev.vendor_device_id}  |  Aktif Çekirdek Sürücüsü: {dev.active_driver}  |  "
                    f"Önerilen Paketler: {', '.join(dev.recommended_packages)}"
                ),
                xalign=0,
            )
            meta.get_style_context().add_class("aether-subtitle")
            info.pack_start(meta, False, False, 0)

            desc = Gtk.Label(label=dev.description, xalign=0)
            desc.set_line_wrap(True)
            info.pack_start(desc, False, False, 0)

            card.pack_start(info, True, True, 0)
            self.list_box.pack_start(card, False, False, 0)

        self.list_box.show_all()
        self._update_command_preview()

    def _selected_packages(self) -> list[str]:
        pkgs: list[str] = []
        for check, dev in self._checkbox_map:
            if check.get_active():
                for pkg in dev.missing_packages:
                    if pkg not in pkgs:
                        pkgs.append(pkg)
        return pkgs

    def _build_install_command(self) -> list[str]:
        pkgs = self._selected_packages()
        if not pkgs:
            return []
        return ["pkexec", "apt-get", "install", "-y", *pkgs]

    def _update_command_preview(self) -> None:
        cmd = self._build_install_command()
        if cmd:
            self.cmd_entry.set_text(" ".join(cmd))
            self.install_btn.set_sensitive(True)
        else:
            self.cmd_entry.set_text("Kurulacak eksik sürücü seçilmedi.")
            self.install_btn.set_sensitive(False)

    def _on_install_clicked(self, _button: Gtk.Button) -> None:
        cmd = self._build_install_command()
        if not cmd:
            return

        self.install_btn.set_sensitive(False)
        self.status_out.set_text("Sürücü kurulumu işleniyor...")

        def worker() -> None:
            code, out, err = run_command_safe(cmd, dry_run=self.dry_run, timeout=300)
            GLib.idle_add(self._on_install_done, code, out, err)

        threading.Thread(target=worker, daemon=True).start()

    def _on_install_done(self, code: int, out: str, err: str) -> bool:
        self.install_btn.set_sensitive(True)
        if code == 0:
            self.status_out.set_text(out or "Sürücü kurulumu tamamlandı.")
        else:
            self.status_out.set_text(f"Hata ({code}): {err or out}")
        return False


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="AetherOS Sürücü Yöneticisi")
    parser.add_argument(
        "--simulate",
        action="store_true",
        help="Örnek NVIDIA + Broadcom + Realtek donanım profilini kullanır",
    )
    parser.add_argument(
        "--live",
        action="store_true",
        help="Dry-run modunu kapatıp gerçek pkexec apt-get kurulumuna izin verir",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv if argv is not None else sys.argv[1:])
    apply_aetheros_css()
    dry_run = (not args.live) or os.environ.get("AETHEROS_DRY_RUN") == "1"
    win = DriverManagerWindow(simulate=args.simulate, dry_run=dry_run)
    win.connect("destroy", Gtk.main_quit)
    win.show_all()
    Gtk.main()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
