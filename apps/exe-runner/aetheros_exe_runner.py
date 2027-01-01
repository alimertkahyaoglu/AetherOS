#!/usr/bin/env python3
"""AetherOS Windows Uygulama Başlatıcısı (.exe / .msi).

Terminal açmadan Wine uyumluluk ortamını hazırlar, uygulamayı başlatır ve
olası hataları kullanıcı dostu GTK 3 pencereleriyle bildirir.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import threading
import time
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
    load_exe_settings,
)

SUPPORTED_EXTENSIONS = {".exe", ".msi"}


class PrefixInitWindow(Gtk.Window):
    """İlk çalıştırmada Wine prefix hazırlanırken gösterilen ilerleme penceresi."""

    def __init__(self, target_file: Path, dry_run: bool) -> None:
        super().__init__(title="AetherOS Windows Uyumluluk Katmanı")
        self.set_default_size(460, 175)
        self.set_resizable(False)
        self.set_position(Gtk.WindowPosition.CENTER)

        self.target_file = target_file
        self.dry_run = dry_run
        self._pulse_id: int | None = None
        self._cancelled = False

        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        outer.set_margin_top(18)
        outer.set_margin_bottom(18)
        outer.set_margin_start(20)
        outer.set_margin_end(20)
        self.add(outer)

        title = Gtk.Label(xalign=0)
        title.set_markup("<b>Windows Uygulama Ortamı Hazırlanıyor...</b>")
        outer.pack_start(title, False, False, 0)

        self.status_label = Gtk.Label(
            label=(
                f"İlk çalıştırma için uyumluluk ortamı kuruluyor ({target_file.name}). "
                "Bu işlem yalnızca bir kez yapılır."
            ),
            xalign=0,
        )
        self.status_label.set_line_wrap(True)
        outer.pack_start(self.status_label, False, False, 0)

        self.progress = Gtk.ProgressBar()
        self.progress.set_show_text(True)
        self.progress.set_text("Başlatılıyor...")
        outer.pack_start(self.progress, False, False, 4)

        btn_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        btn_box.set_halign(Gtk.Align.END)
        cancel_btn = Gtk.Button(label="İptal")
        cancel_btn.connect("clicked", self._on_cancel)
        btn_box.pack_start(cancel_btn, False, False, 0)
        outer.pack_end(btn_box, False, False, 0)

        self._pulse_id = GLib.timeout_add(90, self._pulse_tick)

    def _pulse_tick(self) -> bool:
        self.progress.pulse()
        return True

    def _on_cancel(self, _button: Gtk.Button) -> None:
        self._cancelled = True
        self.stop_and_close()

    @property
    def cancelled(self) -> bool:
        return self._cancelled

    def set_status(self, text: str, progress_text: str | None = None) -> None:
        self.status_label.set_text(text)
        if progress_text is not None:
            self.progress.set_text(progress_text)

    def stop_and_close(self) -> None:
        if self._pulse_id is not None:
            GLib.source_remove(self._pulse_id)
            self._pulse_id = None
        self.destroy()


def show_message_dialog(
    title: str,
    primary_text: str,
    secondary_text: str = "",
    message_type: Gtk.MessageType = Gtk.MessageType.ERROR,
    details: str = "",
) -> None:
    """Kullanıcı dostu GTK 3 uyarı penceresi gösterir (terminal gerektirmez)."""
    dialog = Gtk.MessageDialog(
        transient_for=None,
        flags=0,
        message_type=message_type,
        buttons=Gtk.ButtonsType.OK,
        text=primary_text,
    )
    dialog.set_title(title)
    if secondary_text:
        dialog.format_secondary_text(secondary_text)

    if details.strip():
        expander = Gtk.Expander(label="Teknik Detaylar")
        scrolled = Gtk.ScrolledWindow()
        scrolled.set_min_content_height(110)
        scrolled.set_min_content_width(420)
        text_view = Gtk.TextView()
        text_view.set_editable(False)
        text_view.set_monospace(True)
        text_view.get_buffer().set_text(details.strip())
        scrolled.add(text_view)
        expander.add(scrolled)
        box = dialog.get_content_area()
        box.pack_start(expander, True, True, 8)
        expander.show_all()

    dialog.run()
    dialog.destroy()


def choose_windows_file() -> Path | None:
    """Dosya argümanı verilmediğinde .exe / .msi seçici açar."""
    dialog = Gtk.FileChooserDialog(
        title="Çalıştırılacak Windows Uygulamasını Seçin",
        action=Gtk.FileChooserAction.OPEN,
    )
    dialog.add_buttons(
        Gtk.STOCK_CANCEL,
        Gtk.ResponseType.CANCEL,
        "Çalıştır",
        Gtk.ResponseType.OK,
    )

    exe_filter = Gtk.FileFilter()
    exe_filter.set_name("Windows Uygulamaları (*.exe, *.msi)")
    exe_filter.add_pattern("*.exe")
    exe_filter.add_pattern("*.EXE")
    exe_filter.add_pattern("*.msi")
    exe_filter.add_pattern("*.MSI")
    dialog.add_filter(exe_filter)

    all_filter = Gtk.FileFilter()
    all_filter.set_name("Tüm Dosyalar")
    all_filter.add_pattern("*")
    dialog.add_filter(all_filter)

    response = dialog.run()
    selected = dialog.get_filename()
    dialog.destroy()

    if response == Gtk.ResponseType.OK and selected:
        return Path(selected)
    return None


class ExeRunnerController:
    """Wine prefix hazırlığını ve .exe/.msi başlatma akışını yönetir."""

    def __init__(self, target_file: Path, dry_run: bool = False) -> None:
        self.target_file = target_file
        self.settings = load_exe_settings()
        self.prefix_path = Path(self.settings["prefix_path"]).expanduser()
        self.dry_run = dry_run or os.environ.get("AETHEROS_DRY_RUN") == "1"
        self.wine_available = command_exists("wine")
        self.init_window: PrefixInitWindow | None = None

    def _build_env(self) -> dict[str, str]:
        env = os.environ.copy()
        env["WINEPREFIX"] = str(self.prefix_path)
        env["WINEDEBUG"] = "-all" if self.settings.get("quiet_wine_debug", True) else ""
        return env

    def _prefix_is_ready(self) -> bool:
        return (self.prefix_path / "system.reg").is_file()

    def _build_launch_command(self) -> list[str]:
        suffix = self.target_file.suffix.lower()
        if suffix == ".msi":
            return ["wine", "msiexec", "/i", str(self.target_file)]
        return ["wine", str(self.target_file)]

    def start(self) -> None:
        if not self.target_file.is_file():
            show_message_dialog(
                "Dosya Bulunamadı",
                "Seçilen Windows dosyası bulunamadı.",
                str(self.target_file),
            )
            Gtk.main_quit()
            return

        if self.target_file.suffix.lower() not in SUPPORTED_EXTENSIONS:
            show_message_dialog(
                "Desteklenmeyen Dosya Türü",
                "Yalnızca .exe ve .msi dosyaları başlatılabilir.",
                f"Dosya: {self.target_file.name}",
            )
            Gtk.main_quit()
            return

        if not self.wine_available and not self.dry_run:
            show_message_dialog(
                "Wine Kurulu Değil",
                "Windows uygulamalarını çalıştırmak için Wine bulunamadı.",
                "Sistemde 'wine' paketi eksik. Test etmek için --dry-run parametresini kullanabilirsiniz.",
                details="Önerilen paket kurulumu: sudo apt-get install wine winetricks",
            )
            Gtk.main_quit()
            return

        if not self._prefix_is_ready():
            self.init_window = PrefixInitWindow(self.target_file, self.dry_run)
            self.init_window.show_all()
            thread = threading.Thread(target=self._init_prefix_worker, daemon=True)
            thread.start()
        else:
            self._launch_target()

    def _init_prefix_worker(self) -> None:
        if self.dry_run or not self.wine_available:
            for step, msg in [
                ("Klasör yapısı hazırlanıyor...", "Adım 1/3"),
                ("Temel Windows kayıt defteri oluşturuluyor...", "Adım 2/3"),
                ("Uyumluluk ayarları uygulanıyor...", "Adım 3/3"),
            ]:
                if self.init_window and self.init_window.cancelled:
                    GLib.idle_add(Gtk.main_quit)
                    return
                GLib.idle_add(self._update_init_ui, step, msg)
                time.sleep(0.55)
            GLib.idle_add(self._finish_prefix_init, 0, "")
            return

        try:
            self.prefix_path.mkdir(parents=True, exist_ok=True)
            GLib.idle_add(
                self._update_init_ui,
                "Wine uyumluluk ortamı başlatılıyor...",
                "wineboot --init",
            )
            proc = subprocess.run(
                ["wineboot", "--init"],
                env=self._build_env(),
                capture_output=True,
                text=True,
                timeout=120,
                check=False,
            )
            err = (proc.stderr or proc.stdout or "").strip()
            GLib.idle_add(self._finish_prefix_init, proc.returncode, err)
        except Exception as exc:  # noqa: BLE001
            GLib.idle_add(self._finish_prefix_init, 1, str(exc))

    def _update_init_ui(self, status_text: str, progress_text: str) -> bool:
        if self.init_window is not None:
            self.init_window.set_status(status_text, progress_text)
        return False

    def _finish_prefix_init(self, returncode: int, details: str) -> bool:
        cancelled = self.init_window.cancelled if self.init_window else False
        if self.init_window is not None:
            self.init_window.stop_and_close()
            self.init_window = None

        if cancelled:
            Gtk.main_quit()
            return False

        if returncode != 0:
            show_message_dialog(
                "Uyumluluk Ortamı Hatası",
                "Windows uyumluluk ortamı hazırlanırken bir sorun oluştu.",
                "Sistem ayarlarından Wine prefix sıfırlamayı deneyebilirsiniz.",
                details=details,
            )
            Gtk.main_quit()
            return False

        self._launch_target()
        return False

    def _launch_target(self) -> None:
        cmd = self._build_launch_command()
        if self.dry_run or not self.wine_available:
            show_message_dialog(
                "Dry-Run Başlatma Önizlemesi",
                f"{self.target_file.name} başlatılmaya hazır.",
                "Güvenli test (dry-run) modu aktif olduğu için gerçek işlem başlatılmadı.",
                message_type=Gtk.MessageType.INFO,
                details=(
                    f"Komut: {' '.join(cmd)}\n"
                    f"WINEPREFIX: {self.prefix_path}\n"
                    f"Hedef Windows Sürümü: {self.settings.get('windows_version', 'win10')}\n"
                    f"DPI: {self.settings.get('dpi', 96)}"
                ),
            )
            Gtk.main_quit()
            return

        thread = threading.Thread(target=self._spawn_and_check_worker, args=(cmd,), daemon=True)
        thread.start()

    def _spawn_and_check_worker(self, cmd: list[str]) -> None:
        try:
            proc = subprocess.Popen(
                cmd,
                env=self._build_env(),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                text=True,
                start_new_session=True,
            )
            time.sleep(1.5)
            code = proc.poll()
            if code is not None and code != 0:
                stderr_out = proc.stderr.read() if proc.stderr else ""
                GLib.idle_add(self._on_launch_error, code, stderr_out)
                return
            GLib.idle_add(Gtk.main_quit)
        except Exception as exc:  # noqa: BLE001
            GLib.idle_add(self._on_launch_error, 1, str(exc))

    def _on_launch_error(self, code: int, details: str) -> bool:
        show_message_dialog(
            "Uygulama Başlatılamadı",
            f"{self.target_file.name} çalıştırılırken beklenmeyen bir hata oluştu.",
            f"Çıkış kodu: {code}. Eksik Windows bileşenleri için Ayarlar > Windows Uygulamaları bölümünü kontrol edebilirsiniz.",
            details=details,
        )
        Gtk.main_quit()
        return False


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="AetherOS Windows (.exe/.msi) Başlatıcı")
    parser.add_argument("file", nargs="?", help="Çalıştırılacak .exe veya .msi dosyası")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Wine komutu çalıştırmadan akışı ve prefix hazırlığını simüle eder",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv if argv is not None else sys.argv[1:])
    apply_aetheros_css()

    target = Path(args.file).expanduser() if args.file else choose_windows_file()
    if target is None:
        return 0

    controller = ExeRunnerController(target, dry_run=args.dry_run)
    GLib.idle_add(controller.start)
    Gtk.main()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
