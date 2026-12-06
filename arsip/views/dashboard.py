from django.http import HttpResponse
from accounts.models import UnitKerja
from django.utils.formats import date_format
from datetime import date
from itertools import accumulate
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Sum
from django.db.models.functions import ExtractMonth
from django.shortcuts import redirect, render
from ..exports import BULAN, buat_excel_rekap_gabung, buat_pdf_rekap
from ..models import Arsip
from .umum import URUTAN, _bagian, _filter_periode, _periode, susun_tabel

@login_required
def dashboard(request):
    if not request.user.bisa_arsip:
        if request.user.bisa_surat_kasekwan:
            return redirect("surat_masuk_list")
        raise PermissionDenied
    qs, bagian, _ = _bagian(request, Arsip.objects.untuk(request.user))
    
def _cari(qs, q):
    """Cari di uraian (nomor surat, perihal, dan seterusnya). Kosong = tidak difilter."""
    q = (q or "" ).strip()
    return qs.filter(uraian__icontains=q) if q else qs


def _tahun(request, qs):
    """Tahun rekap dari ?tahun=. Hanya tahun yang ada datanya (atau tahun ini) yang diterima."""
    ini = date.today().year
    pilihan = sorted({d.year for d in qs.dates("tanggal", "year")} | {ini})
    t = request.GET.get("tahun", "")
    return (int(t) if t.isascii() and t.isdigit() and int(t) in pilihan else ini), pilihan


def rekap_bagian(qs, units, tahun):
    """Total berkas (jumlah bks) per bagian per bulan di satu tahun, plus jumlah per bulan dan total kumulatif."""
    hasil = (qs.filter(tanggal__year=tahun)
               .annotate(bln=ExtractMonth("tanggal"))
               .order_by()
               .values("unit_kerja_id", "bln")
               .annotate(total=Sum("jumlah")))
    isi = {(r["unit_kerja_id"], r["bln"]): r["total"] for r in hasil}
    baris = [{"unit": u, "bulan": [isi.get((u.pk, b), 0) for b in range(1, 13)]} for u in units]
    jumlah = [sum(b["bulan"][i] for b in baris) for i in range(12)]
    return {"baris": baris, "jumlah": jumlah, "total": list(accumulate(jumlah)),
            "total_semua": sum(jumlah)}


KLASIFIKASI_REKAP = [
    ("HK", "Hukum (HK)"),
    ("HM", "Humas (HM)"),
    ("KP", "Kepegawaian (KP)"),
    ("KU", "Keuangan (KU)"),
    ("OR", "Organisasi (OR)"),
    ("PA", "Pengelolaan Data (PA)"),
    ("PR", "Perencanaan (PR)"),
    ("PS", "Pengelolaan Aset BMN (PS)"),
    ("PW", "Pengawasan (PW)"),
    ("UM", "Umum (UM)"),
    ("SA", "Sumber Daya Air (SA)"),
    ("SM", "Pengembangan SDM (SM)"),
]


def _saring_bulan(qs, bulan):
    return qs.filter(tanggal__month=bulan) if bulan else qs


def rekap_klasifikasi(qs, units, tahun, bulan=None):
    kode = [k for k, _ in KLASIFIKASI_REKAP]
    hasil = (_saring_bulan(qs.filter(tanggal__year=tahun, kategori__kode__in=kode), bulan)
               .order_by()
               .values("unit_kerja_id", "kategori__kode")
               .annotate(total=Sum("jumlah")))
    isi = {(r["unit_kerja_id"], r["kategori__kode"]): r["total"] for r in hasil}
    baris = [{"unit": u, "kategori": [isi.get((u.pk, k), 0) for k in kode]} for u in units]
    jumlah = [sum(b["kategori"][i] for b in baris) for i in range(len(kode))]
    return {"kategori": [label for _, label in KLASIFIKASI_REKAP], "baris": baris,
            "jumlah": jumlah, "total_semua": sum(jumlah)}


def rekap_jenis_sifat(qs, units, tahun, bulan=None):
    def hitung(field, pilihan):
        hasil = (_saring_bulan(qs.filter(tanggal__year=tahun), bulan)
                   .order_by()
                   .values("unit_kerja_id", field)
                   .annotate(total=Sum("jumlah")))
        isi = {(r["unit_kerja_id"], r[field]): r["total"] for r in hasil}
        kode = [k for k, _ in pilihan]
        baris = [{"unit": u, "nilai": [isi.get((u.pk, k), 0) for k in kode]} for u in units]
        jumlah = [sum(b["nilai"][i] for b in baris) for i in range(len(kode))]
        return {"kolom": [label for _, label in pilihan], "baris": baris,
                "jumlah": jumlah, "total_semua": sum(jumlah)}

    return {
        "jenis": hitung("keterangan", [("asli", "Asli"), ("copy", "Copy")]),
        "sifat": hitung("keamanan", [("terbuka", "Biasa"), ("terbatas", "Terbatas"), ("rahasia", "Rahasia")]),
    }


@login_required
def dashboard(request):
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
    admin = request.user.is_admin_role
    semua = Arsip.objects.all()   # tabel rekap menampilkan total seluruh bagian untuk semua akun
    tahun, pilihan_tahun = _tahun(request, semua)
    unit_rekap = UnitKerja.objects.order_by("id")
    bulan = request.GET.get("bulan", "")
    bulan = int(bulan) if bulan.isdigit() and 1 <= int(bulan) <= 12 else None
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
    if not (u.is_atasan or u.is_admin_role):
        raise PermissionDenied
    semua = Arsip.objects.all()
    tahun, _ = _tahun(request, semua)
    bulan = request.GET.get("bulan", "")
    bulan = int(bulan) if bulan.isdigit() and 1 <= int(bulan) <= 12 else None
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
