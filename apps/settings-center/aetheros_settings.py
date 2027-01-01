#!/usr/bin/env python3
"""AetherOS Ayarlar Merkezi (GTK 3).

Windows Ayarlar mantığında düşük kaynak tüketen 7 sekmeli kontrol paneli:
Sistem, Ekran, Ağ, Güç, Görünüm, Sürücüler ve Windows Uygulamaları (.exe).
"""

from __future__ import annotations

import argparse
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

APPS_DIR = Path(__file__).resolve().parents[1]
if str(APPS_DIR) not in sys.path:
    sys.path.insert(0, str(APPS_DIR))

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk  # noqa: E402

from common.aetheros_core import (  # noqa: E402
    APP_CONFIG_DIR,
    apply_aetheros_css,
    command_exists,
    get_aetheros_version,
    is_linux,
    load_exe_settings,
    run_command_safe,
    save_exe_settings,
)


def _read_system_summary() -> dict[str, str]:
    """Düşük maliyetli sistem bilgilerini toplar (Linux dışı ortamlarda güvenli fallback)."""
    cpu_name = platform.processor() or "Bilinmeyen İşlemci"
    cpu_cores = str(os.cpu_count() or 1)
    mem_total = "Bilinmiyor"
    uptime_str = "Bilinmiyor"

    cpuinfo = Path("/proc/cpuinfo")
    if cpuinfo.is_file():
        for line in cpuinfo.read_text(encoding="utf-8", errors="ignore").splitlines():
            if line.lower().startswith("model name"):
                cpu_name = line.split(":", 1)[1].strip()
                break

    meminfo = Path("/proc/meminfo")
    if meminfo.is_file():
        for line in meminfo.read_text(encoding="utf-8", errors="ignore").splitlines():
            if line.startswith("MemTotal:"):
                kb = int(line.split()[1])
                mem_total = f"{kb / (1024 * 1024):.1f} GB"
                break

    uptime_path = Path("/proc/uptime")
    if uptime_path.is_file():
        secs = int(float(uptime_path.read_text(encoding="utf-8").split()[0]))
        hours, rem = divmod(secs, 3600)
        mins = rem // 60
        uptime_str = f"{hours} sa {mins} dk"

    disk = shutil.disk_usage(Path.home())
    disk_free_gb = disk.free / (1024**3)
    disk_total_gb = disk.total / (1024**3)

    return {
        "os": f"AetherOS {get_aetheros_version()} (Debian Bookworm Tabanlı)",
        "kernel": platform.release(),
        "hostname": platform.node(),
        "cpu": f"{cpu_name} ({cpu_cores} çekirdek)",
        "ram": mem_total,
        "disk": f"{disk_free_gb:.1f} GB boş / {disk_total_gb:.1f} GB toplam",
        "uptime": uptime_str,
    }


def _probe_displays() -> list[str]:
    if command_exists("xrandr"):
        out = subprocess.run(
            ["xrandr", "--current"],
            capture_output=True,
            text=True,
            check=False,
        ).stdout
        lines = [ln.strip() for ln in out.splitlines() if " connected" in ln]
        if lines:
            return lines
    return ["eDP-1 connected primary 1920x1080+0+0 (Önizleme / Simülasyon)"]


def _probe_network() -> list[str]:
    if command_exists("nmcli"):
        out = subprocess.run(
            ["nmcli", "-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "dev"],
            capture_output=True,
            text=True,
            check=False,
        ).stdout.strip()
        if out:
            return out.splitlines()
    return ["wlan0:wifi:connected:Ev-WiFi (Önizleme)", "eth0:ethernet:unavailable:--"]


class SettingsCenterWindow(Gtk.Window):
    """AetherOS Ayarlar Merkezi ana penceresi."""

    TABS = [
        ("system", "Sistem", "computer-symbolic"),
        ("display", "Ekran", "video-display-symbolic"),
        ("network", "Ağ", "network-wired-symbolic"),
        ("power", "Güç", "battery-good-symbolic"),
        ("appearance", "Görünüm", "preferences-desktop-theme-symbolic"),
        ("drivers", "Sürücüler", "drive-harddisk-symbolic"),
        ("windows", "Windows Uygulamaları", "application-x-executable-symbolic"),
    ]

    def __init__(self, dry_run: bool = True) -> None:
        super().__init__(title="AetherOS Ayarlar")
        self.set_default_size(940, 620)
        self.set_position(Gtk.WindowPosition.CENTER)

        self.dry_run = dry_run
        self.exe_settings = load_exe_settings()

        main_vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.add(main_vbox)

        # Üst durum çubuğu
        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        header.get_style_context().add_class("aether-header")
        title_lbl = Gtk.Label(xalign=0)
        title_lbl.set_markup("<span size='large' weight='bold'>AetherOS Ayarlar Merkezi</span>")
        header.pack_start(title_lbl, True, True, 0)

        dry_lbl = Gtk.Label(label="Güvenli Test (Dry-Run):")
        header.pack_start(dry_lbl, False, False, 0)
        self.dry_switch = Gtk.Switch()
        self.dry_switch.set_active(self.dry_run)
        self.dry_switch.set_valign(Gtk.Align.CENTER)
        self.dry_switch.connect("notify::active", self._on_dry_toggled)
        header.pack_start(self.dry_switch, False, False, 0)
        main_vbox.pack_start(header, False, False, 0)

        # Sol Sidebar + Sağ İçerik
        body = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        main_vbox.pack_start(body, True, True, 0)

        self.sidebar = Gtk.ListBox()
        self.sidebar.set_size_request(230, -1)
        self.sidebar.get_style_context().add_class("aether-sidebar")
        self.sidebar.set_selection_mode(Gtk.SelectionMode.SINGLE)
        body.pack_start(self.sidebar, False, False, 0)

        self.stack = Gtk.Stack()
        self.stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.stack.set_transition_duration(120)
        body.pack_start(self.stack, True, True, 0)

        self._build_pages()
        self.sidebar.connect("row-selected", self._on_sidebar_row_selected)
        first_row = self.sidebar.get_row_at_index(0)
        if first_row:
            self.sidebar.select_row(first_row)

        # Alt bildirim satırı
        self.status_bar = Gtk.Label(label="Hazır.", xalign=0)
        self.status_bar.set_margin_top(6)
        self.status_bar.set_margin_bottom(8)
        self.status_bar.set_margin_start(16)
        self.status_bar.set_margin_end(16)
        self.status_bar.get_style_context().add_class("aether-subtitle")
        main_vbox.pack_end(self.status_bar, False, False, 0)

    def _on_dry_toggled(self, switch: Gtk.Switch, _pspec: object) -> None:
        self.dry_run = switch.get_active()
        mode = "aktif" if self.dry_run else "kapalı (canlı sistem)"
        self._set_status(f"Dry-Run modu {mode}.")

    def _set_status(self, msg: str) -> None:
        self.status_bar.set_text(msg)

    def _apply_xfconf(self, channel: str, prop: str, value: str, val_type: str = "string") -> None:
        cmd = ["xfconf-query", "-c", channel, "-p", prop, "-n", "-t", val_type, "-s", value]
        effective_dry = self.dry_run or not command_exists("xfconf-query")
        code, out, err = run_command_safe(cmd, dry_run=effective_dry)
        self._set_status(out if code == 0 else f"Hata: {err}")

    def _build_pages(self) -> None:
        builders = {
            "system": self._page_system,
            "display": self._page_display,
            "network": self._page_network,
            "power": self._page_power,
            "appearance": self._page_appearance,
            "drivers": self._page_drivers,
            "windows": self._page_windows_apps,
        }
        for page_id, label_text, icon_name in self.TABS:
            row = Gtk.ListBoxRow()
            row._page_id = page_id  # type: ignore[attr-defined]
            hbox = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            icon = Gtk.Image.new_from_icon_name(icon_name, Gtk.IconSize.MENU)
            lbl = Gtk.Label(label=label_text, xalign=0)
            hbox.pack_start(icon, False, False, 0)
            hbox.pack_start(lbl, True, True, 0)
            row.add(hbox)
            self.sidebar.add(row)

            scrolled = Gtk.ScrolledWindow()
            scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
            page_widget = builders[page_id]()
            page_widget.set_margin_top(18)
            page_widget.set_margin_bottom(18)
            page_widget.set_margin_start(22)
            page_widget.set_margin_end(22)
            scrolled.add(page_widget)
            self.stack.add_named(scrolled, page_id)

    def _on_sidebar_row_selected(self, _listbox: Gtk.ListBox, row: Gtk.ListBoxRow | None) -> None:
        if row is not None:
            self.stack.set_visible_child_name(row._page_id)  # type: ignore[attr-defined]

    def _section_title(self, title: str, subtitle: str) -> Gtk.Box:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        t = Gtk.Label(xalign=0)
        t.set_markup(f"<span size='x-large' weight='bold'>{title}</span>")
        s = Gtk.Label(label=subtitle, xalign=0)
        s.get_style_context().add_class("aether-subtitle")
        box.pack_start(t, False, False, 0)
        box.pack_start(s, False, False, 0)
        return box

    def _make_card(self) -> Gtk.Box:
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        card.get_style_context().add_class("aether-card")
        return card

    def _page_system(self) -> Gtk.Box:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        box.pack_start(
            self._section_title("Sistem", "Donanım özeti, sürüm ve hafiflik durumu"),
            False,
            False,
            0,
        )
        info = _read_system_summary()
        card = self._make_card()
        for label, value in [
            ("İşletim Sistemi", info["os"]),
            ("Bilgisayar Adı", info["hostname"]),
            ("Çekirdek (Kernel)", info["kernel"]),
            ("İşlemci", info["cpu"]),
            ("Bellek (RAM)", info["ram"]),
            ("Depolama", info["disk"]),
            ("Çalışma Süresi", info["uptime"]),
        ]:
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            k = Gtk.Label(label=label, xalign=0)
            v = Gtk.Label(label=value, xalign=1)
            row.pack_start(k, True, True, 0)
            row.pack_end(v, False, False, 0)
            card.pack_start(row, False, False, 0)
        box.pack_start(card, False, False, 0)

        opt_card = self._make_card()
        opt_title = Gtk.Label(xalign=0)
        opt_title.set_markup("<b>Kaynak Optimizasyonu</b>")
        opt_card.pack_start(opt_title, False, False, 0)
        for text in [
            "Telemetri & Analitik: Devre Dışı",
            "Snapd & Arka Plan İndeksleme (Tracker/Baloo): Kurulu Değil",
            "Otomatik Arka Plan APT Sıçramaları: Devre Dışı (AetherOS Updater kullanır)",
        ]:
            lbl = Gtk.Label(label=f"• {text}", xalign=0)
            opt_card.pack_start(lbl, False, False, 0)
        box.pack_start(opt_card, False, False, 0)
        return box

    def _page_display(self) -> Gtk.Box:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        box.pack_start(
            self._section_title("Ekran", "Çözünürlük ve DPI ölçekleme ayarları"),
            False,
            False,
            0,
        )
        card = self._make_card()
        hdr = Gtk.Label(xalign=0)
        hdr.set_markup("<b>Algılanan Ekranlar</b>")
        card.pack_start(hdr, False, False, 0)
        for line in _probe_displays():
            card.pack_start(Gtk.Label(label=f"• {line}", xalign=0), False, False, 0)
        box.pack_start(card, False, False, 0)

        scale_card = self._make_card()
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        row.pack_start(Gtk.Label(label="Arayüz Ölçekleme (DPI):", xalign=0), True, True, 0)
        combo = Gtk.ComboBoxText()
        for val, text in [("96", "%100 (96 DPI)"), ("120", "%125 (120 DPI)"), ("144", "%150 (144 DPI)")]:
            combo.append(val, text)
        combo.set_active_id("96")
        combo.connect(
            "changed",
            lambda c: self._apply_xfconf("xsettings", "/Xft/DPI", c.get_active_id() or "96", "int"),
        )
        row.pack_end(combo, False, False, 0)
        scale_card.pack_start(row, False, False, 0)
        box.pack_start(scale_card, False, False, 0)
        return box

    def _page_network(self) -> Gtk.Box:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        box.pack_start(
            self._section_title("Ağ", "Wi-Fi, Ethernet ve NetworkManager bağlantıları"),
            False,
            False,
            0,
        )
        card = self._make_card()
        for line in _probe_network():
            card.pack_start(Gtk.Label(label=f"• {line}", xalign=0), False, False, 0)
        box.pack_start(card, False, False, 0)

        btn = Gtk.Button(label="Ağ Bağlantılarını Düzenle (nm-connection-editor)")
        btn.set_halign(Gtk.Align.START)
        btn.connect(
            "clicked",
            lambda _b: self._set_status(
                run_command_safe(
                    ["nm-connection-editor"],
                    dry_run=self.dry_run or not command_exists("nm-connection-editor"),
                )[1]
            ),
        )
        box.pack_start(btn, False, False, 0)
        return box

    def _page_power(self) -> Gtk.Box:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        box.pack_start(
            self._section_title("Güç", "Ekran zaman aşımı ve enerji tasarrufu profilleri"),
            False,
            False,
            0,
        )
        card = self._make_card()
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        row.pack_start(Gtk.Label(label="Ekran Kapatma Süresi (AC):", xalign=0), True, True, 0)
        combo = Gtk.ComboBoxText()
        for mins, txt in [("5", "5 dakika"), ("15", "15 dakika"), ("30", "30 dakika"), ("0", "Asla")]:
            combo.append(mins, txt)
        combo.set_active_id("15")
        combo.connect(
            "changed",
            lambda c: self._apply_xfconf(
                "xfce4-power-manager",
                "/xfce4-power-manager/blank-on-ac",
                c.get_active_id() or "15",
                "int",
            ),
        )
        row.pack_end(combo, False, False, 0)
        card.pack_start(row, False, False, 0)
        box.pack_start(card, False, False, 0)
        return box

    def _page_appearance(self) -> Gtk.Box:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        box.pack_start(
            self._section_title(
                "Görünüm",
                "Masaüstü düzeni (Windows / macOS), tema ve görev çubuğu ayarları",
            ),
            False,
            False,
            0,
        )

        # Masaüstü Düzeni Kartı
        layout_card = self._make_card()
        layout_hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        layout_title = Gtk.Label(xalign=0)
        layout_title.set_markup("<b>Masaüstü Düzeni</b>")
        layout_hdr.pack_start(layout_title, True, True, 0)

        active_layout = self._read_active_layout()
        self.layout_badge = Gtk.Label(
            label=f"Aktif: {'macOS Düzeni' if active_layout == 'macos' else 'Windows Düzeni'}"
        )
        self.layout_badge.get_style_context().add_class("aether-badge-info")
        layout_hdr.pack_end(self.layout_badge, False, False, 0)
        layout_card.pack_start(layout_hdr, False, False, 0)

        layout_desc = Gtk.Label(
            label=(
                "Ekstra ağır dock uygulaması kurmadan tek tıkla Windows (alt görev çubuğu, sağ üst O|HMC) "
                "veya macOS (üst menü barı, altta ortalanmış dock, sol üst CHM|) düzenine geçin."
            ),
            xalign=0,
        )
        layout_desc.set_line_wrap(True)
        layout_desc.get_style_context().add_class("aether-subtitle")
        layout_card.pack_start(layout_desc, False, False, 0)

        btn_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        win_btn = Gtk.Button(label="Windows Düzeni")
        win_btn.connect("clicked", lambda _b: self._apply_desktop_layout("windows"))
        btn_row.pack_start(win_btn, True, True, 0)

        mac_btn = Gtk.Button(label="macOS Düzeni")
        mac_btn.connect("clicked", lambda _b: self._apply_desktop_layout("macos"))
        btn_row.pack_start(mac_btn, True, True, 0)
        layout_card.pack_start(btn_row, False, False, 0)

        self.layout_log_view = Gtk.TextView()
        self.layout_log_view.set_editable(False)
        self.layout_log_view.set_monospace(True)
        self.layout_log_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self.layout_log_view.get_buffer().set_text(
            "Bir düzen seçtiğinizde uygulanacak xfconf-query komutları burada görünür."
        )
        log_scroll = Gtk.ScrolledWindow()
        log_scroll.set_min_content_height(110)
        log_scroll.add(self.layout_log_view)
        layout_card.pack_start(log_scroll, False, False, 0)
        box.pack_start(layout_card, False, False, 0)

        card = self._make_card()

        theme_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        theme_row.pack_start(Gtk.Label(label="Sistem Teması:", xalign=0), True, True, 0)
        theme_combo = Gtk.ComboBoxText()
        theme_combo.append("Adwaita-dark", "Koyu Tema (Önerilen)")
        theme_combo.append("Adwaita", "Açık Tema")
        theme_combo.set_active_id("Adwaita-dark")
        theme_combo.connect(
            "changed",
            lambda c: self._apply_xfconf(
                "xsettings",
                "/Net/ThemeName",
                c.get_active_id() or "Adwaita-dark",
                "string",
            ),
        )
        theme_row.pack_end(theme_combo, False, False, 0)
        card.pack_start(theme_row, False, False, 0)

        panel_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        panel_row.pack_start(Gtk.Label(label="Alt Görev Çubuğu Yüksekliği (px):", xalign=0), True, True, 0)
        spin = Gtk.SpinButton.new_with_range(34, 54, 2)
        spin.set_value(42)
        spin.connect(
            "value-changed",
            lambda s: self._apply_xfconf(
                "xfce4-panel",
                "/panels/panel-1/size",
                str(int(s.get_value())),
                "uint",
            ),
        )
        panel_row.pack_end(spin, False, False, 0)
        card.pack_start(panel_row, False, False, 0)
        box.pack_start(card, False, False, 0)
        return box

    def _read_active_layout(self) -> str:
        layout_file = APP_CONFIG_DIR / "layout.conf"
        if layout_file.is_file():
            val = layout_file.read_text(encoding="utf-8", errors="ignore").strip().lower()
            if val in ("windows", "macos"):
                return val
        return "windows"

    def _apply_desktop_layout(self, layout: str) -> None:
        script = APPS_DIR / "common" / "apply_layout.sh"
        effective_dry = self.dry_run or not is_linux() or not command_exists("xfconf-query")
        cmd = ["bash", str(script)]
        if effective_dry:
            cmd.append("--dry-run")
        cmd.append(layout)

        if command_exists("bash") and is_linux():
            code, out, err = run_command_safe(cmd, dry_run=False, timeout=20)
            output_text = out if code == 0 else f"Hata ({code}): {err or out}"
        else:
            # Linux dışı geliştirme ortamlarında apply_layout.sh önizlemesini doğrudan üret
            preview_cmds = (
                [
                    "[DRY-RUN] xfconf-query -c xfwm4 -p /general/button_layout -n -t string -s \"O|HMC\"",
                    "[DRY-RUN] xfconf-query -c xfwm4 -p /general/title_alignment -n -t string -s \"left\"",
                    "[DRY-RUN] xfconf-query -c xfce4-panel -p /panels -n -a -t int -s 1",
                    "[DRY-RUN] xfconf-query -c xfce4-panel -p /panels/panel-1/position -n -t string -s \"p=8;x=0;y=0\"",
                    "[DRY-RUN] xfconf-query -c xfce4-panel -p /panels/panel-1/size -n -t uint -s 42",
                    "[DRY-RUN] xfce4-panel --restart",
                ]
                if layout == "windows"
                else [
                    "[DRY-RUN] xfconf-query -c xfwm4 -p /general/button_layout -n -t string -s \"CHM|\"",
                    "[DRY-RUN] xfconf-query -c xfwm4 -p /general/title_alignment -n -t string -s \"center\"",
                    "[DRY-RUN] xfconf-query -c xfce4-panel -p /panels -n -a -t int -s 1 -t int -s 2",
                    "[DRY-RUN] xfconf-query -c xfce4-panel -p /panels/panel-1/position -n -t string -s \"p=6;x=0;y=0\"",
                    "[DRY-RUN] xfconf-query -c xfce4-panel -p /panels/panel-1/size -n -t uint -s 28",
                    "[DRY-RUN] xfconf-query -c xfce4-panel -p /panels/panel-2/position -n -t string -s \"p=10;x=0;y=0\"",
                    "[DRY-RUN] xfconf-query -c xfce4-panel -p /panels/panel-2/size -n -t uint -s 52",
                    "[DRY-RUN] xfce4-panel --restart",
                ]
            )
            code = 0
            output_text = "\n".join(preview_cmds)

        self.layout_log_view.get_buffer().set_text(output_text)
        label = "macOS Düzeni" if layout == "macos" else "Windows Düzeni"
        if code == 0:
            suffix = " (Önizleme)" if effective_dry else ""
            self.layout_badge.set_text(f"Seçili: {label}{suffix}")
            self._set_status(
                f"{label} {'komutları önizlendi (Dry-Run)' if effective_dry else 'uygulandı'}."
            )
        else:
            self._set_status(f"Düzen uygulanamadı: {output_text}")

    def _page_drivers(self) -> Gtk.Box:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        box.pack_start(
            self._section_title("Sürücüler", "Ekran kartı ve Wi-Fi sürücü denetimi"),
            False,
            False,
            0,
        )
        card = self._make_card()
        card.pack_start(
            Gtk.Label(
                label="NVIDIA, AMD, Intel ve nadir Wi-Fi çipleri için AetherOS Sürücü Yöneticisini kullanın.",
                xalign=0,
            ),
            False,
            False,
            0,
        )
        launch_btn = Gtk.Button(label="Sürücü Yöneticisini Aç")
        launch_btn.get_style_context().add_class("suggested-action")
        launch_btn.set_halign(Gtk.Align.START)
        launch_btn.connect("clicked", self._open_driver_manager)
        card.pack_start(launch_btn, False, False, 0)
        box.pack_start(card, False, False, 0)
        return box

    def _open_driver_manager(self, _button: Gtk.Button) -> None:
        script = APPS_DIR / "driver-manager" / "aetheros_driver_manager.py"
        subprocess.Popen([sys.executable, str(script)])
        self._set_status("Sürücü Yöneticisi başlatıldı.")

    def _page_windows_apps(self) -> Gtk.Box:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        box.pack_start(
            self._section_title(
                "Windows Uygulamaları (.exe / .msi)",
                "Çift tıklanan Windows programları için uyumluluk ayarları",
            ),
            False,
            False,
            0,
        )
        card = self._make_card()

        # Prefix yolu
        prefix_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        prefix_row.pack_start(Gtk.Label(label="Wine Prefix Klasörü:", xalign=0), False, False, 0)
        self.prefix_entry = Gtk.Entry()
        self.prefix_entry.set_text(str(self.exe_settings.get("prefix_path", "")))
        prefix_row.pack_start(self.prefix_entry, True, True, 0)
        card.pack_start(prefix_row, False, False, 0)

        # Hedef Windows sürümü
        ver_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        ver_row.pack_start(Gtk.Label(label="Varsayılan Windows Sürümü:", xalign=0), True, True, 0)
        self.winver_combo = Gtk.ComboBoxText()
        for code, name in [("win10", "Windows 10"), ("win11", "Windows 11"), ("win7", "Windows 7")]:
            self.winver_combo.append(code, name)
        self.winver_combo.set_active_id(str(self.exe_settings.get("windows_version", "win10")))
        ver_row.pack_end(self.winver_combo, False, False, 0)
        card.pack_start(ver_row, False, False, 0)

        # Sessiz debug anahtarı
        dbg_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        dbg_row.pack_start(Gtk.Label(label="Terminal / Wine Hata Günlüklerini Gizle:", xalign=0), True, True, 0)
        self.quiet_switch = Gtk.Switch()
        self.quiet_switch.set_active(bool(self.exe_settings.get("quiet_wine_debug", True)))
        dbg_row.pack_end(self.quiet_switch, False, False, 0)
        card.pack_start(dbg_row, False, False, 0)

        # Aksiyon butonları
        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        save_btn = Gtk.Button(label="Ayarları Kaydet")
        save_btn.get_style_context().add_class("suggested-action")
        save_btn.connect("clicked", self._save_windows_settings)
        actions.pack_start(save_btn, False, False, 0)

        tricks_btn = Gtk.Button(label="Winetricks Aç")
        tricks_btn.connect(
            "clicked",
            lambda _b: self._set_status(
                run_command_safe(
                    ["winetricks", "--gui"],
                    dry_run=self.dry_run or not command_exists("winetricks"),
                    env={"WINEPREFIX": self.prefix_entry.get_text().strip()},
                )[1]
            ),
        )
        actions.pack_start(tricks_btn, False, False, 0)

        reset_btn = Gtk.Button(label="Prefix'i Sıfırla")
        reset_btn.connect("clicked", self._reset_prefix)
        actions.pack_start(reset_btn, False, False, 0)

        card.pack_start(actions, False, False, 4)
        box.pack_start(card, False, False, 0)
        return box

    def _save_windows_settings(self, _button: Gtk.Button) -> None:
        self.exe_settings["prefix_path"] = self.prefix_entry.get_text().strip()
        self.exe_settings["windows_version"] = self.winver_combo.get_active_id() or "win10"
        self.exe_settings["quiet_wine_debug"] = self.quiet_switch.get_active()
        save_exe_settings(self.exe_settings)
        self._set_status("Windows uygulama ayarları kaydedildi.")

    def _reset_prefix(self, _button: Gtk.Button) -> None:
        target = self.prefix_entry.get_text().strip()
        if self.dry_run:
            self._set_status(f"[DRY-RUN] Wine prefix sıfırlanacaktı: {target}")
            return
        prefix_dir = Path(target).expanduser()
        if prefix_dir.exists():
            shutil.rmtree(prefix_dir)
        self._set_status(f"Wine prefix temizlendi: {prefix_dir}")


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="AetherOS Ayarlar Merkezi")
    parser.add_argument(
        "--live",
        action="store_true",
        help="Dry-run modunu kapatıp gerçek xfconf/sistem değişikliklerini uygular",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv if argv is not None else sys.argv[1:])
    apply_aetheros_css()
    dry_run = (not args.live) or os.environ.get("AETHEROS_DRY_RUN") == "1"
    win = SettingsCenterWindow(dry_run=dry_run)
    win.connect("destroy", Gtk.main_quit)
    win.show_all()
    Gtk.main()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
