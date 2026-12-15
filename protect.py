"""حماية الملفات يلي بتوصل للطالب:
  1. علامة مائية باسم الطالب ورقم بطاقته والـ ID تبعه على كل صفحة (بتتكرر مايلة على كامل الصفحة).
  2. الصور بتوصل مغطّاة (spoiler): الطالب بيضغط عليها ليشوفها.
  3. الحذف التلقائي: كل رسالة بتنبعت بتنحذف بعد المدة يلي حددها المدرّس للمادة (من الإحصائيات).

الصفحات الأصلية (بدون علامة) بتنحفظ على الديسك جنب قاعدة البيانات (مجلد pages)،
والنسخة يلي عليها علامة كل طالب بتنحفظ بتلغرام (file_id) لحتى إذا رجع فتح الملف ما ننعيد الشغل.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import shutil
import time

import pymupdf
from telegram import InputMediaPhoto

from config import DB_PATH, log
from database import execute, q_all, q_one
from pdf_images import PdfError, pdf_to_jpegs
from subjects import get_subject

PAGES_DIR = os.path.join(os.path.dirname(os.path.abspath(DB_PATH)), "pages")
MAX_DELETE_MIN = 47 * 60   # تلغرام بيسمح للبوت يحذف رسائله خلال 48 ساعة بس
DELETE_CHOICES = [0, 30, 60, 180, 360, 720, 1440, MAX_DELETE_MIN]
WATERMARK_TYPES = ("pdf", "album", "photo")


def delete_label(minutes: int) -> str:
    if not minutes:
        return "بدون حذف"
    if minutes < 60:
        return f"{minutes} دقيقة"
    hours = minutes // 60
    if hours in (1, 2):
        return {1: "ساعة", 2: "ساعتين"}[hours]
    return f"{hours} ساعات" if hours <= 10 else f"{hours} ساعة"


# ---------------------------------------------------------------- الصفحات الأصلية (على الديسك)
def _key(file_id: str) -> str:
    return hashlib.sha1(file_id.encode()).hexdigest()[:24]


def save_pages(file_id: str, images: list[bytes]) -> None:
    folder = os.path.join(PAGES_DIR, _key(file_id))
    tmp = folder + ".tmp"
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp, exist_ok=True)
    for i, img in enumerate(images, start=1):
        with open(os.path.join(tmp, f"{i:04d}.jpg"), "wb") as fh:
            fh.write(img)
    shutil.rmtree(folder, ignore_errors=True)
    os.replace(tmp, folder)


def load_pages(file_id: str) -> list[bytes] | None:
    folder = os.path.join(PAGES_DIR, _key(file_id))
    if not os.path.isdir(folder):
        return None
    names = sorted(n for n in os.listdir(folder) if n.endswith(".jpg"))
    if not names:
        return None
    pages = []
    for n in names:
        with open(os.path.join(folder, n), "rb") as fh:
            pages.append(fh.read())
    return pages


def forget_file(file_id: str | None) -> None:
    """لما المدرّس يبدّل ملف: منمسح صفحاته والنسخ يلي عليها علامات الطلاب."""
    if not file_id:
        return
    shutil.rmtree(os.path.join(PAGES_DIR, _key(file_id)), ignore_errors=True)
    execute("DELETE FROM wm_cache WHERE src = ?", (file_id,))


async def _download(bot, file_id: str) -> bytes:
    tg_file = await bot.get_file(file_id)
    return bytes(await tg_file.download_as_bytearray())


async def get_pages(bot, f) -> list[bytes]:
    """الصفحات الأصلية للملف: من الديسك، وإذا مو موجودة منحمّلها من تلغرام (ومنحفظها)."""
    pages = load_pages(f["file_id"])
    if pages:
        return pages
    if f["file_type"] == "pdf":
        pages = await asyncio.to_thread(pdf_to_jpegs, await _download(bot, f["file_id"]))
    elif f["file_type"] == "album":
        pages = [await _download(bot, x) for x in json.loads(f["file_id"])]
    else:  # photo
        pages = [await _download(bot, f["file_id"])]
    await asyncio.to_thread(save_pages, f["file_id"], pages)
    return pages


# ---------------------------------------------------------------- العلامة المائية
def _stamp(text: str, width: float, size: float) -> pymupdf.Document:
    stamp = pymupdf.open()
    page = stamp.new_page(width=width, height=size * 1.8)
    page.insert_htmlbox(
        page.rect,
        f'<p dir="rtl" style="font-size:{size:.0f}px;color:#7a0f2e;text-align:center;font-weight:bold;'
        f'margin:0;white-space:nowrap">{text}</p>',
        opacity=0.25,
    )
    return stamp


def watermark_pages(pages: list[bytes], text: str) -> list[bytes]:
    """بيكتب النص مايل ومكرر على كل صفحة، ومرة واضحة تحت."""
    import math
    from html import escape
    safe = escape(text)
    angle = 25
    out = []
    for img in pages:
        src = pymupdf.open(stream=img, filetype="jpeg")
        w, h = src[0].rect.width, src[0].rect.height
        src.close()
        doc = pymupdf.open()
        page = doc.new_page(width=w, height=h)
        page.insert_image(page.rect, stream=img)
        size = max(min(w, h) / 30, 12)
        sw, sh = w * 0.75, size * 1.8                    # قياس الختم قبل الميلان
        rad = math.radians(angle)
        bw = sw * math.cos(rad) + sh * math.sin(rad)      # قياسه بعد الميلان
        bh = sw * math.sin(rad) + sh * math.cos(rad)
        stamp = _stamp(safe, sw, size)
        rows = 5
        for row in range(rows):
            cy = (h - size * 2) * (row + 0.5) / rows  # منترك مكان للسطر يلي تحت
            cx = w * (0.38 if row % 2 else 0.62)
            r = pymupdf.Rect(cx - bw / 2, cy - bh / 2, cx + bw / 2, cy + bh / 2)
            page.show_pdf_page(r, stamp, 0, rotate=angle, keep_proportion=True)
        foot = h - size * 1.9
        page.insert_htmlbox(
            pymupdf.Rect(size, foot, w - size, h),
            f'<p dir="rtl" style="font-size:{size * 0.9:.0f}px;color:#7a0f2e;text-align:center;margin:0">{safe}</p>',
            opacity=0.6,
        )
        out.append(page.get_pixmap(alpha=False).tobytes("jpeg", jpg_quality=85))
        doc.close()
        stamp.close()
    return out


def viewer_text(viewer) -> str:
    return f"{viewer['full_name']} • بطاقة {viewer['card_number']} • {viewer['user_id']}"


# ---------------------------------------------------------------- الإرسال للطالب
async def send_photos(bot, chat_id: int, images_or_ids: list, spoiler: bool = True) -> list:
    """بيبعت الصور (بايتات أو file_id) بألبومات من 10، مغطّاة. بيرجع كل الرسائل."""
    from utils import with_retry
    msgs: list = []
    for i in range(0, len(images_or_ids), 10):
        chunk = images_or_ids[i:i + 10]
        if len(chunk) == 1:
            msgs.append(await with_retry(lambda: bot.send_photo(chat_id, chunk[0], has_spoiler=spoiler)))
        else:
            msgs += await with_retry(lambda: bot.send_media_group(chat_id, [
                InputMediaPhoto(x, filename=f"page{i + j + 1}.jpg" if isinstance(x, bytes) else None,
                                has_spoiler=spoiler)
                for j, x in enumerate(chunk)
            ]))
    return msgs


def watermark_on(subject: str) -> bool:
    s = get_subject(subject)
    return bool(s["watermark"]) if s and "watermark" in s else True


async def send_watermarked(bot, chat_id: int, f, viewer) -> list:
    """الصفحات كصور مغطّاة، بعلامة الطالب إذا صاحب البوت مفعّلها للمادة.
    أول مرة بتنعمل وبتنحفظ ids، وبعدين بتنبعت من الذاكرة (بدون علامة: نسخة وحدة لكل الطلاب، user_id = 0)."""
    src = f["file_id"]
    marked = watermark_on(f["subject"])
    cache_user = viewer["user_id"] if marked else 0
    row = q_one("SELECT ids FROM wm_cache WHERE src = ? AND user_id = ?", (src, cache_user))
    if row:
        return await send_photos(bot, chat_id, json.loads(row["ids"]))
    pages = await get_pages(bot, f)
    images = await asyncio.to_thread(watermark_pages, pages, viewer_text(viewer)) if marked else pages
    msgs = await send_photos(bot, chat_id, images)
    ids = [m.photo[-1].file_id for m in msgs]
    execute("INSERT OR REPLACE INTO wm_cache(src, user_id, ids) VALUES (?, ?, ?)", (src, cache_user, json.dumps(ids)))
    return msgs


async def upgrade_legacy_document(bot, f) -> str:
    """ملف «document» قديم: إذا PDF منحوّله لنوع pdf (ومنحفظ صفحاته)، غير هيك document_other."""
    try:
        data = await _download(bot, f["file_id"])
    except Exception as err:
        log.warning("legacy file %s/%s/%s download failed: %s", f["subject"], f["exam_num"], f["kind"], err)
        return "document"  # منرجع نجرّب المرة الجاية
    new_type = "document_other"
    if data.startswith(b"%PDF"):
        try:
            pages = await asyncio.to_thread(pdf_to_jpegs, data)
            await asyncio.to_thread(save_pages, f["file_id"], pages)
            new_type = "pdf"
        except PdfError as err:
            log.warning("legacy pdf %s/%s/%s not converted: %s", f["subject"], f["exam_num"], f["kind"], err)
    execute("UPDATE files SET file_type = ? WHERE subject = ? AND exam_num = ? AND kind = ?",
            (new_type, f["subject"], f["exam_num"], f["kind"]))
    return new_type


# ---------------------------------------------------------------- الحذف التلقائي
def delete_after(subject: str) -> int:
    s = get_subject(subject)
    return min(int(s.get("delete_after") or 0), MAX_DELETE_MIN) if s else 0


def schedule_delete(chat_id: int, messages: list, minutes: int) -> None:
    if not minutes:
        return
    at = int(time.time()) + minutes * 60
    for m in messages:
        if m is not None and getattr(m, "message_id", None):
            execute("INSERT INTO autodelete(chat_id, message_id, delete_at) VALUES (?, ?, ?)", (chat_id, m.message_id, at))


async def run_autodelete(context) -> None:
    """بتشتغل كل دقيقة: بتحذف الرسائل يلي خلصت مدتها."""
    now_ts = int(time.time())
    rows = q_all("SELECT rowid, chat_id, message_id FROM autodelete WHERE delete_at <= ? LIMIT 1000", (now_ts,))
    by_chat: dict[int, list] = {}
    for r in rows:
        by_chat.setdefault(r["chat_id"], []).append(r)
    for chat_id, items in by_chat.items():
        ids = [r["message_id"] for r in items]
        for i in range(0, len(ids), 100):
            try:
                await context.bot.delete_messages(chat_id, ids[i:i + 100])
            except Exception as err:  # الرسالة انحذفت من قبل أو صار عمرها أكتر من 48 ساعة
                log.info("autodelete %s: %s", chat_id, err)
        execute(f"DELETE FROM autodelete WHERE rowid IN ({','.join('?' * len(items))})", [r["rowid"] for r in items])
