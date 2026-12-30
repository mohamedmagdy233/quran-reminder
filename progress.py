"""Persistent sequential reading with daily goal, streak, and preserved history."""
from dataclasses import dataclass
from datetime import date, timedelta

TOTAL_AYAHS = 6236


def _safe_int(value, default=0):
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return default


def today_iso():
    return date.today().isoformat()


@dataclass
class ReadingProgress:
    number: int = 1
    ayah_read: bool = False
    tafsir_read: bool = False
    tafsir_completed: int = 0
    daily_date: str = ""
    daily_count: int = 0
    streak: int = 0
    last_read_date: str = ""

    @classmethod
    def from_record(cls, record):
        # The old shuffled app did not collect reading confirmations.
        if record.get("schema_version") not in (2, 3, 4):
            return cls()
        number = record["number"]
        ayah_read = record["ayah_read"]
        tafsir_read = record["tafsir_read"]
        if type(number) is not int or not 1 <= number <= TOTAL_AYAHS:
            raise ValueError("Invalid ayah number in reading progress")
        if type(ayah_read) is not bool or type(tafsir_read) is not bool:
            raise ValueError("Reading confirmations must be boolean")
        tafsir_completed = number - 1 if record["schema_version"] == 2 else record["tafsir_completed"]
        if type(tafsir_completed) is not int or not 0 <= tafsir_completed <= number - 1:
            raise ValueError("Invalid historical tafsir count")
        daily_date = str(record.get("daily_date", "") or "")
        daily_count = _safe_int(record.get("daily_count", 0))
        streak = _safe_int(record.get("streak", 0))
        last_read_date = str(record.get("last_read_date", "") or "")
        return cls(
            number=number,
            ayah_read=ayah_read,
            tafsir_read=tafsir_read,
            tafsir_completed=tafsir_completed,
            daily_date=daily_date,
            daily_count=max(0, daily_count),
            streak=max(0, streak),
            last_read_date=last_read_date,
        )

    def to_record(self):
        return {
            "schema_version": 4,
            "number": self.number,
            "ayah_read": self.ayah_read,
            "tafsir_read": self.tafsir_read,
            "tafsir_completed": self.tafsir_completed,
            "daily_date": self.daily_date,
            "daily_count": self.daily_count,
            "streak": self.streak,
            "last_read_date": self.last_read_date,
        }

    def daily_count_today(self, today=None):
        today = today or today_iso()
        return self.daily_count if self.daily_date == today else 0

    def current_streak(self, today=None):
        today = today or today_iso()
        if not self.last_read_date:
            return 0
        try:
            last = date.fromisoformat(self.last_read_date)
            cur = date.fromisoformat(today)
        except ValueError:
            return 0
        delta = (cur - last).days
        if delta < 0 or delta > 1:
            return 0
        return self.streak

    def mark_read(self, today=None):
        today = today or today_iso()
        already_read = self.ayah_read
        self.ayah_read = True
        if already_read:
            return
        if self.daily_date == today:
            self.daily_count += 1
        else:
            self.daily_date = today
            self.daily_count = 1
        if self.last_read_date != today:
            yesterday = (date.fromisoformat(today) - timedelta(days=1)).isoformat()
            if self.last_read_date == yesterday:
                self.streak += 1
            else:
                self.streak = 1
            self.last_read_date = today

    @property
    def ready(self):
        return self.ayah_read

    @property
    def read_count(self):
        return self.number - 1 + int(self.ayah_read)

    @property
    def tafsir_count(self):
        return self.tafsir_completed + int(self.tafsir_read)

    @property
    def complete_count(self):
        return self.number - 1 + int(self.ready)

    @property
    def percent_read(self):
        return self.read_count / TOTAL_AYAHS * 100

    @property
    def finished(self):
        return self.number == TOTAL_AYAHS and self.ready

    def advance(self):
        if not self.ready or self.number == TOTAL_AYAHS:
            return False
        self.number += 1
        self.tafsir_completed += int(self.tafsir_read)
        self.ayah_read = False
        self.tafsir_read = False
        return True

    def on_reminder(self, visible):
        # A visible verse never changes or closes on a timer.
        if not visible:
            self.advance()
        return self.number
