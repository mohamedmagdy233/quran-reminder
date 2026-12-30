#!/usr/bin/env python3
"""Cross-platform installer for Quran Reminder (Linux / Windows / macOS)."""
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


def ensure_data():
    if not (ROOT / "data/verses.json").exists():
        print("Downloading Quran text & Al-Muyassar tafsir...")
        subprocess.run([sys.executable, str(ROOT / "download_data.py"), str(ROOT / "data/verses.json")], check=True)


def ensure_default_config():
    config_file = HOME / ".config/jisr-quran/config.json"
    if not config_file.exists():
        config_file.parent.mkdir(parents=True, exist_ok=True)
        config_file.write_text(DEFAULT_CONFIG, encoding="utf-8")


def download_fonts(target_dir):
    installed_any = False
    for rel_path, url in FONTS.items():
        target = target_dir / rel_path
        if target.exists():
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        print(f"Downloading font: {rel_path} ...")
        try:
            urllib.request.urlretrieve(url, target)
            installed_any = True
        except Exception as exc:
            print(f"  Warning: could not download {rel_path}: {exc}")
    return installed_any


def ensure_pyside6():
    try:
        import PySide6  # noqa: F401
        return
    except ImportError:
        print("Installing PySide6...")
        subprocess.run([sys.executable, "-m", "pip", "install", "--upgrade", "PySide6"], check=True)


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


def install_linux():
    print("Detected OS: Linux")
    check_linux_deps()
    if download_fonts(HOME / ".local/share/fonts") and shutil.which("fc-cache"):
        subprocess.run(["fc-cache", "-f", str(HOME / ".local/share/fonts")], check=False)

    ensure_data()
    ensure_default_config()

    app_py = ROOT / "app.py"
    launcher = HOME / ".local/bin/jisr-quran"
    launcher.parent.mkdir(parents=True, exist_ok=True)
    launcher.write_text(f'#!/bin/sh\nexec {sys.executable} "{app_py}" "$@"\n', encoding="utf-8")
    os.chmod(launcher, 0o755)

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
    print("\nInstalled and started on Linux successfully!")


def install_windows():
    print("Detected OS: Windows")
    ensure_pyside6()
    download_fonts(ROOT / "fonts")
    ensure_data()
    ensure_default_config()

    entry = ROOT / "platforms/windows/run.py"
    python_exe = Path(sys.executable)
    pythonw = python_exe.with_name("pythonw.exe")
    runner = pythonw if pythonw.exists() else python_exe

    appdata = os.environ.get("APPDATA")
    if appdata:
        startup_dir = Path(appdata) / "Microsoft/Windows/Start Menu/Programs/Startup"
        startup_dir.mkdir(parents=True, exist_ok=True)
        vbs_file = startup_dir / "quran-reminder.vbs"
        vbs_file.write_text(
            f'Set WshShell = CreateObject("WScript.Shell")\n'
            f'WshShell.Run """{runner}"" ""{entry}""", 0, False\n',
            encoding="utf-8",
        )
        print(f"Autostart created: {vbs_file}")

    subprocess.Popen([str(runner), str(entry)], close_fds=True)
    print("\nInstalled and started on Windows successfully!")


def install_macos():
    print("Detected OS: macOS")
    ensure_pyside6()
    download_fonts(ROOT / "fonts")
    ensure_data()
    ensure_default_config()

    entry = ROOT / "platforms/macos/run.py"
    agents_dir = HOME / "Library/LaunchAgents"
    agents_dir.mkdir(parents=True, exist_ok=True)
    plist_file = agents_dir / "com.jisr.quran-reminder.plist"
    plist_file.write_text(
        f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>com.jisr.quran-reminder</string>
  <key>ProgramArguments</key>
  <array>
    <string>{sys.executable}</string>
    <string>{entry}</string>
  </array>
  <key>RunAtLoad</key>
  <true/>
  <key>KeepAlive</key>
  <false/>
</dict>
</plist>
""",
        encoding="utf-8",
    )
    subprocess.run(["launchctl", "unload", str(plist_file)], check=False)
    subprocess.run(["launchctl", "load", str(plist_file)], check=False)
    print(f"\nInstalled and started on macOS successfully! ({plist_file})")


def main():
    system = platform.system()
    if system == "Linux":
        install_linux()
    elif system == "Windows":
        install_windows()
    elif system == "Darwin":
        install_macos()
    else:
        print(f"Unsupported OS: {system}")
        sys.exit(1)


if __name__ == "__main__":
    main()
