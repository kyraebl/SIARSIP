from django.http import HttpResponse
from accounts.models import UnitKerja
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from arsip.audit import catat
from ..exports import buat_excel_inaktif, buat_pdf_inaktif
from ..models import ArsipInaktif
from ..forms import ArsipInaktifForm, ImportExcelForm
from ..importer import FIELD_KOREKSI, ImportGagal, MAKS_BARIS, proses_import_inaktif
from .umum import _bagian, _kirim_file, _modal_pilih_unit, _unit_tujuan, akses_arsip, bukan_atasan

def _inaktif_saring(request):
    """Arsip inaktif sesuai wewenang dan filter (bagian untuk admin, tahun, kata kunci)."""
    dasar = ArsipInaktif.objects.untuk(request.user)
    qs, bagian, _ = _bagian(request, dasar)
    q = request.GET.get("q", "").strip()
    tahun = request.GET.get("tahun", "")
    if tahun.isdigit():
        qs = qs.filter(tahun=int(tahun))
    if q:
        qs = qs.filter(Q(uraian__icontains=q) | Q(kode__icontains=q) | Q(indeks__icontains=q))
    qs = qs.select_related("unit_kerja").order_by("unit_kerja_id", "kode", "no_berkas", "no_urut", "id")
    return dasar, qs, q, tahun, bagian


@login_required
@akses_arsip
@bukan_atasan
def arsip_inaktif_list(request):
    dasar, qs, q, tahun, bagian = _inaktif_saring(request)
    admin = request.user.lihat_semua_bagian
    ctx = {
        "daftar": qs, "jumlah": qs.count(), "q": q, "tahun": tahun, "bagian": bagian,
        "tahun_list": dasar.order_by("-tahun").values_list("tahun", flat=True).distinct(),
        "tampil_bagian": admin and bagian == "semua",
        "units": UnitKerja.objects.order_by("id") if admin else [],
    }
    if request.headers.get("HX-Request"):
        return render(request, "website/inaktif/_tabel.html", ctx)
    return render(request, "website/inaktif/list.html", ctx)


@login_required
@akses_arsip
@bukan_atasan
def arsip_inaktif_form(request, pk=None):
    if not request.headers.get("HX-Request"):
        return redirect("arsip_inaktif_list")
    user = request.user
    obj = get_object_or_404(ArsipInaktif.objects.untuk(user), pk=pk) if pk else None
    unit = obj.unit_kerja if obj else _unit_tujuan(request, user)
    if not unit:
        if user.lihat_semua_bagian:
            return _modal_pilih_unit(request, "Tambah Arsip Inaktif")
        messages.error(request, "Akun ini belum punya unit kerja. Atur dulu lewat halaman admin.")
        return HttpResponse(headers={"HX-Redirect": reverse("arsip_inaktif_list")})

    form = ArsipInaktifForm(request.POST or None, instance=obj)
    if request.method == "POST" and form.is_valid():
        a = form.save(commit=False)
        if not obj:
            a.unit_kerja = unit
        a.save()
        catat(request, "tambah" if not obj else "ubah", "ArsipInaktif", a.pk, str(a))
        messages.success(request, "Arsip inaktif berhasil disimpan.")
        return HttpResponse(headers={"HX-Refresh": "true"})
    judul = "Ubah Arsip Inaktif" if obj else "Tambah Arsip Inaktif"
    return render(request, "website/inaktif/_modal_form.html", {
        "form": form, "judul": judul, "pilih_unit": not user.unit_kerja and not obj, "unit": unit,
    })


@login_required
@akses_arsip
@bukan_atasan
@require_POST
def arsip_inaktif_hapus(request, pk):
    obj = get_object_or_404(ArsipInaktif.objects.untuk(request.user), pk=pk)
    catat(request, "hapus", "ArsipInaktif", obj.pk, str(obj))
    obj.delete()
    messages.success(request, "Arsip inaktif berhasil dihapus.")
    return redirect("arsip_inaktif_list")


def _baca_koreksi(post):
    """Ambil perbaikan dari tabel preview. Nama input: fix|<tab>|<baris>|<field>."""
    hasil = {}
    for nama, nilai in post.items():
        if not nama.startswith("fix|"):
            continue
        bagian = nama.split("|")
        if len(bagian) < 4 or not bagian[-2].isdigit() or bagian[-1] not in FIELD_KOREKSI:
            continue
        if len(hasil) > MAKS_BARIS:
            break
        tab = "|".join(bagian[1:-2])
        hasil.setdefault((tab, int(bagian[-2])), {})[bagian[-1]] = nilai[:200]
    return hasil


@login_required
@akses_arsip
@bukan_atasan
def arsip_inaktif_import(request):
    if not request.headers.get("HX-Request"):
        return redirect("arsip_inaktif_list")
    user = request.user
    unit = _unit_tujuan(request, user)
    if not unit:
        if user.lihat_semua_bagian:
            return _modal_pilih_unit(request, "Import Arsip Inaktif dari Excel")
        messages.error(request, "Akun ini belum punya unit kerja, jadi belum bisa import.")
        return HttpResponse(headers={"HX-Redirect": reverse("arsip_inaktif_list")})

    if request.method != "POST":
        return render(request, "website/inaktif/_modal_import.html", {
            "max_mb": settings.MAX_UPLOAD_MB, "unit": unit, "pilih_unit": not user.unit_kerja})

    form = ImportExcelForm(request.POST, request.FILES)
    if not form.is_valid():
        return render(request, "website/inaktif/_hasil_import.html", {"error": form.errors["file"][0]})
    simpan = request.POST.get("simpan") == "1"
    try:
        hasil = proses_import_inaktif(form.cleaned_data["file"], user, simpan=simpan, unit=unit,
                                      koreksi=_baca_koreksi(request.POST))
    except ImportGagal as e:
        return render(request, "website/inaktif/_hasil_import.html", {"error": str(e)})
    if simpan:
        catat(request, "import", "ArsipInaktif", "", f"{hasil['diimpor']} arsip ke bagian {unit.nama}")
    return render(request, "website/inaktif/_hasil_import.html", {"hasil": hasil, "simpan": simpan, "unit": unit})


@login_required
@akses_arsip
@bukan_atasan
def arsip_inaktif_export(request):
    """Export arsip inaktif.

    Semua bagian: susunan=gabung (default) = satu daftar dengan kolom BAGIAN, terpisah = satu tab per bagian.
    Pilih satu bagian = daftar bagian itu saja. mode per_tahun = satu tab per tahun, gabung = satu tab.
    """
    _, qs, _, tahun, bagian = _inaktif_saring(request)
    if not qs.exists():
        messages.error(request, "Tidak ada arsip inaktif untuk diexport.")
        return redirect("arsip_inaktif_list")

    mode = request.GET.get("mode", "per_tahun")
    gabung_unit = (request.user.lihat_semua_bagian and bagian == "semua"
                   and request.GET.get("susunan", "gabung") != "terpisah")

    if gabung_unit:
        kelompok = [(None, list(qs.order_by("kode", "unit_kerja_id", "no_berkas", "no_urut", "id")))]
    else:
        per_unit = {}
        for a in qs:
            per_unit.setdefault(a.unit_kerja, []).append(a)
        kelompok = list(per_unit.items())

    lembar = []
    for unit, daftar in kelompok:
        awalan = f"{unit.singkatan} " if unit else ""
        if mode == "per_tahun":
            per_tahun = {}
            for a in daftar:
                per_tahun.setdefault(a.tahun, []).append(a)
            for th in sorted(per_tahun):
                lembar.append((f"{awalan}{th}", unit, per_tahun[th]))
        else:
            lembar.append((unit.singkatan if unit else "Semua Bagian", unit, daftar))

    unit_ada = [u for u, _ in kelompok if u]
    label = unit_ada[0].singkatan if len(unit_ada) == 1 else "Semua Bagian"
    if tahun.isdigit():
        label += f" {tahun}"
    return _kirim_file(request, lembar, f"Daftar Arsip Inaktif {label}", buat_excel_inaktif, buat_pdf_inaktif)