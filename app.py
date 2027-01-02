#!/usr/bin/env python3
"""A minimal pitch-black Quran overlay with daily target, streak, Al-Muyassar tafsir, and cached audio."""
import fcntl
import json
import math
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from progress import ReadingProgress, TOTAL_AYAHS
from updater import check_for_update, download_and_install

HOME = Path.home()
ROOT = Path(__file__).resolve().parent / "data"
CONFIG = HOME / ".config/jisr-quran/config.json"
STATE = HOME / ".local/state/jisr-quran/state.json"
STATUS = STATE.with_name("status.json")
AUDIO_CACHE = HOME / ".cache/jisr-quran/audio"
SERVICE = "jisr-quran.service"

RECITERS = [
    # Famous / Primary reciters (top)
    ("ar.minshawi", "المنشاوي"),
    ("ar.husary", "الحصري"),
    ("ar.mahmoudalialbanna", "محمود البنا"),
    ("ar.nasseralqatami", "ناصر القطامي"),
    ("ar.alijaber", "علي جابر"),
    ("ar.alafasy", "العفاسي"),
    ("ar.abdulbasitmurattal", "عبد الباسط"),
    ("ar.mahermuaiqly", "ماهر المعيقلي"),
    ("ar.shaatree", "الشاطري"),
    # Additional reciters (bottom)
    ("ar.muhammadjibreel", "محمد جبريل"),
    ("ar.yasser_ad-dussary", "ياسر الدوسري"),
    ("ar.abdurrahmaansudais", "السديس"),
    ("ar.saoodshuraym", "الشريم"),
    ("ar.saadalghamdi", "سعد الغامدي"),
    ("ar.ahmedajamy", "أحمد العجمي"),
    ("ar.hudhaify", "الحذيفي"),
    ("ar.muhammadayyoub", "محمد أيوب"),
    ("ar.faresabbad", "فارس عباد"),
    ("ar.hanirifai", "هاني الرفاعي"),
]

RECITER_BITRATES = {
    "ar.abdulbasitmurattal": 192,
}

EVERYAYAH_RECITERS = {
    "ar.mahmoudalialbanna": "mahmoud_ali_al_banna_32kbps",
    "ar.nasseralqatami": "Nasser_Alqatami_128kbps",
    "ar.alijaber": "Ali_Jaber_64kbps",
    "ar.muhammadjibreel": "Muhammad_Jibreel_128kbps",
    "ar.yasser_ad-dussary": "Yasser_Ad-Dussary_128kbps",
    "ar.abdurrahmaansudais": "Abdurrahmaan_As-Sudais_192kbps",
    "ar.saoodshuraym": "Saood_ash-Shuraym_128kbps",
    "ar.saadalghamdi": "Ghamadi_40kbps",
    "ar.ahmedajamy": "ahmed_ibn_ali_al_ajamy_128kbps",
    "ar.hudhaify": "Hudhaify_128kbps",
    "ar.muhammadayyoub": "Muhammad_Ayyoub_128kbps",
    "ar.faresabbad": "Fares_Abbad_64kbps",
    "ar.hanirifai": "Hani_Rifai_192kbps",
}

RADIO_STATIONS = [
    ("cairo", "إذاعة القاهرة", "https://stream.radiojar.com/8s5u5tpdtwzuv"),
    ("saudi", "إذاعة السعودية", "https://stream.radiojar.com/0tpy1h0kxtzuv"),
    ("minshawi", "قرآن متواصل — المنشاوي", "https://backup.qurango.net/radio/mohammed_siddiq_alminshawi"),
    ("husary", "قرآن متواصل — الحصري", "https://backup.qurango.net/radio/mahmoud_khalil_alhussary"),
    ("banna", "قرآن متواصل — محمود البنا", "https://backup.qurango.net/radio/mahmoud_ali__albanna"),
    ("abdulbasit", "قرآن متواصل — عبد الباسط", "https://backup.qurango.net/radio/abdulbasit_abdulsamad"),
    ("alafasy", "قرآن متواصل — العفاسي", "https://backup.qurango.net/radio/mishary_alafasi"),
    ("qatami", "قرآن متواصل — القطامي", "https://backup.qurango.net/radio/nasser_alqatami"),
    ("alijaber", "قرآن متواصل — علي جابر", "https://backup.qurango.net/radio/ali_jaber"),
    ("dosari", "قرآن متواصل — الدوسري", "https://backup.qurango.net/radio/yasser_aldosari"),
]


def build_audio_url(reciter, verse):
    if reciter in EVERYAYAH_RECITERS:
        folder = EVERYAYAH_RECITERS[reciter]
        return f"https://everyayah.com/data/{folder}/{verse['surah_number']:03d}{verse['ayah']:03d}.mp3"
    bitrate = RECITER_BITRATES.get(reciter, 128)
    return f"https://cdn.islamic.network/quran/audio/{bitrate}/{reciter}/{verse['number']}.mp3"

DEFAULT_CONFIG = {
    "enabled": True,
    "daily_target": 10,
    "window_hours": 8,
    "interval_seconds": 2880,   # 8h / 10 ayahs = 48 minutes
    "snooze_seconds": 600,      # 10 minutes auto-snooze
    "reciter": "ar.minshawi",   # Default: محمد صديق المنشاوي
    "theme": "dark",            # Default: dark mode ("dark" | "light")
}


def load_config():
    value = dict(DEFAULT_CONFIG)
    if CONFIG.exists():
        try:
            loaded = json.loads(CONFIG.read_text(encoding="utf-8-sig"))
            if isinstance(loaded, dict):
                value.update(loaded)
        except (ValueError, OSError):
            pass
    value["daily_target"] = max(1, int(value.get("daily_target", 10)))
    value["window_hours"] = max(1, int(value.get("window_hours", 8)))
    value["snooze_seconds"] = max(30, int(value.get("snooze_seconds", 600)))
    if "interval_seconds" not in value or int(value["interval_seconds"]) <= 0:
        value["interval_seconds"] = int((value["window_hours"] * 3600) / value["daily_target"])
    else:
        value["interval_seconds"] = max(10, int(value["interval_seconds"]))
    valid_reciters = {code for code, _ in RECITERS}
    if value.get("reciter") not in valid_reciters:
        value["reciter"] = "ar.minshawi"
    if value.get("theme") not in ("dark", "light"):
        value["theme"] = "dark"
    return value


def _atomic_write_text(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        with open(temporary, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        temporary.replace(path)
    except Exception:
        try:
            if temporary.exists():
                temporary.unlink()
        except OSError:
            pass
        raise


def write_json(path, value, backup=False):
    text = json.dumps(value, ensure_ascii=False, indent=2) + "\n"
    _atomic_write_text(path, text)
    if backup:
        bak = path.with_name(f"{path.name}.bak")
        try:
            _atomic_write_text(bak, text)
        except OSError:
            pass


def _read_progress_file(path):
    raw = path.read_text(encoding="utf-8-sig")
    if not raw.strip():
        raise ValueError("Empty state file")
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("State JSON must be an object")
    return ReadingProgress.from_record(data)


def load_state_with_status(state_path=None, backup_path=None):
    """Return (ReadingProgress, can_persist) with .bak recovery and overwrite protection."""
    state_path = state_path or STATE
    backup_path = backup_path or state_path.with_name(f"{state_path.name}.bak")
    existed = state_path.exists()
    if existed:
        for attempt in range(5):
            try:
                return _read_progress_file(state_path), True
            except (OSError, ValueError):
                time.sleep(0.05 * (attempt + 1))
    if backup_path.exists():
        for attempt in range(3):
            try:
                return _read_progress_file(backup_path), True
            except (OSError, ValueError):
                time.sleep(0.05)
    return ReadingProgress(), not existed


def normalize_ar(text):
    return (
        text.strip()
        .replace("أ", "ا")
        .replace("إ", "ا")
        .replace("آ", "ا")
        .replace("ة", "ه")
        .replace("ى", "ي")
        .lower()
    )


def has_internet(timeout=1.5):
    """Fast TCP connectivity check for radio streaming."""
    for host, port in (("1.1.1.1", 443), ("8.8.8.8", 53)):
        try:
            with socket.create_connection((host, port), timeout=timeout):
                return True
        except OSError:
            continue
    return False


def to_arabic_digits(number):
    return str(number).translate(str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩"))


def control(mode):
    if mode == "--status":
        value = json.loads(STATUS.read_text()) if STATUS.exists() else {"running": False}
        progress = ReadingProgress.from_record(json.loads(STATE.read_text()) if STATE.exists() else {})
        value.update({
            "read_count": progress.read_count,
            "daily_count": progress.daily_count_today(),
            "streak": progress.current_streak(),
            "percent_read": progress.percent_read,
            "number": progress.number,
        })
        print(json.dumps(value, ensure_ascii=False, indent=2))
        return
    if mode == "--stop":
        config = load_config()
        config["enabled"] = False
        write_json(CONFIG, config)
        subprocess.run(["systemctl", "--user", "stop", SERVICE], check=True)
        return
    if mode == "--hide":
        subprocess.run(["systemctl", "--user", "kill", "--signal=SIGUSR2", "--kill-whom=main", SERVICE], check=True)
        return
    if mode == "--restore" and not load_config()["enabled"]:
        return
    if mode not in ("--start", "--show", "--restore"):
        raise SystemExit("Usage: jisr-quran [--show|--hide|--start|--stop|--status]")
    config = load_config()
    config["enabled"] = True
    write_json(CONFIG, config)
    names = [key for key in ("DISPLAY", "XAUTHORITY", "WAYLAND_DISPLAY", "NIRI_SOCKET", "XDG_RUNTIME_DIR", "XDG_SESSION_TYPE") if key in os.environ]
    if names:
        subprocess.run(["systemctl", "--user", "import-environment", *names], check=True)
    active = subprocess.run(["systemctl", "--user", "is-active", "--quiet", SERVICE]).returncode == 0
    subprocess.run(["systemctl", "--user", "start", SERVICE], check=True)
    if active and mode == "--show":
        subprocess.run(["systemctl", "--user", "kill", "--signal=SIGUSR1", "--kill-whom=main", SERVICE], check=True)


def _terminate_other_instances():
    """Stop any stray/legacy quran-reminder app.py processes other than this PID."""
    my_pid = os.getpid()
    proc_root = Path("/proc")
    if not proc_root.exists():
        return
    for proc in proc_root.iterdir():
        if not proc.name.isdigit():
            continue
        pid = int(proc.name)
        if pid == my_pid:
            continue
        try:
            args = [a for a in (proc / "cmdline").read_bytes().decode("utf-8", errors="ignore").split("\x00") if a]
            if len(args) >= 2:
                exe = Path(args[0]).name
                script = args[1]
                if exe.startswith("python") and script.endswith("quran-reminder/app.py"):
                    os.kill(pid, signal.SIGTERM)
        except (OSError, ValueError):
            continue


def run(test_callback=None):
    lock_fd = None
    if test_callback is None:
        STATE.parent.mkdir(parents=True, exist_ok=True)
        lock_path = STATE.with_name("quran-reminder.lock")
        replacing = "--replace" in sys.argv
        lock_fd = open(lock_path, "a+")
        locked = False
        attempts = 30 if replacing else 1
        for _ in range(attempts):
            try:
                fcntl.flock(lock_fd.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                locked = True
                break
            except BlockingIOError:
                if not replacing:
                    break
                time.sleep(0.1)
        if not locked:
            if not replacing:
                # Signal the already-running instance to show its window
                try:
                    lock_fd.seek(0)
                    existing_pid = int(lock_fd.read().strip())
                    if existing_pid > 0 and existing_pid != os.getpid():
                        os.kill(existing_pid, signal.SIGUSR1)
                except (OSError, ValueError):
                    pass
            lock_fd.close()
            return
        lock_fd.seek(0)
        lock_fd.truncate()
        lock_fd.write(str(os.getpid()))
        lock_fd.flush()
        # Clean up any leftover older instances that didn't use flock
        _terminate_other_instances()

    import gi
    # GNOME Wayland does not support wlr-layer-shell or keep-above on Wayland surfaces.
    # Choose GDK_BACKEND BEFORE importing Gtk/Gdk because libgdk caches the backend on import.
    GtkLayerShell = None
    if os.environ.get("WAYLAND_DISPLAY"):
        try:
            gi.require_version("GtkLayerShell", "0.1")
            from gi.repository import GtkLayerShell
        except (ValueError, ImportError):
            pass
    if os.environ.get("WAYLAND_DISPLAY") and GtkLayerShell is None and os.environ.get("DISPLAY"):
        os.environ["GDK_BACKEND"] = "x11"

    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    from gi.repository import Gdk, GdkPixbuf, GLib, Gtk, Pango

    Gst = None
    try:
        gi.require_version("Gst", "1.0")
        from gi.repository import Gst as _Gst
        _Gst.init(None)
        Gst = _Gst
    except (ValueError, ImportError):
        pass

    from ui import IconButton, IslamicDivider, make_svg_image

    Gtk.init([])
    use_layer_shell = GtkLayerShell is not None and GtkLayerShell.is_supported()
    data = json.loads((ROOT / "verses.json").read_text())
    verses = data["verses"]
    if len(verses) != 6236:
        raise RuntimeError("Incomplete Quran data")

    # Precompute surah ayah counts for local progress display
    surah_totals = {}
    for v in verses:
        sn = v["surah_number"]
        surah_totals[sn] = surah_totals.get(sn, 0) + 1

    settings = Gtk.Settings.get_default()
    settings.set_property("gtk-application-prefer-dark-theme", True)
    css = Gtk.CssProvider()
    css.load_from_data(b"""
        window { background: transparent; }
        #card {
            background: #000000;
            border: 1px solid rgba(255, 255, 255, 0.08);
            border-radius: 26px;
            padding: 26px 38px 20px 38px;
        }
        label { color: #f5f7f8; font-family: 'Alexandria', 'Noto Sans Arabic', sans-serif; }
        .surah-name { font-size: 14px; font-weight: 600; color: #f5f7f8; }
        .surah-pos { font-size: 12px; font-weight: 400; color: #5c656e; }
        .stat-streak { font-size: 12px; font-weight: 500; color: #d4af37; }
        .stat-daily { font-size: 12px; font-weight: 500; color: #10b981; }
        .stat-overall { font-size: 12px; font-weight: 400; color: #5c656e; }
        button.update-btn {
            background-image: none;
            background-color: rgba(61, 255, 139, 0.16);
            border: 1.5px solid #3DFF8B;
            border-radius: 999px;
            padding: 6px 18px;
            min-height: 30px;
        }
        button.update-btn label {
            color: #3DFF8B;
            font-family: 'Alexandria', 'Noto Sans Arabic', sans-serif;
            font-size: 12.5px;
            font-weight: 600;
        }
        button.update-btn:hover {
            background-image: none;
            background-color: #3DFF8B;
        }
        button.update-btn:hover label { color: #07190f; }
        .milestone {
            font-size: 12.5px;
            font-weight: 500;
            color: #e9cf74;
            background: rgba(212, 175, 55, 0.10);
            border: 1px solid rgba(212, 175, 55, 0.22);
            border-radius: 999px;
            padding: 5px 16px;
        }
        .verse {
            font-family: 'Aref Ruqaa', 'Noto Naskh Arabic', serif;
            font-size: 36px;
            color: #ffffff;
        }
        #tafsir-card {
            background: rgba(255, 255, 255, 0.03);
            border-radius: 16px;
            padding: 12px 18px;
        }
        .tafsir-tag { font-size: 11px; font-weight: 600; color: #10b981; }
        .tafsir-text { font-size: 13.5px; font-weight: 300; color: #cbd5e1; }
        #dock {
            background: #0b0c0d;
            border: 1px solid rgba(255, 255, 255, 0.07);
            border-radius: 18px;
            padding: 6px 10px;
        }
        .dock-sep { background: rgba(255, 255, 255, 0.08); min-width: 1px; min-height: 18px; }
        button {
            background-image: none;
            background-color: transparent;
            color: #cbd5e1;
            border: 1px solid transparent;
            border-radius: 12px;
            padding: 8px 10px;
            font-family: 'Alexandria', 'Noto Sans Arabic', sans-serif;
            font-size: 12.5px;
            outline-style: none;
            outline-width: 0px;
            outline-color: transparent;
            box-shadow: none;
            text-shadow: none;
        }
        button:focus, button:active, button:checked, button:focus:hover, button:active:hover {
            outline-style: none;
            outline-width: 0px;
            outline-color: transparent;
            border-color: transparent;
            box-shadow: none;
        }
        button:hover { background-color: rgba(255, 255, 255, 0.07); color: #ffffff; }
        button.icon-action { min-width: 38px; min-height: 36px; padding: 6px; border-radius: 12px; }
        button.icon-active {
            background-color: rgba(16, 185, 129, 0.14);
            border-color: rgba(16, 185, 129, 0.30);
        }
        #play-btn {
            background-image: none;
            background-color: rgba(255, 255, 255, 0.08);
            border: 1px solid rgba(255, 255, 255, 0.10);
            border-radius: 999px;
            min-width: 38px;
            min-height: 38px;
            padding: 6px;
        }
        #play-btn:hover {
            background-image: none;
            background-color: rgba(16, 185, 129, 0.22);
            border-color: rgba(16, 185, 129, 0.45);
        }
        #play-btn.playing {
            background-image: none;
            background-color: #10b981;
            border-color: #10b981;
        }
        button.reciter-trigger {
            background-image: none;
            background-color: rgba(255, 255, 255, 0.04);
            border: 1px solid rgba(255, 255, 255, 0.08);
            border-radius: 10px;
            padding: 6px 12px;
            min-height: 34px;
            color: #e5e7eb;
        }
        button.reciter-trigger:hover,
        button.reciter-trigger:checked {
            background-image: none;
            background-color: rgba(255, 255, 255, 0.09);
            border-color: rgba(255, 255, 255, 0.18);
            color: #ffffff;
        }
        button.reciter-trigger label {
            color: #e5e7eb;
            font-family: 'Alexandria', 'Noto Sans Arabic', sans-serif;
            font-size: 12.5px;
            font-weight: 400;
        }
        popover, popover.background {
            background-image: none;
            background-color: #0d0f11;
            border: 1px solid rgba(255, 255, 255, 0.14);
            border-radius: 14px;
            box-shadow: none;
            padding: 6px;
        }
        popover.light, popover.light.background {
            background-image: none;
            background-color: #ffffff;
            border: 1px solid rgba(15, 23, 42, 0.18);
            box-shadow: none;
        }
        popover.light label { color: #0f172a; }
        popover.light .interval-title { color: #0f172a; }
        popover.light .interval-hint { color: #64748b; }
        popover.light entry {
            background-image: none;
            background-color: #f8fafc;
            color: #0f172a;
            border-color: rgba(15, 23, 42, 0.20);
        }
        popover.light button.reciter-item label { color: #1e293b; }
        popover.light button.reciter-item:hover {
            background-color: rgba(5, 150, 105, 0.12);
        }
        popover.light button.reciter-item:hover label { color: #047857; }
        popover.light button.reciter-item.selected {
            background-color: rgba(5, 150, 105, 0.14);
        }
        popover.light button.reciter-item.selected label { color: #047857; }
        popover.light button.radio-stop-btn {
            background-color: rgba(220, 38, 38, 0.10);
            border-color: rgba(220, 38, 38, 0.35);
        }
        popover.light button.radio-stop-btn label { color: #b91c1c; }
        button.reciter-item {
            background-image: none;
            background-color: transparent;
            border: none;
            border-radius: 9px;
            padding: 7px 14px;
            min-width: 150px;
        }
        button.reciter-item label {
            color: #cbd5e1;
            font-family: 'Alexandria', 'Noto Sans Arabic', sans-serif;
            font-size: 12.5px;
        }
        button.reciter-item:hover {
            background-image: none;
            background-color: rgba(16, 185, 129, 0.14);
        }
        button.reciter-item:hover label { color: #10b981; }
        button.reciter-item.selected {
            background-image: none;
            background-color: rgba(16, 185, 129, 0.16);
        }
        button.radio-stop-btn {
            background-image: none;
            background-color: rgba(239, 68, 68, 0.16);
            border: 1px solid rgba(239, 68, 68, 0.42);
            border-radius: 10px;
            padding: 7px 14px;
            min-width: 170px;
        }
        button.radio-stop-btn label {
            color: #fca5a5;
            font-family: 'Alexandria', 'Noto Sans Arabic', sans-serif;
            font-size: 12.5px;
            font-weight: 600;
        }
        button.radio-stop-btn:hover {
            background-image: none;
            background-color: rgba(239, 68, 68, 0.28);
        }
        #radio-mini {
            background: #0b0c0d;
            border: 1px solid rgba(16, 185, 129, 0.50);
            border-radius: 999px;
            padding: 4px 8px;
        }
        #radio-mini.bubble {
            padding: 0px;
            border: none;
            background: transparent;
        }
        button.bubble-circle {
            background-image: none;
            background-color: #0b0c0d;
            border: 1.5px solid #10b981;
            border-radius: 26px;
            min-width: 52px;
            min-height: 52px;
            padding: 0px;
            margin: 0px;
        }
        button.bubble-circle:hover {
            background-image: none;
            background-color: #0e241c;
        }
        #radio-mini label {
            color: #e5e7eb;
            font-family: 'Alexandria', 'Noto Sans Arabic', sans-serif;
            font-size: 11.5px;
            font-weight: 500;
        }
        button.mini-btn {
            background-image: none;
            background-color: rgba(255, 255, 255, 0.08);
            border: none;
            border-radius: 999px;
            padding: 2px 6px;
            min-width: 24px;
            min-height: 24px;
        }
        button.mini-btn label { color: #f5f7f8; font-size: 11px; }
        button.mini-btn:hover { background-color: rgba(16, 185, 129, 0.25); }
        button.mini-stop {
            background-image: none;
            background-color: rgba(239, 68, 68, 0.24);
            border: none;
            border-radius: 999px;
            padding: 2px 6px;
            min-width: 24px;
            min-height: 24px;
        }
        button.mini-stop label { color: #fca5a5; font-size: 11px; font-weight: 600; }
        button.mini-stop:hover { background-color: rgba(239, 68, 68, 0.40); }
        button.reciter-item.selected label { color: #10b981; font-weight: 600; }
        entry.interval-entry {
            background-image: none;
            background-color: #050607;
            color: #f5f7f8;
            border: 1px solid rgba(255, 255, 255, 0.14);
            border-radius: 10px;
            padding: 6px 10px;
            font-family: 'Alexandria', 'Noto Sans Arabic', sans-serif;
            font-size: 13px;
            min-width: 90px;
        }
        entry.interval-entry:focus { border-color: #10b981; }
        button.save-interval-btn {
            background-image: none;
            background-color: #0e7a5a;
            border: none;
            border-radius: 10px;
            padding: 6px 14px;
        }
        button.save-interval-btn label {
            color: #ffffff;
            font-family: 'Alexandria', 'Noto Sans Arabic', sans-serif;
            font-size: 12.5px;
            font-weight: 500;
        }
        button.save-interval-btn:hover { background-color: #10b981; }
        .interval-title { font-size: 12.5px; font-weight: 500; color: #f5f7f8; }
        .interval-hint { font-size: 11px; color: #7c8791; }
        button.read-btn {
            background-color: #0e7a5a;
            color: #ffffff;
            border-radius: 12px;
            padding: 8px 18px;
            font-weight: 500;
            min-height: 36px;
        }
        button.read-btn label { color: #ffffff; font-family: 'Alexandria', 'Noto Sans Arabic', sans-serif; font-size: 12.5px; font-weight: 500; }
        button.read-btn:hover { background-color: #10b981; }
        button.read-btn:active { background-color: #0b6349; }
        combobox button.combo {
            background: transparent;
            border: 1px solid transparent;
            border-radius: 10px;
            color: #a8b0b8;
            padding: 6px 10px;
            font-family: 'Alexandria', 'Noto Sans Arabic', sans-serif;
            font-size: 12.5px;
        }
        combobox button.combo:hover { background: rgba(255, 255, 255, 0.06); color: #ffffff; }
        combobox cellview { color: #e5e7eb; font-family: 'Alexandria', 'Noto Sans Arabic', sans-serif; font-size: 12.5px; }
        menu { background: #0d0f11; border: 1px solid rgba(255, 255, 255, 0.1); border-radius: 12px; padding: 4px; }
        menuitem { color: #e5e7eb; font-family: 'Alexandria', 'Noto Sans Arabic', sans-serif; font-size: 12.5px; padding: 6px 12px; border-radius: 8px; }
        menuitem:hover { background: rgba(16, 185, 129, 0.16); color: #10b981; }
        progressbar trough { background-color: rgba(255, 255, 255, 0.05); border: none; min-height: 3px; border-radius: 3px; }
        progressbar progress { background-color: #10b981; border: none; min-height: 3px; border-radius: 3px; }
        scrolledwindow { border: none; background: transparent; }
        scrollbar { background: transparent; }
        scrollbar slider { background: #262c30; border-radius: 6px; min-width: 4px; }
        scrollbar slider:hover { background: #3f484e; }

        /* Calm Paper Light Mode */
        #card.light {
            background: #faf9f6;
            border-color: rgba(17, 24, 39, 0.12);
        }
        #card.light label { color: #111827; }
        #card.light .surah-name { color: #111827; }
        #card.light .surah-pos { color: #6b7280; }
        #card.light .stat-overall { color: #6b7280; }
        #card.light .stat-daily { color: #059669; }
        #card.light .stat-streak { color: #b45309; }
        #card.light .verse { color: #0f172a; }
        #card.light #tafsir-card { background: rgba(15, 23, 42, 0.05); }
        #card.light .tafsir-tag { color: #059669; }
        #card.light .tafsir-text { color: #334155; }
        #card.light #dock {
            background: #e7e5dc;
            border-color: rgba(15, 23, 42, 0.14);
        }
        #card.light .dock-sep { background: rgba(15, 23, 42, 0.16); }
        #card.light button { color: #334155; }
        #card.light button label { color: #334155; }
        #card.light button:hover { background-color: rgba(15, 23, 42, 0.09); color: #0f172a; }
        #card.light button:hover label { color: #0f172a; }
        #card.light button.read-btn { background-color: #0e7a5a; color: #ffffff; }
        #card.light button.read-btn label { color: #ffffff; }
        #card.light button.read-btn:hover { background-color: #10b981; }
        #card.light button.read-btn:hover label { color: #ffffff; }
        #card.light button.icon-active {
            background-color: rgba(5, 150, 105, 0.14);
            border-color: rgba(5, 150, 105, 0.35);
        }
        #card.light button.reciter-trigger {
            background-color: #f8f7f3;
            border-color: rgba(15, 23, 42, 0.18);
            color: #0f172a;
        }
        #card.light button.reciter-trigger label { color: #0f172a; }
        #card.light #play-btn {
            background-color: #ffffff;
            border-color: rgba(15, 23, 42, 0.18);
        }
        #card.light #play-btn.playing {
            background-color: #10b981;
            border-color: #10b981;
        }
        #card.light progressbar trough { background-color: rgba(15, 23, 42, 0.08); }
    """)
    Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_USER + 1)

    class Reminder:
        def __init__(self):
            self.progress, self.state_readable = load_state_with_status()
            self.config = load_config()
            self.visible = False
            self.tafsir_open = False
            self.animation = None
            self.pending = None
            self.timer = None
            self.next_due = 0
            self.playing = False
            self.audio_token = 0
            self.player = None
            self.radio_player = None
            self.radio_active_id = None
            self.radio_reconnect_timer = None
            if Gst is not None:
                self.player = Gst.ElementFactory.make("playbin", "quran-audio")
                if self.player:
                    bus = self.player.get_bus()
                    bus.add_signal_watch()
                    bus.connect("message::eos", self.on_audio_end)
                    bus.connect("message::error", self.on_audio_end)
                self.radio_player = Gst.ElementFactory.make("playbin", "quran-radio")
                if self.radio_player:
                    # Buffer ~6s / 1.5MB ahead for smooth uninterrupted live playback
                    self.radio_player.set_property("buffer-duration", 6_000_000_000)
                    self.radio_player.set_property("buffer-size", 1_572_864)
                    rbus = self.radio_player.get_bus()
                    rbus.add_signal_watch()
                    rbus.connect("message::error", self.on_radio_error)
                    rbus.connect("message::eos", self.on_radio_error)

            GLib.set_prgname("quran-reminder")
            self.window = Gtk.Window(title="آية من القرآن")
            icon_path = Path(__file__).resolve().parent / "assets" / "icon.png"
            if icon_path.exists():
                try:
                    Gtk.Window.set_default_icon_from_file(str(icon_path))
                    self.window.set_icon_from_file(str(icon_path))
                except Exception:
                    pass
            self.window.set_decorated(False)
            self.window.set_resizable(False)
            self.window.set_accept_focus(False)
            self.window.set_app_paintable(True)
            self.window.set_visual(self.window.get_screen().get_rgba_visual())
            if use_layer_shell:
                GtkLayerShell.init_for_window(self.window)
                GtkLayerShell.set_namespace(self.window, "jisr-quran-reminder")
                GtkLayerShell.set_layer(self.window, GtkLayerShell.Layer.OVERLAY)
                GtkLayerShell.set_keyboard_mode(self.window, GtkLayerShell.KeyboardMode.NONE)
                GtkLayerShell.set_exclusive_zone(self.window, 0)
            else:
                self.window.set_type_hint(Gdk.WindowTypeHint.UTILITY)
                self.window.set_keep_above(True)
                self.window.stick()
                self.window.set_skip_taskbar_hint(True)
                self.window.set_skip_pager_hint(True)
                self.window.set_position(Gtk.WindowPosition.CENTER_ALWAYS)

            monitor = Gdk.Display.get_default().get_monitor(0)
            geometry = monitor.get_geometry()
            self.popup_width = min(1020, geometry.width - 80)
            self.popup_height = min(460, geometry.height - 120)
            self.window.set_default_size(self.popup_width, self.popup_height)

            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
            card.set_direction(Gtk.TextDirection.LTR)
            card.set_name("card")
            card.set_size_request(self.popup_width, -1)
            self.card = card
            self.theme = self.config.get("theme", "dark")
            self.window.add(card)

            # 1. Top Meta Bar
            topbar = Gtk.Box(spacing=16)
            topbar.set_direction(Gtk.TextDirection.LTR)

            stats_box = Gtk.Box(spacing=14)
            self.overall_label = Gtk.Label()
            self.overall_label.get_style_context().add_class("stat-overall")
            self.daily_label = Gtk.Label()
            self.daily_label.get_style_context().add_class("stat-daily")
            self.streak_label = Gtk.Label()
            self.streak_label.get_style_context().add_class("stat-streak")
            stats_box.pack_start(self.overall_label, False, False, 0)
            stats_box.pack_start(self.daily_label, False, False, 0)
            stats_box.pack_start(self.streak_label, False, False, 0)

            surah_box = Gtk.Box(spacing=8)
            self.surah_pos_label = Gtk.Label()
            self.surah_pos_label.get_style_context().add_class("surah-pos")
            self.surah_name_label = Gtk.Label()
            self.surah_name_label.get_style_context().add_class("surah-name")
            surah_box.pack_start(self.surah_pos_label, False, False, 0)
            surah_box.pack_start(self.surah_name_label, False, False, 0)

            topbar.pack_start(stats_box, False, False, 0)
            topbar.pack_end(surah_box, False, False, 0)
            card.pack_start(topbar, False, False, 0)

            # Optional Milestone Pill
            self.milestone_label = Gtk.Label()
            self.milestone_label.get_style_context().add_class("milestone")
            self.milestone_label.set_halign(Gtk.Align.CENTER)
            self.milestone_label.set_no_show_all(True)
            card.pack_start(self.milestone_label, False, False, 0)

            # Optional Update Pill (shown only when a newer GitHub Release exists)
            self.pending_update = None
            self.update_button = Gtk.Button(label="يوجد تحديث جديد — اضغط للتحديث ↻")
            self.update_button.get_style_context().add_class("update-btn")
            self.update_button.set_halign(Gtk.Align.CENTER)
            self.update_button.set_no_show_all(True)
            self._enable_pointer_cursor(self.update_button)
            self.update_button.connect("clicked", self.on_update_clicked)
            card.pack_start(self.update_button, False, False, 0)

            # 2. Hero Verse + Optional Tafsir
            scroll = Gtk.ScrolledWindow()
            scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
            scroll.set_propagate_natural_height(True)
            scroll.set_min_content_height(140)
            scroll.set_max_content_height(max(200, self.popup_height - 170))
            self.scroll = scroll

            self.selected_reciter = self.config["reciter"]
            self.copy_reset_timer = None
            content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
            content.set_margin_top(26)
            content.set_margin_bottom(10)
            self.arabic = self.label("verse", Pango.Alignment.CENTER)
            self.arabic.set_max_width_chars(88)
            content.pack_start(self.arabic, False, False, 0)
            content.pack_start(IslamicDivider(), False, False, 0)

            self.tafsir_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            self.tafsir_box.set_name("tafsir-card")
            self.tafsir_box.set_margin_start(28)
            self.tafsir_box.set_margin_end(28)
            self.tafsir_box.set_no_show_all(True)
            self.tafsir_tag = Gtk.Label(label="أفهم · التفسير الميسّر")
            self.tafsir_tag.get_style_context().add_class("tafsir-tag")
            self.tafsir_text = self.label("tafsir-text", Pango.Alignment.CENTER)
            self.tafsir_text.set_max_width_chars(80)
            self.tafsir_box.pack_start(self.tafsir_tag, False, False, 0)
            self.tafsir_box.pack_start(self.tafsir_text, False, False, 0)
            content.pack_start(self.tafsir_box, False, False, 0)

            scroll.add(content)
            card.pack_start(scroll, True, True, 0)

            # 3. Unified Minimal Dock
            dock = Gtk.Box(spacing=8)
            dock.set_direction(Gtk.TextDirection.LTR)
            dock.set_name("dock")

            # Left side (primary actions): Read + Next + Snooze (10m)
            left_group = Gtk.Box(spacing=6)
            self.read_button = Gtk.Button()
            self.read_button.get_style_context().add_class("read-btn")
            self._enable_pointer_cursor(self.read_button)
            read_inner = Gtk.Box(spacing=6)
            read_inner.pack_start(Gtk.Label(label="قرأت"), False, False, 0)
            read_inner.pack_start(make_svg_image('<polyline points="20 6 9 17 4 12"/>', color="#ffffff", size=15, stroke_width=2.4), False, False, 0)
            self.read_button.add(read_inner)
            self.read_button.set_tooltip_text("تمت القراءة — الآية التالية بعد الموعد المحدد")
            self.read_button.connect("clicked", self.confirm_reading)

            sep_left = Gtk.Box()
            sep_left.get_style_context().add_class("dock-sep")

            self.next_button = IconButton("next", "آية كمان — الانتقال للآية التالية الآن", color="#10b981", size=18)
            self.next_button.connect("clicked", self.read_and_next)

            self.snooze_button = IconButton("snooze", "تأجيل 10 دقائق", color="#a8b0b8", size=18)
            self.snooze_button.connect("clicked", self.snooze)

            self.copy_button = IconButton("copy", "نسخ الآية", color="#a8b0b8", size=17)
            self.copy_button.connect("clicked", self.copy_verse)

            self.settings_button = Gtk.MenuButton()
            self.settings_button.get_style_context().add_class("icon-action")
            self.settings_button.set_tooltip_text("مدة ظهور الآية (بالدقائق)")
            self._enable_pointer_cursor(self.settings_button)
            self.settings_button.add(make_svg_image(IconButton.ICONS["settings"][0], color="#a8b0b8", size=17, stroke_width=1.65))
            self._build_settings_popover()

            left_group.pack_start(self.read_button, False, False, 0)
            left_group.pack_start(sep_left, False, False, 2)
            left_group.pack_start(self.next_button, False, False, 0)
            left_group.pack_start(self.snooze_button, False, False, 0)
            left_group.pack_start(self.copy_button, False, False, 0)
            left_group.pack_start(self.settings_button, False, False, 0)

            self.theme_button = IconButton("moon", "تبديل الوضع الفاتح / الداكن", color="#a8b0b8", size=16)
            self.theme_button.connect("clicked", self.toggle_theme)
            left_group.pack_start(self.theme_button, False, False, 0)

            self.check_update_btn = IconButton("refresh", "تحقق من وجود تحديث", color="#a8b0b8", size=16)
            self.check_update_btn.connect("clicked", self.manual_check_update)
            left_group.pack_start(self.check_update_btn, False, False, 0)

            self.radio_button = Gtk.MenuButton()
            self.radio_button.get_style_context().add_class("icon-action")
            self.radio_button.set_tooltip_text("إذاعة القرآن الكريم (تحتاج إنترنت)")
            self._enable_pointer_cursor(self.radio_button)
            self.radio_button.add(make_svg_image(IconButton.ICONS["radio"][0], color="#a8b0b8", size=17, stroke_width=1.7))
            self._build_radio_popover()
            left_group.pack_start(self.radio_button, False, False, 0)
            self._checking_update = False
            self.status_popover = Gtk.Popover.new(self.check_update_btn)
            self.status_popover.set_position(Gtk.PositionType.TOP)
            self.status_popover.set_modal(False)
            self.status_popover_label = Gtk.Label(label="")
            self.status_popover_label.get_style_context().add_class("interval-title")
            self.status_popover_label.set_margin_top(6)
            self.status_popover_label.set_margin_bottom(6)
            self.status_popover_label.set_margin_start(12)
            self.status_popover_label.set_margin_end(12)
            self.status_popover.add(self.status_popover_label)

            # Right side: Tafsir ("أفهم") + Custom Dark Reciter Dropdown + Play/Pause
            right_group = Gtk.Box(spacing=8)
            self.tafsir_button = IconButton("book", "أفهم — عرض التفسير الميسّر", color="#a8b0b8", size=17)
            self.tafsir_button.connect("clicked", self.toggle_tafsir)

            sep_right = Gtk.Box()
            sep_right.get_style_context().add_class("dock-sep")

            self.reciter_button = Gtk.MenuButton()
            self.reciter_button.set_direction(Gtk.TextDirection.LTR)
            self.reciter_button.get_style_context().add_class("reciter-trigger")
            self._enable_pointer_cursor(self.reciter_button)
            self.reciter_button.set_tooltip_text("اختر القارئ")
            trigger_inner = Gtk.Box(spacing=6)
            self.reciter_label = Gtk.Label(label=dict(RECITERS).get(self.selected_reciter, "المنشاوي"))
            trigger_inner.pack_start(make_svg_image('<polyline points="6 9 12 15 18 9"/>', color="#7c8791", size=13, stroke_width=2.2), False, False, 0)
            trigger_inner.pack_start(self.reciter_label, False, False, 0)
            self.reciter_button.add(trigger_inner)

            self.reciter_popover = Gtk.Popover.new(self.reciter_button)
            self.reciter_popover.set_position(Gtk.PositionType.TOP)
            pop_container = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            pop_container.set_margin_top(6)
            pop_container.set_margin_bottom(6)
            pop_container.set_margin_start(6)
            pop_container.set_margin_end(6)

            self.reciter_search = Gtk.Entry()
            self.reciter_search.set_placeholder_text("ابحث عن قارئ...")
            self.reciter_search.get_style_context().add_class("interval-entry")
            self.reciter_search.set_direction(Gtk.TextDirection.RTL)
            self.reciter_search.connect("changed", self._filter_reciters)
            pop_container.pack_start(self.reciter_search, False, False, 0)

            pop_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            self.reciter_item_buttons = {}
            self.reciter_item_names = {}
            for code, label_text in RECITERS:
                item_btn = Gtk.Button()
                item_btn.get_style_context().add_class("reciter-item")
                self._enable_pointer_cursor(item_btn)
                if code == self.selected_reciter:
                    item_btn.get_style_context().add_class("selected")
                item_lbl = Gtk.Label(label=label_text)
                item_lbl.set_xalign(1.0)
                item_btn.add(item_lbl)
                item_btn.connect("clicked", lambda _b, c=code, l=label_text: self.select_reciter(c, l))
                pop_box.pack_start(item_btn, False, False, 0)
                self.reciter_item_buttons[code] = item_btn
                self.reciter_item_names[code] = normalize_ar(label_text)
            pop_box.show_all()
            pop_scroll = Gtk.ScrolledWindow()
            pop_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
            pop_scroll.set_propagate_natural_height(True)
            pop_scroll.set_max_content_height(250)
            pop_scroll.add(pop_box)
            pop_container.pack_start(pop_scroll, True, True, 0)
            pop_container.show_all()
            self.reciter_popover.add(pop_container)
            self.reciter_popover.connect("show", self._on_reciter_popover_open)
            self.reciter_popover.connect("closed", lambda *_: self.window.set_accept_focus(False))
            self.reciter_button.set_popover(self.reciter_popover)

            self.play_button = IconButton("play", "استماع للآية (يُحفظ أوفلاين)", color="#f5f7f8", size=15)
            self.play_button.set_name("play-btn")
            self.play_button.connect("clicked", self.toggle_audio)

            right_group.pack_start(self.tafsir_button, False, False, 0)
            right_group.pack_start(sep_right, False, False, 2)
            right_group.pack_start(self.reciter_button, False, False, 0)
            right_group.pack_start(self.play_button, False, False, 0)

            dock.pack_start(left_group, False, False, 0)
            dock.pack_end(right_group, False, False, 0)
            card.pack_start(dock, False, False, 0)

            # 4. Hairline Progress Bar
            self.progress_bar = Gtk.ProgressBar()
            card.pack_start(self.progress_bar, False, False, 0)

            self.window.connect("delete-event", lambda *_: True)
            for sig, action in ((signal.SIGUSR1, self.show), (signal.SIGUSR2, self.hide)):
                GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, sig, lambda callback=action: callback() or True)
            GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, self.shutdown)
            self._apply_theme()
            self.show()
            GLib.timeout_add_seconds(3, self._start_update_check)
            GLib.timeout_add_seconds(1800, self._periodic_update_check)

        def _periodic_update_check(self):
            self._start_update_check()
            return True

        def _start_update_check(self, force=False):
            now = time.monotonic()
            last = getattr(self, "_last_update_check", 0.0)
            if not force and last and (now - last) < 15.0:
                return False
            self._last_update_check = now

            def worker():
                info = check_for_update(Path(__file__).resolve().parent)
                if info:
                    GLib.idle_add(self._show_update_banner, info)

            threading.Thread(target=worker, daemon=True).start()
            return False

        def _show_update_banner(self, info):
            already_same = self.pending_update and self.pending_update.get("sha") == info.get("sha")
            self.pending_update = info
            self.update_button.set_sensitive(True)
            self.update_button.set_label("يوجد تحديث جديد — اضغط للتحديث ↻")
            self.update_button.show()
            if not already_same:
                try:
                    subprocess.Popen(
                        ["notify-send", "آية من القرآن", f"يتوفر تحديث جديد ({info['tag']}) — افتح التطبيق للتحديث"],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                except OSError:
                    pass
            return False

        def on_update_clicked(self, *_):
            if not self.pending_update:
                return
            info = self.pending_update
            self.update_button.set_sensitive(False)
            self.update_button.set_label("جاري تحميل التحديث...")

            def worker():
                ok = download_and_install(info)
                if ok:
                    GLib.idle_add(Gtk.main_quit)
                else:
                    GLib.idle_add(self._reset_update_button)

            threading.Thread(target=worker, daemon=True).start()

        def _reset_update_button(self):
            self.update_button.set_sensitive(True)
            self.update_button.set_label("تعذّر التحديث — اضغط للمحاولة")
            return False

        def _build_settings_popover(self):
            self.settings_popover = Gtk.Popover.new(self.settings_button)
            self.settings_popover.set_position(Gtk.PositionType.TOP)
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            box.set_margin_top(10)
            box.set_margin_bottom(10)
            box.set_margin_start(12)
            box.set_margin_end(12)

            title = Gtk.Label(label="الآية تظهر كل قد إيه؟")
            title.get_style_context().add_class("interval-title")
            box.pack_start(title, False, False, 0)

            total_min = int(round(load_config()["interval_seconds"] / 60))
            cur_h, cur_m = divmod(total_min, 60)

            row = Gtk.Box(spacing=8)
            row.set_direction(Gtk.TextDirection.RTL)

            h_box = Gtk.Box(spacing=4)
            h_lbl = Gtk.Label(label="ساعة")
            h_lbl.get_style_context().add_class("interval-hint")
            self.hours_entry = Gtk.Entry()
            self.hours_entry.get_style_context().add_class("interval-entry")
            self.hours_entry.set_width_chars(3)
            self.hours_entry.set_text(str(cur_h))
            self.hours_entry.connect("activate", self.save_interval)
            h_box.pack_start(self.hours_entry, False, False, 0)
            h_box.pack_start(h_lbl, False, False, 0)

            m_box = Gtk.Box(spacing=4)
            m_lbl = Gtk.Label(label="دقيقة")
            m_lbl.get_style_context().add_class("interval-hint")
            self.minutes_entry = Gtk.Entry()
            self.minutes_entry.get_style_context().add_class("interval-entry")
            self.minutes_entry.set_width_chars(3)
            self.minutes_entry.set_text(str(cur_m))
            self.minutes_entry.connect("activate", self.save_interval)
            m_box.pack_start(self.minutes_entry, False, False, 0)
            m_box.pack_start(m_lbl, False, False, 0)

            save_btn = Gtk.Button(label="حفظ")
            save_btn.get_style_context().add_class("save-interval-btn")
            self._enable_pointer_cursor(save_btn)
            save_btn.connect("clicked", self.save_interval)

            row.pack_start(h_box, False, False, 0)
            row.pack_start(m_box, False, False, 0)
            row.pack_start(save_btn, False, False, 0)
            box.pack_start(row, False, False, 0)

            self.interval_hint = Gtk.Label(label="")
            self.interval_hint.get_style_context().add_class("interval-hint")
            box.pack_start(self.interval_hint, False, False, 0)

            box.show_all()
            self.settings_popover.add(box)
            self.settings_popover.connect("show", lambda *_: self.window.set_accept_focus(True))
            self.settings_popover.connect("closed", lambda *_: self.window.set_accept_focus(False))
            self.settings_button.set_popover(self.settings_popover)

        def manual_check_update(self, *_):
            if getattr(self, "_checking_update", False):
                return
            self._checking_update = True
            self._start_refresh_spin()

            def worker():
                info = check_for_update(Path(__file__).resolve().parent)
                GLib.idle_add(self._on_manual_update_result, info)

            threading.Thread(target=worker, daemon=True).start()

        def _start_refresh_spin(self):
            self._spin_angle = 0
            if getattr(self, "_spin_timer", None):
                GLib.source_remove(self._spin_timer)

            def tick():
                self._spin_angle = (self._spin_angle + 30) % 360
                svg = (
                    f'<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" '
                    f'fill="none" stroke="#10b981" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
                    f'<g transform="rotate({self._spin_angle} 12 12)">{IconButton.ICONS["refresh"][0]}</g></svg>'
                )
                loader = GdkPixbuf.PixbufLoader.new_with_type("svg")
                loader.write(svg.encode("utf-8"))
                loader.close()
                old = self.check_update_btn.get_child()
                if old:
                    self.check_update_btn.remove(old)
                img = Gtk.Image.new_from_pixbuf(loader.get_pixbuf())
                self.check_update_btn.add(img)
                img.show()
                return True

            self._spin_timer = GLib.timeout_add(45, tick)

        def _stop_refresh_spin(self):
            timer = getattr(self, "_spin_timer", None)
            if timer:
                GLib.source_remove(timer)
                self._spin_timer = None
            self.check_update_btn.set_icon("refresh", color="#334155" if self.theme == "light" else "#a8b0b8")

        def _on_manual_update_result(self, info):
            self._stop_refresh_spin()
            self._checking_update = False
            if info:
                self._show_update_banner(info)
            else:
                self.status_popover_label.set_text("أنت على آخر إصدار")
                self.status_popover_label.show()
                self.status_popover.popup()
                GLib.timeout_add(2400, self._hide_up_to_date_pill)
            return False

        def _hide_up_to_date_pill(self):
            self.status_popover.popdown()
            return False

        def save_interval(self, *_):
            try:
                hours = float((self.hours_entry.get_text().strip() or "0").replace(",", "."))
                minutes = float((self.minutes_entry.get_text().strip() or "0").replace(",", "."))
                if hours < 0 or minutes < 0 or (hours == 0 and minutes == 0):
                    raise ValueError("must be positive")
            except ValueError:
                self.interval_hint.set_text("اكتب وقت أكبر من صفر")
                return
            seconds = max(10, int(round(hours * 3600 + minutes * 60)))
            cfg = load_config()
            cfg["interval_seconds"] = seconds
            self.config = cfg
            write_json(CONFIG, cfg)
            if not self.visible:
                self.schedule(seconds)
            self.interval_hint.set_text("")
            self.settings_popover.popdown()

        def _build_radio_popover(self):
            self.radio_popover = Gtk.Popover.new(self.radio_button)
            self.radio_popover.set_position(Gtk.PositionType.TOP)
            container = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            container.set_margin_top(8)
            container.set_margin_bottom(8)
            container.set_margin_start(8)
            container.set_margin_end(8)

            note = Gtk.Label(label="إذاعة القرآن الكريم · تحتاج إنترنت")
            note.get_style_context().add_class("interval-hint")
            container.pack_start(note, False, False, 2)

            self.radio_stop_btn = Gtk.Button(label="■ إيقاف الإذاعة")
            self.radio_stop_btn.get_style_context().add_class("radio-stop-btn")
            self.radio_stop_btn.set_no_show_all(True)
            self._enable_pointer_cursor(self.radio_stop_btn)
            self.radio_stop_btn.connect("clicked", lambda *_: self.stop_radio())
            container.pack_start(self.radio_stop_btn, False, False, 2)

            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            self.radio_item_buttons = {}
            for sid, slabel, surl in RADIO_STATIONS:
                btn = Gtk.Button()
                btn.get_style_context().add_class("reciter-item")
                self._enable_pointer_cursor(btn)
                lbl = Gtk.Label(label=slabel)
                lbl.set_xalign(1.0)
                btn.add(lbl)
                btn.connect("clicked", lambda _b, i=sid, l=slabel, u=surl: self.start_radio(i, l, u))
                box.pack_start(btn, False, False, 0)
                self.radio_item_buttons[sid] = btn

            scroll = Gtk.ScrolledWindow()
            scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
            scroll.set_propagate_natural_height(True)
            scroll.set_max_content_height(210)
            scroll.add(box)
            container.pack_start(scroll, True, True, 0)

            container.show_all()
            self.radio_stop_btn.hide()
            self.radio_popover.add(container)
            self.radio_popover.connect("show", self._check_radio_internet)
            self.radio_button.set_popover(self.radio_popover)
            self._build_radio_mini_bar()

        def _sync_radio_ui(self):
            is_light = self.theme == "light"
            accent = "#059669" if is_light else "#10b981"
            idle = "#1f2937" if is_light else "#a8b0b8"
            sw = 1.85 if is_light else 1.65
            active = bool(self.radio_active_id)
            if active:
                self.radio_button.get_style_context().add_class("icon-active")
                self.radio_stop_btn.show()
            else:
                self.radio_button.get_style_context().remove_class("icon-active")
                self.radio_stop_btn.hide()
                for btn in self.radio_item_buttons.values():
                    btn.get_style_context().remove_class("selected")
            self._set_menu_button_icon(self.radio_button, "radio", color=accent if active else idle, size=17, stroke_width=sw)

        def _check_radio_internet(self, *_):
            self._sync_radio_ui()

            def worker():
                if not has_internet():
                    GLib.idle_add(self._show_radio_offline_modal)

            threading.Thread(target=worker, daemon=True).start()

        def _show_radio_offline_modal(self):
            self.radio_popover.popdown()
            dialog = Gtk.MessageDialog(
                transient_for=self.window,
                modal=True,
                message_type=Gtk.MessageType.WARNING,
                buttons=Gtk.ButtonsType.OK,
                text="يجب الاتصال بالإنترنت أولاً",
            )
            dialog.format_secondary_text("إذاعة القرآن الكريم تحتاج اتصالاً بالإنترنت للتشغيل.")
            dialog.set_title("إذاعة القرآن الكريم")
            dialog.run()
            dialog.destroy()
            return False

        def _build_radio_mini_bar(self):
            self._mini_drag = None
            self._mini_dragged = False
            self.radio_collapsed = True
            self.radio_mini_positioned = False
            self.radio_paused = False
            self._mini_pos = None
            self._last_bar_x = 0
            self._last_bar_y = 0

            # 1) Compact expanded bar window
            self.radio_mini = Gtk.Window(title="إذاعة القرآن")
            self.radio_mini.set_decorated(False)
            self.radio_mini.set_resizable(False)
            self.radio_mini.set_accept_focus(False)
            if use_layer_shell:
                GtkLayerShell.init_for_window(self.radio_mini)
                GtkLayerShell.set_namespace(self.radio_mini, "jisr-quran-radio")
                GtkLayerShell.set_layer(self.radio_mini, GtkLayerShell.Layer.OVERLAY)
                GtkLayerShell.set_keyboard_mode(self.radio_mini, GtkLayerShell.KeyboardMode.NONE)
                GtkLayerShell.set_exclusive_zone(self.radio_mini, 0)
                GtkLayerShell.set_anchor(self.radio_mini, GtkLayerShell.Edge.TOP, True)
                GtkLayerShell.set_anchor(self.radio_mini, GtkLayerShell.Edge.LEFT, True)
            else:
                self.radio_mini.set_type_hint(Gdk.WindowTypeHint.UTILITY)
                self.radio_mini.set_keep_above(True)
                self.radio_mini.stick()
                self.radio_mini.set_skip_taskbar_hint(True)
                self.radio_mini.set_skip_pager_hint(True)
            self.radio_mini.set_app_paintable(True)
            self.radio_mini.set_visual(self.radio_mini.get_screen().get_rgba_visual())
            self.radio_mini.add_events(
                Gdk.EventMask.BUTTON_PRESS_MASK
                | Gdk.EventMask.BUTTON_RELEASE_MASK
                | Gdk.EventMask.POINTER_MOTION_MASK
            )
            self.radio_mini.connect("button-press-event", lambda w, e: self._on_win_press(self.radio_mini, e))
            self.radio_mini.connect("motion-notify-event", lambda w, e: self._on_win_motion(self.radio_mini, e))
            self.radio_mini.connect("button-release-event", lambda w, e: self._on_win_release(False, e))

            pill = Gtk.Box(spacing=5)
            pill.set_direction(Gtk.TextDirection.LTR)
            pill.set_name("radio-mini")

            self.mini_stop_btn = Gtk.Button(label="■")
            self.mini_stop_btn.set_tooltip_text("إيقاف الإذاعة")
            self.mini_stop_btn.get_style_context().add_class("mini-stop")
            self._enable_pointer_cursor(self.mini_stop_btn)
            self.mini_stop_btn.connect("clicked", lambda *_: self.stop_radio())

            self.mini_toggle_btn = Gtk.Button(label="❚❚")
            self.mini_toggle_btn.set_tooltip_text("إيقاف مؤقت / تشغيل")
            self.mini_toggle_btn.get_style_context().add_class("mini-btn")
            self._enable_pointer_cursor(self.mini_toggle_btn)
            self.mini_toggle_btn.connect("clicked", self.toggle_radio_pause)

            self.mini_label = Gtk.Label(label="الإذاعة")

            self.mini_collapse_btn = Gtk.Button(label="—")
            self.mini_collapse_btn.set_tooltip_text("تصغير ككورة")
            self.mini_collapse_btn.get_style_context().add_class("mini-btn")
            self._enable_pointer_cursor(self.mini_collapse_btn)
            self.mini_collapse_btn.connect("clicked", lambda *_: self._set_radio_collapsed(True))

            self.mini_open_btn = Gtk.Button(label="الآية")
            self.mini_open_btn.set_tooltip_text("فتح نافذة الآية")
            self.mini_open_btn.get_style_context().add_class("mini-btn")
            self._enable_pointer_cursor(self.mini_open_btn)
            self.mini_open_btn.connect("clicked", lambda *_: self.show())

            pill.pack_start(self.mini_stop_btn, False, False, 0)
            pill.pack_start(self.mini_toggle_btn, False, False, 0)
            pill.pack_start(self.mini_label, False, False, 3)
            pill.pack_start(self.mini_collapse_btn, False, False, 0)
            pill.pack_start(self.mini_open_btn, False, False, 0)
            pill.show_all()
            self.radio_mini.add(pill)
            self.radio_mini.hide()

            # 2) Separate true 52x52 Messenger bubble window
            self.radio_bubble = Gtk.Window(title="إذاعة القرآن")
            self.radio_bubble.set_decorated(False)
            self.radio_bubble.set_resizable(False)
            self.radio_bubble.set_accept_focus(False)
            if use_layer_shell:
                GtkLayerShell.init_for_window(self.radio_bubble)
                GtkLayerShell.set_namespace(self.radio_bubble, "jisr-quran-radio-bubble")
                GtkLayerShell.set_layer(self.radio_bubble, GtkLayerShell.Layer.OVERLAY)
                GtkLayerShell.set_keyboard_mode(self.radio_bubble, GtkLayerShell.KeyboardMode.NONE)
                GtkLayerShell.set_exclusive_zone(self.radio_bubble, 0)
                GtkLayerShell.set_anchor(self.radio_bubble, GtkLayerShell.Edge.TOP, True)
                GtkLayerShell.set_anchor(self.radio_bubble, GtkLayerShell.Edge.LEFT, True)
            else:
                self.radio_bubble.set_type_hint(Gdk.WindowTypeHint.UTILITY)
                self.radio_bubble.set_keep_above(True)
                self.radio_bubble.stick()
                self.radio_bubble.set_skip_taskbar_hint(True)
                self.radio_bubble.set_skip_pager_hint(True)
            self.radio_bubble.set_app_paintable(True)
            self.radio_bubble.set_visual(self.radio_bubble.get_screen().get_rgba_visual())
            self.radio_bubble.set_default_size(52, 52)

            bubble_box = Gtk.Box()
            bubble_box.set_name("radio-mini")
            bubble_box.get_style_context().add_class("bubble")

            bubble_btn = Gtk.Button()
            bubble_btn.get_style_context().add_class("bubble-circle")
            bubble_btn.set_tooltip_text("اضغط للفتح · اسحب للتحريك")
            bubble_btn.set_size_request(52, 52)
            self.bubble_btn = bubble_btn
            self._wave_phase = 0.0
            self._wave_timer = None
            self._wave_area = Gtk.DrawingArea()
            self._wave_area.set_size_request(24, 24)
            self._wave_area.set_halign(Gtk.Align.CENTER)
            self._wave_area.set_valign(Gtk.Align.CENTER)
            self._wave_area.connect("draw", self._draw_bubble_wave)
            bubble_btn.add(self._wave_area)
            self._enable_pointer_cursor(bubble_btn)
            bubble_btn.add_events(
                Gdk.EventMask.BUTTON_PRESS_MASK
                | Gdk.EventMask.BUTTON_RELEASE_MASK
                | Gdk.EventMask.POINTER_MOTION_MASK
            )
            bubble_btn.connect("button-press-event", lambda w, e: self._on_win_press(self.radio_bubble, e))
            bubble_btn.connect("motion-notify-event", lambda w, e: self._on_win_motion(self.radio_bubble, e))
            bubble_btn.connect("button-release-event", lambda w, e: self._on_win_release(True, e))
            bubble_btn.connect("clicked", lambda *_: self._set_radio_collapsed(False) if not self._mini_dragged else None)
            bubble_box.pack_start(bubble_btn, False, False, 0)
            bubble_box.show_all()
            self.radio_bubble.add(bubble_box)
            self.radio_bubble.set_position(Gtk.WindowPosition.NONE)
            self.radio_mini.set_position(Gtk.WindowPosition.NONE)
            self.radio_bubble.hide()

        def _draw_bubble_wave(self, widget, cr):
            w = widget.get_allocated_width()
            h = widget.get_allocated_height()
            cy = h / 2.0
            bar_w = 3.2
            gap = 3.4
            total_w = 3 * bar_w + 2 * gap
            start_x = (w - total_w) / 2.0
            paused = getattr(self, "radio_paused", False)
            cr.set_source_rgb(0x10 / 255.0, 0xb9 / 255.0, 0x81 / 255.0)
            offsets = (0.0, 1.35, 2.7)
            for i, off in enumerate(offsets):
                if paused:
                    bh = 4.0
                else:
                    s = (math.sin(self._wave_phase + off) + 1.0) * 0.5
                    bh = 5.0 + s * 13.0
                x = start_x + i * (bar_w + gap)
                y = cy - bh / 2.0
                r = bar_w / 2.0
                cr.new_sub_path()
                cr.arc(x + r, y + r, r, math.pi, 0)
                cr.arc(x + r, y + bh - r, r, 0, math.pi)
                cr.close_path()
                cr.fill()
            return False

        def _tick_bubble_wave(self):
            if not getattr(self, "radio_active_id", None) or not self.radio_bubble.get_visible():
                self._wave_timer = None
                return False
            self._wave_phase += 0.22
            self._wave_area.queue_draw()
            return True

        def _ensure_bubble_wave(self):
            self._wave_area.queue_draw()
            if self._wave_timer is None:
                self._wave_timer = GLib.timeout_add(33, self._tick_bubble_wave)

        def _is_wayland(self):
            display = Gdk.Display.get_default()
            return display is not None and "wayland" in type(display).__name__.lower()

        def _move_radio_win(self, win, x, y):
            if use_layer_shell:
                GtkLayerShell.set_margin(win, GtkLayerShell.Edge.LEFT, int(x))
                GtkLayerShell.set_margin(win, GtkLayerShell.Edge.TOP, int(y))
            else:
                win.move(int(x), int(y))

        def _monitor_workarea_for(self, x=None, y=None):
            display = Gdk.Display.get_default()
            monitor = None
            if x is not None and y is not None and hasattr(display, "get_monitor_at_point"):
                monitor = display.get_monitor_at_point(int(x), int(y))
            if monitor is None:
                monitor = display.get_primary_monitor() or display.get_monitor(0)
            return monitor.get_workarea()

        def _clamp_to_monitor(self, x, y, w, h):
            wa = self._monitor_workarea_for(x + w / 2, y + h / 2)
            x = max(wa.x + 12, min(x, wa.x + wa.width - w - 16))
            y = max(wa.y + 12, min(y, wa.y + wa.height - h - 16))
            return int(x), int(y)

        def _set_radio_collapsed(self, collapsed):
            self.radio_collapsed = collapsed
            if collapsed:
                if self.radio_mini.get_visible():
                    mx, my = self.radio_mini.get_position()
                    mw, _mh = self.radio_mini.get_size()
                    # Keep the bubble anchored to the bar's RIGHT edge so it never jumps left
                    if self._mini_pos is None or abs(mx - self._last_bar_x) > 2 or abs(my - self._last_bar_y) > 2:
                        self._mini_pos = (mx + mw - 52, my)
                self.radio_mini.hide()
                bx = by = None
                if self._mini_pos:
                    bx, by = self._clamp_to_monitor(self._mini_pos[0], self._mini_pos[1], 52, 52)
                    self._mini_pos = (bx, by)
                    self._move_radio_win(self.radio_bubble, bx, by)
                self.radio_bubble.show_all()
                if not use_layer_shell:
                    self.radio_bubble.set_keep_above(True)
                    self.radio_bubble.stick()
                if bx is not None and by is not None:
                    self._move_radio_win(self.radio_bubble, bx, by)
                    GLib.idle_add(lambda x=bx, y=by: (self._move_radio_win(self.radio_bubble, x, y), False)[1])
                self._ensure_bubble_wave()
            else:
                if self.radio_bubble.get_visible() and not use_layer_shell:
                    self._mini_pos = self.radio_bubble.get_position()
                self.radio_bubble.hide()
                self.radio_mini.show_all()
                if not use_layer_shell:
                    self.radio_mini.set_keep_above(True)
                    self.radio_mini.stick()
                pref_w = self.radio_mini.get_preferred_width()[1]
                pref_h = self.radio_mini.get_preferred_height()[1]
                if self._mini_pos:
                    # Anchor bar's RIGHT edge to the bubble's RIGHT edge (zero gap, exact spot)
                    bx, by = self._mini_pos
                    wa = self._monitor_workarea_for(bx + 26, by + 26)
                    mx = max(wa.x + 12, min(bx + 52 - pref_w, wa.x + wa.width - pref_w - 16))
                    my = max(wa.y + 12, min(by, wa.y + wa.height - pref_h - 16))
                    mx, my = int(mx), int(my)
                    self._last_bar_x, self._last_bar_y = mx, my
                    self._move_radio_win(self.radio_mini, mx, my)
                    GLib.idle_add(lambda x=mx, y=my: (self._move_radio_win(self.radio_mini, x, y), False)[1])

        def _on_win_press(self, win, event):
            if event.button == 1:
                wx, wy = win.get_position()
                self._mini_drag = (win, event.x_root - wx, event.y_root - wy, event.x_root, event.y_root)
                self._mini_dragged = False
            return False

        def _on_win_motion(self, win, event):
            if self._mini_drag and self._mini_drag[0] is win:
                _, dx, dy, sx, sy = self._mini_drag
                if abs(event.x_root - sx) > 5 or abs(event.y_root - sy) > 5:
                    self._mini_dragged = True
                if self._mini_dragged:
                    if self._is_wayland():
                        self._mini_drag = None
                        self.radio_mini_positioned = True
                        win.begin_move_drag(1, int(event.x_root), int(event.y_root), event.time)
                        return True
                    w, h = win.get_size()
                    nx, ny = self._clamp_to_monitor(event.x_root - dx, event.y_root - dy, w, h)
                    self._move_radio_win(win, nx, ny)
                    self._mini_pos = (nx, ny)
                    self.radio_mini_positioned = True
            return False

        def _on_win_release(self, is_bubble, _event):
            was_dragged = self._mini_dragged
            self._mini_drag = None
            if is_bubble and not was_dragged:
                self._set_radio_collapsed(False)
            return False

        def _position_mini_bar(self):
            if not self.radio_mini_positioned:
                wa = self._monitor_workarea_for()
                # Bottom-right corner of primary monitor, lifted slightly above the bottom edge
                self._mini_pos = (wa.x + wa.width - 52 - 16, wa.y + wa.height - 52 - 120)
                self.radio_mini_positioned = True
            self._set_radio_collapsed(self.radio_collapsed)

        def toggle_radio_pause(self, *_):
            if not self.radio_player or Gst is None or not self.radio_active_id:
                return
            if getattr(self, "radio_paused", False):
                self.radio_paused = False
                self.radio_player.set_state(Gst.State.PLAYING)
                self.mini_toggle_btn.set_label("❚❚")
            else:
                self.radio_paused = True
                self.radio_player.set_state(Gst.State.PAUSED)
                self.mini_toggle_btn.set_label("▶")

        def start_radio(self, station_id, label_text, url):
            self.radio_popover.popdown()
            if not self.radio_player or Gst is None:
                return
            self.stop_audio()
            if self.radio_reconnect_timer:
                GLib.source_remove(self.radio_reconnect_timer)
                self.radio_reconnect_timer = None
            self.radio_active_id = station_id
            self.radio_active_url = url
            self.radio_paused = False
            self.radio_player.set_state(Gst.State.NULL)
            self.radio_player.set_property("uri", url)
            self.radio_player.set_state(Gst.State.PLAYING)
            self.radio_button.get_style_context().add_class("icon-active")
            self.radio_stop_btn.show()
            self._sync_radio_ui()
            short_name = label_text.replace("قرآن متواصل — ", "").replace("إذاعة ", "")
            self.mini_label.set_text(short_name)
            self.mini_toggle_btn.set_label("❚❚")
            for sid, btn in self.radio_item_buttons.items():
                ctx = btn.get_style_context()
                ctx.add_class("selected") if sid == station_id else ctx.remove_class("selected")
            self.status_popover_label.set_text(f"جاري تشغيل: {label_text} (تحتاج إنترنت)")
            self.status_popover_label.show()
            self.status_popover.popup()
            GLib.timeout_add(2400, self._hide_up_to_date_pill)

        def stop_radio(self):
            self.radio_popover.popdown()
            self.radio_active_id = None
            self.radio_active_url = None
            self.radio_paused = False
            if self.radio_reconnect_timer:
                GLib.source_remove(self.radio_reconnect_timer)
                self.radio_reconnect_timer = None
            if self.radio_player and Gst is not None:
                self.radio_player.set_state(Gst.State.NULL)
            if hasattr(self, "radio_mini"):
                self.radio_mini.hide()
            if hasattr(self, "radio_bubble"):
                self.radio_bubble.hide()
            self._sync_radio_ui()

        def on_radio_error(self, *_):
            if not self.radio_active_id or not getattr(self, "radio_active_url", None):
                return
            if self.radio_reconnect_timer:
                return

            def reconnect():
                self.radio_reconnect_timer = None
                if self.radio_active_id and self.radio_player and Gst is not None:
                    self.radio_player.set_state(Gst.State.NULL)
                    self.radio_player.set_property("uri", self.radio_active_url)
                    self.radio_player.set_state(Gst.State.PLAYING)
                return False

            self.radio_reconnect_timer = GLib.timeout_add_seconds(3, reconnect)

        def _set_menu_button_icon(self, btn, icon_name, color, size=17, stroke_width=1.65):
            child = btn.get_child()
            if child is not None:
                btn.remove(child)
            img = make_svg_image(IconButton.ICONS[icon_name][0], color=color, size=size, stroke_width=stroke_width)
            img.show()
            btn.add(img)

        def _apply_theme(self):
            is_light = self.theme == "light"
            ctx = self.card.get_style_context()
            popovers = (
                getattr(self, "settings_popover", None),
                getattr(self, "radio_popover", None),
                getattr(self, "reciter_popover", None),
                getattr(self, "status_popover", None),
            )
            if is_light:
                ctx.add_class("light")
                for pop in popovers:
                    if pop is not None:
                        pop.get_style_context().add_class("light")
                icon_color = "#1f2937"
                accent = "#059669"
                sw = 1.85
                self.theme_button.set_icon("sun", color="#b45309", stroke_width=1.85)
                self.play_button.set_icon("pause" if self.playing else "play", color="#02140d" if self.playing else "#1f2937", stroke_width=1.85)
            else:
                ctx.remove_class("light")
                for pop in popovers:
                    if pop is not None:
                        pop.get_style_context().remove_class("light")
                icon_color = "#a8b0b8"
                accent = "#10b981"
                sw = 1.65
                self.theme_button.set_icon("moon", color="#a8b0b8", stroke_width=1.65)
                self.play_button.set_icon("pause" if self.playing else "play", color="#02140d" if self.playing else "#f5f7f8", stroke_width=1.65)
            self.next_button.set_icon("next", color=accent, stroke_width=sw)
            self.snooze_button.set_icon("snooze", color=icon_color, stroke_width=sw)
            self.copy_button.set_icon("copy", color=icon_color, stroke_width=sw)
            self.check_update_btn.set_icon("refresh", color=icon_color, stroke_width=sw)
            self.tafsir_button.set_icon("book", color=accent if self.tafsir_open else icon_color, stroke_width=sw)
            self._set_menu_button_icon(self.settings_button, "settings", color=icon_color, size=17, stroke_width=sw)
            self._set_menu_button_icon(self.radio_button, "radio", color=accent if self.radio_active_id else icon_color, size=17, stroke_width=sw)

        def toggle_theme(self, *_):
            self.theme = "light" if self.theme == "dark" else "dark"
            cfg = load_config()
            cfg["theme"] = self.theme
            self.config = cfg
            write_json(CONFIG, cfg)
            self._apply_theme()

        def _enable_pointer_cursor(self, widget):
            widget.add_events(Gdk.EventMask.ENTER_NOTIFY_MASK | Gdk.EventMask.LEAVE_NOTIFY_MASK)
            widget.connect("enter-notify-event", lambda w, _e: (w.get_event_window().set_cursor(Gdk.Cursor.new_from_name(w.get_display(), "pointer")) if w.get_event_window() else None) or False)
            widget.connect("leave-notify-event", lambda w, _e: (w.get_event_window().set_cursor(None) if w.get_event_window() else None) or False)

        def label(self, style, alignment, text=""):
            lbl = Gtk.Label(label=text)
            lbl.set_direction(Gtk.TextDirection.LTR)
            lbl.set_line_wrap(True)
            lbl.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
            lbl.set_max_width_chars(64)
            lbl.set_xalign(1 if alignment == Pango.Alignment.RIGHT else 0.5)
            lbl.set_justify(Gtk.Justification.RIGHT if alignment == Pango.Alignment.RIGHT else Gtk.Justification.CENTER)
            lbl.get_style_context().add_class(style)
            return lbl

        def status(self):
            cfg = load_config()
            write_json(STATUS, {
                "running": True,
                "visible": self.visible,
                "number": self.progress.number,
                "interval_seconds": cfg["interval_seconds"],
                "snooze_seconds": cfg["snooze_seconds"],
                "daily_target": cfg["daily_target"],
                "daily_count": self.progress.daily_count_today(),
                "streak": self.progress.current_streak(),
                "reciter": cfg["reciter"],
                "next_due_unix": self.next_due,
                "edition": "quran-uthmani",
                "tafsir_visible": self.tafsir_open,
                "read_count": self.progress.read_count,
                "percent_read": self.progress.percent_read,
            })

        def persist(self, force=False):
            if not self.state_readable and not force:
                return
            self.state_readable = True
            write_json(STATE, self.progress.to_record(), backup=True)

        def refresh_progress(self):
            cfg = load_config()
            verse = verses[self.progress.number - 1]
            surah_total = surah_totals.get(verse["surah_number"], 1)
            self.surah_name_label.set_text(verse["surah_name"])
            self.surah_pos_label.set_text(f'{to_arabic_digits(verse["ayah"])} / {to_arabic_digits(surah_total)}')
            daily = self.progress.daily_count_today()
            target = cfg["daily_target"]
            streak = self.progress.current_streak()
            self.daily_label.set_text(f"{daily} / {target}")
            self.streak_label.set_text(f"{streak} أيام" if streak else "ابدأ اليوم")
            self.overall_label.set_text(f"{self.progress.percent_read:.2f}%")
            self.progress_bar.set_fraction(self.progress.read_count / TOTAL_AYAHS)

            # Subtle milestone celebration
            if daily >= target:
                self.milestone_label.set_text(f"ما شاء الله — أكملت وردك اليومي ({target} آيات)")
                self.milestone_label.show()
            elif verse["ayah"] == surah_total:
                self.milestone_label.set_text(f"آخر آية في {verse['surah_name']} — ما شاء الله")
                self.milestone_label.show()
            else:
                self.milestone_label.hide()

        def set_loading(self, active):
            child = self.play_button.get_child()
            if active:
                if isinstance(child, Gtk.Spinner):
                    return
                if child:
                    self.play_button.remove(child)
                spinner = Gtk.Spinner()
                spinner.set_size_request(16, 16)
                spinner.start()
                self.play_button.add(spinner)
                spinner.show()
            else:
                self.play_button.set_icon("play", color="#0f172a" if self.theme == "light" else "#f5f7f8")

        def stop_audio(self):
            self.audio_token += 1
            self.playing = False
            if self.player and Gst is not None:
                self.player.set_state(Gst.State.NULL)
            self.set_loading(False)
            self.play_button.get_style_context().remove_class("playing")

        def on_audio_end(self, *_):
            GLib.idle_add(self.stop_audio)

        def copy_verse(self, *_):
            verse = verses[self.progress.number - 1]
            text = f'{verse["arabic"]} ({verse["surah_name"]}: {verse["ayah"]})'
            clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
            clipboard.set_text(text, -1)
            clipboard.store()
            self.copy_button.set_icon("check", color="#10b981")
            if self.copy_reset_timer:
                GLib.source_remove(self.copy_reset_timer)
            self.copy_reset_timer = GLib.timeout_add(1500, self._reset_copy_icon)

        def _reset_copy_icon(self):
            self.copy_reset_timer = None
            self.copy_button.set_icon("copy", color="#334155" if self.theme == "light" else "#a8b0b8")
            return False

        def _on_reciter_popover_open(self, *_):
            self.window.set_accept_focus(True)
            self.reciter_search.set_text("")
            self._filter_reciters()

        def _filter_reciters(self, *_):
            q = normalize_ar(self.reciter_search.get_text())
            for code, btn in self.reciter_item_buttons.items():
                match = (not q) or (q in self.reciter_item_names.get(code, ""))
                btn.show() if match else btn.hide()

        def select_reciter(self, code, label_text):
            self.reciter_popover.popdown()
            self.selected_reciter = code
            self.reciter_label.set_text(label_text)
            for c, btn in self.reciter_item_buttons.items():
                ctx = btn.get_style_context()
                ctx.add_class("selected") if c == code else ctx.remove_class("selected")
            cfg = load_config()
            cfg["reciter"] = code
            self.config = cfg
            write_json(CONFIG, cfg)
            if self.playing:
                self.stop_audio()
                self.toggle_audio()

        def prefetch_audio(self, number=None, reciter=None):
            reciter = reciter or self.selected_reciter or "ar.minshawi"
            number = number or self.progress.number
            cache_path = AUDIO_CACHE / reciter / f"{number}.mp3"
            if cache_path.exists():
                return

            def download():
                try:
                    cache_path.parent.mkdir(parents=True, exist_ok=True)
                    url = build_audio_url(reciter, verses[number - 1])
                    tmp = cache_path.with_suffix(".prefetch.tmp")
                    req = urllib.request.Request(url, headers={"User-Agent": "jisr-quran-reminder/1.0"})
                    with urllib.request.urlopen(req, timeout=15) as resp:
                        tmp.write_bytes(resp.read())
                    if not cache_path.exists():
                        tmp.replace(cache_path)
                    else:
                        tmp.unlink(missing_ok=True)
                except Exception:
                    pass

            threading.Thread(target=download, daemon=True).start()

        def toggle_audio(self, *_):
            if self.playing:
                self.stop_audio()
                return
            if self.radio_active_id:
                self.stop_radio()
            if not self.player or Gst is None:
                return
            reciter = self.selected_reciter or "ar.minshawi"
            number = self.progress.number
            cache_path = AUDIO_CACHE / reciter / f"{number}.mp3"
            self.playing = True
            self.audio_token += 1
            token = self.audio_token
            if not cache_path.exists():
                self.set_loading(True)

            def fetch_and_play():
                try:
                    if not cache_path.exists():
                        cache_path.parent.mkdir(parents=True, exist_ok=True)
                        url = build_audio_url(reciter, verses[number - 1])
                        tmp = cache_path.with_suffix(".tmp")
                        req = urllib.request.Request(url, headers={"User-Agent": "jisr-quran-reminder/1.0"})
                        with urllib.request.urlopen(req, timeout=15) as resp:
                            tmp.write_bytes(resp.read())
                        tmp.replace(cache_path)
                    GLib.idle_add(self._start_playback, token, cache_path)
                except Exception:
                    GLib.idle_add(self.stop_audio)

            threading.Thread(target=fetch_and_play, daemon=True).start()

        def _start_playback(self, token, path):
            if token != self.audio_token or not self.playing or not self.player:
                return False
            self.player.set_state(Gst.State.NULL)
            self.player.set_property("uri", path.as_uri())
            self.player.set_state(Gst.State.PLAYING)
            self.play_button.set_icon("pause", color="#02140d")
            self.play_button.get_style_context().add_class("playing")
            return False

        def toggle_tafsir(self, *_):
            self.tafsir_open = not self.tafsir_open
            if self.tafsir_open:
                self.tafsir_tag.show()
                self.tafsir_text.show()
                self.tafsir_box.show()
                self.tafsir_button.get_style_context().add_class("icon-active")
                self.tafsir_button.set_icon("book", color="#10b981")
            else:
                self.tafsir_box.hide()
                self.tafsir_button.get_style_context().remove_class("icon-active")
                self.tafsir_button.set_icon("book", color="#334155" if self.theme == "light" else "#a8b0b8")
            self.status()

        def confirm_reading(self, *_):
            if not self.visible:
                return
            self.stop_audio()
            self.progress.mark_read()
            self.persist(force=True)
            self.refresh_progress()
            self.hide(delay_seconds=load_config()["interval_seconds"])

        def read_and_next(self, *_):
            if not self.visible:
                return
            self.stop_audio()
            self.progress.mark_read()
            self.progress.advance()
            self.persist(force=True)
            self.tafsir_open = False
            self.tafsir_box.hide()
            self.tafsir_button.get_style_context().remove_class("icon-active")
            self.tafsir_button.set_icon("book", color="#334155" if self.theme == "light" else "#a8b0b8")
            self._render_current_verse()
            self.cancel_timer()

        def snooze(self, *_):
            self.stop_audio()
            self.hide(delay_seconds=load_config()["snooze_seconds"])

        def _render_current_verse(self):
            verse = verses[self.progress.number - 1]
            self.arabic.set_text(f'{verse["arabic"]}  ﴿{to_arabic_digits(verse["ayah"])}﴾')
            self.tafsir_text.set_text(verse.get("tafsir", ""))
            self.refresh_progress()
            self.scroll.get_vadjustment().set_value(0)
            self.prefetch_audio(number=self.progress.number)

        def animate(self, opening, done=None):
            if self.animation:
                GLib.source_remove(self.animation)
                self.animation = None
            start = time.monotonic()
            initial = Gtk.Widget.get_opacity(self.window)
            target = 1.0 if opening else 0.0

            def tick():
                progress = min(1.0, (time.monotonic() - start) / 0.25)
                eased = 1 - (1 - progress) ** 3
                Gtk.Widget.set_opacity(self.window, initial + (target - initial) * eased)
                if progress < 1:
                    return True
                self.animation = None
                if done:
                    done()
                self.status()
                return False

            self.animation = GLib.timeout_add(16, tick)

        def show(self):
            if self.pending:
                GLib.source_remove(self.pending)
                self.pending = None
            self.cancel_timer()
            if self.visible:
                self.window.present()
                return False
            self.progress.on_reminder(visible=self.visible)
            self._render_current_verse()
            self.tafsir_open = False
            self.tafsir_box.hide()
            self.tafsir_button.get_style_context().remove_class("icon-active")
            self.tafsir_button.set_icon("book", color="#334155" if self.theme == "light" else "#a8b0b8")
            Gtk.Widget.set_opacity(self.window, 0)
            self.window.show_all()
            if not use_layer_shell:
                self.window.set_keep_above(True)
                self.window.stick()
            if not self.tafsir_open:
                self.tafsir_box.hide()
            if hasattr(self, "radio_mini"):
                self.radio_mini.hide()
            if hasattr(self, "radio_bubble"):
                self.radio_bubble.hide()
            self.visible = True
            self.animate(True)
            self.persist()
            self.status()
            self._start_update_check()
            return False

        def hide(self, delay_seconds=None):
            if self.pending:
                GLib.source_remove(self.pending)
                self.pending = None
            self.stop_audio()
            if self.visible:
                self.visible = False
                self.animate(False, self.window.hide)
                self.schedule(delay_seconds)
                if self.radio_active_id and hasattr(self, "radio_mini"):
                    self._position_mini_bar()
            return False

        def cancel_timer(self):
            if self.timer:
                GLib.source_remove(self.timer)
                self.timer = None

        def schedule(self, delay_seconds=None):
            self.cancel_timer()
            interval = int(delay_seconds) if delay_seconds is not None else load_config()["interval_seconds"]
            self.next_due = time.time() + interval
            self.timer = GLib.timeout_add(interval * 1000, self.on_timer)
            self.status()

        def on_timer(self):
            self.timer = None
            if self.visible:
                return False
            self._apply_theme()
            self.show()
            return False

        def shutdown(self):
            self.stop_audio()
            self.stop_radio()
            write_json(STATUS, {"running": False, "visible": False})
            Gtk.main_quit()
            return False

    reminder = Reminder()
    if test_callback:
        GLib.idle_add(test_callback, reminder)
    Gtk.main()


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "--show"
    run() if mode == "--run" else control(mode)
