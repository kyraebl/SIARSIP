from django.http import HttpResponse, FileResponse, Http404
from accounts.models import UnitKerja
from django.conf import settings
from django.utils.formats import date_format
from datetime import date
from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Q

from master.models import Kategori, KodeTujuan, Pengesah
from ..exports import BULAN, buat_excel, buat_pdf, label_periode
from ..models import Arsip
from ..forms import ArsipForm, ImportExcelForm
from ..importer import FIELD_KOREKSI_AKTIF, ImportGagal, baca_koreksi, proses_import
from ..audit import catat
from .umum import URUTAN, _bagian, _bulan_berikut, _filter_periode, _kirim_file, _konteks_halaman, _modal_pilih_unit, _per_halaman, _periode, _unit_tujuan, akses_arsip, bukan_atasan, potong_grup, susun_tabel

def buat_lembar(data, unit, awal, akhir, mode, awalan=""):
    """Kumpulan tab Excel untuk satu kelompok data. unit=None berarti gabungan semua bagian.

    mode "gabung" = satu tab untuk seluruh rentang, selain itu satu tab per bulan.
    """
    gabungan = unit is None
    pengesah = None if gabungan else Pengesah.objects.filter(unit_kerja=unit).first()
    unit_label = "SEMUA BAGIAN" if gabungan else unit.nama.upper()

    def ambil(dari, sampai):
        per = (_filter_periode(data, dari, sampai)
               .select_related("kategori", "kode_tujuan", "unit_kerja")
               .order_by(*URUTAN))
        return susun_tabel(per)

    def tab(nama, dari, sampai, grup):
        bulan_label, tahun_label = label_periode(dari, sampai)
        return {"nama": nama, "unit_label": unit_label, "bulan": bulan_label,
                "tahun": tahun_label, "grup": grup, "pengesah": pengesah, "gabungan": gabungan}

    hasil = []
    if mode == "gabung":
        grup = ambil(awal, akhir)
        if grup:
            hasil.append(tab(awalan.strip(" -") or "Daftar Isi Berkas", awal, akhir, grup))
    else:
        banyak_tahun = awal.year != akhir.year
        b = awal
        while b <= akhir:
            grup = ambil(b, b)
            if grup:
                nama = awalan + BULAN[b.month - 1].title()
                if banyak_tahun:
                    nama += f" {b.year}"
                hasil.append(tab(nama, b, b, grup))
            b = _bulan_berikut(b)
    return hasil


@login_required
@akses_arsip
def arsip_export(request):
    user = request.user
    qs, bagian, unit_pilih = _bagian(request, Arsip.objects.untuk(user))
    if not user.lihat_semua_bagian:
        unit_pilih = user.unit_kerja
        if not unit_pilih:
            messages.error(request, "Akun ini belum punya unit kerja, jadi belum bisa export.")
            return redirect("dashboard")
        qs = qs.filter(unit_kerja=unit_pilih)

    awal, akhir = _periode(request, qs)
    mode = request.GET.get("mode", "per_bulan")
    terpisah = unit_pilih is None and request.GET.get("susunan") == "terpisah"

    lembar = []
    if terpisah:
        for u in UnitKerja.objects.order_by("id"):
            lembar += buat_lembar(qs.filter(unit_kerja=u), u, awal, akhir, mode, awalan=f"{u.singkatan} - ")
    else:
        lembar = buat_lembar(qs, unit_pilih, awal, akhir, mode)

    if not lembar:
        messages.error(request, "Tidak ada arsip pada periode yang dipilih.")
        return redirect("arsip_list")

    label = unit_pilih.singkatan if unit_pilih else "Semua Bagian"
    nama_file = f"Daftar Isi Berkas {label} {awal:%Y-%m}"
    if akhir != awal:
        nama_file += f" sd {akhir:%Y-%m}"
    return _kirim_file(request, lembar, nama_file, buat_excel, buat_pdf)


@login_required
@akses_arsip
@bukan_atasan
def arsip_list(request):
    qs = (Arsip.objects.untuk(request.user)
          .select_related("kategori", "kode_tujuan", "unit_kerja")
          .order_by(*URUTAN))
    qs, bagian, _ = _bagian(request, qs)
    q = request.GET.get("q", "").strip()
    bulan = request.GET.get("bulan", "")
    kat = request.GET.get("kat", "")
    if bulan:
        try:
            y, m = map(int, bulan.split("-"))
            qs = qs.filter(tanggal__year=y, tanggal__month=m)
        except ValueError:
            pass
    if kat:
        qs = qs.filter(kategori__kode=kat)
    if q:
        qs = qs.filter(uraian__icontains=q)
    jumlah = qs.count()
    per = _per_halaman(request)
    pager = Paginator(range(jumlah), per)
    halaman = pager.get_page(request.GET.get("page"))
    ctx = {
        "grup": potong_grup(susun_tabel(qs), halaman.start_index() - 1, halaman.end_index()),
        **_konteks_halaman(pager, halaman, per),
        "q": q, "bulan": bulan, "kat": kat,
        "kategori_list": Kategori.objects.all(),
        "tahun_ini": date.today().year,
        "bagian": bagian,
        "tampil_bagian": request.user.lihat_semua_bagian and bagian == "semua",
        "units": UnitKerja.objects.order_by("id") if request.user.lihat_semua_bagian else [],
    }
    if request.headers.get("HX-Request"):
        return render(request, "website/aktif/_tabel.html", ctx)
    return render(request, "website/aktif/list.html", ctx)


@login_required
@akses_arsip
def arsip_form(request, pk=None):
    if not request.headers.get("HX-Request"):
        return redirect("dashboard")

    user = request.user
    obj = get_object_or_404(Arsip.objects.untuk(user), pk=pk) if pk else None
    unit = obj.unit_kerja if obj else _unit_tujuan(request, user)
    if not unit:
        if user.lihat_semua_bagian:
            return _modal_pilih_unit(request, "Tambah Arsip")
        messages.error(request, "Akun ini belum punya unit kerja. Atur dulu lewat halaman admin.")
        return HttpResponse(headers={"HX-Redirect": reverse("dashboard")})

    berkas_lama = obj.berkas.name if obj else ""
    form = ArsipForm(request.POST or None, request.FILES or None, instance=obj, unit=unit)

    if request.method == "POST" and form.is_valid():
        a = form.save(commit=False)
        if not obj:
            a.unit_kerja = unit
            a.created_by = user
        a.save()
        if berkas_lama and berkas_lama != a.berkas.name:
            a.berkas.storage.delete(berkas_lama)
        catat(request, "tambah" if not obj else "ubah", "Arsip", a.pk, str(a))
        messages.success(request, f"Arsip berhasil disimpan di bulan {date_format(a.tanggal, 'F Y')}.")
        return HttpResponse(headers={"HX-Refresh": "true"})

    ctx = {
        "form": form,
        "judul": "Ubah Arsip" if obj else "Tambah Arsip",
        "max_mb": settings.MAX_UPLOAD_MB,
        "tujuan_map": {str(t.pk): {"kode": t.kode, "jabatan": t.nama_jabatan}
                       for t in KodeTujuan.objects.all()},
        "kategori_map": {str(k.pk): k.kode for k in Kategori.objects.all()},
        "bebas": form.bebas,
        "pilih_unit": not user.unit_kerja and not obj,
        "unit": unit,
        "pakai_r2": settings.USE_R2,
    }
    return render(request, "website/aktif/_modal_form.html", ctx)


@login_required
@akses_arsip
@bukan_atasan
@require_POST
def arsip_hapus(request, pk):
    obj = get_object_or_404(Arsip.objects.untuk(request.user), pk=pk)
    obj.delete()
    catat(request, "hapus", "Arsip", obj.pk, str(obj))
    messages.success(request, "Arsip berhasil dihapus.")
    return redirect("arsip_list")


@login_required
@akses_arsip
def arsip_berkas(request, pk):
    a = get_object_or_404(Arsip.objects.untuk(request.user), pk=pk)
    if not a.berkas:
        raise Http404("Arsip ini belum punya berkas.")

    if settings.USE_R2:
        if not a.berkas.storage.exists(a.berkas.name):
            Arsip.objects.filter(pk=a.pk).update(berkas="")
            messages.error(request, "Berkas tidak ditemukan di penyimpanan. Silakan unggah ulang.")
            return redirect("arsip_list")
        catat(request, "lihat_berkas", "Arsip", a.pk, str(a))
        return redirect(a.berkas.url)

    if not a.berkas.storage.exists(a.berkas.name):
        Arsip.objects.filter(pk=a.pk).update(berkas="")
        messages.error(request, "Berkas tidak ditemukan di penyimpanan. Silakan unggah ulang.")
        return redirect("arsip_list")

    catat(request, "lihat_berkas", "Arsip", a.pk, str(a))
    f = a.berkas.open("rb")

    resp = FileResponse(f, content_type="application/pdf")
    resp["Content-Disposition"] = f'inline; filename="arsip-{a.pk}.pdf"'
    resp["X-Content-Type-Options"] = "nosniff"
    resp["Cache-Control"] = "private, no-store"
    return resp


@login_required
@akses_arsip
def arsip_import(request):
    if not request.headers.get("HX-Request"):
        return redirect("dashboard")

    user = request.user
    unit = _unit_tujuan(request, user)
    if not unit:
        if user.lihat_semua_bagian:
            return _modal_pilih_unit(request, "Import dari Excel")
        messages.error(request, "Akun ini belum punya unit kerja, jadi belum bisa import.")
        return HttpResponse(headers={"HX-Redirect": reverse("dashboard")})

    if request.method != "POST":
        return render(request, "website/aktif/_modal_import.html", {
            "max_mb": settings.MAX_UPLOAD_MB, "unit": unit, "pilih_unit": not user.unit_kerja})

    form = ImportExcelForm(request.POST, request.FILES)
    if not form.is_valid():
        return render(request, "website/aktif/_hasil_import.html", {"error": form.errors["file"][0]})

    simpan = request.POST.get("simpan") == "1"
    try:
        hasil = proses_import(form.cleaned_data["file"], user, simpan=simpan, unit=unit,
                              koreksi=baca_koreksi(request.POST, FIELD_KOREKSI_AKTIF))
    except ImportGagal as e:
        return render(request, "website/aktif/_hasil_import.html", {"error": str(e)})
    if simpan:
        catat(request, "import", "Arsip", "", f"{hasil['diimpor']} arsip ke bagian {unit.nama}")
    return render(request, "website/aktif/_hasil_import.html", {"hasil": hasil, "simpan": simpan})