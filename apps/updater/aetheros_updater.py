#!/usr/bin/env python3
"""AetherOS Güncelleme Yöneticisi (GTK 3).

Hem Debian APT paket güncellemelerini hem de GitHub Releases üzerindeki
özel AetherOS araç/tema sürümlerini tek noktadan denetler.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from dataclasses import dataclass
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
    get_aetheros_version,
    load_updater_config,
    run_command_safe,
    save_updater_config,
)


@dataclass
class AptUpdateItem:
    package: str
    new_version: str
    current_version: str


@dataclass
class ReleaseCheckResult:
    current_version: str
    latest_version: str
    has_update: bool
    release_url: str
    notes: str
    no_release: bool = False
    error: str = ""


def _parse_version_tuple(ver: str) -> tuple[int, ...]:
    nums = [int(x) for x in re.findall(r"\d+", ver)]
    return tuple(nums) if nums else (0,)


def check_apt_updates(simulate: bool = False) -> tuple[list[AptUpdateItem], bool]:
    """APT ile bekleyen paket güncellemelerini güvenli/salt-okunur denetler."""
    if simulate or not command_exists("apt"):
        sample = [
            AptUpdateItem("firefox-esr", "128.6.0esr-1~deb12u1", "128.5.0esr-1~deb12u1"),
            AptUpdateItem("linux-image-amd64", "6.1.123-1", "6.1.119-1"),
            AptUpdateItem("wine", "8.0~repack-4+deb12u1", "8.0~repack-4"),
        ]
        return sample, True

    proc = subprocess.run(
        ["apt", "list", "--upgradable"],
        capture_output=True,
        text=True,
        check=False,
    )
    items: list[AptUpdateItem] = []
    for line in proc.stdout.splitlines():
        if "/" not in line or line.startswith("Listing"):
            continue
        pkg = line.split("/", 1)[0].strip()
        parts = line.split()
        new_ver = parts[1] if len(parts) > 1 else "?"
        cur_match = re.search(r"\[upgradable from:\s*([^\]]+)\]", line)
        cur_ver = cur_match.group(1).strip() if cur_match else "-"
        items.append(AptUpdateItem(pkg, new_ver, cur_ver))
    return items, False


def check_github_release(repo: str, simulate: bool = False) -> ReleaseCheckResult:
    """GitHub Releases API üzerinden AetherOS sürüm kontrolü yapar."""
    current = get_aetheros_version()
    if simulate:
        return ReleaseCheckResult(
            current_version=current,
            latest_version="0.2.0",
            has_update=_parse_version_tuple("0.2.0") > _parse_version_tuple(current),
            release_url=f"https://github.com/{repo}/releases/tag/v0.2.0",
            notes="• Xfce alt görev çubuğu iyileştirmeleri\n• Güncel NVIDIA & Wi-Fi veritabanı",
        )

    url = f"https://api.github.com/repos/{repo}/releases/latest"
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"AetherOS-Updater/{current}",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        tag = str(payload.get("tag_name", current)).lstrip("vV")
        html_url = str(payload.get("html_url", f"https://github.com/{repo}/releases"))
        body = str(payload.get("body", "")).strip() or "Sürüm notu belirtilmemiş."
        return ReleaseCheckResult(
            current_version=current,
            latest_version=tag,
            has_update=_parse_version_tuple(tag) > _parse_version_tuple(current),
            release_url=html_url,
            notes=body,
        )
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return ReleaseCheckResult(
                current_version=current,
                latest_version=current,
                has_update=False,
                release_url=f"https://github.com/{repo}/releases",
                notes=f"Henüz yayınlanmış bir sürüm yok, mevcut sürüm: {current}",
                no_release=True,
            )
        return ReleaseCheckResult(
            current_version=current,
            latest_version=current,
            has_update=False,
            release_url=f"https://github.com/{repo}/releases",
            notes="",
            error=f"GitHub API yanıtı: HTTP {exc.code}",
        )
    except Exception as exc:  # noqa: BLE001
        return ReleaseCheckResult(
            current_version=current,
            latest_version=current,
            has_update=False,
            release_url=f"https://github.com/{repo}/releases",
            notes="",
            error=f"Bağlantı kurulamadı: {exc}",
        )


class UpdaterWindow(Gtk.Window):
    """AetherOS Güncelleme Yöneticisi ana penceresi."""

    def __init__(self, simulate: bool = False, dry_run: bool = True) -> None:
        super().__init__(title="AetherOS Güncelleme Yöneticisi")
        self.set_default_size(820, 560)
        self.set_position(Gtk.WindowPosition.CENTER)

        self.simulate_mode = simulate
        self.dry_run = dry_run
        self.config = load_updater_config()
        self.apt_items: list[AptUpdateItem] = []

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.add(root)

        # Üst Başlık
        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        header.get_style_context().add_class("aether-header")
        tbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        t_lbl = Gtk.Label(xalign=0)
        t_lbl.set_markup("<span size='large' weight='bold'>AetherOS Güncelleme Yöneticisi</span>")
        s_lbl = Gtk.Label(
            label=f"Mevcut AetherOS Sürümü: {get_aetheros_version()}  •  APT + GitHub Releases",
            xalign=0,
        )
        s_lbl.get_style_context().add_class("aether-subtitle")
        tbox.pack_start(t_lbl, False, False, 0)
        tbox.pack_start(s_lbl, False, False, 0)
        header.pack_start(tbox, True, True, 0)

        self.sim_check = Gtk.CheckButton(label="Simülasyon")
        self.sim_check.set_active(self.simulate_mode)
        header.pack_start(self.sim_check, False, False, 0)

        header.pack_start(Gtk.Label(label="Dry-Run:"), False, False, 4)
        self.dry_switch = Gtk.Switch()
        self.dry_switch.set_active(self.dry_run)
        self.dry_switch.set_valign(Gtk.Align.CENTER)
        self.dry_switch.connect("notify::active", self._on_dry_toggled)
        header.pack_start(self.dry_switch, False, False, 0)

        self.check_btn = Gtk.Button(label="Güncellemeleri Denetle")
        self.check_btn.connect("clicked", lambda _b: self.run_check())
        header.pack_end(self.check_btn, False, False, 0)
        root.pack_start(header, False, False, 0)

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        content.set_margin_top(14)
        content.set_margin_bottom(14)
        content.set_margin_start(16)
        content.set_margin_end(16)
        root.pack_start(content, True, True, 0)

        # GitHub Releases Kartı
        gh_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        gh_card.get_style_context().add_class("aether-card")
        gh_top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        gh_title = Gtk.Label(xalign=0)
        gh_title.set_markup("<b>AetherOS Araçları ve Temaları (GitHub Releases)</b>")
        gh_top.pack_start(gh_title, True, True, 0)
        self.gh_badge = Gtk.Label(label="Bekleniyor")
        self.gh_badge.get_style_context().add_class("aether-badge-info")
        gh_top.pack_end(self.gh_badge, False, False, 0)
        gh_card.pack_start(gh_top, False, False, 0)

        repo_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        repo_row.pack_start(Gtk.Label(label="GitHub Deposu:", xalign=0), False, False, 0)
        self.repo_entry = Gtk.Entry()
        self.repo_entry.set_text(str(self.config.get("github_repo", "alimertkahyaoglu/AetherOS")))
        repo_row.pack_start(self.repo_entry, True, True, 0)
        save_repo_btn = Gtk.Button(label="Kaydet")
        save_repo_btn.connect("clicked", self._on_save_repo)
        repo_row.pack_end(save_repo_btn, False, False, 0)
        gh_card.pack_start(repo_row, False, False, 0)

        self.gh_details = Gtk.Label(label="Denetlemek için 'Güncellemeleri Denetle' düğmesine basın.", xalign=0)
        self.gh_details.set_line_wrap(True)
        gh_card.pack_start(self.gh_details, False, False, 0)
        content.pack_start(gh_card, False, False, 0)

        # Debian APT Paketleri Kartı
        apt_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        apt_card.get_style_context().add_class("aether-card")
        apt_top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        apt_title = Gtk.Label(xalign=0)
        apt_title.set_markup("<b>Debian Sistem Paketleri (APT)</b>")
        apt_top.pack_start(apt_title, True, True, 0)
        self.apt_badge = Gtk.Label(label="0 Güncelleme")
        self.apt_badge.get_style_context().add_class("aether-badge-info")
        apt_top.pack_end(self.apt_badge, False, False, 0)
        apt_card.pack_start(apt_top, False, False, 0)

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_min_content_height(180)
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.apt_list = Gtk.ListBox()
        self.apt_list.set_selection_mode(Gtk.SelectionMode.NONE)
        scrolled.add(self.apt_list)
        apt_card.pack_start(scrolled, True, True, 0)
        content.pack_start(apt_card, True, True, 0)

        # İlerleme & Alt Eylem Çubuğu
        self.progress = Gtk.ProgressBar()
        self.progress.set_show_text(True)
        self.progress.set_text("Hazır")
        content.pack_start(self.progress, False, False, 0)

        footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self.status_lbl = Gtk.Label(label="Hazır.", xalign=0)
        self.status_lbl.set_ellipsize(3)
        footer.pack_start(self.status_lbl, True, True, 0)

        self.apply_btn = Gtk.Button(label="Sistem Güncellemelerini Uygula")
        self.apply_btn.get_style_context().add_class("suggested-action")
        self.apply_btn.connect("clicked", self._on_apply_updates)
        footer.pack_end(self.apply_btn, False, False, 0)
        content.pack_start(footer, False, False, 0)

        self.run_check()

    def _on_dry_toggled(self, switch: Gtk.Switch, _pspec: object) -> None:
        self.dry_run = switch.get_active()

    def _on_save_repo(self, _btn: Gtk.Button) -> None:
        self.config["github_repo"] = self.repo_entry.get_text().strip()
        save_updater_config(self.config)
        self.status_lbl.set_text("GitHub depo adresi kaydedildi.")

    def run_check(self) -> None:
        self.check_btn.set_sensitive(False)
        self.progress.set_fraction(0.25)
        self.progress.set_text("Güncellemeler denetleniyor...")
        repo = self.repo_entry.get_text().strip()
        sim = self.sim_check.get_active()

        def worker() -> None:
            apt_items, apt_sim = check_apt_updates(simulate=sim)
            gh_res = check_github_release(repo, simulate=sim)
            GLib.idle_add(self._on_check_complete, apt_items, apt_sim, gh_res)

        threading.Thread(target=worker, daemon=True).start()

    def _on_check_complete(
        self,
        apt_items: list[AptUpdateItem],
        apt_sim: bool,
        gh_res: ReleaseCheckResult,
    ) -> bool:
        self.check_btn.set_sensitive(True)
        self.progress.set_fraction(1.0)
        self.progress.set_text("Denetim tamamlandı")

        self.apt_items = apt_items
        for child in self.apt_list.get_children():
            self.apt_list.remove(child)

        for item in apt_items:
            row = Gtk.ListBoxRow()
            hbox = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            hbox.set_margin_top(6)
            hbox.set_margin_bottom(6)
            hbox.set_margin_start(8)
            hbox.set_margin_end(8)
            hbox.pack_start(Gtk.Label(label=item.package, xalign=0), True, True, 0)
            hbox.pack_end(
                Gtk.Label(label=f"{item.current_version}  →  {item.new_version}", xalign=1),
                False,
                False,
                0,
            )
            row.add(hbox)
            self.apt_list.add(row)
        self.apt_list.show_all()

        sim_tag = " (Önizleme)" if apt_sim else ""
        self.apt_badge.set_text(f"{len(apt_items)} Paket{sim_tag}")

        if gh_res.error:
            self.gh_badge.set_text("Çevrimdışı / Bilgi Yok")
            self.gh_details.set_text(f"{gh_res.error} (Mevcut sürüm: {gh_res.current_version})")
        elif gh_res.no_release:
            self.gh_badge.set_text("Henüz Sürüm Yok")
            self.gh_details.set_text(
                f"Henüz yayınlanmış bir sürüm yok, mevcut sürüm: {gh_res.current_version}"
            )
        elif gh_res.has_update:
            self.gh_badge.set_text(f"Yeni Sürüm: v{gh_res.latest_version}")
            self.gh_details.set_text(
                f"Mevcut: {gh_res.current_version} → Yeni: {gh_res.latest_version}\n"
                f"Adres: {gh_res.release_url}\n{gh_res.notes}"
            )
        else:
            self.gh_badge.set_text("Güncel")
            self.gh_details.set_text(f"AetherOS araçları güncel (v{gh_res.current_version}).")

        self.status_lbl.set_text("Denetim tamamlandı.")
        return False

    def _on_apply_updates(self, _button: Gtk.Button) -> None:
        self.apply_btn.set_sensitive(False)
        self.progress.set_fraction(0.4)
        self.progress.set_text("Güncelleme komutu hazırlanıyor...")

        cmd = ["pkexec", "bash", "-c", "apt-get update && apt-get upgrade -y"]

        def worker() -> None:
            code, out, err = run_command_safe(cmd, dry_run=self.dry_run, timeout=600)
            GLib.idle_add(self._on_apply_done, code, out, err)

        threading.Thread(target=worker, daemon=True).start()

    def _on_apply_done(self, code: int, out: str, err: str) -> bool:
        self.apply_btn.set_sensitive(True)
        self.progress.set_fraction(1.0)
        if code == 0:
            self.progress.set_text("Tamamlandı")
            self.status_lbl.set_text(out or "Sistem güncellemeleri başarıyla uygulandı.")
        else:
            self.progress.set_text("Hata")
            self.status_lbl.set_text(f"Güncelleme hatası ({code}): {err or out}")
        return False


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="AetherOS Güncelleme Yöneticisi")
    parser.add_argument(
        "--simulate",
        action="store_true",
        help="Örnek APT ve GitHub Releases verileriyle arayüzü test eder",
    )
    parser.add_argument(
        "--live",
        action="store_true",
        help="Dry-run modunu kapatıp gerçek APT güncellemesi çalıştırır",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv if argv is not None else sys.argv[1:])
    apply_aetheros_css()
    dry_run = (not args.live) or os.environ.get("AETHEROS_DRY_RUN") == "1"
    win = UpdaterWindow(simulate=args.simulate, dry_run=dry_run)
    win.connect("destroy", Gtk.main_quit)
    win.show_all()
    Gtk.main()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
