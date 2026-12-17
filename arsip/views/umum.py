"""Helper bersama antar view: akses, paginasi, periode, dan pengiriman file."""
from datetime import date
from functools import wraps
from itertools import groupby

from django.conf import settings
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import redirect, render

from accounts.models import UnitKerja
from ..audit import catat
from ..waktu import bulan_berikut

URUTAN = ("kategori__urutan", "kategori__kode", "sub_kode", "tanggal", "id")
PER_HALAMAN = (10, 25, 50, 100)

def _per_halaman(request):
    """Jumlah data per halaman dari ?per=. Default 25."""
    per = request.GET.get("per", "")
    return int(per) if per.isdigit() and int(per) in PER_HALAMAN else 25


def _konteks_halaman(pager, halaman, per):
    return {
        "halaman": halaman, "jumlah": pager.count, "per": per, "per_opsi": PER_HALAMAN,
        "rentang": list(pager.get_elided_page_range(halaman.number, on_each_side=1, on_ends=1)),
        "elipsis": Paginator.ELLIPSIS,
    }

def bukan_atasan(view):
    """Atasan hanya boleh lihat rekap, tidak boleh menyentuh isi arsip."""
    @wraps(view)
    def _w(request, *a, **kw):
        if request.user.is_atasan:
            raise PermissionDenied
        return view(request, *a, **kw)
    return _w


def akses_surat_kasekwan(view):
    """Surat Masuk/Keluar Kasekwan hanya untuk Admin dan unit yang dicentang aksesnya (lihat Unit Kerja)."""
    @wraps(view)
    def _w(request, *a, **kw):
        if not request.user.bisa_surat_kasekwan:
            raise PermissionDenied
        return view(request, *a, **kw)
    return _w

def akses_arsip(view):
    """Arsip Aktif/Inaktif tidak boleh dibuka unit yang akses arsipnya dimatikan (lihat Unit Kerja)."""
    @wraps(view)
    def _w(request, *a, **kw):
        if not request.user.bisa_arsip:
            raise PermissionDenied
        return view(request, *a, **kw)
    return _w

def _unit_tujuan(request, user):
    """Unit tujuan data baru. Staf: unitnya sendiri. Admin tanpa unit: dipilih lewat parameter unit."""
    if user.unit_kerja:
        return user.unit_kerja
    if user.lihat_semua_bagian:
        pk = request.POST.get("unit") or request.GET.get("unit")
        if pk and pk.isdigit():
            return UnitKerja.objects.filter(pk=pk).first()
    return None


def _modal_pilih_unit(request, judul):
    return render(request, "website/shared/_modal_pilih_unit.html", {
        "judul": judul, "url": request.path,
        "unit_list": UnitKerja.objects.order_by("singkatan"),
    })


def susun_tabel(qs):
    """Kelompokkan per kategori > kode klasifikasi, lengkap dengan No. Berkas dan No. Item."""
    grup = []
    for _, per_kat in groupby(qs, key=lambda a: a.kategori_id):
        per_kat = list(per_kat)
        berkas = []
        for no, (_, per_kode) in enumerate(groupby(per_kat, key=lambda a: a.sub_kode), start=1):
            per_kode = list(per_kode)
            berkas.append({
                "no": no,
                "kode": per_kode[0].kode_klasifikasi,
                "baris": list(enumerate(per_kode, start=1)),
            })
        grup.append({"kategori": per_kat[0].kategori, "berkas": berkas})
    return grup


def _bulan(teks):
    try:
        y, m = map(int, teks.split("-"))
        return date(y, m, 1)
    except (ValueError, AttributeError):
        return None


def _periode(request, qs):
    """Ambil rentang bulan dari ?dari=&sampai=. Default: bulan berjalan."""
    awal = _bulan(request.GET.get("dari"))
    akhir = _bulan(request.GET.get("sampai"))
    if not awal:
        awal = date.today().replace(day=1)
    akhir = akhir or awal
    if akhir < awal:
        awal, akhir = akhir, awal
    return awal, akhir


def _filter_periode(qs, awal, akhir):
    return qs.filter(tanggal__gte=awal, tanggal__lt=bulan_berikut(akhir))


def _kirim_file(request, lembar, nama_file, buat_excel_fn, buat_pdf_fn):
    """Kirim hasil export sebagai Excel atau PDF sesuai ?tipe=. Isinya sama, hanya bentuk file."""
    if request.GET.get("tipe") == "pdf":
        data, jenis, ekstensi = buat_pdf_fn(lembar), "application/pdf", "pdf"
    else:
        data, ekstensi = buat_excel_fn(lembar), "xlsx"
        jenis = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    resp = HttpResponse(data, content_type=jenis)
    resp["Content-Disposition"] = f'attachment; filename="{nama_file}.{ekstensi}"'
    return resp


def _bagian(request, qs):
    """Filter bagian untuk admin: ?bagian=semua atau ?bagian=<id unit>. Staf selalu unitnya sendiri."""
    if not request.user.lihat_semua_bagian:
        return qs, "semua", None
    pilih = request.GET.get("bagian", "semua")
    unit = UnitKerja.objects.filter(pk=int(pilih)).first() if pilih.isdigit() else None
    if unit:
        return qs.filter(unit_kerja=unit), str(unit.pk), unit
    return qs, "semua", None

def potong_grup(grup, mulai, akhir):
    """Ambil baris ke-mulai sampai ke-akhir (0-based) dari hasil susun_tabel.

    No. berkas dan No. item tetap sesuai urutan di seluruh data, jadi halaman 2 tidak mulai lagi dari 1."""
    hasil, i = [], 0
    for g in grup:
        berkas = []
        for b in g["berkas"]:
            baris = []
            for item in b["baris"]:
                if mulai <= i < akhir:
                    baris.append(item)
                i += 1
            if baris:
                berkas.append({**b, "baris": baris})
        if berkas:
            hasil.append({**g, "berkas": berkas})
    return hasil


def _sajikan_berkas(request, obj, *, objek, nama_file, url_list, label):
    """Tampilkan PDF milik obj (redirect ke R2 atau stream dari folder media), sekaligus dicatat di log."""
    if not obj.berkas:
        raise Http404(f"{label} ini belum punya berkas.")

    if not obj.berkas.storage.exists(obj.berkas.name):
        type(obj).objects.filter(pk=obj.pk).update(berkas="")
        messages.error(request, "Berkas tidak ditemukan di penyimpanan. Silakan unggah ulang.")
        return redirect(url_list)

    catat(request, "lihat_berkas", objek, obj.pk, str(obj))
    if settings.USE_R2:
        return redirect(obj.berkas.url)

    resp = FileResponse(obj.berkas.open("rb"), content_type="application/pdf")
    resp["Content-Disposition"] = f'inline; filename="{nama_file}"'
    resp["X-Content-Type-Options"] = "nosniff"
    resp["Cache-Control"] = "private, no-store"
    return resp
