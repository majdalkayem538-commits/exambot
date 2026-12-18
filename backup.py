"""النسخ الاحتياطي لقاعدة البيانات.

كل يوم الساعة 3 الفجر (بتوقيت TIMEZONE) وبأمر /backup لصاحب البوت:
  1. نسخة متطابقة من قاعدة البيانات حتى لو البوت شغّال (sqlite backup API)، مضغوطة .gz
  2. بتنحفظ بمجلد backups جنب قاعدة البيانات (منحتفظ بآخر KEEP_COPIES نسخة)
  3. وبتنبعت لصاحب البوت كملف على تلغرام، لحتى تضل في نسخة برّا السيرفر

الاسترجاع: فك ضغط الملف (exam_bot_....db.gz ← exam_bot.db)، وقّف البوت، وحطّه مكان DB_PATH.
"""

from __future__ import annotations

import asyncio
import gzip
import os
import shutil
import sqlite3
from contextlib import closing
from datetime import time as dtime

from telegram import Update
from telegram.ext import ContextTypes

from config import DB_PATH, OWNER_ID, TZ, is_owner, log
from database import local_now

BACKUP_DIR = os.path.join(os.path.dirname(os.path.abspath(DB_PATH)), "backups")
BACKUP_TIME = dtime(3, 0, tzinfo=TZ)
KEEP_COPIES = 14               # آخر أسبوعين على الديسك
MAX_SEND_MB = 45               # تلغرام بيسمح للبوت يبعت ملفات لحد 50 ميغا


def make_backup() -> str:
    """بيعمل نسخة مضغوطة وبيرجع مسارها."""
    os.makedirs(BACKUP_DIR, exist_ok=True)
    stamp = local_now().strftime("%Y-%m-%d_%H%M")
    raw = os.path.join(BACKUP_DIR, f"exam_bot_{stamp}.db")
    with closing(sqlite3.connect(DB_PATH, timeout=30)) as src, closing(sqlite3.connect(raw)) as dst:
        src.backup(dst)
    with closing(sqlite3.connect(raw)) as check:
        if check.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise RuntimeError("النسخة الاحتياطية طلعت تالفة")
    gz = raw + ".gz"
    with open(raw, "rb") as fin, gzip.open(gz, "wb", compresslevel=6) as fout:
        shutil.copyfileobj(fin, fout)
    os.remove(raw)
    prune()
    return gz


def prune() -> None:
    copies = sorted(f for f in os.listdir(BACKUP_DIR) if f.startswith("exam_bot_") and f.endswith(".db.gz"))
    for old in copies[:-KEEP_COPIES]:
        os.remove(os.path.join(BACKUP_DIR, old))


def _stats() -> str:
    with closing(sqlite3.connect(DB_PATH, timeout=30)) as conn:
        subjects = conn.execute("SELECT COUNT(*) FROM subjects").fetchone()[0]
        students = conn.execute("SELECT COUNT(*) FROM requests WHERE status = 'approved'").fetchone()[0]
        files = conn.execute("SELECT COUNT(*) FROM files").fetchone()[0]
    return f"📚 مواد: {subjects} | 👥 طلاب مقبولين: {students} | 📂 ملفات: {files}"


async def send_backup(bot, chat_id: int) -> None:
    """بيعمل نسخة وبيبعتها. أي خطأ بيوصل كرسالة بدل ما يضيع."""
    try:
        path = await asyncio.to_thread(make_backup)
        size_mb = os.path.getsize(path) / 1024 / 1024
        caption = f"💾 نسخة احتياطية — {local_now():%Y-%m-%d %H:%M}\n{_stats()}\nالحجم: {size_mb:.2f} ميغا"
        if size_mb > MAX_SEND_MB:
            await bot.send_message(chat_id, caption + f"\n⚠️ أكبر من {MAX_SEND_MB} ميغا، انحفظت على السيرفر بس: {os.path.basename(path)}",
                                   protect_content=False)
            return
        with open(path, "rb") as fh:
            await bot.send_document(chat_id, fh, filename=os.path.basename(path), caption=caption,
                                    protect_content=False)
        log.info("backup sent: %s (%.2f MB)", path, size_mb)
    except Exception as err:
        log.exception("backup failed")
        try:
            await bot.send_message(chat_id, f"⚠️ النسخة الاحتياطية فشلت: {type(err).__name__}. التفاصيل باللوغ.")
        except Exception:
            pass


async def backup_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    if OWNER_ID:
        await send_backup(context.bot, OWNER_ID)
    else:  # بدون OWNER_ID منحفظها على الديسك بس
        try:
            await asyncio.to_thread(make_backup)
        except Exception:
            log.exception("backup failed")


async def backup_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/backup: نسخة فورية لصاحب البوت."""
    if not is_owner(update.effective_user.id):
        return
    await update.message.reply_text("⏳ عم جهّز النسخة الاحتياطية...")
    await send_backup(context.bot, update.effective_chat.id)
