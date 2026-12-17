"""View register Surat Masuk dan Surat Keluar Kasekwan (satu logika untuk dua jenis)."""
from dataclasses import dataclass
from datetime import date
from typing import Callable

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from master.models import Kategori
from ..audit import catat
from ..exports import (BULAN, buat_excel_surat_keluar, buat_excel_surat_masuk, buat_pdf_surat_keluar,
                       buat_pdf_surat_masuk, label_periode)
from ..forms import ImportExcelForm, SuratKeluarForm, SuratMasukForm
from ..importer import (FIELD_KOREKSI_SURAT_KELUAR, FIELD_KOREKSI_SURAT_MASUK, ImportGagal, baca_koreksi,
                        proses_import_surat_keluar, proses_import_surat_masuk)
from ..models import SuratKeluar, SuratMasuk
from ..waktu import bulan_berikut
from .umum import (_kirim_file, _konteks_halaman, _per_halaman, _periode, _sajikan_berkas,
                   akses_surat_kasekwan)


@dataclass(frozen=True)
class JenisSurat:
    jenis: str              
    model: type
    form: type
    kolom_cari: tuple
    proses_import: Callable
    field_koreksi: tuple
    buat_excel: Callable
    buat_pdf: Callable

    @property
    def nama(self):
        return f"Surat {self.jenis.title()}"

    @property
    def url_list(self):
        return f"surat_{self.jenis}_list"

    @property
    def objek(self):
        return f"Surat{self.jenis.title()}"

    def queryset(self):
        return self.model.objects.select_related("kategori").order_by("tanggal_surat", "id")


MASUK = JenisSurat(
    "masuk", SuratMasuk, SuratMasukForm,
    ("isi_ringkas", "dari", "kepada", "tembusan", "keterangan", "nomor_urut", "sub_kode", "kode_asal",
     "kategori__kode"),
    proses_import_surat_masuk, FIELD_KOREKSI_SURAT_MASUK, buat_excel_surat_masuk, buat_pdf_surat_masuk,
)
KELUAR = JenisSurat(
    "keluar", SuratKeluar, SuratKeluarForm,
    ("isi_ringkas", "kepada", "tembusan", "keterangan", "nomor_urut", "sub_kode", "kategori__kode"),
    proses_import_surat_keluar, FIELD_KOREKSI_SURAT_KELUAR, buat_excel_surat_keluar, buat_pdf_surat_keluar,
)


def _susun_lembar(j, awal, akhir, mode):
    """Tab Excel/PDF. mode "gabung" = satu tab untuk seluruh rentang, selain itu satu tab per bulan."""
    qs = j.queryset()

    def tab(nama, dari, sampai):
        daftar = list(qs.periode(dari, sampai))
        if not daftar:
            return []
        bulan, tahun = label_periode(dari, sampai)
        return [{"nama": nama, "bulan": bulan, "tahun": tahun, "daftar": daftar}]

    if mode == "gabung":
        return tab(j.nama, awal, akhir)

    hasil = []
    banyak_tahun = awal.year != akhir.year
    b = awal
    while b <= akhir:
        hasil += tab(BULAN[b.month - 1] + (f" {b.year}" if banyak_tahun else ""), b, b)
        b = bulan_berikut(b)
    return hasil


def _daftar(j, request):
    qs = j.queryset()
    q = request.GET.get("q", "").strip()
    bulan = request.GET.get("bulan", "")
    sifat = request.GET.get("sifat", "")
    kat = request.GET.get("kat", "")
    if bulan:
        try:
            y, m = map(int, bulan.split("-"))
            qs = qs.filter(tanggal_surat__year=y, tanggal_surat__month=m)
        except ValueError:
            pass
    if sifat in j.model.Sifat.values:
        qs = qs.filter(sifat=sifat)
    if kat:
        qs = qs.filter(kategori__kode=kat)
    if q:
        cari = Q()
        for kolom in j.kolom_cari:
            cari |= Q(**{f"{kolom}__icontains": q})
        qs = qs.filter(cari)
    per = _per_halaman(request)
    pager = Paginator(qs, per)
    halaman = pager.get_page(request.GET.get("page"))
    ctx = {
        "daftar": halaman, **_konteks_halaman(pager, halaman, per),
        "q": q, "bulan": bulan, "sifat": sifat, "kat": kat,
        "kategori_list": Kategori.objects.all(),
        "sifat_list": j.model.Sifat.choices,
        "tahun_ini": date.today().year,
        "jenis": j.jenis,
    }
    templat = "_tabel.html" if request.headers.get("HX-Request") else "list.html"
    return render(request, f"website/surat/{templat}", ctx)


def _form(j, request, pk=None):
    if not request.headers.get("HX-Request"):
        return redirect(j.url_list)

    obj = get_object_or_404(j.model, pk=pk) if pk else None
    berkas_lama = obj.berkas.name if obj else ""
    form = j.form(request.POST or None, request.FILES or None, instance=obj)

    if request.method == "POST" and form.is_valid():
        s = form.save(commit=False)
        if not obj:
            s.created_by = request.user
        s.save()
        if berkas_lama and berkas_lama != s.berkas.name:
            s.berkas.storage.delete(berkas_lama)
        catat(request, "ubah" if obj else "tambah", j.objek, s.pk, str(s))
        messages.success(request, f"{j.nama.capitalize()} berhasil disimpan.")
        return HttpResponse(headers={"HX-Refresh": "true"})

    return render(request, "website/surat/_modal_form.html", {
        "form": form,
        "judul": f"{'Ubah' if obj else 'Tambah'} {j.nama}",
        "max_mb": settings.MAX_UPLOAD_MB,
        "kategori_map": {str(k.pk): k.kode for k in Kategori.objects.all()},
        "pakai_r2": settings.USE_R2,
        "jenis": j.jenis,
    })


def _hapus(j, request, pk):
    obj = get_object_or_404(j.model, pk=pk)
    ket = str(obj)
    obj.delete()
    catat(request, "hapus", j.objek, pk, ket)
    messages.success(request, f"{j.nama.capitalize()} berhasil dihapus.")
    return redirect(j.url_list)


def _berkas(j, request, pk):
    s = get_object_or_404(j.model, pk=pk)
    return _sajikan_berkas(request, s, objek=j.objek, nama_file=f"surat-{j.jenis}-{s.pk}.pdf",
                           url_list=j.url_list, label="Surat")


def _export(j, request):
    awal, akhir = _periode(request, None)
    lembar = _susun_lembar(j, awal, akhir, request.GET.get("mode", "per_bulan"))
    if not lembar:
        messages.error(request, f"Tidak ada {j.nama.lower()} pada periode yang dipilih.")
        return redirect(j.url_list)

    nama_file = f"{j.nama} Kasekwan {awal:%Y-%m}"
    if akhir != awal:
        nama_file += f" sd {akhir:%Y-%m}"
    return _kirim_file(request, lembar, nama_file, j.buat_excel, j.buat_pdf)


def _import(j, request):
    if not request.headers.get("HX-Request"):
        return redirect(j.url_list)

    konteks = {"jenis": j.jenis, "url_import": f"surat_{j.jenis}_import"}
    if request.method != "POST":
        return render(request, "website/shared/_modal_import_surat.html",
                      {**konteks, "max_mb": settings.MAX_UPLOAD_MB})

    templat = "website/shared/_hasil_import_surat.html"
    form = ImportExcelForm(request.POST, request.FILES)
    if not form.is_valid():
        return render(request, templat, {"error": form.errors["file"][0]})

    simpan = request.POST.get("simpan") == "1"
    try:
        hasil = j.proses_import(form.cleaned_data["file"], request.user, simpan=simpan,
                                koreksi=baca_koreksi(request.POST, j.field_koreksi))
    except ImportGagal as e:
        return render(request, templat, {"error": str(e)})
    if simpan:
        catat(request, "import", j.objek, "", f"{hasil['diimpor']} {j.nama.lower()}")
    return render(request, templat, {**konteks, "hasil": hasil, "simpan": simpan})


def _buat_view(fungsi, jenis_surat, *dekorator):
    """Bungkus fungsi generik jadi view untuk satu jenis surat, lengkap dengan cek akses."""
    def view(request, *args, **kwargs):
        return fungsi(jenis_surat, request, *args, **kwargs)
    for d in (*dekorator, akses_surat_kasekwan, login_required):
        view = d(view)
    return view


surat_masuk_list = _buat_view(_daftar, MASUK)
surat_masuk_form = _buat_view(_form, MASUK)
surat_masuk_hapus = _buat_view(_hapus, MASUK, require_POST)
surat_masuk_berkas = _buat_view(_berkas, MASUK)
surat_masuk_export = _buat_view(_export, MASUK)
surat_masuk_import = _buat_view(_import, MASUK)

surat_keluar_list = _buat_view(_daftar, KELUAR)
surat_keluar_form = _buat_view(_form, KELUAR)
surat_keluar_hapus = _buat_view(_hapus, KELUAR, require_POST)
surat_keluar_berkas = _buat_view(_berkas, KELUAR)
surat_keluar_export = _buat_view(_export, KELUAR)
surat_keluar_import = _buat_view(_import, KELUAR)
