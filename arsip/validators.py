from django.conf import settings
from django.core.exceptions import ValidationError


def validasi_pdf(f):
    if getattr(f, "_committed", True):
        return
    if not f.name.lower().endswith(".pdf"):
        raise ValidationError("File harus berformat PDF.")
    if f.size > settings.MAX_UPLOAD_MB * 1024 * 1024:
        raise ValidationError(f"Ukuran file maksimal {settings.MAX_UPLOAD_MB} MB.")
    kepala = f.read(5)
    f.seek(0)
    if kepala != b"%PDF-":
        raise ValidationError("File harus berupa PDF yang valid.")