# Quran Reminder — آية من القرآن

تذكير قرآني هادئ على سطح المكتب بثيم أسود غامق مريح للعين، يعمل أوفلاين بالكامل (القرآن كامل + التفسير الميسّر) وبدون أخذ `focus` من الكيبورد.

![Quran Reminder Preview](preview.png)

### بيعمل إيه؟
- يعرض **10 آيات يومياً** موزّعة تلقائياً على **8 ساعات** (كل 48 دقيقة بعد الضغط على **قرأت**).
- يحفظ تقدمك، **الهدف اليومي**، **Streak** الأيام، وتقدم السورة ونسبة الختمة.
- خط **الرقعة (`Aref Ruqaa`)** للآيات وخط **`Alexandria`** للواجهة.
- **تأجيل 10 دقائق**، **آية كمان** للانتقال الفوري، وزر **نسخ الآية**.
- **أفهم (التفسير الميسّر)** مخفي افتراضياً وبيتفتح بأيقونة كتاب واحدة.
- **الاستماع للآية** مع قائمة قراء (الافتراضي: **المنشاوي**) وحفظ أوفلاين للآيات التي تم تشغيلها.

---

## التشغيل

### Linux
```bash
git clone https://github.com/mohamedmagdy233/quran-reminder.git
cd quran-reminder
python3 install.py
```

### Windows
```powershell
git clone https://github.com/mohamedmagdy233/quran-reminder.git
cd quran-reminder
powershell -ExecutionPolicy Bypass -File platforms\windows\install.ps1
```

### macOS
```bash
git clone https://github.com/mohamedmagdy233/quran-reminder.git
cd quran-reminder
sh platforms/macos/install.sh
```

> `install.py` يكتشف نظام التشغيل تلقائياً ويشغّل النسخة المناسبة (`GTK 3 + systemd` على Linux، و`PySide6` مع autostart على Windows وmacOS).
