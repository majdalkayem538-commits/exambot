"""تحويل ملف PDF لصور (صورة لكل صفحة)، لحتى الطالب ما يوصله ملف PDF يقدر يحفظه.
الصور بتنبعت محمية متل كل رسائل البوت (ما بتتحوّل ولا بتنحفظ)."""

from __future__ import annotations

import pymupdf

MAX_PAGES = 60           # أكتر من هيك بنطلب من المدرّس يقسم الملف
MAX_DOWNLOAD_MB = 20     # حد تلغرام لتنزيل ملف من البوت
ZOOM = 2.0               # 144 DPI: واضح للقراءة وحجمه معقول
JPEG_QUALITY = 85


class PdfError(Exception):
    """خطأ برسالة جاهزة للمدرّس."""


def is_pdf(document) -> bool:
    name = (document.file_name or "").lower()
    return document.mime_type == "application/pdf" or name.endswith(".pdf")


def pdf_to_jpegs(data: bytes) -> list[bytes]:
    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception as err:
        raise PdfError("⚠️ ما قدرت أفتح ملف الـ PDF. تأكد إنه مو تالف وجرّب مرة تانية.") from err
    with doc:
        if doc.needs_pass:
            raise PdfError("⚠️ ملف الـ PDF عليه كلمة سر. شيلها وارفعه من جديد.")
        if doc.page_count == 0:
            raise PdfError("⚠️ ملف الـ PDF فاضي.")
        if doc.page_count > MAX_PAGES:
            raise PdfError(f"⚠️ الملف فيه {doc.page_count} صفحة، والحد {MAX_PAGES}. قسمه لملفين وارفعه.")
        images = []
        for page in doc:
            # تلغرام بيرفض الصورة إذا العرض + الطول أكتر من 10000 بكسل
            r = page.rect
            zoom = min(ZOOM, 9000 / max(r.width + r.height, 1))
            pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
            images.append(pix.tobytes("jpeg", jpg_quality=JPEG_QUALITY))
        return images
