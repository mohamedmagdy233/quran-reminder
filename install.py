#!/usr/bin/env python3
"""Cross-platform installer entry point for Quran Reminder."""
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import urllib.request

ROOT = Path(__file__).resolve().parent
HOME = Path.home()

FONTS = {
    "Alexandria/Alexandria.ttf": "https://github.com/google/fonts/raw/main/ofl/alexandria/Alexandria%5Bwght%5D.ttf",
    "ArefRuqaa/ArefRuqaa-Regular.ttf": "https://github.com/google/fonts/raw/main/ofl/arefruqaa/ArefRuqaa-Regular.ttf",
    "ArefRuqaa/ArefRuqaa-Bold.ttf": "https://github.com/google/fonts/raw/main/ofl/arefruqaa/ArefRuqaa-Bold.ttf",
}

DEFAULT_CONFIG = """{
  "enabled": true,
  "daily_target": 10,
  "window_hours": 8,
  "interval_seconds": 2880,
  "snooze_seconds": 600,
  "reciter": "ar.minshawi"
}
"""


def check_linux_deps():
    missing = []
    try:
        import gi
        gi.require_version("Gtk", "3.0")
        gi.require_version("Gdk", "3.0")
        from gi.repository import Gtk  # noqa: F401
    except Exception:
        missing.append("GTK 3 Python bindings (python3-gi, gir1.2-gtk-3.0)")

    try:
        import gi
        gi.require_version("Gst", "1.0")
        from gi.repository import Gst  # noqa: F401
    except Exception:
        missing.append("GStreamer Python bindings (gir1.2-gstreamer-1.0, gstreamer1.0-plugins-good)")

    if missing:
        print("Missing Linux dependencies:")
        for item in missing:
            print(f"  - {item}")
        if shutil.which("apt"):
            print("\nInstall them with:")
            print("  sudo apt update && sudo apt install -y python3-gi gir1.2-gtk-3.0 gir1.2-gstreamer-1.0 gstreamer1.0-plugins-good gstreamer1.0-plugins-base")
        elif shutil.which("dnf"):
            print("\nInstall them with:")
            print("  sudo dnf install -y python3-gobject gtk3 gstreamer1 gstreamer1-plugins-good")
        elif shutil.which("pacman"):
            print("\nInstall them with:")
            print("  sudo pacman -S --needed python-gobject gtk3 gstreamer gst-plugins-good")
        sys.exit(1)


def install_fonts_linux():
    fonts_dir = HOME / ".local/share/fonts"
    installed_any = False
    for rel_path, url in FONTS.items():
        target = fonts_dir / rel_path
        if target.exists():
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        print(f"Downloading font: {rel_path} ...")
        try:
            urllib.request.urlretrieve(url, target)
            installed_any = True
        except Exception as exc:
            print(f"  Warning: could not download {rel_path}: {exc}")
    if installed_any and shutil.which("fc-cache"):
        subprocess.run(["fc-cache", "-f", str(fonts_dir)], check=False)


def install_linux():
    print("Detected OS: Linux")
    check_linux_deps()
    install_fonts_linux()

    app_py = ROOT / "app.py"
    if not (ROOT / "data/verses.json").exists():
        print("Downloading Quran text & Al-Muyassar tafsir...")
        subprocess.run([sys.executable, str(ROOT / "download_data.py"), str(ROOT / "data/verses.json")], check=True)

    # Default config (preserve existing user settings)
    config_file = HOME / ".config/jisr-quran/config.json"
    if not config_file.exists():
        config_file.parent.mkdir(parents=True, exist_ok=True)
        config_file.write_text(DEFAULT_CONFIG, encoding="utf-8")

    # Launcher wrapper
    launcher = HOME / ".local/bin/jisr-quran"
    launcher.parent.mkdir(parents=True, exist_ok=True)
    launcher.write_text(f'#!/bin/sh\nexec {sys.executable} "{app_py}" "$@"\n', encoding="utf-8")
    os.chmod(launcher, 0o755)

    # systemd user service
    service_file = HOME / ".config/systemd/user/jisr-quran.service"
    service_file.parent.mkdir(parents=True, exist_ok=True)
    service_file.write_text(
        f"""[Unit]
Description=Quran Desktop Reminder
After=graphical-session.target

[Service]
Type=simple
ExecStart={sys.executable} "{app_py}" --run
Restart=on-failure
RestartSec=5

[Install]
WantedBy=default.target
""",
        encoding="utf-8",
    )

    # Autostart desktop entry
    autostart_file = HOME / ".config/autostart/jisr-quran.desktop"
    autostart_file.parent.mkdir(parents=True, exist_ok=True)
    autostart_file.write_text(
        f"""[Desktop Entry]
Type=Application
Name=Quran Reminder
Comment=Show a Quran reminder on login
Exec={launcher} --restore
Terminal=false
X-GNOME-Autostart-enabled=true
""",
        encoding="utf-8",
    )

    subprocess.run(["systemctl", "--user", "daemon-reload"], check=False)
    subprocess.run(["systemctl", "--user", "enable", "jisr-quran.service"], check=False)
    subprocess.run([str(launcher), "--start"], check=False)
    print("\nInstalled and started successfully!")
    print("Control commands:")
    print(f"  {launcher} --show")
    print(f"  {launcher} --stop")
    print(f"  {launcher} --status")


def main():
    system = platform.system()
    if system == "Linux":
        install_linux()
    elif system == "Darwin":
        print("Detected OS: macOS")
        print("This release uses Linux GTK 3 / GStreamer / systemd for the native overlay.")
        print("You can preview the UI by opening design-preview.html in your browser.")
    elif system == "Windows":
        print("Detected OS: Windows")
        print("This release uses Linux GTK 3 / GStreamer / systemd for the native overlay.")
        print("You can preview the UI by opening design-preview.html in your browser.")
    else:
        print(f"Unsupported OS: {system}")
        sys.exit(1)


if __name__ == "__main__":
    main()
