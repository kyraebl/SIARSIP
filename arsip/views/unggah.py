import os
import re
import uuid

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.files.storage import default_storage
from django.http import JsonResponse
from django.views.decorators.http import require_POST

from master.models import Kategori
from ..models import Arsip
from .umum import _unit_tujuan

# jenis -> folder di R2 (khusus "arsip", path lengkapnya disusun di buat_kunci)
FOLDER = {"arsip": "berkas", "surat_keluar": "surat_keluar", "surat_masuk": "surat_masuk"}


def _boleh(user, jenis):
    if jenis == "arsip":
        return user.bisa_arsip and not user.is_atasan
    return user.bisa_surat_kasekwan


def _bersih(teks, panjang=100):
    return re.sub(r"[^\w\s().\-]", "", teks or "").strip()[:panjang]


def _unit_arsip(request):
    """Unit tujuan: arsip yang diubah (kalau ada), unit akun staf, atau unit pilihan admin."""
    pk = request.POST.get("arsip", "")
    if pk.isdigit():
        obj = Arsip.objects.untuk(request.user).select_related("unit_kerja").filter(pk=pk).first()
        return obj.unit_kerja if obj else None
    return _unit_tujuan(request, request.user)


def buat_kunci(jenis, nama_asli, unit=None, kategori=None):
    dasar = _bersih(os.path.splitext(os.path.basename(nama_asli))[0]) or "berkas"
    if jenis == "arsip":
        folder = f"berkas/{_bersih(unit.singkatan).upper() or 'UMUM'}/{_bersih(kategori.kode).upper() or 'LAINNYA'}"
        # kalau nama sudah dipakai, otomatis diberi akhiran acak (sama seperti perilaku lama)
        return default_storage.get_available_name(f"{folder}/{dasar}.pdf")
    return f"{FOLDER[jenis]}/{uuid.uuid4().hex[:8]}-{dasar[:45]}.pdf"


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

    unit = kategori = None
    if jenis == "arsip":
        pk = request.POST.get("kategori", "")
        kategori = Kategori.objects.filter(pk=pk).first() if pk.isdigit() else None
        if not kategori:
            return JsonResponse({"error": "Pilih kategori dulu sebelum mengunggah berkas."}, status=400)
        unit = _unit_arsip(request)
        if not unit:
            return JsonResponse({"error": "Unit kerja tidak ditemukan."}, status=400)

    kunci = buat_kunci(jenis, nama, unit, kategori)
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