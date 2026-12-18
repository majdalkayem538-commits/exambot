"""
بوت اختبارات تلغرام — عدد مواد غير محدود (بيضيفهم صاحب البوت من البوت نفسه)، لكل مادة مدرّس (أدمن)،
وعدد غير محدود من الاختبارات، لكل اختبار ملف حلول.

الملفات:
  main.py          ← التشغيل وربط الأوامر والأزرار بالوظائف (هاد الملف)
  config.py        ← الإعدادات من الـ Environment
  database.py      ← قاعدة البيانات
  subjects.py      ← المواد والمدرّسين (من قاعدة البيانات) والصلاحيات
  owner.py         ← لوحة صاحب البوت «⚙️ إدارة المواد»
  keyboards.py     ← كل الأزرار والقوائم
  utils.py         ← أدوات مساعدة
  common.py        ← /start (وروابط دعوة المدرّسين) وتوجيه الأزرار الثابتة
  registration.py  ← تسجيل الطالب
  student.py       ← شغل الطالب (الاختبارات وزر «لقد أنهيت الحل»)
  teacher.py       ← شغل المدرّس (القبول، الرفع)
  stats.py         ← الإحصائيات، إيقاف/إرجاع اشتراك طالب، ومدة الحذف التلقائي
  pdf_images.py    ← تحويل PDF لصور
  backup.py        ← نسخة احتياطية يومية الساعة 3 الفجر (وبأمر /backup)
  protect.py       ← حماية الملفات: علامة مائية لكل طالب، صور مغطّاة، حذف تلقائي

التشغيل:  python main.py
"""

from __future__ import annotations

import html
import sys
import time

from telegram import BotCommand, Update
from telegram.constants import ParseMode
from telegram.ext import (Application, CallbackQueryHandler, CommandHandler, ContextTypes, Defaults, MessageHandler,
                          PicklePersistence, filters)

from backup import BACKUP_TIME, backup_cmd, backup_job
from common import cancel_cmd, fallback_text, menu_router, noop, start
from config import BOT_TOKEN, OWNER_ID, STATE_PATH, log
from database import init_db
from keyboards import MENU_FILTER
from owner import manage_cmd, owner_callback, owner_text
from protect import run_autodelete
from registration import build_registration_handler
from stats import stats_callback, stats_cmd
from student import finish_back, finish_confirmed, finish_pressed, open_exam, show_menu, student_media
from subjects import ADMINS, OWNER, STATS_VIEWERS
from teacher import (admin_decision, admin_file, pending_cmd, set_file_cmd, upload_number, upload_page,
                     upload_subject)

_last_alert = 0.0


async def set_commands(app: Application) -> None:
    # زر "Menu" جنب مكان الكتابة
    await app.bot.set_my_commands([
        BotCommand("start", "القائمة الرئيسية"),
        BotCommand("cancel", "إلغاء العملية الحالية"),
    ])


async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    """أي خطأ ما انمسك: بينكتب باللوغ، وبيوصل تنبيه لصاحب البوت (مرة كل 10 دقايق بالأكتر)."""
    global _last_alert
    log.error("Unhandled error", exc_info=context.error)
    if isinstance(update, Update) and update.callback_query:
        try:
            await update.callback_query.answer("صار خطأ، جرّب مرة تانية.", show_alert=True)
        except Exception:
            pass
    if OWNER_ID and time.monotonic() - _last_alert > 600:
        _last_alert = time.monotonic()
        try:
            await context.bot.send_message(
                OWNER_ID, f"⚠️ صار خطأ بالبوت:\n<code>{html.escape(repr(context.error))[:500]}</code>\n(التفاصيل باللوغ)"
            )
        except Exception:
            pass


def build_app() -> Application:
    app = (
        Application.builder()
        .token(BOT_TOKEN)
        # الحماية: كل رسالة/ملف من البوت ممنوع تحويله أو حفظه أو نسخه
        .defaults(Defaults(parse_mode=ParseMode.HTML, protect_content=True))
        # حفظ المحادثات المفتوحة (تسجيل، رفع ملف، إدخال صاحب البوت) على الديسك، فما بتضيع مع الـ restart
        .persistence(PicklePersistence(filepath=STATE_PATH))
        .post_init(set_commands)
        .build()
    )
    private = filters.ChatType.PRIVATE & filters.UpdateType.MESSAGE  # رسائل جديدة بس (مو تعديل رسالة قديمة)

    # صاحب البوت لما يكون عم يكتب اسم مادة أو ID (بيوقف هون إذا كان منستنى منه شي)
    app.add_handler(MessageHandler(private & OWNER & filters.TEXT & ~filters.COMMAND & ~MENU_FILTER, owner_text), group=-1)

    app.add_handler(build_registration_handler())
    app.add_handler(CommandHandler("start", start, filters=private))
    app.add_handler(CommandHandler("cancel", cancel_cmd, filters=private))
    app.add_handler(CallbackQueryHandler(admin_decision, pattern=r"^(reg_ok|reg_no):\d+$"))
    app.add_handler(CallbackQueryHandler(show_menu, pattern=r"^menu:\d+(:\d+)?$"))
    app.add_handler(CallbackQueryHandler(open_exam, pattern=r"^ex:\d+:\d+$"))
    app.add_handler(CallbackQueryHandler(finish_pressed, pattern=r"^fin:\d+$"))
    app.add_handler(CallbackQueryHandler(finish_confirmed, pattern=r"^fin_yes:\d+$"))
    app.add_handler(CallbackQueryHandler(finish_back, pattern=r"^fin_no:\d+$"))
    app.add_handler(CallbackQueryHandler(upload_subject, pattern=r"^up:(exam|solution):s\d+$"))
    app.add_handler(CallbackQueryHandler(upload_page, pattern=r"^upg:(exam|solution):s\d+:\d+$"))
    app.add_handler(CallbackQueryHandler(upload_number, pattern=r"^upn:(exam|solution):s\d+:\d+$"))
    app.add_handler(CallbackQueryHandler(
        stats_callback, pattern=r"^(sto|sts:s\d+|stc:s\d+|st[le]:s\d+:\d+|sta:s\d+|stz:s\d+:\d+|std:\d+:\d+|stv:(ask|rev|res):\d+:\d+)$"))
    app.add_handler(CallbackQueryHandler(owner_callback, pattern=r"^own:(list|new|nt:[fm]|(s|ren|tch|ttl|tog|adm|wm|del|delok):s\d+)$"))
    app.add_handler(CallbackQueryHandler(noop, pattern=r"^noop$"))

    app.add_handler(CommandHandler(["setexam", "setsolution"], set_file_cmd, filters=private & ADMINS))
    app.add_handler(CommandHandler("pending", pending_cmd, filters=private & ADMINS))
    app.add_handler(CommandHandler("stats", stats_cmd, filters=private & STATS_VIEWERS))
    app.add_handler(CommandHandler("subjects", manage_cmd, filters=private & OWNER))
    app.add_handler(CommandHandler("backup", backup_cmd, filters=private & OWNER))
    app.add_handler(MessageHandler(private & ADMINS & (filters.Document.ALL | filters.PHOTO | filters.VIDEO), admin_file))

    app.add_handler(MessageHandler(private & ~ADMINS & (filters.PHOTO | filters.Document.ALL | filters.VIDEO), student_media))
    app.add_handler(MessageHandler(private & MENU_FILTER, menu_router))
    app.add_handler(MessageHandler(private & filters.TEXT & ~filters.COMMAND, fallback_text))

    app.add_error_handler(on_error)
    # الحذف التلقائي: كل دقيقة منحذف الرسائل يلي خلصت مدتها
    app.job_queue.run_repeating(run_autodelete, interval=60, first=15, name="autodelete")
    # نسخة احتياطية كل يوم الساعة 3 الفجر (بتوقيت TIMEZONE)، بتنبعت لصاحب البوت
    app.job_queue.run_daily(backup_job, time=BACKUP_TIME, name="daily-backup")
    return app


def main() -> None:
    if ":" not in BOT_TOKEN:
        sys.exit("⚠️ قيمة BOT_TOKEN مو صحيحة. انسخها كاملة من @BotFather.")
    init_db()
    app = build_app()
    log.info("Bot started")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
