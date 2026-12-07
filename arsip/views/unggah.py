import re
import uuid
import os

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.files.storage import default_storage
from django.http import JsonResponse
from django.views.decorators.http import require_POST

from .umum import akses_surat_kasekwan

FOLDER = {"surat_keluar": "surat_keluar", "surat_masuk": "surat_masuk"}


def buat_kunci(jenis, nama_asli):
    """Nama file di R2: <folder>/<kode acak>-<nama bersih>.pdf, sama gayanya dengan models.py."""
    dasar = os.path.splitext(os.path.basename(nama_asli))[0]
    dasar = re.sub(r"[^\w\s().\-]", "", dasar).strip()[:45] or "surat"
    return f"{FOLDER[jenis]}/{uuid.uuid4().hex[:8]}-{dasar}.pdf"


@login_required
@akses_surat_kasekwan
@require_POST
def berkas_presign(request):
    if not settings.USE_R2:
        return JsonResponse({"error": "Upload langsung hanya aktif di R2."}, status=400)

    jenis = request.POST.get("jenis", "")
    nama = request.POST.get("nama", "")
    try:
        ukuran = int(request.POST.get("ukuran", ""))
    except ValueError:
        return JsonResponse({"error": "Ukuran file tidak valid."}, status=400)

    if jenis not in FOLDER:
        return JsonResponse({"error": "Jenis berkas tidak dikenal."}, status=400)
    if not nama.lower().endswith(".pdf"):
        return JsonResponse({"error": "File harus berformat PDF."}, status=400)
    if ukuran <= 0 or ukuran > settings.MAX_UPLOAD_MB * 1024 * 1024:
        return JsonResponse({"error": f"Ukuran file maksimal {settings.MAX_UPLOAD_MB} MB."}, status=400)

    kunci = buat_kunci(jenis, nama)
    klien = default_storage.connection.meta.client
    url = klien.generate_presigned_url(
        "put_object",
        Params={
            "Bucket": default_storage.bucket_name,
            "Key": kunci,
            "ContentType": "application/pdf",
            "ContentLength": ukuran,   
        },
        ExpiresIn=300,
    )
    return JsonResponse({"url": url, "kunci": kunci})