# AetherOS Mimari ve Teknik Dokümantasyon

AetherOS, **Debian Stable (Bookworm)** ve **Xfce** tabanlı, son kullanıcının teknik Linux ayrıntılarıyla karşılaşmadan Windows alışkanlıklarıyla kullanabileceği, düşük CPU/RAM tüketimli bir masaüstü dağıtımıdır.

---

## 1. Düşük Kaynak Tüketimi ve Devre Dışı Bırakılan Servisler

`build/auto/config` içinde `--apt-recommends false` ve `--apt-indices false` bayrakları kullanılarak yalnızca temel bağımlılıklar kurulur. Ayrıca `build/config/hooks/live/0100-optimize-system.hook.chroot` ile aşağıdaki servis ve özellikler kapatılır/kaldırılır:

| Bileşen / Servis | Durum | Neden Devre Dışı? |
|---|---|---|
| **Snapd (`snapd`)** | Kurulu Değil | Arka plan mount noktaları, ek RAM yükü ve yavaş uygulama açılışlarını önlemek için dahil edilmez. |
| **Tracker / Baloo İndeksleme** | Kaldırıldı (`/etc/xdg/autostart/tracker*`) | Disk I/O ve CPU sıçramalarını önlemek için dosya içerik indeksleme kullanılmaz. |
| **Geoclue / Telemetri** | Kaldırıldı | Konum/telemetri servisleri gizlilik ve kaynak tasarrufu için kapatılır. |
| **`apt-daily.timer` & `apt-daily-upgrade.timer`** | Devre Dışı & Masked | Masaüstü açılışında rastgele APT kilitlenmesi ve CPU kullanımını engeller. Güncellemeler kullanıcı kontrolünde `aetheros-updater` üzerinden yapılır. |
| **`ModemManager.service`** | Devre Dışı & Masked | Hücresel modem kullanmayan masaüstü/dizüstü sistemlerde gereksiz bellek tüketimini azaltır. |
| **`avahi-daemon.service` / `.socket`** | Devre Dışı & Masked | Yerel ağ mDNS keşfi çoğu son kullanıcı senaryosunda gerekmediği için kapatılır. |
| **`systemd-journald` günlük boyutu** | `32M` disk / `16M` RAM sınırı | `/etc/systemd/journald.conf.d/99-aetheros-size.conf` ile günlük büyümesi sınırlandırılır. |

---

## 2. Windows Benzeri Masaüstü Düzeni (`config/desktop/`)

`build/build.sh`, `config/desktop/` altındaki tüm yapılandırmaları canlı dosya sisteminin `/etc/skel/` dizinine kopyalar. Böylece her yeni kullanıcı Windows'a tanıdık bir düzenle başlar:

- **Alt Görev Çubuğu (`xfce4-panel.xml`)**: Ekranın altında 42 px yüksekliğinde koyu panel; solda **Başlat (Whisker Menu)**, sabitlenmiş **Dosyalar (Thunar)** ve **Tarayıcı (Firefox ESR)** simgeleri, ortada gruplanmış pencere düğmeleri, sağda sistem tepsisi, güç, saat ve en sağda **Masaüstünü Göster** düğmesi.
- **Pencere Kontrolleri (`xfwm4.xml`)**: `O|HMC` düğme sırası (sağ üstte Küçült, Büyüt, Kapat) ve kenarlara sürükleyerek pencere yaslama (`tile_on_move`).
- **Tek Tıkla Windows / macOS Profil Geçişi (`config/desktop/profiles/` & `apps/common/apply_layout.sh`)**: Ayarlar Merkezi > Görünüm sekmesinden ek dock yazılımı kurmadan Windows düzeni (`O|HMC`, tek alt panel) ile macOS düzeni (`CHM|`, üst ince sistem çubuğu + altta ortalanmış yuvarlak hatlı dock paneli) arasında geçiş yapılabilir.
- **Kısayollar (`xfce4-keyboard-shortcuts.xml`)**:
  - `Super` (Windows tuşu): Başlat menüsü
  - `Win + E`: Dosya yöneticisi (`thunar`)
  - `Win + I`: AetherOS Ayarlar Merkezi (`aetheros-settings`)
  - `Win + R`: Çalıştır (`xfce4-appfinder --collapsed`)
  - `Win + L`: Ekranı kilitle (`xflock4`)
  - `Alt + Tab` / `Alt + F4`: Pencere geçişi ve pencere kapatma
  - `Ctrl + Shift + Esc`: Görev yöneticisi (`xfce4-taskmanager`)

---

## 3. Doğrudan `.exe` ve `.msi` Mimarisi (`config/mime/` & `apps/exe-runner/`)

1. **MIME Tanımlama**: `config/mime/aetheros-exe.xml` ve `mimeapps.list`, `.exe` (`application/x-ms-dos-executable`, `application/vnd.microsoft.portable-executable`, `application/x-dosexec`) ve `.msi` (`application/x-msi`) türlerini `aetheros-exe-runner.desktop` başlatıcısına bağlar.
2. **Sessiz Wine Prefix Kurulumu**: Kullanıcı ilk kez bir `.exe` veya `.msi` dosyasına çift tıkladığında `apps/exe-runner/aetheros_exe_runner.py`, `~/.local/share/aetheros/wineprefix` dizininin hazır olup olmadığını (`system.reg`) denetler.
3. **Terminal Açmadan Geri Bildirim**: Prefix yoksa `wineboot --init`, `WINEDEBUG=-all` ile arka planda çalıştırılır ve kullanıcıya yalnızca sade bir GTK 3 ilerleme çubuğu gösterilir.
4. **Hata Yönetimi ve Ayarlar**: Uygulama ilk 1.5 saniyede hata koduyla kapanırsa kullanıcıya genişletilebilir "Teknik Detaylar" bölümü içeren bir GTK 3 uyarı penceresi açılır. Prefix yolu, hedef Windows sürümü (`win10`/`win11`/`win7`) ve hata günlüğü baskılama ayarları `~/.config/aetheros/exe-settings.json` dosyasında tutulur ve `Ayarlar > Windows Uygulamaları` sekmesinden yönetilir.

---

## 4. Donanım ve Sürücü Mimarisi (`apps/driver-manager/`)

- `lspci -nnk` (PCI/PCIe GPU ve ağ denetleyicileri) ile `lsusb` (USB Wi-Fi dongle'ları) çıktıları ayrıştırılır.
- Üretici/aygıt kimlikleri (`10de` NVIDIA, `1002` AMD, `8086` Intel, `14e4` Broadcom, `10ec`/`0bda` Realtek, `168c`/`17cb` Qualcomm Atheros, `14c3`/`0e8d` MediaTek) Debian `main contrib non-free non-free-firmware` depolarındaki sürücü/firmware paketleriyle eşleştirilir.
- `dpkg-query` ile mevcut kurulum durumu kontrol edilir ve eksik paketler için `pkexec apt-get install -y ...` komutu üretilir.
- **Güvenli Varsayılan**: Uygulama varsayılan olarak **Dry-Run** modunda açılır; gerçek kurulum için arayüzdeki Dry-Run anahtarının kapatılması veya `--live` parametresiyle çalıştırılması gerekir.

---

## 5. Çift Kaynaklı Güncelleme Mimarisi (`apps/updater/`)

- **Sistem Paketleri (APT)**: `apt list --upgradable` ile güvenlik ve Debian paket güncellemelerini okur; onay verildiğinde `pkexec` aracılığıyla `apt-get update && apt-get upgrade -y` komutunu çalıştırır (varsayılan olarak Dry-Run).
- **AetherOS Bileşenleri (GitHub Releases)**: `https://api.github.com/repos/alimertkahyaoglu/AetherOS/releases/latest` uç noktasını sorgulayarak yerel `/etc/aetheros/version` (veya geliştirme ortamındaki `VERSION`) dosyasıyla karşılaştırır; henüz sürüm yayınlanmamışsa (HTTP 404) kullanıcıya bilgilendirici mesaj gösterir.

---

## 6. ISO Derleme ve QEMU Üzerinde Test Etme

### Debian / Ubuntu Host Üzerinde ISO Derleme
```bash
sudo apt-get update
sudo apt-get install -y live-build debootstrap squashfs-tools xorriso
cd build
sudo ./build.sh
```
Üretilen ISO `dist/aetheros-0.1.0-amd64.iso` konumunda oluşturulur. Önceki derleme artıklarını temizlemek için:
```bash
cd build
sudo ./build.sh --clean
```

### QEMU Üzerinde ISO Testi
KVM hızlandırmalı BIOS modunda test etmek için:
```bash
qemu-system-x86_64 \
  -enable-kvm \
  -m 2048 \
  -smp 2 \
  -cpu host \
  -vga virtio \
  -display gtk \
  -cdrom dist/aetheros-0.1.0-amd64.iso \
  -boot d
```

UEFI modunda test etmek için (`ovmf` paketi gerekir):
```bash
qemu-system-x86_64 \
  -enable-kvm \
  -m 2048 \
  -smp 2 \
  -cpu host \
  -vga virtio \
  -bios /usr/share/ovmf/OVMF.fd \
  -cdrom dist/aetheros-0.1.0-amd64.iso \
  -boot d
```

---

## 7. ISO Derlemeden Önce `apps/` Arayüzlerini Yerel Ortamda Test Etme

Debian / Ubuntu / WSLg (GUI destekli Linux) üzerinde yalnızca Python 3 ve PyGObject yeterlidir:
```bash
sudo apt-get install -y python3-gi gir1.2-gtk-3.0
```
Uygulamalar varsayılan olarak güvenli (`dry-run`) modda açılır:
```bash
python3 apps/settings-center/aetheros_settings.py
python3 apps/driver-manager/aetheros_driver_manager.py --simulate
python3 apps/updater/aetheros_updater.py --simulate
python3 apps/exe-runner/aetheros_exe_runner.py --dry-run /yol/ornek.exe
```
