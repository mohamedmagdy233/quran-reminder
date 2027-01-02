#!/usr/bin/env python3
"""Cross-platform (Windows & macOS) pitch-black Quran Reminder using PySide6."""
import json
import os
from pathlib import Path
import socket
import ssl
import subprocess
import sys
import threading
import time
import urllib.request

ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from progress import ReadingProgress, TOTAL_AYAHS  # noqa: E402
from updater import check_for_update, download_and_install  # noqa: E402

HOME = Path.home()
DATA_PATH = ROOT / "data" / "verses.json"
CONFIG = HOME / ".config" / "jisr-quran" / "config.json"
STATE = HOME / ".local" / "state" / "jisr-quran" / "state.json"
STATE_BAK = HOME / ".local" / "state" / "jisr-quran" / "state.json.bak"
AUDIO_CACHE = HOME / ".cache" / "jisr-quran" / "audio"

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
    "reciter": "ar.minshawi",
    "theme": "dark",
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
    value["interval_seconds"] = max(10, int(value.get("interval_seconds", 2880)))
    if value.get("reciter") not in {c for c, _ in RECITERS}:
        value["reciter"] = "ar.minshawi"
    if value.get("theme") not in ("dark", "light"):
        value["theme"] = "dark"
    return value


def _atomic_write_text(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        for attempt in range(6):
            try:
                tmp.replace(path)
                return
            except PermissionError:
                if attempt == 5:
                    raise
                time.sleep(0.05 * (attempt + 1))
    except Exception:
        try:
            if tmp.exists():
                tmp.unlink()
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
    """Return (ReadingProgress, can_persist).

    Never silently wipes an existing unreadable/locked state.json back to ayah 1.
    Falls back to state.json.bak if state.json is missing, empty, or corrupted.
    """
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


def load_state():
    progress, _ = load_state_with_status()
    return progress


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


def _ssl_context():
    """Return a working SSLContext on macOS/Windows PyInstaller bundles."""
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        pass
    for ca_path in ("/etc/ssl/cert.pem", "/private/etc/ssl/cert.pem"):
        if os.path.exists(ca_path):
            return ssl.create_default_context(cafile=ca_path)
    return ssl.create_default_context()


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


def run_qt():
    from PySide6.QtCore import Qt, QLockFile, QTimer, QUrl, Signal, QObject
    from PySide6.QtNetwork import QLocalServer, QLocalSocket
    from PySide6.QtGui import QFontDatabase, QGuiApplication, QCursor, QIcon
    from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
    from PySide6.QtWidgets import (
        QApplication,
        QFrame,
        QHBoxLayout,
        QLabel,
        QMenu,
        QLineEdit,
        QMessageBox,
        QProgressBar,
        QPushButton,
        QScrollArea,
        QVBoxLayout,
        QWidget,
        QWidgetAction,
    )

    app = QApplication.instance() or QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    icon_file = ROOT / "assets" / "icon.png"
    if icon_file.exists():
        app.setWindowIcon(QIcon(str(icon_file)))

    # Single-instance guard so two copies never overwrite state.json back to ayah 1.
    # If already running, ask the running instance to show its window instead of doing nothing.
    ipc_name = "quran-reminder-ipc"
    STATE.parent.mkdir(parents=True, exist_ok=True)
    lock_file = QLockFile(str(STATE.with_name("quran-reminder.lock")))
    lock_file.setStaleLockTime(0)
    if not lock_file.tryLock(100):
        sock = QLocalSocket()
        sock.connectToServer(ipc_name)
        if sock.waitForConnected(300):
            sock.write(b"SHOW")
            sock.waitForBytesWritten(300)
            sock.disconnectFromServer()
        sys.exit(0)

    # Load bundled/installed Alexandria & Aref Ruqaa fonts if present
    fonts_dir = ROOT / "fonts"
    if fonts_dir.exists():
        for font_file in fonts_dir.rglob("*.ttf"):
            QFontDatabase.addApplicationFont(str(font_file))

    data = json.loads(DATA_PATH.read_text(encoding="utf-8"))
    verses = data["verses"]
    surah_totals = {}
    for v in verses:
        sn = v["surah_number"]
        surah_totals[sn] = surah_totals.get(sn, 0) + 1

    class AudioBridge(QObject):
        ready = Signal(int, str)
        failed = Signal(int)
        update_ready = Signal(dict)
        manual_update_result = Signal(object)
        update_done = Signal(bool)
        radio_offline = Signal()

    class ReminderWindow(QWidget):
        def __init__(self):
            super().__init__()
            self.progress, self.state_readable = load_state_with_status()
            self.config = load_config()
            self.selected_reciter = self.config["reciter"]
            self.theme = self.config.get("theme", "dark")
            self.tafsir_open = False
            self.playing = False
            self.audio_token = 0

            self.bridge = AudioBridge()
            self.bridge.ready.connect(self._start_playback)
            self.bridge.failed.connect(self._on_audio_failed)
            self.bridge.update_ready.connect(self._show_update_banner)
            self.bridge.manual_update_result.connect(self._on_manual_update_result)
            self.bridge.update_done.connect(self._on_update_done)
            self.bridge.radio_offline.connect(self._show_radio_offline_modal)
            self.pending_update = None

            self.audio_output = QAudioOutput()
            self.audio_output.setVolume(1.0)
            self.player = QMediaPlayer()
            self.player.setAudioOutput(self.audio_output)
            self.player.mediaStatusChanged.connect(self._on_media_status)
            self._afplay_proc = None
            self._afplay_timer = QTimer(self)
            self._afplay_timer.setInterval(250)
            self._afplay_timer.timeout.connect(self._check_afplay)

            self.radio_audio_output = QAudioOutput()
            self.radio_audio_output.setVolume(1.0)
            self.radio_player = QMediaPlayer()
            self.radio_player.setAudioOutput(self.radio_audio_output)
            self.radio_active_id = None
            self.radio_active_url = None
            self._radio_reconnect_pending = False
            self.radio_player.errorOccurred.connect(self._on_radio_error)
            self.radio_player.mediaStatusChanged.connect(self._on_radio_media_status)

            self.setWindowTitle("آية من القرآن")
            if icon_file.exists():
                self.setWindowIcon(QIcon(str(icon_file)))
            self.setWindowFlags(
                Qt.WindowType.FramelessWindowHint
                | Qt.WindowType.WindowStaysOnTopHint
                | Qt.WindowType.Tool
            )
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
            self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
            self.setLayoutDirection(Qt.LayoutDirection.LeftToRight)

            screen = QGuiApplication.primaryScreen().availableGeometry()
            width = min(1020, screen.width() - 80)
            self.setFixedWidth(width)

            outer = QVBoxLayout(self)
            outer.setContentsMargins(0, 0, 0, 0)

            self.card = QFrame()
            self.card.setObjectName("card")
            card_layout = QVBoxLayout(self.card)
            card_layout.setContentsMargins(38, 26, 38, 20)
            card_layout.setSpacing(14)
            outer.addWidget(self.card)

            # 1. Top Meta Bar
            topbar = QHBoxLayout()
            stats = QHBoxLayout()
            stats.setSpacing(14)
            self.overall_label = QLabel()
            self.overall_label.setObjectName("statOverall")
            self.daily_label = QLabel()
            self.daily_label.setObjectName("statDaily")
            self.streak_label = QLabel()
            self.streak_label.setObjectName("statStreak")
            stats.addWidget(self.overall_label)
            stats.addWidget(self.daily_label)
            stats.addWidget(self.streak_label)
            topbar.addLayout(stats)
            topbar.addStretch(1)

            surah_box = QHBoxLayout()
            surah_box.setSpacing(8)
            self.surah_pos_label = QLabel()
            self.surah_pos_label.setObjectName("surahPos")
            self.surah_name_label = QLabel()
            self.surah_name_label.setObjectName("surahName")
            surah_box.addWidget(self.surah_pos_label)
            surah_box.addWidget(self.surah_name_label)
            topbar.addLayout(surah_box)
            card_layout.addLayout(topbar)

            # Optional Milestone Pill
            self.milestone_label = QLabel()
            self.milestone_label.setObjectName("milestone")
            self.milestone_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.milestone_label.hide()
            card_layout.addWidget(self.milestone_label, alignment=Qt.AlignmentFlag.AlignCenter)

            # Optional Update Pill
            self.update_btn = QPushButton("يوجد تحديث جديد — اضغط للتحديث ↻")
            self.update_btn.setObjectName("updateBtn")
            self.update_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
            self.update_btn.clicked.connect(self.on_update_clicked)
            self.update_btn.hide()
            card_layout.addWidget(self.update_btn, alignment=Qt.AlignmentFlag.AlignCenter)

            # 2. Scrollable Hero Verse + Optional Tafsir
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.Shape.NoFrame)
            scroll.setMaximumHeight(260)
            scroll.setAutoFillBackground(False)
            scroll.viewport().setObjectName("scrollViewport")
            scroll.viewport().setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
            scroll.viewport().setStyleSheet("background-color: #000000; border: none;")
            scroll_content = QWidget()
            scroll_content.setObjectName("scrollContent")
            scroll_content.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
            scroll_content.setStyleSheet("background-color: #000000;")
            scroll_layout = QVBoxLayout(scroll_content)
            scroll_layout.setContentsMargins(0, 20, 0, 10)
            scroll_layout.setSpacing(14)

            self.arabic = QLabel()
            self.arabic.setObjectName("verse")
            self.arabic.setWordWrap(True)
            self.arabic.setAlignment(Qt.AlignmentFlag.AlignCenter)
            scroll_layout.addWidget(self.arabic)

            divider = QLabel("────  ◇  ────")
            divider.setObjectName("divider")
            divider.setAlignment(Qt.AlignmentFlag.AlignCenter)
            scroll_layout.addWidget(divider)

            self.tafsir_frame = QFrame()
            self.tafsir_frame.setObjectName("tafsirCard")
            tafsir_layout = QVBoxLayout(self.tafsir_frame)
            tafsir_layout.setContentsMargins(18, 12, 18, 12)
            tafsir_layout.setSpacing(6)
            tafsir_tag = QLabel("أفهم · التفسير الميسّر")
            tafsir_tag.setObjectName("tafsirTag")
            tafsir_tag.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.tafsir_text = QLabel()
            self.tafsir_text.setObjectName("tafsirText")
            self.tafsir_text.setWordWrap(True)
            self.tafsir_text.setAlignment(Qt.AlignmentFlag.AlignCenter)
            tafsir_layout.addWidget(tafsir_tag)
            tafsir_layout.addWidget(self.tafsir_text)
            self.tafsir_frame.hide()
            scroll_layout.addWidget(self.tafsir_frame)

            scroll.setWidget(scroll_content)
            card_layout.addWidget(scroll)

            # 3. Unified Minimal Dock
            dock = QFrame()
            dock.setObjectName("dock")
            dock_layout = QHBoxLayout(dock)
            dock_layout.setContentsMargins(10, 6, 10, 6)
            dock_layout.setSpacing(8)

            self.read_btn = QPushButton("قرأت ✓")
            self.read_btn.setObjectName("readBtn")
            self.read_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
            self.read_btn.clicked.connect(self.confirm_reading)

            self.next_btn = QPushButton("←")
            self.next_btn.setObjectName("nextBtn")
            self.next_btn.setToolTip("آية كمان — الانتقال للآية التالية الآن")
            self.next_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
            self.next_btn.clicked.connect(self.read_and_next)

            self.snooze_btn = QPushButton("⏱")
            self.snooze_btn.setObjectName("iconBtn")
            self.snooze_btn.setToolTip("تأجيل 10 دقائق")
            self.snooze_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
            self.snooze_btn.clicked.connect(self.snooze)

            self.copy_btn = QPushButton("⧉")
            self.copy_btn.setObjectName("iconBtn")
            self.copy_btn.setToolTip("نسخ الآية")
            self.copy_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
            self.copy_btn.clicked.connect(self.copy_verse)

            self.settings_btn = QPushButton("⚙")
            self.settings_btn.setObjectName("iconBtn")
            self.settings_btn.setToolTip("مدة ظهور الآية (بالدقائق)")
            self.settings_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
            self._build_settings_menu()

            dock_layout.addWidget(self.read_btn)
            dock_layout.addWidget(self.next_btn)
            dock_layout.addWidget(self.snooze_btn)
            dock_layout.addWidget(self.copy_btn)
            dock_layout.addWidget(self.settings_btn)

            self.theme_btn = QPushButton("☾")
            self.theme_btn.setObjectName("iconBtn")
            self.theme_btn.setToolTip("تبديل الوضع الفاتح / الداكن")
            self.theme_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
            self.theme_btn.clicked.connect(self.toggle_theme)
            dock_layout.addWidget(self.theme_btn)

            self.check_update_btn = QPushButton("↻")
            self.check_update_btn.setObjectName("iconBtn")
            self.check_update_btn.setToolTip("تحقق من وجود تحديث")
            self.check_update_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
            self.check_update_btn.clicked.connect(self.manual_check_update)
            dock_layout.addWidget(self.check_update_btn)

            self.radio_btn = QPushButton("◉")
            self.radio_btn.setObjectName("iconBtn")
            self.radio_btn.setToolTip("إذاعة القرآن الكريم (تحتاج إنترنت)")
            self.radio_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
            self._build_radio_menu()
            dock_layout.addWidget(self.radio_btn)
            dock_layout.addStretch(1)

            self.tafsir_btn = QPushButton("أفهم")
            self.tafsir_btn.setObjectName("tafsirBtn")
            self.tafsir_btn.setToolTip("عرض/إخفاء التفسير الميسّر")
            self.tafsir_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
            self.tafsir_btn.clicked.connect(self.toggle_tafsir)

            self.reciter_btn = QPushButton(f"▾  {dict(RECITERS).get(self.selected_reciter, 'المنشاوي')}")
            self.reciter_btn.setObjectName("reciterBtn")
            self.reciter_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
            self.reciter_btn.setToolTip("اختر القارئ")
            self.reciter_menu = QMenu(self.reciter_btn)
            self.reciter_menu.setObjectName("reciterMenu")
            self.reciter_menu.setMaximumHeight(310)
            self.reciter_search = QLineEdit()
            self.reciter_search.setPlaceholderText("ابحث عن قارئ...")
            self.reciter_search.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            self.reciter_search.setStyleSheet(
                "background: #050607; color: #f5f7f8; border: 1px solid rgba(255,255,255,0.14); "
                "border-radius: 8px; padding: 6px 10px; margin: 4px 6px; font-family: 'Alexandria', sans-serif; font-size: 12px;"
            )
            search_action = QWidgetAction(self.reciter_menu)
            search_action.setDefaultWidget(self.reciter_search)
            self.reciter_search_action = search_action
            self.reciter_menu.addAction(search_action)
            self.reciter_actions = []
            for code, label_text in RECITERS:
                action = self.reciter_menu.addAction(label_text)
                action.triggered.connect(lambda _checked=False, c=code, l=label_text: self.select_reciter(c, l))
                self.reciter_actions.append((action, normalize_ar(label_text)))
            self.reciter_search.textChanged.connect(self._filter_reciters)
            self.reciter_menu.aboutToShow.connect(self._on_reciter_menu_show)
            self.reciter_btn.setMenu(self.reciter_menu)

            self.play_btn = QPushButton("▶")
            self.play_btn.setObjectName("playBtn")
            self.play_btn.setToolTip("استماع للآية (يُحفظ أوفلاين)")
            self.play_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
            self.play_btn.clicked.connect(self.toggle_audio)

            dock_layout.addWidget(self.tafsir_btn)
            dock_layout.addWidget(self.reciter_btn)
            dock_layout.addWidget(self.play_btn)
            card_layout.addWidget(dock)

            # 4. Hairline Progress Bar
            self.progress_bar = QProgressBar()
            self.progress_bar.setTextVisible(False)
            self.progress_bar.setFixedHeight(3)
            self.progress_bar.setRange(0, TOTAL_AYAHS)
            card_layout.addWidget(self.progress_bar)

            self.setStyleSheet("""
                #card {
                    background: #000000;
                    border: 1px solid rgba(255, 255, 255, 0.08);
                    border-radius: 26px;
                }
                QLabel { color: #f5f7f8; font-family: 'Alexandria', 'Segoe UI', sans-serif; background: transparent; }
                #surahName { font-size: 14px; font-weight: 600; color: #f5f7f8; }
                #surahPos { font-size: 12px; color: #5c656e; }
                #statStreak { font-size: 12px; font-weight: 500; color: #d4af37; }
                #statDaily { font-size: 12px; font-weight: 500; color: #10b981; }
                #statOverall { font-size: 12px; color: #5c656e; }
                #milestone {
                    font-size: 12.5px; color: #e9cf74;
                    background: rgba(212, 175, 55, 0.12);
                    border: 1px solid rgba(212, 175, 55, 0.25);
                    border-radius: 12px; padding: 5px 16px;
                }
                #updateBtn {
                    font-size: 12px; font-weight: 500; color: #3DFF8B;
                    background: rgba(61, 255, 139, 0.12);
                    border: 1px solid rgba(61, 255, 139, 0.38);
                    border-radius: 14px; padding: 5px 16px;
                }
                #updateBtn:hover { background: #3DFF8B; color: #07190f; }
                #verse { font-family: 'Aref Ruqaa', 'Amiri', serif; font-size: 36px; color: #ffffff; }
                #divider { color: rgba(16, 185, 129, 0.55); font-size: 12px; }
                #tafsirCard { background: rgba(255, 255, 255, 0.04); border-radius: 16px; }
                #tafsirTag { font-size: 11px; font-weight: 600; color: #10b981; }
                #tafsirText { font-size: 13.5px; color: #cbd5e1; }
                #dock {
                    background: #0b0c0d;
                    border: 1px solid rgba(255, 255, 255, 0.07);
                    border-radius: 18px;
                }
                QPushButton {
                    font-family: 'Alexandria', 'Segoe UI', sans-serif;
                    font-size: 12.5px; color: #cbd5e1;
                    background: transparent; border: 1px solid transparent;
                    border-radius: 12px; padding: 6px 10px; outline: none;
                }
                QPushButton:focus, QPushButton:pressed { outline: none; border-color: transparent; }
                QPushButton:hover { background: rgba(255, 255, 255, 0.08); color: #ffffff; }
                #readBtn { background: #0e7a5a; color: #ffffff; font-weight: 500; padding: 8px 18px; }
                #readBtn:hover { background: #10b981; }
                #readBtn:pressed { background: #0b6349; }
                #nextBtn { color: #10b981; font-size: 16px; min-width: 36px; }
                #iconBtn { font-size: 16px; min-width: 36px; }
                #tafsirBtn { padding: 6px 12px; }
                #tafsirBtn[active="true"] {
                    background: rgba(16, 185, 129, 0.14);
                    color: #10b981;
                    border: 1px solid rgba(16, 185, 129, 0.30);
                }
                #reciterBtn {
                    background: rgba(255, 255, 255, 0.05);
                    border: 1px solid rgba(255, 255, 255, 0.09);
                    border-radius: 10px; padding: 6px 12px; color: #e5e7eb;
                }
                #reciterBtn::menu-indicator { image: none; width: 0px; }
                QMenu {
                    background: #0d0f11; color: #e5e7eb;
                    border: 1px solid rgba(255, 255, 255, 0.12);
                    border-radius: 12px; padding: 6px;
                    font-family: 'Alexandria', 'Segoe UI', sans-serif;
                }
                QMenu::item { padding: 7px 16px; border-radius: 8px; }
                QMenu::item:selected { background: rgba(16, 185, 129, 0.16); color: #10b981; }
                #playBtn {
                    background: rgba(255, 255, 255, 0.08);
                    border: 1px solid rgba(255, 255, 255, 0.12);
                    border-radius: 19px; min-width: 38px; max-width: 38px;
                    min-height: 38px; max-height: 38px; padding: 0; color: #f5f7f8;
                }
                #playBtn[playing="true"] {
                    background: #10b981; border-color: #10b981; color: #02140d;
                }
                QProgressBar { background: rgba(255, 255, 255, 0.05); border: none; border-radius: 2px; }
                QProgressBar::chunk { background: #10b981; border-radius: 2px; }
                QScrollArea, QWidget#scrollViewport, QWidget#scrollContent {
                    background: #000000;
                    background-color: #000000;
                    border: none;
                }
            """)

            self.timer = QTimer(self)
            self.timer.setSingleShot(True)
            self.timer.timeout.connect(self.show_reminder)

            self.scroll = scroll
            self.scroll_content = scroll_content
            self._apply_theme()
            self.show_reminder()
            QTimer.singleShot(3000, self._start_update_check)
            self.update_timer = QTimer(self)
            self.update_timer.timeout.connect(self._start_update_check)
            self.update_timer.start(1800 * 1000)

        def _start_update_check(self, force=False):
            now = time.monotonic()
            last = getattr(self, "_last_update_check", 0.0)
            if not force and last and (now - last) < 15.0:
                return
            self._last_update_check = now

            def worker():
                info = check_for_update(ROOT)
                if info:
                    self.bridge.update_ready.emit(info)

            threading.Thread(target=worker, daemon=True).start()

        def _show_update_banner(self, info):
            already_same = self.pending_update and self.pending_update.get("sha") == info.get("sha")
            self.pending_update = info
            self.update_btn.setEnabled(True)
            self.update_btn.setText("يوجد تحديث جديد — اضغط للتحديث ↻")
            self.update_btn.show()
            self.center()
            if not already_same and not self.isVisible():
                self.show()

        def on_update_clicked(self):
            if not self.pending_update:
                return
            info = self.pending_update
            self.update_btn.setEnabled(False)
            self.update_btn.setText("جاري تحميل التحديث...")

            def worker():
                ok = download_and_install(info)
                self.bridge.update_done.emit(ok)

            threading.Thread(target=worker, daemon=True).start()

        def _on_update_done(self, ok):
            if ok:
                QApplication.quit()
            else:
                self.update_btn.setEnabled(True)
                self.update_btn.setText("تعذّر التحديث — اضغط للمحاولة")

        def _build_settings_menu(self):
            menu = QMenu(self.settings_btn)
            container = QWidget()
            container.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
            container.setStyleSheet("background-color: #0d0f11; border-radius: 10px;")
            self.settings_container = container
            layout = QVBoxLayout(container)
            layout.setContentsMargins(10, 10, 10, 10)
            layout.setSpacing(8)

            title = QLabel("الآية تظهر كل قد إيه؟")
            title.setStyleSheet("font-size: 12px; color: #f5f7f8; font-weight: 500;")
            self.settings_title = title
            layout.addWidget(title)

            total_min = int(round(load_config()["interval_seconds"] / 60))
            cur_h, cur_m = divmod(total_min, 60)

            row = QHBoxLayout()
            row.setSpacing(6)
            field_style = (
                "background: #050607; color: #f5f7f8; border: 1px solid rgba(255,255,255,0.16); "
                "border-radius: 8px; padding: 5px 6px; font-family: 'Alexandria', sans-serif;"
            )
            lbl_style = "font-size: 11px; color: #7c8791;"

            self.hours_input = QLineEdit(str(cur_h))
            self.hours_input.setStyleSheet(field_style)
            self.hours_input.setFixedWidth(44)
            self.hours_input.returnPressed.connect(self.save_interval)
            h_lbl = QLabel("ساعة")
            h_lbl.setStyleSheet(lbl_style)
            self.h_lbl = h_lbl

            self.minutes_input = QLineEdit(str(cur_m))
            self.minutes_input.setStyleSheet(field_style)
            self.minutes_input.setFixedWidth(44)
            self.minutes_input.returnPressed.connect(self.save_interval)
            m_lbl = QLabel("دقيقة")
            m_lbl.setStyleSheet(lbl_style)
            self.m_lbl = m_lbl

            save_btn = QPushButton("حفظ")
            save_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
            save_btn.setStyleSheet(
                "background: #0e7a5a; color: #fff; border-radius: 8px; padding: 5px 12px;"
            )
            save_btn.clicked.connect(self.save_interval)

            row.addWidget(save_btn)
            row.addWidget(m_lbl)
            row.addWidget(self.minutes_input)
            row.addWidget(h_lbl)
            row.addWidget(self.hours_input)
            layout.addLayout(row)

            self.interval_hint = QLabel("")
            self.interval_hint.setStyleSheet("font-size: 11px; color: #7c8791;")
            layout.addWidget(self.interval_hint)

            action = QWidgetAction(menu)
            action.setDefaultWidget(container)
            menu.addAction(action)
            self.settings_menu = menu
            self.settings_menu.aboutToShow.connect(
                lambda: (
                    self.activateWindow(),
                    self.settings_menu.activateWindow(),
                    QTimer.singleShot(0, lambda: self.hours_input.setFocus(Qt.FocusReason.PopupFocusReason)),
                )
            )
            self.settings_btn.setMenu(menu)

        def manual_check_update(self):
            if getattr(self, "_checking_update", False):
                return
            self._checking_update = True
            self.check_update_btn.setStyleSheet("font-size: 16px; min-width: 36px; color: #10b981;")
            self._spin_step = 0
            frames = ["◐", "◓", "◑", "◒"]
            if not hasattr(self, "_spin_timer"):
                self._spin_timer = QTimer(self)
                self._spin_timer.timeout.connect(
                    lambda: (
                        setattr(self, "_spin_step", (self._spin_step + 1) % 4),
                        self.check_update_btn.setText(frames[self._spin_step]),
                    )
                )
            self.check_update_btn.setText(frames[0])
            self._spin_timer.start(100)

            def worker():
                info = check_for_update(ROOT)
                self.bridge.manual_update_result.emit(info)

            threading.Thread(target=worker, daemon=True).start()

        def _on_manual_update_result(self, info):
            if hasattr(self, "_spin_timer"):
                self._spin_timer.stop()
            self.check_update_btn.setText("↻")
            self.check_update_btn.setStyleSheet("")
            self._checking_update = False
            if info:
                self._show_update_banner(info)
            else:
                if not hasattr(self, "_status_popup"):
                    self._status_popup = QMenu(self.check_update_btn)
                is_light = self.theme == "light"
                self._status_popup.setStyleSheet(
                    f"QMenu {{ background: {'#ffffff' if is_light else '#0d0f11'}; "
                    f"color: {'#0f172a' if is_light else '#f5f7f8'}; "
                    f"border: 1px solid {'rgba(15,23,42,0.18)' if is_light else 'rgba(255,255,255,0.14)'}; "
                    f"border-radius: 10px; padding: 6px 14px; font-family: 'Alexandria', sans-serif; font-size: 12px; }}"
                )
                self._status_popup.clear()
                self._status_popup.addAction("أنت على آخر إصدار")
                pos = self.check_update_btn.mapToGlobal(self.check_update_btn.rect().topLeft())
                self._status_popup.popup(pos)
                self._status_popup.adjustSize()
                pos.setY(pos.y() - self._status_popup.height() - 6)
                self._status_popup.move(pos)
                QTimer.singleShot(2400, self._status_popup.close)

        def save_interval(self):
            try:
                hours = float((self.hours_input.text().strip() or "0").replace(",", "."))
                minutes = float((self.minutes_input.text().strip() or "0").replace(",", "."))
                if hours < 0 or minutes < 0 or (hours == 0 and minutes == 0):
                    raise ValueError("must be positive")
            except ValueError:
                self.interval_hint.setText("اكتب وقت أكبر من صفر")
                return
            seconds = max(10, int(round(hours * 3600 + minutes * 60)))
            cfg = load_config()
            cfg["interval_seconds"] = seconds
            self.config = cfg
            write_json(CONFIG, cfg)
            if not self.isVisible():
                self.schedule(seconds)
            self.interval_hint.setText("")
            self.settings_menu.close()

        def _apply_theme(self):
            is_light = self.theme == "light"
            bg = "#faf9f6" if is_light else "#000000"
            dock_bg = "#e7e5dc" if is_light else "#0b0c0d"
            fg = "#0f172a" if is_light else "#f5f7f8"
            muted = "#64748b" if is_light else "#5c656e"
            icon_fg = "#0f172a" if is_light else "#cbd5e1"
            accent = "#047857" if is_light else "#10b981"
            hover_bg = "rgba(15,23,42,0.10)" if is_light else "rgba(255,255,255,0.08)"
            border = "rgba(15,23,42,0.16)" if is_light else "rgba(255,255,255,0.08)"
            self.scroll.viewport().setStyleSheet(f"background-color: {bg}; border: none;")
            self.scroll_content.setStyleSheet(f"background-color: {bg};")
            self.card.setStyleSheet(f"QFrame#card {{ background: {bg}; border: 1px solid {border}; border-radius: 26px; }}")
            self.surah_name_label.setStyleSheet(f"font-size: 14px; font-weight: 600; color: {fg};")
            self.surah_pos_label.setStyleSheet(f"font-size: 12px; color: {muted};")
            self.overall_label.setStyleSheet(f"font-size: 12px; color: {muted};")
            self.arabic.setStyleSheet(f"font-family: 'Aref Ruqaa', 'Amiri', serif; font-size: 36px; color: {fg};")
            self.tafsir_frame.setStyleSheet(
                f"QFrame#tafsirCard {{ background: {'rgba(15,23,42,0.05)' if is_light else 'rgba(255,255,255,0.04)'}; border-radius: 16px; }}"
            )
            self.tafsir_text.setStyleSheet(f"font-size: 13.5px; color: {'#334155' if is_light else '#cbd5e1'}; background: transparent;")
            dock = self.findChild(QFrame, "dock")
            dock.setStyleSheet(
                f"QFrame#dock {{ background: {dock_bg}; border: 1px solid {border}; border-radius: 18px; }}"
                f"QFrame#dock QPushButton {{ color: {icon_fg}; background: transparent; border: 1px solid transparent; outline: none; border-radius: 12px; padding: 6px 10px; }}"
                f"QFrame#dock QPushButton::menu-indicator {{ image: none; width: 0px; height: 0px; }}"
                f"QFrame#dock QPushButton:hover {{ background: {hover_bg}; color: {fg}; }}"
                f"QFrame#dock QPushButton:focus, QFrame#dock QPushButton:pressed {{ outline: none; border-color: transparent; }}"
                f"QFrame#dock QPushButton#readBtn {{ background: #0e7a5a; color: #ffffff; font-weight: 500; padding: 8px 18px; }}"
                f"QFrame#dock QPushButton#readBtn:hover {{ background: #10b981; }}"
                f"QFrame#dock QPushButton#nextBtn {{ color: {accent}; font-size: 16px; min-width: 36px; }}"
                f"QFrame#dock QPushButton#tafsirBtn[active=\"true\"] {{ background: {'rgba(5,150,105,0.14)' if is_light else 'rgba(16,185,129,0.14)'}; color: {accent}; border: 1px solid {'rgba(5,150,105,0.35)' if is_light else 'rgba(16,185,129,0.30)'}; }}"
                f"QFrame#dock QPushButton#reciterBtn {{ background: {'#f8f7f3' if is_light else 'rgba(255,255,255,0.05)'}; border: 1px solid {'rgba(15,23,42,0.18)' if is_light else 'rgba(255,255,255,0.09)'}; color: {fg}; border-radius: 10px; padding: 6px 12px; }}"
                f"QFrame#dock QPushButton#playBtn {{ background: {'#ffffff' if is_light else 'rgba(255,255,255,0.08)'}; border: 1px solid {'rgba(15,23,42,0.18)' if is_light else 'rgba(255,255,255,0.12)'}; color: {fg}; border-radius: 19px; min-width: 38px; max-width: 38px; min-height: 38px; max-height: 38px; padding: 0; }}"
                f"QFrame#dock QPushButton#playBtn[playing=\"true\"] {{ background: #10b981; border-color: #10b981; color: #02140d; }}"
            )
            self.theme_btn.setText("☀" if is_light else "☾")
            self.theme_btn.setStyleSheet(f"font-size: 16px; min-width: 36px; color: {'#b45309' if is_light else '#a8b0b8'};")

            menu_bg = "#ffffff" if is_light else "#0d0f11"
            menu_fg = "#0f172a" if is_light else "#e5e7eb"
            menu_border = "rgba(15,23,42,0.18)" if is_light else "rgba(255,255,255,0.12)"
            sel_bg = "rgba(5,150,105,0.12)" if is_light else "rgba(16,185,129,0.16)"
            sel_fg = "#047857" if is_light else "#10b981"
            input_bg = "#f8fafc" if is_light else "#050607"
            input_fg = "#0f172a" if is_light else "#f5f7f8"
            hint_fg = "#64748b" if is_light else "#7c8791"

            menu_qss = (
                f"QMenu {{ background: {menu_bg}; color: {menu_fg}; border: 1px solid {menu_border}; "
                f"border-radius: 12px; padding: 6px; font-family: 'Alexandria', sans-serif; }}"
                f"QMenu::item {{ padding: 7px 16px; border-radius: 8px; }}"
                f"QMenu::item:selected {{ background: {sel_bg}; color: {sel_fg}; }}"
            )
            field_qss = (
                f"background: {input_bg}; color: {input_fg}; border: 1px solid {menu_border}; "
                f"border-radius: 8px; padding: 5px 6px; font-family: 'Alexandria', sans-serif; font-size: 12px;"
            )
            if hasattr(self, "reciter_menu"):
                self.reciter_menu.setStyleSheet(menu_qss)
            if hasattr(self, "reciter_search"):
                self.reciter_search.setStyleSheet(field_qss + " margin: 4px 6px;")
            if hasattr(self, "radio_menu"):
                self.radio_menu.setStyleSheet(menu_qss)
            if hasattr(self, "settings_menu"):
                self.settings_menu.setStyleSheet(menu_qss)
            if hasattr(self, "settings_container"):
                self.settings_container.setStyleSheet(f"background-color: {menu_bg}; border-radius: 10px;")
            if hasattr(self, "settings_title"):
                self.settings_title.setStyleSheet(f"font-size: 12px; color: {input_fg}; font-weight: 500;")
            if hasattr(self, "hours_input"):
                self.hours_input.setStyleSheet(field_qss)
            if hasattr(self, "minutes_input"):
                self.minutes_input.setStyleSheet(field_qss)
            if hasattr(self, "h_lbl"):
                self.h_lbl.setStyleSheet(f"font-size: 11px; color: {hint_fg};")
            if hasattr(self, "m_lbl"):
                self.m_lbl.setStyleSheet(f"font-size: 11px; color: {hint_fg};")
            if hasattr(self, "interval_hint"):
                self.interval_hint.setStyleSheet(f"font-size: 11px; color: {hint_fg};")

        def toggle_theme(self):
            self.theme = "light" if self.theme == "dark" else "dark"
            cfg = load_config()
            cfg["theme"] = self.theme
            self.config = cfg
            write_json(CONFIG, cfg)
            self._apply_theme()

        def persist(self, force=False):
            if not self.state_readable and not force:
                return
            self.state_readable = True
            write_json(STATE, self.progress.to_record(), backup=True)

        def center(self):
            self.adjustSize()
            screen = QGuiApplication.primaryScreen().availableGeometry()
            self.move(
                screen.x() + (screen.width() - self.width()) // 2,
                screen.y() + (screen.height() - self.height()) // 2,
            )

        def refresh(self):
            cfg = load_config()
            verse = verses[self.progress.number - 1]
            surah_total = surah_totals.get(verse["surah_number"], 1)
            self.surah_name_label.setText(verse["surah_name"])
            self.surah_pos_label.setText(f'{to_arabic_digits(verse["ayah"])} / {to_arabic_digits(surah_total)}')
            daily = self.progress.daily_count_today()
            target = cfg["daily_target"]
            streak = self.progress.current_streak()
            self.daily_label.setText(f"{daily} / {target}")
            self.streak_label.setText(f"{streak} أيام" if streak else "ابدأ اليوم")
            self.overall_label.setText(f"{self.progress.percent_read:.2f}%")
            self.progress_bar.setValue(self.progress.read_count)
            self.arabic.setText(f'{verse["arabic"]}  ﴿{to_arabic_digits(verse["ayah"])}﴾')
            self.tafsir_text.setText(verse.get("tafsir", ""))

            if daily >= target:
                self.milestone_label.setText(f"ما شاء الله — أكملت وردك اليومي ({target} آيات)")
                self.milestone_label.show()
            elif verse["ayah"] == surah_total:
                self.milestone_label.setText(f"آخر آية في {verse['surah_name']} — ما شاء الله")
                self.milestone_label.show()
            else:
                self.milestone_label.hide()
            self.center()

        def schedule(self, delay_seconds=None):
            interval = int(delay_seconds) if delay_seconds is not None else load_config()["interval_seconds"]
            self.timer.start(interval * 1000)

        def show_reminder(self):
            self.timer.stop()
            if self.isVisible():
                self.raise_()
                return
            self.progress.on_reminder(visible=self.isVisible())
            self.tafsir_open = False
            self.tafsir_frame.hide()
            self.tafsir_btn.setProperty("active", False)
            self.tafsir_btn.style().polish(self.tafsir_btn)
            self.refresh()
            self.prefetch_audio(number=self.progress.number)
            self.persist()
            self.radio_mini.hide()
            self.show()
            self.raise_()
            if sys.platform == "win32":
                try:
                    import ctypes
                    # HWND_TOPMOST=-1, SWP_NOSIZE|SWP_NOMOVE|SWP_NOACTIVATE
                    ctypes.windll.user32.SetWindowPos(int(self.winId()), -1, 0, 0, 0, 0, 0x0013)
                except Exception:
                    pass
            self._start_update_check()

        def closeEvent(self, event):
            # Only the Read or Snooze buttons may dismiss the reminder.
            event.ignore()

        def confirm_reading(self):
            self.stop_audio()
            self.progress.mark_read()
            self.persist(force=True)
            self.refresh()
            self.hide()
            if self.radio_active_id:
                self._position_mini_bar()
            self.schedule(load_config()["interval_seconds"])

        def read_and_next(self):
            self.stop_audio()
            self.progress.mark_read()
            self.progress.advance()
            self.persist(force=True)
            self.tafsir_open = False
            self.tafsir_frame.hide()
            self.tafsir_btn.setProperty("active", False)
            self.tafsir_btn.style().polish(self.tafsir_btn)
            self.refresh()
            self.prefetch_audio(number=self.progress.number)
            self.timer.stop()

        def snooze(self):
            self.stop_audio()
            self.hide()
            if self.radio_active_id:
                self._position_mini_bar()
            self.schedule(load_config()["snooze_seconds"])

        def copy_verse(self):
            verse = verses[self.progress.number - 1]
            text = f'{verse["arabic"]} ({verse["surah_name"]}: {verse["ayah"]})'
            QApplication.clipboard().setText(text)
            self.copy_btn.setText("✓")
            QTimer.singleShot(1500, lambda: self.copy_btn.setText("⧉"))

        def toggle_tafsir(self):
            self.tafsir_open = not self.tafsir_open
            self.tafsir_frame.setVisible(self.tafsir_open)
            self.tafsir_btn.setProperty("active", self.tafsir_open)
            self.tafsir_btn.style().polish(self.tafsir_btn)
            self.center()

        def _on_reciter_menu_show(self):
            self.reciter_search.clear()
            self._filter_reciters("")
            self.activateWindow()
            self.reciter_menu.activateWindow()
            self.reciter_menu.setActiveAction(self.reciter_search_action)
            QTimer.singleShot(0, lambda: self.reciter_search.setFocus(Qt.FocusReason.PopupFocusReason))

        def _filter_reciters(self, query):
            q = normalize_ar(query)
            for action, norm_name in self.reciter_actions:
                action.setVisible((not q) or (q in norm_name))

        def select_reciter(self, code, label_text):
            self.selected_reciter = code
            self.reciter_btn.setText(f"▾  {label_text}")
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
                    with urllib.request.urlopen(req, timeout=15, context=_ssl_context()) as resp:
                        tmp.write_bytes(resp.read())
                    if not cache_path.exists():
                        tmp.replace(cache_path)
                    else:
                        tmp.unlink(missing_ok=True)
                except Exception:
                    pass

            threading.Thread(target=download, daemon=True).start()

        def stop_audio(self):
            self.audio_token += 1
            self.playing = False
            self._afplay_timer.stop()
            if self._afplay_proc is not None:
                try:
                    self._afplay_proc.terminate()
                except OSError:
                    pass
                self._afplay_proc = None
            self.player.stop()
            self.play_btn.setText("▶")
            self.play_btn.setProperty("playing", False)
            self.play_btn.style().polish(self.play_btn)

        def _check_afplay(self):
            if self._afplay_proc is not None and self._afplay_proc.poll() is not None:
                self._afplay_proc = None
                self._afplay_timer.stop()
                self.stop_audio()

        def _build_radio_menu(self):
            menu = QMenu(self.radio_btn)
            note = menu.addAction("إذاعة القرآن الكريم · تحتاج إنترنت")
            note.setEnabled(False)
            self.radio_stop_action = menu.addAction("■ إيقاف الإذاعة")
            self.radio_stop_action.triggered.connect(self.stop_radio)
            self.radio_stop_action.setVisible(False)
            menu.addSeparator()
            for sid, slabel, surl in RADIO_STATIONS:
                act = menu.addAction(slabel)
                act.triggered.connect(lambda _c=False, i=sid, l=slabel, u=surl: self.start_radio(i, l, u))
            self.radio_menu = menu
            self.radio_menu.aboutToShow.connect(self._check_radio_internet)
            self.radio_btn.setMenu(menu)
            self._build_radio_mini_bar()

        def _check_radio_internet(self):
            self.radio_stop_action.setVisible(bool(self.radio_active_id))
            if not self.radio_active_id:
                self.radio_btn.setStyleSheet("")

            def worker():
                if not has_internet():
                    self.bridge.radio_offline.emit()

            threading.Thread(target=worker, daemon=True).start()

        def _show_radio_offline_modal(self):
            self.radio_menu.close()
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Icon.Warning)
            box.setWindowTitle("إذاعة القرآن الكريم")
            box.setText("يجب الاتصال بالإنترنت أولاً")
            box.setInformativeText("إذاعة القرآن الكريم تحتاج اتصالاً بالإنترنت للتشغيل.")
            box.setStandardButtons(QMessageBox.StandardButton.Ok)
            box.exec()

        def _build_radio_mini_bar(self):
            parent_win = self

            class DraggableMini(QWidget):
                def __init__(self):
                    super().__init__()
                    self._drag_offset = None
                    self._drag_start = None
                    self._dragged = False

                def mousePressEvent(self, event):
                    if event.button() == Qt.MouseButton.LeftButton:
                        self._drag_start = event.globalPosition().toPoint()
                        self._drag_offset = self._drag_start - self.frameGeometry().topLeft()
                        self._dragged = False

                def mouseMoveEvent(self, event):
                    if self._drag_offset is not None:
                        cur = event.globalPosition().toPoint()
                        if (cur - self._drag_start).manhattanLength() > 5:
                            self._dragged = True
                        if self._dragged:
                            self.move(cur - self._drag_offset)
                            parent_win.radio_mini_positioned = True

                def mouseReleaseEvent(self, event):
                    was_dragged = self._dragged
                    self._drag_offset = None
                    if not was_dragged and parent_win.radio_collapsed:
                        parent_win._set_radio_collapsed(False)

            mini = DraggableMini()
            mini.setWindowFlags(
                Qt.WindowType.FramelessWindowHint
                | Qt.WindowType.WindowStaysOnTopHint
                | Qt.WindowType.Tool
                | Qt.WindowType.WindowDoesNotAcceptFocus
            )
            mini.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
            mini.setStyleSheet(
                "QWidget { background: #0b0c0d; border: 1px solid rgba(16,185,129,0.5); border-radius: 19px; "
                "color: #f5f7f8; font-family: 'Alexandria', 'Segoe UI', sans-serif; font-size: 11.5px; }"
                "QPushButton { background: rgba(255,255,255,0.08); border: none; border-radius: 11px; padding: 3px 7px; color: #f5f7f8; min-width: 22px; min-height: 22px; }"
                "QPushButton:hover { background: rgba(16,185,129,0.28); }"
                "QPushButton#miniStop { background: rgba(239,68,68,0.24); color: #fca5a5; font-weight: 600; }"
                "QPushButton#miniStop:hover { background: rgba(239,68,68,0.40); }"
            )
            lay = QHBoxLayout(mini)
            lay.setContentsMargins(7, 5, 7, 5)
            lay.setSpacing(4)

            self.mini_bubble_lbl = QLabel("◉")
            self.mini_bubble_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.mini_bubble_lbl.setFixedSize(52, 52)
            self.mini_bubble_lbl.setStyleSheet(
                "background: #0b0c0d; border: 1.5px solid #10b981; border-radius: 26px; "
                "color: #10b981; font-size: 22px; padding: 0;"
            )
            self.mini_bubble_lbl.setCursor(QCursor(Qt.CursorShape.OpenHandCursor))
            self.mini_bubble_lbl.hide()

            self.mini_controls = QWidget()
            self.mini_controls.setStyleSheet("border: none; background: transparent;")
            ctrl_lay = QHBoxLayout(self.mini_controls)
            ctrl_lay.setContentsMargins(0, 0, 0, 0)
            ctrl_lay.setSpacing(4)

            stop_b = QPushButton("■")
            stop_b.setObjectName("miniStop")
            stop_b.setToolTip("إيقاف الإذاعة")
            stop_b.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
            stop_b.clicked.connect(self.stop_radio)

            self.mini_toggle_btn = QPushButton("❚❚")
            self.mini_toggle_btn.setToolTip("إيقاف مؤقت / تشغيل")
            self.mini_toggle_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
            self.mini_toggle_btn.clicked.connect(self.toggle_radio_pause)

            self.mini_label = QLabel("الإذاعة")
            self.mini_label.setStyleSheet("border: none; padding: 0 4px;")

            collapse_b = QPushButton("—")
            collapse_b.setToolTip("تصغير ككورة")
            collapse_b.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
            collapse_b.clicked.connect(lambda: self._set_radio_collapsed(True))

            open_b = QPushButton("الآية")
            open_b.setToolTip("فتح نافذة الآية")
            open_b.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
            open_b.clicked.connect(self.show_reminder)

            ctrl_lay.addWidget(stop_b)
            ctrl_lay.addWidget(self.mini_toggle_btn)
            ctrl_lay.addWidget(self.mini_label)
            ctrl_lay.addWidget(collapse_b)
            ctrl_lay.addWidget(open_b)

            lay.addWidget(self.mini_bubble_lbl)
            lay.addWidget(self.mini_controls)
            self.radio_mini = mini
            self.radio_paused = False
            self.radio_collapsed = True
            self.radio_mini_positioned = False

        def _set_radio_collapsed(self, collapsed):
            prev_w = self.radio_mini.width()
            prev_right = self.radio_mini.x() + prev_w if self.radio_mini_positioned and prev_w > 0 else None
            prev_y = self.radio_mini.y() if self.radio_mini_positioned else None
            self.radio_collapsed = collapsed
            self.mini_controls.setVisible(not collapsed)
            self.mini_bubble_lbl.setVisible(collapsed)
            if collapsed:
                self.radio_mini.setStyleSheet("QWidget { background: transparent; border: none; }")
                self.radio_mini.layout().setContentsMargins(0, 0, 0, 0)
            else:
                self.radio_mini.setStyleSheet(
                    "QWidget { background: #0b0c0d; border: 1px solid rgba(16,185,129,0.5); border-radius: 19px; "
                    "color: #f5f7f8; font-family: 'Alexandria', 'Segoe UI', sans-serif; font-size: 11.5px; }"
                    "QPushButton { background: rgba(255,255,255,0.08); border: none; border-radius: 11px; padding: 3px 7px; color: #f5f7f8; min-width: 22px; min-height: 22px; }"
                    "QPushButton:hover { background: rgba(16,185,129,0.28); }"
                    "QPushButton#miniStop { background: rgba(239,68,68,0.24); color: #fca5a5; font-weight: 600; }"
                    "QPushButton#miniStop:hover { background: rgba(239,68,68,0.40); }"
                )
                self.radio_mini.layout().setContentsMargins(7, 5, 7, 5)
            self.radio_mini.adjustSize()
            new_w = self.radio_mini.width() or (52 if collapsed else self.radio_mini.sizeHint().width())
            new_h = self.radio_mini.height() or (52 if collapsed else self.radio_mini.sizeHint().height())
            if prev_right is None or prev_y is None:
                screen = QGuiApplication.primaryScreen().availableGeometry()
                # Bottom-right corner, lifted slightly above the bottom edge (matches Linux)
                raw_x = screen.x() + screen.width() - new_w - 16
                raw_y = screen.y() + screen.height() - new_h - 120
            else:
                from PySide6.QtCore import QPoint
                # Keep RIGHT edge anchored to the exact bubble/bar spot on whichever monitor it sits on
                raw_x = prev_right - new_w
                raw_y = prev_y
                target_screen = QGuiApplication.screenAt(QPoint(int(prev_right - 1), int(prev_y + 1)))
                screen = (target_screen or QGuiApplication.primaryScreen()).availableGeometry()
            x = max(screen.x() + 12, min(raw_x, screen.x() + screen.width() - new_w - 16))
            y = max(screen.y() + 12, min(raw_y, screen.y() + screen.height() - new_h - 16))
            self.radio_mini.move(int(x), int(y))

        def _position_mini_bar(self):
            screen = QGuiApplication.primaryScreen().availableGeometry()
            if not self.radio_mini_positioned:
                self._set_radio_collapsed(self.radio_collapsed)
                w = self.radio_mini.width() or 52
                h = self.radio_mini.height() or 52
                self.radio_mini.move(
                    int(screen.x() + screen.width() - w - 16),
                    int(screen.y() + screen.height() - h - 120),
                )
                self.radio_mini_positioned = True
            else:
                self._set_radio_collapsed(self.radio_collapsed)
            self.radio_mini.show()
            self.radio_mini.raise_()
            if sys.platform == "win32":
                try:
                    import ctypes
                    # HWND_TOPMOST=-1, SWP_NOSIZE|SWP_NOMOVE|SWP_NOACTIVATE
                    ctypes.windll.user32.SetWindowPos(int(self.radio_mini.winId()), -1, 0, 0, 0, 0, 0x0013)
                except Exception:
                    pass

        def toggle_radio_pause(self):
            if not self.radio_active_id:
                return
            if self.radio_paused:
                self.radio_paused = False
                self.radio_player.play()
                self.mini_toggle_btn.setText("❚❚")
            else:
                self.radio_paused = True
                self.radio_player.pause()
                self.mini_toggle_btn.setText("▶")

        def start_radio(self, station_id, label_text, url):
            self.stop_audio()
            self.radio_active_id = station_id
            self.radio_active_url = url
            self.radio_paused = False
            self.radio_player.setSource(QUrl(url))
            self.radio_player.play()
            self.radio_stop_action.setVisible(True)
            short_name = label_text.replace("قرآن متواصل — ", "").replace("إذاعة ", "")
            self.mini_label.setText(short_name)
            self.mini_toggle_btn.setText("❚❚")
            self.radio_btn.setStyleSheet("font-size: 16px; min-width: 36px; color: #10b981;")
            self.radio_btn.setToolTip(f"شغّال: {label_text}")

        def stop_radio(self):
            self.radio_active_id = None
            self.radio_active_url = None
            self._radio_reconnect_pending = False
            self.radio_paused = False
            self.radio_player.stop()
            self.radio_stop_action.setVisible(False)
            self.radio_mini.hide()
            self.radio_btn.setStyleSheet("")
            self.radio_btn.setToolTip("إذاعة القرآن الكريم (تحتاج إنترنت)")

        def _on_radio_media_status(self, status):
            if status in (
                QMediaPlayer.MediaStatus.EndOfMedia,
                QMediaPlayer.MediaStatus.InvalidMedia,
            ):
                self._on_radio_error(f"mediaStatus={status!r}")

        def _on_radio_error(self, *args):
            if not self.radio_active_id or not self.radio_active_url:
                return
            if self._radio_reconnect_pending:
                return
            self._radio_reconnect_pending = True
            try:
                log_path = STATE.with_name("audio.log")
                log_path.parent.mkdir(parents=True, exist_ok=True)
                with open(log_path, "a", encoding="utf-8") as lf:
                    lf.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} radio={self.radio_active_id} err={args!r}\n")
            except OSError:
                pass

            def reconnect():
                self._radio_reconnect_pending = False
                if self.radio_active_id and self.radio_active_url and not self.radio_paused:
                    self.radio_player.stop()
                    self.radio_player.setSource(QUrl(self.radio_active_url))
                    self.radio_player.play()

            QTimer.singleShot(3000, reconnect)

        def toggle_audio(self):
            if self.playing:
                self.stop_audio()
                return
            if self.radio_active_id:
                self.stop_radio()
            reciter = self.selected_reciter or "ar.minshawi"
            number = self.progress.number
            cache_path = AUDIO_CACHE / reciter / f"{number}.mp3"
            self.playing = True
            self.audio_token += 1
            token = self.audio_token
            self.play_btn.setText("…")

            def fetch():
                try:
                    if not cache_path.exists():
                        cache_path.parent.mkdir(parents=True, exist_ok=True)
                        url = build_audio_url(reciter, verses[number - 1])
                        tmp = cache_path.with_suffix(".tmp")
                        req = urllib.request.Request(url, headers={"User-Agent": "jisr-quran-reminder/1.0"})
                        with urllib.request.urlopen(req, timeout=15, context=_ssl_context()) as resp:
                            tmp.write_bytes(resp.read())
                        tmp.replace(cache_path)
                    self.bridge.ready.emit(token, str(cache_path))
                except Exception as exc:
                    try:
                        log_path = STATE.with_name("audio.log")
                        log_path.parent.mkdir(parents=True, exist_ok=True)
                        with open(log_path, "a", encoding="utf-8") as lf:
                            lf.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} reciter={reciter} ayah={number} err={exc!r}\n")
                    except OSError:
                        pass
                    self.bridge.failed.emit(token)

            threading.Thread(target=fetch, daemon=True).start()

        def _start_playback(self, token, path_str):
            if token != self.audio_token or not self.playing:
                return
            if sys.platform == "darwin" and os.path.exists("/usr/bin/afplay"):
                try:
                    self._afplay_proc = subprocess.Popen(
                        ["/usr/bin/afplay", path_str],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                    self._afplay_timer.start()
                except Exception as exc:
                    try:
                        with open(STATE.with_name("audio.log"), "a", encoding="utf-8") as lf:
                            lf.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} afplay err={exc!r}\n")
                    except OSError:
                        pass
                    self.stop_audio()
                    return
            else:
                self.player.setSource(QUrl.fromLocalFile(path_str))
                self.player.play()
            self.play_btn.setText("❚❚")
            self.play_btn.setProperty("playing", True)
            self.play_btn.style().polish(self.play_btn)

        def _on_audio_failed(self, token):
            if token == self.audio_token:
                self.stop_audio()

        def _on_media_status(self, status):
            if status == QMediaPlayer.MediaStatus.EndOfMedia:
                self.stop_audio()

    win = ReminderWindow()  # noqa: F841
    QLocalServer.removeServer(ipc_name)
    ipc_server = QLocalServer()

    def _on_ipc_connection():
        client = ipc_server.nextPendingConnection()
        if client is not None:
            client.readAll()
            client.close()
        win.show_reminder()

    ipc_server.newConnection.connect(_on_ipc_connection)
    ipc_server.listen(ipc_name)
    sys.exit(app.exec())


if __name__ == "__main__":
    run_qt()
