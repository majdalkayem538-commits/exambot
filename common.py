"""الشغلات المشتركة: /start (مع روابط دعوة المدرّسين)، توجيه الأزرار الثابتة، والرسائل العامة."""

from __future__ import annotations

from telegram import Update
from telegram.ext import ContextTypes

from config import OWNER_ID, REQ_LABELS, is_owner
from database import user_requests
from keyboards import (ADMIN_BTNS, BTN_EXAMS, BTN_MANAGE, BTN_PENDING, BTN_REGISTER, BTN_STATS, BTN_STATUS,
                       BTN_UP_EXAM, BTN_UP_SOL, main_keyboard)
from owner import manage_cmd
from stats import stats_cmd
from student import my_exams
from subjects import admin_subjects, gu, is_admin, subject_name, teacher_title, use_invite
from teacher import pending_cmd, set_file_cmd
from utils import e, safe_send


def status_text(user_id: int) -> str:
    reqs = user_requests(user_id)
    if not reqs:
        return f"ما عندك أي طلب لسّا.\nاضغط «{BTN_REGISTER}» تحت لتبلّش."
    return "<b>طلباتك:</b>\n" + "\n".join(
        f"#{r['id']} — {e(teacher_title(r['subject']))} ({e(subject_name(r['subject']))}): {REQ_LABELS[r['status']]}"
        for r in reqs[:5]
    )


async def accept_invite(update: Update, context: ContextTypes.DEFAULT_TYPE, token: str) -> bool:
    """/start adm_<token>: صاحب الرابط بيصير مدرّس المادة."""
    user = update.effective_user
    key, old_admin = use_invite(token, user.id)
    if not key:
        await update.message.reply_text("⚠️ رابط الدعوة هاد مستخدم من قبل أو انلغى. اطلب رابط جديد من صاحب البوت.")
        return False
    who = f"@{e(user.username)}" if user.username else f"<code>{user.id}</code>"
    if OWNER_ID and OWNER_ID != user.id:
        await safe_send(
            context.bot, OWNER_ID,
            f"✅ {e(user.full_name)} ({who}) صار مدرّس مادة <b>{e(subject_name(key))}</b> عن طريق رابط الدعوة.",
        )
    if old_admin and old_admin != user.id:
        await safe_send(
            context.bot, old_admin,
            f"ℹ️ ما عاد حسابك مسؤول عن مادة <b>{e(subject_name(key))}</b>.",
            reply_markup=main_keyboard(old_admin),
        )
    return True


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if context.args and context.args[0].startswith("adm_"):
        await accept_invite(update, context, context.args[0][4:])
    context.user_data.pop("own_wait", None)
    kb = main_keyboard(user.id)
    if is_admin(user.id):
        subs = admin_subjects(user.id)
        names = "، ".join(subject_name(s) for s in subs)
        extra = f"\n{BTN_MANAGE} — إضافة مواد وتعيين مدرّسين" if is_owner(user.id) else ""
        await update.message.reply_text(
            f"أهلاً {e(teacher_title(subs[0]))} 👋\n"
            + gu(user.id, "أنتِ مسؤولة عن", "أنت مسؤول عن") + f": <b>{e(names)}</b>\n\n"
            f"{BTN_UP_EXAM} — إضافة اختبار جديد أو تبديل ملف اختبار\n"
            f"{BTN_UP_SOL} — رفع ملف حلول لأي اختبار\n"
            f"{BTN_PENDING} — طلبات التسجيل يلي بتستنى ردّك\n"
            f"{BTN_STATS} — طلابك وكم اختبار خلّص كل واحد، وحالة الملفات{extra}\n\n"
            "طلبات التسجيل الجديدة بتوصلك هون تلقائياً مع أزرار قبول/رفض.",
            reply_markup=kb,
        )
        return

    if is_owner(user.id):
        await update.message.reply_text(
            f"أهلاً 👋 أنت صاحب البوت.\n"
            f"{BTN_STATS} — إحصائيات كل المواد\n"
            f"{BTN_MANAGE} — إضافة مواد، تعديلها، وتعيين المدرّس (الأدمن) لكل مادة",
            reply_markup=kb,
        )
        return

    if not user_requests(user.id):
        text = (
            "أهلاً بك في منصة الاختبارات 👋\n\n"
            f"اضغط «{BTN_REGISTER}» تحت لتسجّل بالمادة يلي بدك ياها."
        )
    else:
        text = status_text(user.id) + "\n\nاستخدم الأزرار تحت 👇"
    await update.message.reply_text(text, reply_markup=kb)


async def menu_router(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """بيوجّه ضغطة الزر الثابت للوظيفة المناسبة."""
    text = update.message.text
    uid = update.effective_user.id
    context.user_data.pop("own_wait", None)  # أي زر بيلغي إدخال نص معلّق عند صاحب البوت
    admin = is_admin(uid)
    if text == BTN_MANAGE:
        if is_owner(uid):
            await manage_cmd(update, context)
        else:
            await update.message.reply_text("هاد الزر لصاحب البوت بس.", reply_markup=main_keyboard(uid))
        return
    if text == BTN_STATS and is_owner(uid):
        await stats_cmd(update, context)
        return
    if text in ADMIN_BTNS:
        if not admin:
            await update.message.reply_text("هاد الزر للمدرّسين بس.", reply_markup=main_keyboard(uid))
        elif text in (BTN_UP_EXAM, BTN_UP_SOL):
            await set_file_cmd(update, context)
        elif text == BTN_PENDING:
            await pending_cmd(update, context)
        else:
            await stats_cmd(update, context)
        return
    if admin or is_owner(uid):
        await update.message.reply_text(gu(uid, "استخدمي", "استخدم") + " الأزرار تحت 👇", reply_markup=main_keyboard(uid))
        return
    if text == BTN_EXAMS:
        await my_exams(update, context)
    elif text == BTN_STATUS:
        await update.message.reply_text(status_text(uid))


async def fallback_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    uid = update.effective_user.id
    await update.message.reply_text(gu(uid, "استخدمي", "استخدم") + " الأزرار تحت 👇", reply_markup=main_keyboard(uid))


async def cancel_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/cancel خارج محادثة التسجيل: بيلغي أي رفع ملف أو إدخال معلّق."""
    context.user_data.pop("upload", None)
    context.user_data.pop("own_wait", None)
    await update.message.reply_text("تم الإلغاء.", reply_markup=main_keyboard(update.effective_user.id))


async def noop(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.callback_query.answer()
