"""لوحة صاحب البوت «⚙️ إدارة المواد»: إضافة مادة، تعديل اسمها واسم المدرّس، فتح/إيقاف التسجيل،
تفعيل/إيقاف العلامة المائية، حذف المادة، وتعيين المدرّس (الأدمن) برابط دعوة أو بالـ ID الرقمي.

المدرّس الجديد بياخد كل شي عند المدرّسين التانيين تلقائياً (رفع اختبارات وحلول، قبول الطلاب، الإحصائيات)،
لأن كل الصلاحيات بتنقرا من جدول subjects.

الأزرار تحت الرسائل: own:<action>[:<subject>]
الإدخال النصي (اسم، ID...) محفوظ بـ user_data["own_wait"] = (شو منستنى، المادة)
"""

from __future__ import annotations

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, LinkPreviewOptions, Update
from telegram.error import TelegramError
from telegram.ext import ApplicationHandlerStop, ContextTypes

from config import TITLE_F, TITLE_M, is_owner
from database import q_one
from keyboards import main_keyboard
from protect import forget_file
from subjects import (add_subject, admin_subjects, all_subjects, delete_subject, get_subject, new_invite, subject_counts,
                      subject_name, teacher_title, update_subject)
from utils import e, safe_send

MAX_NAME = 60
NO_PREVIEW = LinkPreviewOptions(is_disabled=True)


# ---------------------------------------------------------------- الشاشات
def list_screen() -> tuple[str, InlineKeyboardMarkup]:
    subs = all_subjects()
    lines = [f"<b>⚙️ إدارة المواد</b> ({len(subs)})\n"]
    for k, s in subs.items():
        state = "🔓" if s["open"] else "🔒"
        admin = "" if s["admin_id"] else "  ⚠️ بلا مدرّس"
        lines.append(f"{state} <b>{e(s['name'])}</b> — {e(teacher_title(k))}{admin}")
    lines.append("\n🔓 التسجيل مفتوح   🔒 التسجيل موقوف\nاختار مادة لتعدّلها، أو ضيف مادة جديدة 👇")
    rows = [[InlineKeyboardButton(f"📚 {s['name']}", callback_data=f"own:s:{k}")] for k, s in subs.items()]
    rows.append([InlineKeyboardButton("➕ مادة جديدة", callback_data="own:new")])
    return "\n".join(lines), InlineKeyboardMarkup(rows)


async def admin_label(context: ContextTypes.DEFAULT_TYPE, admin_id: int | None) -> str:
    if not admin_id:
        return "⚠️ لسّا ما تعيّن"
    try:
        chat = await context.bot.get_chat(admin_id)
        name = e(chat.full_name or "")
        user = f" @{e(chat.username)}" if chat.username else ""
        return f"{name}{user} (<code>{admin_id}</code>)"
    except TelegramError:
        return f"<code>{admin_id}</code>"


async def subject_screen(context: ContextTypes.DEFAULT_TYPE, key: str) -> tuple[str, InlineKeyboardMarkup]:
    s = get_subject(key)
    students = q_one("SELECT COUNT(*) c FROM requests WHERE subject = ? AND status = 'approved'", (key,))["c"]
    exams = q_one("SELECT COUNT(*) c FROM files WHERE subject = ? AND kind = 'exam'", (key,))["c"]
    text = (
        f"<b>📚 {e(s['name'])}</b>\n\n"
        f"👩‍🏫 المدرّس: {e(teacher_title(key))}\n"
        f"🔑 حساب المدرّس (الأدمن): {await admin_label(context, s['admin_id'])}\n"
        f"📝 التسجيل: {'🔓 مفتوح' if s['open'] else '🔒 موقوف (الطلاب الحاليين بيكمّلوا عادي)'}\n"
        f"💧 العلامة المائية: {'✅ مفعّلة (اسم الطالب ورقم بطاقته على كل صفحة)' if s['watermark'] else '⛔️ موقوفة'}\n"
        f"👥 طلاب مقبولين: {students} | 📂 اختبارات: {exams}"
    )
    other = TITLE_M if s["title"] == TITLE_F else TITLE_F
    rows = [
        [InlineKeyboardButton("✏️ اسم المادة", callback_data=f"own:ren:{key}"),
         InlineKeyboardButton("✏️ اسم المدرّس", callback_data=f"own:tch:{key}")],
        [InlineKeyboardButton(f"🔁 خلّيه «{other}»", callback_data=f"own:ttl:{key}")],
        [InlineKeyboardButton("👩‍🏫 تعيين / تغيير حساب المدرّس", callback_data=f"own:adm:{key}")],
        [InlineKeyboardButton("🔒 إيقاف التسجيل" if s["open"] else "🔓 فتح التسجيل", callback_data=f"own:tog:{key}")],
        [InlineKeyboardButton("💧 إيقاف العلامة المائية" if s["watermark"] else "💧 تفعيل العلامة المائية",
                              callback_data=f"own:wm:{key}")],
        [InlineKeyboardButton("🗑 حذف المادة", callback_data=f"own:del:{key}")],
        [InlineKeyboardButton("↩️ كل المواد", callback_data="own:list")],
    ]
    return text, InlineKeyboardMarkup(rows)


def delete_confirm_screen(key: str) -> tuple[str, InlineKeyboardMarkup]:
    c = subject_counts(key)
    text = (
        f"⚠️ <b>حذف مادة {e(subject_name(key))}</b>\n\n"
        "رح ينحذف نهائياً، وما في رجعة:\n"
        f"• {c['requests']} طلب تسجيل (منهن {c['students']} طالب مقبول)\n"
        f"• {c['attempts']} محاولة اختبار وسجلّ الطلاب فيها\n"
        f"• {c['exams']} اختبار و {c['solutions']} ملف حلول\n\n"
        "الطلاب ما عاد بيشوفوا المادة، والمدرّس بتنشال صلاحيته عنها.\n"
        "إذا بدك توقف المادة بس وتحتفظ بالبيانات، استعمل «🔒 إيقاف التسجيل» بدل الحذف."
    )
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("🗑 نعم، احذفها نهائياً", callback_data=f"own:delok:{key}")],
        [InlineKeyboardButton("↩️ لا، رجوع", callback_data=f"own:s:{key}")],
    ])
    return text, kb


async def admin_screen(context: ContextTypes.DEFAULT_TYPE, key: str) -> tuple[str, InlineKeyboardMarkup]:
    token = new_invite(key)
    link = f"https://t.me/{context.bot.username}?start=adm_{token}"
    current = get_subject(key)["admin_id"]
    text = (
        f"<b>👩‍🏫 حساب مدرّس مادة {e(subject_name(key))}</b>\n"
        f"الحالي: {await admin_label(context, current)}\n\n"
        "<b>الطريقة الأسهل:</b> ابعت هالرابط للمدرّس (اضغط عليه لتنسخه)، وأول ما يفتحه ويضغط Start بيصير هو المسؤول عن المادة:\n"
        f"<code>{link}</code>\n\n"
        "<b>أو</b> ابعتلي هون الـ ID الرقمي تبعه (بيجيبه من @userinfobot).\n\n"
        "ℹ️ الرابط لمرة وحدة، وكل ما تفتح هالشاشة بينعمل رابط جديد والقديم بيبطل.\n"
        "إذا في مدرّس قديم، بتنشال صلاحيته عن هي المادة لحظة ما يتعيّن الجديد."
    )
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("↩️ رجوع", callback_data=f"own:s:{key}")]])
    return text, kb


async def send_admin_screen(message, context: ContextTypes.DEFAULT_TYPE, key: str) -> None:
    """رسالة جديدة بدون حماية (protect_content=False) لحتى صاحب البوت يقدر ينسخ الرابط أو يحوّله."""
    text, kb = await admin_screen(context, key)
    await message.reply_text(text, reply_markup=kb, link_preview_options=NO_PREVIEW, protect_content=False)


# ---------------------------------------------------------------- مساعدات
async def _edit(query, text: str, kb: InlineKeyboardMarkup | None = None) -> None:
    try:
        await query.edit_message_text(text, reply_markup=kb, link_preview_options=NO_PREVIEW)
    except TelegramError:
        await query.message.reply_text(text, reply_markup=kb, link_preview_options=NO_PREVIEW)


def _wait(context: ContextTypes.DEFAULT_TYPE, what: str, key: str | None = None) -> None:
    context.user_data["own_wait"] = (what, key)


def clean_name(text: str) -> str | None:
    text = " ".join((text or "").split())
    if not text or len(text) > MAX_NAME:
        return None
    return text


async def set_admin(context: ContextTypes.DEFAULT_TYPE, key: str, new_admin: int) -> str:
    """بيعيّن المدرّس وبيخبّر الجديد والقديم. بيرجع ملاحظة لصاحب البوت."""
    old = get_subject(key)["admin_id"]
    update_subject(key, admin_id=new_admin, invite_token=None)
    name = e(subject_name(key))
    ok = await safe_send(
        context.bot, new_admin,
        f"👋 صرت المسؤول عن مادة <b>{name}</b> ({e(teacher_title(key))}).\n"
        "اضغط /start لتشوف كل الأزرار.",
        reply_markup=main_keyboard(new_admin),
    )
    if old and old != new_admin:
        await safe_send(
            context.bot, old, f"ℹ️ ما عاد حسابك مسؤول عن مادة <b>{name}</b>.", reply_markup=main_keyboard(old)
        )
    if ok:
        return "✅ تعيّن المدرّس ووصله إشعار."
    return ("✅ تعيّن المدرّس، بس ما قدرت أبعتله رسالة لأنه لسّا ما فتح البوت.\n"
            "خلّيه يفتح البوت ويضغط Start، وبتطلعله أزرار المدرّس.")


# ---------------------------------------------------------------- الهاندلرز
async def manage_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_owner(update.effective_user.id):
        return
    context.user_data.pop("own_wait", None)
    text, kb = list_screen()
    await update.message.reply_text(text, reply_markup=kb)


async def owner_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not is_owner(query.from_user.id):
        await query.answer("هاد لصاحب البوت بس.", show_alert=True)
        return
    parts = query.data.split(":")
    action = parts[1]
    key = parts[2] if len(parts) > 2 else None
    if key and action != "nt" and not get_subject(key):
        await query.answer("هي المادة مو موجودة.", show_alert=True)
        return
    if action == "tog" and not get_subject(key)["open"] and not get_subject(key)["admin_id"]:
        await query.answer("عيّن حساب المدرّس أول شي، بعدين افتح التسجيل.", show_alert=True)
        return
    await query.answer()
    context.user_data.pop("own_wait", None)

    if action == "list":
        await _edit(query, *list_screen())
    elif action == "s":
        await _edit(query, *await subject_screen(context, key))
    elif action == "new":
        context.user_data["own_new"] = {}
        _wait(context, "new_name")
        await _edit(query, "➕ <b>مادة جديدة</b>\n\nابعتلي <b>اسم المادة</b>.\nللإلغاء: /cancel")
    elif action == "nt":  # اختيار آنسة/أستاذ للمادة الجديدة
        new = context.user_data.get("own_new") or {}
        if not new.get("name"):
            await _edit(query, "انتهت الجلسة. ابدأ من جديد 👇", list_screen()[1])
            return
        new["title"] = TITLE_M if key == "m" else TITLE_F
        context.user_data["own_new"] = new
        _wait(context, "new_teacher")
        await _edit(query, f"📚 {e(new['name'])} — {new['title']}\n\nابعتلي <b>اسم {new['title']}</b> (مثلاً: سمارا).")
    elif action == "ren":
        _wait(context, "name", key)
        await _edit(query, f"✏️ ابعتلي الاسم الجديد لمادة <b>{e(subject_name(key))}</b>.\nللإلغاء: /cancel")
    elif action == "tch":
        _wait(context, "teacher", key)
        await _edit(query, f"✏️ ابعتلي اسم المدرّس الجديد لمادة <b>{e(subject_name(key))}</b> "
                           f"(بدون «{get_subject(key)['title']}»).\nللإلغاء: /cancel")
    elif action == "ttl":
        s = get_subject(key)
        update_subject(key, title=TITLE_M if s["title"] == TITLE_F else TITLE_F)
        await _edit(query, *await subject_screen(context, key))
    elif action == "tog":
        s = get_subject(key)
        update_subject(key, open=0 if s["open"] else 1)
        await _edit(query, *await subject_screen(context, key))
    elif action == "wm":
        s = get_subject(key)
        update_subject(key, watermark=0 if s["watermark"] else 1)
        await _edit(query, *await subject_screen(context, key))
    elif action == "del":
        await _edit(query, *delete_confirm_screen(key))
    elif action == "delok":
        name, admin = subject_name(key), get_subject(key)["admin_id"]
        for fid in delete_subject(key):
            forget_file(fid)
        if admin and admin != query.from_user.id:
            await safe_send(context.bot, admin, f"ℹ️ مادة <b>{e(name)}</b> انحذفت من البوت.",
                            reply_markup=main_keyboard(admin))
        text, kb = list_screen()
        await _edit(query, f"🗑 انحذفت مادة <b>{e(name)}</b> مع كل بياناتها.\n\n" + text, kb)
    elif action == "adm":
        _wait(context, "admin_id", key)
        await send_admin_screen(query.message, context, key)


async def owner_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """الإدخال النصي لصاحب البوت. إذا ما في شي منستناه، منترك الرسالة لباقي الهاندلرز."""
    wait = context.user_data.get("own_wait")
    if not wait or not is_owner(update.effective_user.id):
        return
    what, key = wait
    text = update.message.text
    reply = update.message.reply_text

    if key and not get_subject(key):
        context.user_data.pop("own_wait", None)
        raise ApplicationHandlerStop

    if what in ("new_name", "name", "new_teacher", "teacher"):
        value = clean_name(text)
        if not value:
            await reply(f"⚠️ الاسم لازم يكون بين 1 و {MAX_NAME} حرف. جرّب مرة تانية أو /cancel")
            raise ApplicationHandlerStop
        if what == "new_name":
            if any(s["name"] == value for s in all_subjects().values()):
                await reply("⚠️ في مادة بنفس الاسم. ابعت اسم تاني أو /cancel")
                raise ApplicationHandlerStop
            context.user_data["own_new"] = {"name": value}
            context.user_data.pop("own_wait", None)
            kb = InlineKeyboardMarkup([[
                InlineKeyboardButton(f"👩‍🏫 {TITLE_F}", callback_data="own:nt:f"),
                InlineKeyboardButton(f"👨‍🏫 {TITLE_M}", callback_data="own:nt:m"),
            ]])
            await reply(f"📚 {e(value)}\n\nمين بيدرّسها؟", reply_markup=kb)
        elif what == "new_teacher":
            new = context.user_data.pop("own_new", None) or {}
            context.user_data.pop("own_wait", None)
            if not new.get("name"):
                await reply("انتهت الجلسة. ابدأ من جديد من «⚙️ إدارة المواد».")
                raise ApplicationHandlerStop
            key = add_subject(new["name"], value, new.get("title", TITLE_F))
            _wait(context, "admin_id", key)
            await reply(f"✅ انضافت مادة <b>{e(new['name'])}</b>.\nهلّق ضلّ نعيّن حساب المدرّس 👇")
            await send_admin_screen(update.message, context, key)
        else:
            update_subject(key, **{what: value})
            context.user_data.pop("own_wait", None)
            await reply("✅ تم التعديل.")
            text2, kb = await subject_screen(context, key)
            await reply(text2, reply_markup=kb)
        raise ApplicationHandlerStop

    if what == "admin_id":
        raw = text.strip().translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789"))
        if not raw.isdigit() or len(raw) > 15:
            await reply("⚠️ الـ ID لازم يكون رقم بس (من @userinfobot). جرّب مرة تانية، أو ابعتله الرابط، أو /cancel")
            raise ApplicationHandlerStop
        new_admin = int(raw)
        context.user_data.pop("own_wait", None)
        note = await set_admin(context, key, new_admin)
        others = [s for s in admin_subjects(new_admin) if s != key]
        if others:
            note += "\nℹ️ هالحساب مسؤول كمان عن: " + "، ".join(e(subject_name(s)) for s in others)
        await reply(note)
        text2, kb = await subject_screen(context, key)
        await reply(text2, reply_markup=kb)
        raise ApplicationHandlerStop
