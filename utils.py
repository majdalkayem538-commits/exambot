"""أدوات مساعدة: تنسيق النصوص وإرسال الملفات والرسائل."""

from __future__ import annotations

import asyncio
import html
import json

from telegram import InputMediaPhoto
from telegram.error import BadRequest, Forbidden, RetryAfter, TimedOut

from config import log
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


async def send_stored_file(bot, chat_id: int, f, caption: str, reply_markup=None) -> None:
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
