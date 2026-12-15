"""أدوات مساعدة: تنسيق النصوص وإرسال الملفات والرسائل."""

from __future__ import annotations

import asyncio
import html

from telegram.error import BadRequest, Forbidden, RetryAfter, TimedOut

from config import log
from protect import (WATERMARK_TYPES, delete_after, delete_label, get_pages, schedule_delete, send_photos,
                     send_watermarked, upgrade_legacy_document)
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


async def send_stored_file(bot, chat_id: int, f, caption: str, reply_markup=None, viewer=None) -> bool:
    """بيبعت ملف اختبار أو حلول. إذا viewer (الطالب) موجود: PDF والصور بيوصلوا صور بعلامته المائية ومغطّاة،
    وكل الرسائل بتنحذف بعد المدة يلي حددها المدرّس. بيرجع False إذا ما قدر يبعت (وبيخبّر الطالب)."""
    has_subject = "subject" in f.keys()
    minutes = delete_after(f["subject"]) if has_subject and viewer else 0
    if minutes:
        caption += f"\n\n⏱ رح تنحذف بعد {delete_label(minutes)}. فيك ترجع تفتحها من «📚 اختباراتي»."
    ftype = f["file_type"]
    msgs: list = []
    try:
        if ftype == "document" and viewer and has_subject:
            ftype = await upgrade_legacy_document(bot, f)
            f = {**dict(f), "file_type": ftype}
        if ftype in WATERMARK_TYPES and viewer:
            msgs = await send_watermarked(bot, chat_id, f, viewer)
            msgs.append(await with_retry(lambda: bot.send_message(chat_id, caption, reply_markup=reply_markup)))
        elif ftype in WATERMARK_TYPES:  # بدون طالب (معاينة): الصفحات الأصلية
            msgs = await send_photos(bot, chat_id, await get_pages(bot, f), spoiler=False)
            msgs.append(await with_retry(lambda: bot.send_message(chat_id, caption, reply_markup=reply_markup)))
        elif ftype == "video":
            msgs = [await with_retry(lambda: bot.send_video(
                chat_id, f["file_id"], caption=caption, reply_markup=reply_markup, has_spoiler=bool(viewer)))]
        else:  # Word وغيره: ما منقدر نحط عليه علامة، بيوصل محمي متل ما هو
            msgs = [await with_retry(lambda: bot.send_document(
                chat_id, f["file_id"], caption=caption, reply_markup=reply_markup))]
    except Exception as err:
        log.warning("send file to %s failed: %s", chat_id, err)
        if msgs:
            schedule_delete(chat_id, msgs, minutes)
        if not isinstance(err, Forbidden):
            await safe_send(bot, chat_id, "⚠️ ما قدرت جهّز الملف هلّق. جرّب كمان شوي.")
        return False
    schedule_delete(chat_id, msgs, minutes)
    return True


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
