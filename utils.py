"""أدوات مساعدة: تنسيق النصوص وإرسال الملفات والرسائل."""

from __future__ import annotations

import asyncio
import html
import json

from telegram import InputMediaPhoto
from telegram.error import BadRequest, Forbidden, RetryAfter, TimedOut

from config import log
from database import execute
from pdf_images import PdfError, pdf_to_jpegs
from subjects import subject_name


def e(text) -> str:
    return html.escape(str(text or ""))


def student_card(row, title: str) -> str:
    who = f"@{e(row['username'])}" if row["username"] else f"<code>{row['user_id']}</code>"
    return (
        f"<b>{title}</b>\n"
        f"👤 الاسم: {e(row['full_name'])}\n"
        f"📚 المادة: {e(subject_name(row['subject']))}\n"
        f"🪪 بطاقة الاشتراك: <code>{e(row['card_number'])}</code>\n"
        f"🔗 الحساب: {who}\n"
        f"🕒 {e(row['updated_at'])}"
    )


async def upload_album(bot, chat_id: int, images: list[bytes]) -> list[str]:
    """بيبعت الصور (10 بكل ألبوم) وبيرجع الـ file_id تبع كل صورة لنحفظها."""
    ids: list[str] = []
    for i in range(0, len(images), 10):
        chunk = images[i:i + 10]
        if len(chunk) == 1:
            sent = [await with_retry(lambda: bot.send_photo(chat_id, chunk[0]))]
        else:
            sent = await with_retry(lambda: bot.send_media_group(
                chat_id, [InputMediaPhoto(img, filename=f"page{i + j + 1}.jpg") for j, img in enumerate(chunk)]))
        ids += [m.photo[-1].file_id for m in sent]
    return ids


def _set_file(f, file_type: str, file_id: str | None = None) -> None:
    execute(
        "UPDATE files SET file_type = ?, file_id = COALESCE(?, file_id) WHERE subject = ? AND exam_num = ? AND kind = ?",
        (file_type, file_id, f["subject"], f["exam_num"], f["kind"]),
    )


async def convert_old_pdf(bot, chat_id: int, f) -> bool:
    """ملف PDF مرفوع قبل ميزة الصور: بينزّله، بيحوّله، بيبعت الصور للطالب، وبيحفظها مكان الـ PDF.
    بيرجع True إذا انبعت كصور. إذا الملف مو PDF، بيتعلّم لحتى ما نرجع ننزّله كل مرة."""
    try:
        tg_file = await bot.get_file(f["file_id"])
        data = bytes(await tg_file.download_as_bytearray())
    except Exception as err:  # مشكلة شبكة أو ملف كبير: منبعته متل ما هو هالمرة، ومنجرّب المرة الجاية
        log.warning("old file %s/%s/%s download failed: %s", f["subject"], f["exam_num"], f["kind"], err)
        if "too big" in str(err).lower():
            _set_file(f, "document_other")
        return False
    if not data.startswith(b"%PDF"):
        _set_file(f, "document_other")
        return False
    try:
        images = await asyncio.to_thread(pdf_to_jpegs, data)
    except PdfError as err:
        log.warning("old pdf %s/%s/%s not converted: %s", f["subject"], f["exam_num"], f["kind"], err)
        _set_file(f, "document_other")
        return False
    ids = await upload_album(bot, chat_id, images)
    _set_file(f, "album", json.dumps(ids))
    log.info("old pdf %s/%s/%s converted to %d images", f["subject"], f["exam_num"], f["kind"], len(ids))
    return True


async def send_stored_file(bot, chat_id: int, f, caption: str, reply_markup=None) -> None:
    if f["file_type"] == "document" and "subject" in f.keys() and await convert_old_pdf(bot, chat_id, f):
        await with_retry(lambda: bot.send_message(chat_id, caption, reply_markup=reply_markup))
        return
    if f["file_type"] == "album":
        # ملف PDF متحوّل لصور: الصفحات كألبومات (10 صور بالألبوم)، وبعدين رسالة فيها العنوان والزر
        ids = json.loads(f["file_id"])
        for i in range(0, len(ids), 10):
            chunk = ids[i:i + 10]
            if len(chunk) == 1:
                await with_retry(lambda: bot.send_photo(chat_id, chunk[0]))
            else:
                await with_retry(lambda: bot.send_media_group(chat_id, [InputMediaPhoto(x) for x in chunk]))
        await with_retry(lambda: bot.send_message(chat_id, caption, reply_markup=reply_markup))
        return
    if f["file_type"] == "photo":
        await bot.send_photo(chat_id, f["file_id"], caption=caption, reply_markup=reply_markup)
    elif f["file_type"] == "video":
        await bot.send_video(chat_id, f["file_id"], caption=caption, reply_markup=reply_markup)
    else:
        await bot.send_document(chat_id, f["file_id"], caption=caption, reply_markup=reply_markup)


async def close_admin_card(query, note: str) -> None:
    """يشيل الأزرار من رسالة الآنسة ويضيف شو صار."""
    msg = query.message
    try:
        await query.edit_message_text((msg.text_html or "") + f"\n\n{note}", reply_markup=None)
    except BadRequest:
        pass


async def with_retry(make_call, tries: int = 3):
    """بينفّذ طلب تلغرام، وإذا تلغرام قال «استنى» (RetryAfter) أو علّق الاتصال، بيستنى وبيعيد."""
    for attempt in range(tries):
        try:
            return await make_call()
        except RetryAfter as err:
            if attempt == tries - 1:
                raise
            wait = err.retry_after
            wait = wait.total_seconds() if hasattr(wait, "total_seconds") else float(wait)
            await asyncio.sleep(wait + 1)
        except TimedOut:
            if attempt == tries - 1:
                raise
            await asyncio.sleep(2)


async def safe_send(bot, chat_id: int, text: str, **kw) -> bool:
    try:
        await with_retry(lambda: bot.send_message(chat_id, text, **kw))
        return True
    except (Forbidden, BadRequest, RetryAfter, TimedOut) as err:
        log.warning("send to %s failed: %s", chat_id, err)
        return False
