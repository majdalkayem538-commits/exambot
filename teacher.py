"""شغل المدرّس (الآنسة أو الأستاذ): قبول/رفض التسجيل، رفع الاختبارات والحلول، الطلبات المعلّقة.
(الإحصائيات بملف stats.py)"""

from __future__ import annotations

import asyncio

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.error import BadRequest
from telegram.ext import ContextTypes

from config import REQ_LABELS, log
from database import execute, get_file, get_request, now, q_all, set_attempt
from keyboards import (BTN_EXAMS, BTN_REGISTER, BTN_UP_EXAM, BTN_UP_SOL, KIND_LABEL, main_keyboard, reg_buttons,
                       upload_menu)
from pdf_images import MAX_DOWNLOAD_MB, PdfError, is_pdf, pdf_to_jpegs
from protect import forget_file, save_pages, send_photos, watermark_pages
from subjects import admin_of, admin_subjects, gs, gu, subject_name
from utils import close_admin_card, e, safe_send, send_stored_file, student_card


async def admin_decision(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    action, raw_id = query.data.split(":")
    req = get_request(int(raw_id))
    if not req or admin_of(req["subject"]) != query.from_user.id:
        await query.answer("هاد الطلب مو لمادتك.", show_alert=True)
        return
    if req["status"] != "pending":
        await query.answer("تم التعامل مع هاد الطلب من قبل.", show_alert=True)
        await close_admin_card(query, f"ℹ️ الحالة: {REQ_LABELS[req['status']]}")
        return
    await query.answer()
    if action == "reg_ok":
        execute("UPDATE requests SET status = 'approved', updated_at = ? WHERE id = ?", (now(), req["id"]))
        await safe_send(
            context.bot, req["user_id"],
            f"🎉 تمت الموافقة على طلبك #{req['id']} لمادة <b>{e(subject_name(req['subject']))}</b>.\n"
            f"اضغط «{BTN_EXAMS}» تحت لتشوف الاختبارات.",
            reply_markup=main_keyboard(req["user_id"]),
        )
        await close_admin_card(query, "✅ <b>تم القبول</b>")
    else:
        execute("UPDATE requests SET status = 'rejected', updated_at = ? WHERE id = ?", (now(), req["id"]))
        await safe_send(
            context.bot, req["user_id"],
            f"❌ تم رفض طلبك #{req['id']} لمادة {e(subject_name(req['subject']))}.\n"
            f"إذا في خطأ بالمعلومات فيك تقدّم طلب جديد من «{BTN_REGISTER}».",
        )
        await close_admin_card(query, "❌ <b>تم الرفض</b>")


async def send_upload_menu(message, subject: str, kind: str) -> None:
    text, kb = upload_menu(subject, kind)
    await message.reply_text(text, reply_markup=kb)


async def set_file_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    text = update.message.text
    kind = "solution" if (text == BTN_UP_SOL or "solution" in text) else "exam"
    context.user_data.pop("upload", None)
    subjects = admin_subjects(update.effective_user.id)
    if not subjects:
        return
    if len(subjects) == 1:
        await send_upload_menu(update.message, subjects[0], kind)
        return
    kb = InlineKeyboardMarkup([[InlineKeyboardButton(subject_name(s), callback_data=f"up:{kind}:{s}")] for s in subjects])
    await update.message.reply_text("لأي مادة؟", reply_markup=kb)


async def upload_subject(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    _, kind, subject = query.data.split(":")
    if subject not in admin_subjects(query.from_user.id):
        await query.answer("مو مادتك.", show_alert=True)
        return
    await query.answer()
    await send_upload_menu(query.message, subject, kind)


async def upload_page(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    _, kind, subject, page = query.data.split(":")
    if subject not in admin_subjects(query.from_user.id):
        await query.answer("مو مادتك.", show_alert=True)
        return
    await query.answer()
    text, kb = upload_menu(subject, kind, int(page))
    try:
        await query.edit_message_text(text, reply_markup=kb)
    except BadRequest:
        pass


async def upload_number(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    _, kind, subject, num = query.data.split(":")
    if subject not in admin_subjects(query.from_user.id):
        await query.answer("مو مادتك.", show_alert=True)
        return
    num = int(num)
    if kind == "solution" and not get_file(subject, num, "exam"):
        await query.answer("هاد الاختبار مو موجود.", show_alert=True)
        return
    await query.answer()
    context.user_data["upload"] = (subject, num, kind)
    await query.message.reply_text(
        gs(subject, "ابعتيلي", "ابعتلي")
        + f" هلّق ملف {KIND_LABEL[kind]} رقم <b>{num}</b> لمادة {e(subject_name(subject))} "
        "(PDF أو صورة أو فيديو).\nللإلغاء: /cancel"
    )


async def deliver_waiting(context: ContextTypes.DEFAULT_TYPE, subject: str, num: int, admin_chat: int) -> None:
    """بعد رفع ملف حلول: بيبعتو لكل طالب خلص هاد الاختبار وكان بينطر (بعلامة كل طالب).
    بيشتغل بالخلفية وعلى مهله، وإذا تلغرام قال «استنى» بيستنى وبيكمّل بدل ما يوقف بالنص."""
    waiting = q_all(
        "SELECT a.id, r.user_id, r.full_name, r.card_number FROM attempts a JOIN requests r ON r.id = a.request_id"
        " WHERE r.subject = ? AND a.exam_num = ? AND a.status = 'waiting' AND r.status = 'approved'",
        (subject, num),
    )
    if not waiting or not get_file(subject, num, "solution"):
        return
    sent = failed = 0
    caption = f"✅ وصلت حلول {e(subject_name(subject))} — اختبار {num}"
    for w in waiting:
        sol = get_file(subject, num, "solution")  # منعيد القراءة: إذا كان PDF قديم بيتحوّل مرة وحدة بس
        if await send_stored_file(context.bot, w["user_id"], sol, caption, viewer=w):
            set_attempt(w["id"], "done")
            sent += 1
        else:  # طالب حاظر البوت أو أي خطأ: منكمّل مع الباقي
            failed += 1
        await asyncio.sleep(0.5)  # كل طالب كذا صورة: منمشي على مهلنا
    note = f"📨 انبعتت حلول اختبار {num} لـ {sent} طالب كانوا بانتظارها."
    if failed:
        note += f"\n⚠️ {failed} طالب ما وصلهم (غالباً حاظرين البوت). بيضلّوا بالانتظار، وبتوصلهم إذا انرفع الملف من جديد."
    await safe_send(context.bot, admin_chat, note)


async def check_pdf(context: ContextTypes.DEFAULT_TYPE, msg, uid: int) -> bool:
    """بينزّل الـ PDF، بيحوّل صفحاته لصور ويحفظها، وبيبعت للمدرّس معاينة أول صفحة بالعلامة المائية.
    بيرجع False إذا صار خطأ (وبيخبّر المدرّس)."""
    doc = msg.document
    if doc.file_size and doc.file_size > MAX_DOWNLOAD_MB * 1024 * 1024:
        await msg.reply_text(f"⚠️ الملف أكبر من {MAX_DOWNLOAD_MB} ميغا. صغّره أو قسمه لملفين، وابعته مرة تانية.")
        return False
    status = await msg.reply_text("⏳ عم حوّل الملف لصور (صفحة صفحة)...")
    try:
        tg_file = await doc.get_file()
        data = bytes(await tg_file.download_as_bytearray())
        images = await asyncio.to_thread(pdf_to_jpegs, data)
        await asyncio.to_thread(save_pages, doc.file_id, images)
        preview = await asyncio.to_thread(watermark_pages, images[:1], "معاينة • اسم الطالب • بطاقة 12345")
    except PdfError as err:
        await status.edit_text(str(err))
        return False
    except Exception:
        log.exception("PDF download/convert failed")
        await status.edit_text("⚠️ صار خطأ وأنا عم حوّل الملف. جرّب تبعته مرة تانية.")
        return False
    await send_photos(context.bot, uid, preview, spoiler=False)
    try:
        await status.edit_text(
            f"🖼 تحوّل الملف لـ {len(images)} صفحة. هي أول صفحة متل ما رح يشوفها الطالب 👆\n"
            "كل طالب بيوصله اسمه ورقم بطاقته على كل صفحة، والصور مغطّاة لحتى يضغط عليها."
        )
    except BadRequest:
        pass
    return True


async def admin_file(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    pending = context.user_data.pop("upload", None)
    msg = update.message
    uid = update.effective_user.id
    if not pending or pending[0] not in admin_subjects(uid):
        await msg.reply_text(
            gu(uid, "لرفع ملف اضغطي", "لرفع ملف اضغط") + f" «{BTN_UP_EXAM}» أو «{BTN_UP_SOL}» "
            + gu(uid, "واختاري", "واختار") + " الرقم أولاً.",
            reply_markup=main_keyboard(uid),
        )
        return
    subject, num, kind = pending
    if msg.document and is_pdf(msg.document):
        if not await check_pdf(context, msg, uid):
            context.user_data["upload"] = pending  # منخلّيه يجرّب يبعت الملف مرة تانية بدون ما يختار الرقم من جديد
            return
        file_id, ftype = msg.document.file_id, "pdf"
    elif msg.document:
        file_id, ftype = msg.document.file_id, "document"
    elif msg.photo:
        file_id, ftype = msg.photo[-1].file_id, "photo"
    else:
        file_id, ftype = msg.video.file_id, "video"
    old = get_file(subject, num, kind)
    execute(
        "INSERT OR REPLACE INTO files(subject, exam_num, kind, file_id, file_type) VALUES (?, ?, ?, ?, ?)",
        (subject, num, kind, file_id, ftype),
    )
    if old and old["file_id"] != file_id:
        forget_file(old["file_id"])  # النسخ القديمة (والعلامات عليها) ما عاد إلها لزوم
    note = ""
    if kind == "solution":
        waiting = q_all(
            "SELECT COUNT(*) c FROM attempts a JOIN requests r ON r.id = a.request_id"
            " WHERE r.subject = ? AND a.exam_num = ? AND a.status = 'waiting' AND r.status = 'approved'",
            (subject, num),
        )[0]["c"]
        if waiting:
            note = f"\n📨 عم تنبعت الحلول لـ {waiting} طالب كانوا بانتظارها، وبيوصلك إشعار لما تخلص."
            context.application.create_task(
                deliver_waiting(context, subject, num, uid), update=update, name=f"deliver:{subject}:{num}"
            )
    await msg.reply_text(f"✅ تم حفظ ملف {KIND_LABEL[kind]} رقم {num} لمادة {e(subject_name(subject))}.{note}")
    await send_upload_menu(msg, subject, kind)


async def pending_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    subjects = admin_subjects(update.effective_user.id)
    if not subjects:
        return
    marks = ",".join("?" * len(subjects))
    regs = q_all(
        f"SELECT * FROM requests WHERE subject IN ({marks}) AND status = 'pending' ORDER BY id LIMIT 30", subjects
    )
    if not regs:
        await update.message.reply_text("ما في طلبات تسجيل معلّقة 👌")
        return
    for r in regs:
        await update.message.reply_text(student_card(r, f"📥 طلب تسجيل #{r['id']}"), reply_markup=reg_buttons(r["id"]))
