"""View dashboard dan export rekap."""
from datetime import date

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.utils.formats import date_format

from accounts.models import UnitKerja
from ..exports import BULAN, buat_excel_rekap_gabung, buat_pdf_rekap
from ..models import Arsip
from ..rekap import bulan_rekap, rekap_bagian, rekap_jenis_sifat, rekap_klasifikasi, tahun_rekap
from .umum import URUTAN, _bagian, _filter_periode, _periode, susun_tabel


def _cari(qs, q):
    """Cari di uraian (nomor surat, perihal, dan seterusnya). Kosong = tidak difilter."""
    q = (q or "").strip()
    return qs.filter(uraian__icontains=q) if q else qs


@login_required
def dashboard(request):
    if not request.user.bisa_arsip:
        if request.user.bisa_surat_kasekwan:
            return redirect("surat_masuk_list")
        raise PermissionDenied
    qs, bagian, _ = _bagian(request, Arsip.objects.untuk(request.user))
    atasan = request.user.is_atasan
    dasar = Arsip.objects.all() if atasan else qs
    awal, akhir = _periode(request, qs)
    q = request.GET.get("q", "").strip()
    per = (_cari(_filter_periode(qs, awal, akhir), q)
           .select_related("kategori", "kode_tujuan", "unit_kerja")
           .order_by(*URUTAN))
    today = date.today()
    stats = [
        ("Total arsip", dasar.count()),
        (f"Arsip bulan ini ({date_format(today, 'F Y')})",
        dasar.filter(tanggal__year=today.year, tanggal__month=today.month).count()),
    ]
    admin = request.user.lihat_semua_bagian
    semua = Arsip.objects.all()   
    tahun, pilihan_tahun = tahun_rekap(request, semua)
    unit_rekap = UnitKerja.objects.order_by("id")
    bulan = bulan_rekap(request)
    return render(request, "dashboard.html", {
        "stats": stats,
        "atasan": atasan,
        "rekap": rekap_bagian(semua, unit_rekap, tahun),
        "rekap_klas": rekap_klasifikasi(semua, unit_rekap, tahun, bulan),
        "rekap_js": rekap_jenis_sifat(semua, unit_rekap, tahun, bulan),
        "bulan_rekap": bulan,
        "tahun": tahun,
        "pilihan_tahun": pilihan_tahun,
        "nama_bulan": BULAN,
        "jumlah": per.count(),
        "q": q,
        "grup": susun_tabel(per),
        "dari": f"{awal:%Y-%m}",
        "sampai": f"{akhir:%Y-%m}",
        "mode": request.GET.get("mode", "per_bulan"),
        "units": UnitKerja.objects.order_by("id") if admin else [],
        "bagian": bagian,
        "susunan": request.GET.get("susunan", "gabung"),
        "tampil_bagian": admin and bagian == "semua",
    })


@login_required
def rekap_export(request):
    """Export 4 tabel rekap (bagian, klasifikasi, jenis, sifat) dalam 1 sheet. ?tipe=pdf untuk PDF, default Excel."""
    u = request.user
    if not (u.is_atasan or u.lihat_semua_bagian):
        raise PermissionDenied
    semua = Arsip.objects.all()
    tahun, _ = tahun_rekap(request, semua)
    bulan = bulan_rekap(request)
    units = UnitKerja.objects.order_by("id")
    bag = rekap_bagian(semua, units, tahun)
    klas = rekap_klasifikasi(semua, units, tahun, bulan)
    js = rekap_jenis_sifat(semua, units, tahun, bulan)
    periode = (BULAN[bulan - 1].title() if bulan else "Januari - Desember")

    def blok(judul, kepala, baris, jumlah):
        return {"judul": judul, "kepala": list(kepala),
                "baris": [(unit.singkatan, nilai) for unit, nilai in baris], "jumlah": jumlah}

    b_bagian = blok(f"Total berkas per bagian, tahun {tahun}", [b.title() for b in BULAN],
                    [(b["unit"], b["bulan"]) for b in bag["baris"]], bag["jumlah"])
    b_klas = blok(f"Total berkas per klasifikasi ({periode})", klas["kategori"],
                  [(b["unit"], b["kategori"]) for b in klas["baris"]], klas["jumlah"])
    b_jenis = blok(f"Total berkas per jenis ({periode})", js["jenis"]["kolom"],
                   [(b["unit"], b["nilai"]) for b in js["jenis"]["baris"]], js["jenis"]["jumlah"])
    b_sifat = blok(f"Total berkas per sifat ({periode})", js["sifat"]["kolom"],
                   [(b["unit"], b["nilai"]) for b in js["sifat"]["baris"]], js["sifat"]["jumlah"])

    if request.GET.get("tipe") == "pdf":
        data = buat_pdf_rekap(tahun, periode, b_bagian, b_klas, b_jenis, b_sifat)
        jenis_file, ekstensi = "application/pdf", "pdf"
    else:
        data = buat_excel_rekap_gabung(tahun, periode, b_bagian, b_klas, b_jenis, b_sifat)
        jenis_file, ekstensi = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "xlsx"
    resp = HttpResponse(data, content_type=jenis_file)
    resp["Content-Disposition"] = f'attachment; filename="Rekap Berkas {tahun}.{ekstensi}"'
    return resp
