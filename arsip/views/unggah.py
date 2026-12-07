import os
import re
import uuid

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.files.storage import default_storage
from django.http import JsonResponse
from django.views.decorators.http import require_POST

# jenis -> folder di R2
FOLDER = {"arsip": "berkas", "surat_keluar": "surat_keluar", "surat_masuk": "surat_masuk"}


def _boleh(user, jenis):
    if jenis == "arsip":
        return user.bisa_arsip and not user.is_atasan
    return user.bisa_surat_kasekwan


def buat_kunci(jenis, nama_asli):
    """<folder>/<kode acak>-<nama bersih>.pdf (kode acak mencegah nama bentrok)."""
    dasar = os.path.splitext(os.path.basename(nama_asli))[0]
    dasar = re.sub(r"[^\w\s().\-]", "", dasar).strip()[:45] or "berkas"
    return f"{FOLDER[jenis]}/{uuid.uuid4().hex[:8]}-{dasar}.pdf"


@login_required
@require_POST
def berkas_presign(request):
    if not settings.USE_R2:
        return JsonResponse({"error": "Upload langsung hanya aktif di R2."}, status=400)

    jenis = request.POST.get("jenis", "")
    if jenis not in FOLDER:
        return JsonResponse({"error": "Jenis berkas tidak dikenal."}, status=400)
    if not _boleh(request.user, jenis):
        return JsonResponse({"error": "Tidak punya akses."}, status=403)

    nama = request.POST.get("nama", "")
    try:
        ukuran = int(request.POST.get("ukuran", ""))
    except ValueError:
        return JsonResponse({"error": "Ukuran file tidak valid."}, status=400)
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