"""المواد والمدرّسين: محفوظين بقاعدة البيانات (جدول subjects) وبيتعدّلوا من البوت عن طريق صاحب البوت.

كل الملفات التانية بتسأل هون: شو المواد؟ مين أدمن هالمادة؟ هالشخص أدمن؟
في نسخة بالذاكرة (cache) بتتحدّث بعد كل تعديل، لحتى ما نقرا القاعدة مع كل رسالة.
"""

from __future__ import annotations

import secrets
from contextlib import closing

from telegram.ext import filters

from config import TITLE_F, TITLE_M, is_owner
from database import db, execute, now, q_all, q_one

_cache: dict[str, dict] | None = None


def reload() -> None:
    global _cache
    rows = q_all("SELECT * FROM subjects ORDER BY CAST(SUBSTR(key, 2) AS INTEGER)")
    _cache = {r["key"]: dict(r) for r in rows}


def all_subjects() -> dict[str, dict]:
    if _cache is None:
        reload()
    return _cache  # type: ignore[return-value]


def get_subject(key: str) -> dict | None:
    return all_subjects().get(key)


def subject_name(key: str) -> str:
    s = get_subject(key)
    return s["name"] if s else "مادة محذوفة"


def teacher_title(key: str) -> str:
    """مثلاً: الآنسة سمارا / الأستاذ أحمد"""
    s = get_subject(key)
    if not s:
        return "المدرّس"
    return f"{s['title']} {s['teacher']}".strip()


def admin_of(key: str) -> int | None:
    s = get_subject(key)
    return s["admin_id"] if s else None


def admin_subjects(user_id: int) -> list[str]:
    return [k for k, s in all_subjects().items() if s["admin_id"] == user_id]


def is_admin(user_id: int) -> bool:
    return bool(admin_subjects(user_id))


def registrable() -> dict[str, dict]:
    """المواد يلي الطالب بيقدر يسجّل فيها: التسجيل مفتوح وإلها مدرّس."""
    return {k: s for k, s in all_subjects().items() if s["open"] and s["admin_id"]}


# ---------------------------------------------------------------- مذكّر أو مؤنّث بنصوص المدرّس
def male_subject(key: str) -> bool:
    s = get_subject(key)
    return bool(s and s["title"] == TITLE_M)


def male_admin(user_id: int) -> bool:
    subs = admin_subjects(user_id)
    return bool(subs) and male_subject(subs[0])


def gs(key: str, fem: str, masc: str) -> str:
    """نص حسب مدرّس المادة (الآنسة ← fem، الأستاذ ← masc)."""
    return masc if male_subject(key) else fem


def gu(user_id: int, fem: str, masc: str) -> str:
    """نص حسب المدرّس نفسه."""
    return masc if male_admin(user_id) else fem


# ---------------------------------------------------------------- التعديل (لصاحب البوت)
def next_key() -> str:
    row = q_one("SELECT MAX(CAST(SUBSTR(key, 2) AS INTEGER)) m FROM subjects")
    return f"s{(row['m'] or 0) + 1}"


def add_subject(name: str, teacher: str, title: str) -> str:
    key = next_key()
    execute(
        "INSERT INTO subjects(key, name, teacher, title, admin_id, open, created_at) VALUES (?, ?, ?, ?, NULL, 1, ?)",
        (key, name, teacher, title if title in (TITLE_F, TITLE_M) else TITLE_F, now()),
    )
    reload()
    return key


def update_subject(key: str, **fields) -> None:
    allowed = {"name", "teacher", "title", "admin_id", "open", "invite_token", "delete_after", "watermark"}
    cols = [c for c in fields if c in allowed]
    if not cols:
        return
    execute(
        f"UPDATE subjects SET {', '.join(c + ' = ?' for c in cols)} WHERE key = ?",
        (*[fields[c] for c in cols], key),
    )
    reload()


def subject_counts(key: str) -> dict:
    return {
        "students": q_one("SELECT COUNT(*) c FROM requests WHERE subject = ? AND status = 'approved'", (key,))["c"],
        "requests": q_one("SELECT COUNT(*) c FROM requests WHERE subject = ?", (key,))["c"],
        "attempts": q_one(
            "SELECT COUNT(*) c FROM attempts a JOIN requests r ON r.id = a.request_id WHERE r.subject = ?", (key,))["c"],
        "exams": q_one("SELECT COUNT(*) c FROM files WHERE subject = ? AND kind = 'exam'", (key,))["c"],
        "solutions": q_one("SELECT COUNT(*) c FROM files WHERE subject = ? AND kind = 'solution'", (key,))["c"],
    }


def delete_subject(key: str) -> list[str]:
    """بيحذف المادة وكل شي إلها (طلبات، محاولات، ملفات) بخطوة وحدة.
    بيرجع file_id تبع ملفاتها لحتى ينمسحوا من الديسك."""
    with closing(db()) as conn, conn:
        file_ids = [r["file_id"] for r in conn.execute("SELECT file_id FROM files WHERE subject = ?", (key,))]
        conn.execute("DELETE FROM attempts WHERE request_id IN (SELECT id FROM requests WHERE subject = ?)", (key,))
        conn.execute("DELETE FROM requests WHERE subject = ?", (key,))
        conn.execute("DELETE FROM files WHERE subject = ?", (key,))
        conn.execute("DELETE FROM subjects WHERE key = ?", (key,))
    reload()
    return file_ids


def new_invite(key: str) -> str:
    """رابط دعوة جديد للمادة (القديم بيبطل)."""
    token = secrets.token_urlsafe(12)
    update_subject(key, invite_token=token)
    return token


def use_invite(token: str, user_id: int) -> tuple[str | None, int | None]:
    """بيعيّن صاحب الرابط أدمن للمادة. بيرجع (المادة، الأدمن القديم) أو (None, None) إذا الرابط مو صالح."""
    if not token:
        return None, None
    for key, s in all_subjects().items():
        if s["invite_token"] and secrets.compare_digest(s["invite_token"], token):
            old = s["admin_id"]
            update_subject(key, admin_id=user_id, invite_token=None)
            return key, old
    return None, None


# ---------------------------------------------------------------- فلاتر تلغرام (بتتحدّث لحالها لما تتغيّر المواد)
class _AdminFilter(filters.MessageFilter):
    def filter(self, message) -> bool:
        return bool(message.from_user) and is_admin(message.from_user.id)


class _StatsFilter(filters.MessageFilter):
    def filter(self, message) -> bool:
        return bool(message.from_user) and (is_admin(message.from_user.id) or is_owner(message.from_user.id))


class _OwnerFilter(filters.MessageFilter):
    def filter(self, message) -> bool:
        return bool(message.from_user) and is_owner(message.from_user.id)


ADMINS = _AdminFilter(name="admins")
STATS_VIEWERS = _StatsFilter(name="stats_viewers")
OWNER = _OwnerFilter(name="owner")
