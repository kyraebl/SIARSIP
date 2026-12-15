from datetime import date

from django.conf import settings
from django.contrib import messages
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Q

from master.models import Kategori
from ..audit import catat
from ..exports import BULAN, buat_excel_surat_keluar, buat_pdf_surat_keluar, label_periode
from ..forms import SuratKeluarForm, ImportExcelForm
from ..importer import FIELD_KOREKSI_SURAT_KELUAR, ImportGagal, baca_koreksi, proses_import_surat_keluar
from ..models import SuratKeluar
from .umum import _bulan_berikut, _kirim_file, _konteks_halaman, _per_halaman, _periode, akses_surat_kasekwan

OBJEK = "SuratKeluar"


def _queryset():
    return SuratKeluar.objects.select_related("kategori").order_by("tanggal_surat", "id")


def _susun_lembar(qs, awal, akhir, mode):
    """Tab Excel/PDF. mode "gabung" = satu tab untuk seluruh rentang, selain itu satu tab per bulan."""
    if mode == "gabung":
        daftar = list(qs.periode(awal, akhir))
        bulan, tahun = label_periode(awal, akhir)
        return [{"nama": "Surat Keluar", "bulan": bulan, "tahun": tahun, "daftar": daftar}] if daftar else []

    hasil = []
    banyak_tahun = awal.year != akhir.year
    b = awal
    while b <= akhir:
        daftar = list(qs.periode(b, b))
        if daftar:
            nama = BULAN[b.month - 1] + (f" {b.year}" if banyak_tahun else "")
            bulan, tahun = label_periode(b, b)
            hasil.append({"nama": nama, "bulan": bulan, "tahun": tahun, "daftar": daftar})
        b = _bulan_berikut(b)
    return hasil


@login_required
@akses_surat_kasekwan
def surat_keluar_list(request):
    qs = _queryset()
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
    if sifat in SuratKeluar.Sifat.values:
        qs = qs.filter(sifat=sifat)
    if kat:
        qs = qs.filter(kategori__kode=kat)
    if q:
        qs = qs.filter(
            Q(isi_ringkas__icontains=q) | Q(kepada__icontains=q) | Q(tembusan__icontains=q)
            | Q(keterangan__icontains=q) | Q(nomor_urut__icontains=q) | Q(sub_kode__icontains=q)
            | Q(kategori__kode__icontains=q)
        )
    per = _per_halaman(request)
    pager = Paginator(qs, per)
    halaman = pager.get_page(request.GET.get("page"))
    ctx = {
        "daftar": halaman, **_konteks_halaman(pager, halaman, per),
        "q": q, "bulan": bulan, "sifat": sifat, "kat": kat,
        "kategori_list": Kategori.objects.all(),
        "sifat_list": SuratKeluar.Sifat.choices,
        "tahun_ini": date.today().year,
    }
    if request.headers.get("HX-Request"):
        return render(request, "website/surat_keluar/_tabel.html", ctx)
    return render(request, "website/surat_keluar/list.html", ctx)


@login_required
@akses_surat_kasekwan
def surat_keluar_form(request, pk=None):
    if not request.headers.get("HX-Request"):
        return redirect("surat_keluar_list")

    obj = get_object_or_404(SuratKeluar, pk=pk) if pk else None
    berkas_lama = obj.berkas.name if obj else ""
    form = SuratKeluarForm(request.POST or None, request.FILES or None, instance=obj)

    if request.method == "POST" and form.is_valid():
        s = form.save(commit=False)
        if not obj:
            s.created_by = request.user
        s.save()
        if berkas_lama and berkas_lama != s.berkas.name:
            s.berkas.storage.delete(berkas_lama)
        catat(request, "ubah" if obj else "tambah", OBJEK, s.pk, str(s))
        messages.success(request, "Surat keluar berhasil disimpan.")
        return HttpResponse(headers={"HX-Refresh": "true"})

    return render(request, "website/surat_keluar/_modal_form.html", {
        "form": form,
        "judul": "Ubah Surat Keluar" if obj else "Tambah Surat Keluar",
        "max_mb": settings.MAX_UPLOAD_MB,
        "kategori_map": {str(k.pk): k.kode for k in Kategori.objects.all()},
        "pakai_r2": settings.USE_R2,
    })


@login_required
@akses_surat_kasekwan
@require_POST
def surat_keluar_hapus(request, pk):
    obj = get_object_or_404(SuratKeluar, pk=pk)
    ket = str(obj)
    obj.delete()
    catat(request, "hapus", OBJEK, pk, ket)
    messages.success(request, "Surat keluar berhasil dihapus.")
    return redirect("surat_keluar_list")


@login_required
@akses_surat_kasekwan
def surat_keluar_berkas(request, pk):
    s = get_object_or_404(SuratKeluar, pk=pk)
    if not s.berkas:
        raise Http404("Surat ini belum punya berkas.")

    if not s.berkas.storage.exists(s.berkas.name):
        SuratKeluar.objects.filter(pk=s.pk).update(berkas="")
        messages.error(request, "Berkas tidak ditemukan di penyimpanan. Silakan unggah ulang.")
        return redirect("surat_keluar_list")

    catat(request, "lihat_berkas", OBJEK, s.pk, str(s))
    if settings.USE_R2:
        return redirect(s.berkas.url)

    resp = FileResponse(s.berkas.open("rb"), content_type="application/pdf")
    resp["Content-Disposition"] = f'inline; filename="surat-keluar-{s.pk}.pdf"'
    resp["X-Content-Type-Options"] = "nosniff"
    resp["Cache-Control"] = "private, no-store"
    return resp


@login_required
@akses_surat_kasekwan
def surat_keluar_export(request):
    awal, akhir = _periode(request, None)
    mode = request.GET.get("mode", "per_bulan")
    lembar = _susun_lembar(_queryset(), awal, akhir, mode)
    if not lembar:
        messages.error(request, "Tidak ada surat keluar pada periode yang dipilih.")
        return redirect("surat_keluar_list")

    nama_file = f"Surat Keluar Kasekwan {awal:%Y-%m}"
    if akhir != awal:
        nama_file += f" sd {akhir:%Y-%m}"
    return _kirim_file(request, lembar, nama_file, buat_excel_surat_keluar, buat_pdf_surat_keluar)


@login_required
@akses_surat_kasekwan
def surat_keluar_import(request):
    if not request.headers.get("HX-Request"):
        return redirect("surat_keluar_list")

    if request.method != "POST":
        return render(request, "website/shared/_modal_import_surat.html", {
            "max_mb": settings.MAX_UPLOAD_MB, "jenis": "keluar", "url_import": "surat_keluar_import"})

    form = ImportExcelForm(request.POST, request.FILES)
    if not form.is_valid():
        return render(request, "website/shared/_hasil_import_surat.html", {"error": form.errors["file"][0]})

    simpan = request.POST.get("simpan") == "1"
    try:
        hasil = proses_import_surat_keluar(form.cleaned_data["file"], request.user, simpan=simpan,
                                          koreksi=baca_koreksi(request.POST, FIELD_KOREKSI_SURAT_KELUAR))
    except ImportGagal as e:
        return render(request, "website/shared/_hasil_import_surat.html", {"error": str(e)})
    if simpan:
        catat(request, "import", OBJEK, "", f"{hasil['diimpor']} surat keluar")
    return render(request, "website/shared/_hasil_import_surat.html", {
        "hasil": hasil, "simpan": simpan, "jenis": "keluar", "url_import": "surat_keluar_import"})