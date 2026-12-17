"""Perhitungan rekap berkas, dipakai dashboard web, export rekap, dan dashboard admin."""
from datetime import date
from itertools import accumulate

from django.db.models import Sum
from django.db.models.functions import ExtractMonth

def tahun_rekap(request, qs):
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
        "jenis": hitung("keterangan", [("asli", "Asli"), ("copy", "Copy"), ("asli_copy", "Asli dan Copy")]),
        "sifat": hitung("keamanan", [("terbuka", "Biasa"), ("terbatas", "Terbatas"), ("rahasia", "Rahasia")]),
    }


def bulan_rekap(request):
    """Bulan dari ?bulan=1..12, None kalau kosong atau tidak valid."""
    bulan = request.GET.get("bulan", "")
    return int(bulan) if bulan.isdigit() and 1 <= int(bulan) <= 12 else None
