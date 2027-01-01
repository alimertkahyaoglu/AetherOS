"""AetherOS GTK 3 uygulamaları için ortak yardımcı modül."""

from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
from pathlib import Path
from typing import Any

APP_CONFIG_DIR = Path.home() / ".config" / "aetheros"
DEFAULT_PREFIX_DIR = Path.home() / ".local" / "share" / "aetheros" / "wineprefix"
EXE_SETTINGS_FILE = APP_CONFIG_DIR / "exe-settings.json"
UPDATER_CONFIG_FILE = APP_CONFIG_DIR / "updater.json"

DEFAULT_EXE_SETTINGS: dict[str, Any] = {
    "prefix_path": str(DEFAULT_PREFIX_DIR),
    "windows_version": "win10",
    "dpi": 96,
    "quiet_wine_debug": True,
}

DEFAULT_UPDATER_CONFIG: dict[str, Any] = {
    "github_repo": "alimertkahyaoglu/AetherOS",
    "check_apt": True,
    "check_github": True,
}

AETHEROS_GTK_CSS = b"""
.aether-header {
    padding: 12px 16px;
    border-bottom: 1px solid alpha(currentColor, 0.12);
}
.aether-title {
    font-size: 16px;
    font-weight: 700;
}
.aether-subtitle {
    font-size: 12px;
    opacity: 0.72;
}
.aether-card {
    background-color: alpha(currentColor, 0.04);
    border: 1px solid alpha(currentColor, 0.12);
    border-radius: 8px;
    padding: 12px 14px;
}
.aether-badge-ok {
    background-color: rgba(34, 197, 94, 0.18);
    color: #22c55e;
    border-radius: 999px;
    padding: 2px 10px;
    font-size: 11px;
    font-weight: 600;
}
.aether-badge-warn {
    background-color: rgba(245, 158, 11, 0.18);
    color: #f59e0b;
    border-radius: 999px;
    padding: 2px 10px;
    font-size: 11px;
    font-weight: 600;
}
.aether-badge-info {
    background-color: rgba(59, 130, 246, 0.18);
    color: #60a5fa;
    border-radius: 999px;
    padding: 2px 10px;
    font-size: 11px;
    font-weight: 600;
}
.aether-sidebar {
    border-right: 1px solid alpha(currentColor, 0.10);
}
.aether-sidebar row {
    padding: 10px 14px;
    border-radius: 6px;
    margin: 2px 6px;
}
"""


def get_repo_root() -> Path:
    """apps/common/aetheros_core.py konumundan proje kökünü döndürür."""
    return Path(__file__).resolve().parents[2]


def get_aetheros_version() -> str:
    """Kurulu sistemdeki veya depodaki AetherOS sürümünü okur."""
    candidates = [
        Path("/etc/aetheros/version"),
        get_repo_root() / "VERSION",
    ]
    for path in candidates:
        if path.is_file():
            text = path.read_text(encoding="utf-8").strip()
            if text:
                return text
    return "0.1.0"


def load_json_config(path: Path, defaults: dict[str, Any]) -> dict[str, Any]:
    """JSON yapılandırma dosyasını varsayılanlarla birleştirerek okur."""
    data = dict(defaults)
    if path.is_file():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data.update(loaded)
        except (OSError, json.JSONDecodeError):
            pass
    return data


def save_json_config(path: Path, data: dict[str, Any]) -> None:
    """JSON yapılandırma dosyasını güvenli biçimde diske yazar."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def load_exe_settings() -> dict[str, Any]:
    return load_json_config(EXE_SETTINGS_FILE, DEFAULT_EXE_SETTINGS)


def save_exe_settings(settings: dict[str, Any]) -> None:
    save_json_config(EXE_SETTINGS_FILE, settings)


def load_updater_config() -> dict[str, Any]:
    return load_json_config(UPDATER_CONFIG_FILE, DEFAULT_UPDATER_CONFIG)


def save_updater_config(settings: dict[str, Any]) -> None:
    save_json_config(UPDATER_CONFIG_FILE, settings)


def apply_aetheros_css() -> None:
    """Hafif AetherOS GTK 3 CSS stillerini etkinleştirir."""
    import gi

    gi.require_version("Gtk", "3.0")
    from gi.repository import Gdk, Gtk

    screen = Gdk.Screen.get_default()
    if screen is None:
        return
    provider = Gtk.CssProvider()
    provider.load_from_data(AETHEROS_GTK_CSS)
    Gtk.StyleContext.add_provider_for_screen(
        screen,
        provider,
        Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
    )


def is_linux() -> bool:
    return platform.system().lower() == "linux"


def command_exists(binary: str) -> bool:
    return shutil.which(binary) is not None


def run_command_safe(
    cmd: list[str],
    dry_run: bool = True,
    timeout: int = 30,
    env: dict[str, str] | None = None,
) -> tuple[int, str, str]:
    """Komutu dry-run kontrollü şekilde çalıştırır."""
    if dry_run:
        return 0, f"[DRY-RUN] Çalıştırılacak komut: {' '.join(cmd)}", ""

    merged_env = os.environ.copy()
    if env:
        merged_env.update(env)

    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            env=merged_env,
            check=False,
        )
        return proc.returncode, proc.stdout.strip(), proc.stderr.strip()
    except FileNotFoundError:
        return 127, "", f"Komut bulunamadı: {cmd[0]}"
    except subprocess.TimeoutExpired:
        return 124, "", f"Komut zaman aşımına uğradı ({timeout}s): {' '.join(cmd)}"
    except OSError as exc:
        return 1, "", str(exc)
