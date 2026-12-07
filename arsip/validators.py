import re
from botocore.exceptions import ClientError
from django.core.files.storage import default_storage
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


def cek_berkas_r2(kunci, folder):
    """Cek file yang diunggah langsung ke R2: nama, ukuran, dan header PDF. File tidak valid dihapus."""
    if not settings.USE_R2:
        raise ValidationError("Upload langsung tidak aktif.")
    if (not re.fullmatch(rf"{re.escape(folder)}/[\w\s().\-/]{{1,300}}\.pdf", kunci)
            or ".." in kunci or "//" in kunci):
        raise ValidationError("Nama berkas tidak valid.")

    klien = default_storage.connection.meta.client
    bucket = default_storage.bucket_name
    try:
        info = klien.head_object(Bucket=bucket, Key=kunci)
    except ClientError:
        raise ValidationError("Berkas belum terunggah. Silakan coba lagi.")

    if info["ContentLength"] > settings.MAX_UPLOAD_MB * 1024 * 1024:
        klien.delete_object(Bucket=bucket, Key=kunci)
        raise ValidationError(f"Ukuran file maksimal {settings.MAX_UPLOAD_MB} MB.")

    awal = klien.get_object(Bucket=bucket, Key=kunci, Range="bytes=0-4")["Body"].read()
    if awal != b"%PDF-":
        klien.delete_object(Bucket=bucket, Key=kunci)
        raise ValidationError("File harus berupa PDF yang valid.")