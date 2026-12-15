"""الإعدادات: بتنقرا كلها من الـ Environment.

مطلوبة:
  BOT_TOKEN            توكن البوت من @BotFather

مهمة (بدونها ما في إدارة مواد):
  OWNER_ID             الـ ID الرقمي تبعك كصاحب البوت (من @userinfobot):
                       بتضيف مواد وبتعيّن مدرّسين من زر «⚙️ إدارة المواد»، وبتشوف إحصائيات كل المواد

اختيارية:
  DB_PATH              مكان قاعدة البيانات (exam_bot.db — على Render: /var/data/exam_bot.db)
  TIMEZONE             توقيت الأوقات يلي بتنحفظ وبتنعرض (افتراضياً Asia/Damascus)

لأول تشغيل بس (لما قاعدة البيانات ما فيها مواد): بتنضاف هالمواد تلقائياً.
بعدها المواد بتنحفظ بقاعدة البيانات وبتتعدّل من البوت، وهالمتغيرات ما عاد إلها تأثير.
  SUBJECT_1_NAME / SUBJECT_1_TEACHER / SUBJECT_1_ADMIN_ID
  SUBJECT_2_NAME / SUBJECT_2_TEACHER / SUBJECT_2_ADMIN_ID
"""

from __future__ import annotations

import logging
import os
import sys
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s: %(message)s", level=logging.INFO)
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("exam_bot")


def env_required(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        sys.exit(f"⚠️ المتغير {name} مو موجود بالـ Environment. ضيفه وأعد التشغيل.")
    return value


def env_int_optional(name: str) -> int:
    value = os.getenv(name, "").strip()
    if not value:
        return 0
    if not value.lstrip("-").isdigit():
        sys.exit(f"⚠️ المتغير {name} لازم يكون رقم (الـ ID الرقمي من @userinfobot)، مو '{value}'.")
    return int(value)


BOT_TOKEN = env_required("BOT_TOKEN")
DB_PATH = os.getenv("DB_PATH", "exam_bot.db").strip() or "exam_bot.db"
STATE_PATH = os.path.join(os.path.dirname(os.path.abspath(DB_PATH)), "bot_state.pickle")

OWNER_ID = env_int_optional("OWNER_ID")
if not OWNER_ID:
    log.warning("OWNER_ID مو محدد: ما حدا رح يقدر يضيف مواد أو يعيّن مدرّسين من البوت.")

try:
    TZ = ZoneInfo(os.getenv("TIMEZONE", "").strip() or "Asia/Damascus")
except ZoneInfoNotFoundError:
    sys.exit("⚠️ قيمة TIMEZONE مو صحيحة. مثال صحيح: Asia/Damascus")

# المواد الأولية (لأول تشغيل بس)
SEED_DEFAULTS = [("التحليل الكلي", "سمارا"), ("الرياضيات الاقتصادية", "زينب")]
SEED_SUBJECTS: list[dict] = []
for i, (default_name, default_teacher) in enumerate(SEED_DEFAULTS, start=1):
    SEED_SUBJECTS.append({
        "key": f"s{i}",
        "name": os.getenv(f"SUBJECT_{i}_NAME", "").strip() or default_name,
        "teacher": os.getenv(f"SUBJECT_{i}_TEACHER", "").strip() or default_teacher,
        "admin": env_int_optional(f"SUBJECT_{i}_ADMIN_ID") or None,
    })

TITLE_F, TITLE_M = "الآنسة", "الأستاذ"

REQ_LABELS = {
    "pending": "⏳ بانتظار موافقة المدرّس",
    "rejected": "❌ مرفوض",
    "approved": "✅ مقبول",
    "revoked": "🚫 موقوف",
}
# حالات الاختبار عند الطالب: بدون محاولة ▫️ | exam_sent 📝 | waiting ⏳ (خلص وبينطر الحلول) | done ✅
ATT_ICONS = {None: "▫️", "exam_sent": "📝", "waiting": "⏳", "done": "✅"}
PAGE_STUDENT = 20  # عدد الاختبارات بكل صفحة عند الطالب
PAGE_ADMIN = 25  # عدد الأرقام بكل صفحة عند المدرّس


def is_owner(user_id: int) -> bool:
    return bool(OWNER_ID) and user_id == OWNER_ID
