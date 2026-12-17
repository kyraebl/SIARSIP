"""Halaman admin untuk arsip dan log aktivitas."""
import unfold
from datetime import date

from django.conf import settings
from django.contrib import admin
from django.contrib.admin.views.main import ChangeList
from django.core.exceptions import PermissionDenied
from django.db.models import Max, Min, Q
from django.shortcuts import redirect, render
from django.template.response import TemplateResponse
from django.urls import path
from django.utils.formats import date_format
from unfold.admin import ModelAdmin
from unfold.decorators import display
from django.db import models
from unfold.widgets import UnfoldAdminFileFieldWidget

from accounts.models import UnitKerja
from master.models import Kategori
from .audit import catat
from .exports import BULAN
from .forms import ImportExcelForm
from .importer import (ImportGagal, proses_import, proses_import_inaktif, proses_import_surat_keluar, proses_import_surat_masuk)
from .models import Arsip, ArsipInaktif, AuditLog, SuratKeluar, SuratMasuk
from .rekap import bulan_rekap, rekap_bagian, rekap_jenis_sifat, rekap_klasifikasi, tahun_rekap
from .views.umum import PER_HALAMAN, URUTAN, susun_tabel


class AuditMixin:
    """Catat tambah/ubah/hapus dari halaman admin ke Log Aktivitas."""
    nama_objek = ""   

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        catat(request, "ubah" if change else "tambah", self.nama_objek, obj.pk, str(obj))

    def delete_model(self, request, obj):
        pk, ket = obj.pk, str(obj)
        super().delete_model(request, obj)
        catat(request, "hapus", self.nama_objek, pk, ket)

    def delete_queryset(self, request, queryset):
        daftar = [(o.pk, str(o)) for o in queryset]
        super().delete_queryset(request, queryset)
        for pk, ket in daftar:
            catat(request, "hapus", self.nama_objek, pk, ket)

def _import_dari_admin(model_admin, request, templat, proses, kunci_cek):
    """Import Excel dari halaman admin. Bagian tujuan dipilih manual karena superadmin tidak punya unit kerja."""
    if request.method != "POST" or not model_admin.has_add_permission(request):
        raise PermissionDenied
    uid = request.POST.get("unit", "")
    unit = UnitKerja.objects.filter(pk=uid).first() if uid.isdigit() else None
    if not unit:
        return render(request, templat, {"error": "Pilih bagian tujuan dulu."})
    form = ImportExcelForm(request.POST, request.FILES)
    if not form.is_valid():
        return render(request, templat, {"error": form.errors["file"][0]})
    simpan = request.POST.get("simpan") == "1"
    try:
        hasil = proses(form.cleaned_data["file"], request.user, simpan=simpan, unit=unit)
    except ImportGagal as e:
        return render(request, templat, {"error": str(e)})
    if simpan and hasil["diimpor"]:
        catat(request, "import", model_admin.nama_objek, "", f"{hasil['diimpor']} arsip ke bagian {unit.nama}")
    return render(request, templat, {
        "hasil": hasil, "simpan": simpan, "unit": unit,
        "cek_awal": any(hasil.get(k) for k in kunci_cek),
    })

class BerkasAdminWidget(UnfoldAdminFileFieldWidget):
    template_name = "arsip/widgets/berkas_file_input.html"

@admin.register(Arsip)
class ArsipAdmin(AuditMixin, ModelAdmin):
    nama_objek = "Arsip"
    formfield_overrides = {models.FileField: {"widget": BerkasAdminWidget}}
    list_display = ("kode_klasifikasi", "uraian", "tanggal", "jumlah",
                    "keterangan", "keamanan", "unit_kerja")
    readonly_fields = ("uraian",)
    list_before_template = "admin/aktif/panel.html"
    ordering = URUTAN
    list_select_related = ("kategori", "kode_tujuan", "unit_kerja")
    change_list_template = "admin/aktif/change_list.html"

    def get_search_results(self, request, queryset, search_term):
        term = search_term.strip()
        if term:
            queryset = queryset.filter(uraian__icontains=term)
        return queryset, False

    def lookup_allowed(self, lookup, value, *args, **kwargs):
        if lookup == "kategori__kode":
            return True
        return super().lookup_allowed(lookup, value, *args, **kwargs)
    
    def _rekap(self, request):
        """Tabel rekap yang sama dengan dashboard web."""
        semua = Arsip.objects.all()
        tahun, pilihan_tahun = tahun_rekap(request, semua)
        bulan = bulan_rekap(request)

        units = UnitKerja.objects.order_by("id")
        bag = rekap_bagian(semua, units, tahun)
        klas = rekap_klasifikasi(semua, units, tahun, bulan)
        js = rekap_jenis_sifat(semua, units, tahun, bulan)

        def tabel(uid, judul, grup, kolom, baris, data, **extra):
            return {"uid": uid, "judul": judul, "grup": grup, "kolom": kolom,
                    "baris": [(b["unit"].singkatan, b[baris]) for b in data["baris"]],
                    "jumlah": data["jumlah"], "total_semua": data["total_semua"], **extra}

        today = date.today()
        rekap_stats = [
            ("Total arsip", semua.count()),
            (f"Arsip bulan ini ({date_format(today, 'F Y')})",
             semua.filter(tanggal__year=today.year, tanggal__month=today.month).count()),
        ]

        return {
            "rekap_tabel": [
                tabel("bagian", "Total berkas per bagian", None, [b.title() for b in BULAN], "bulan", bag,
                      penuh=True, pakai_no=True),
                tabel("klasifikasi", "Total berkas per klasifikasi", "Klasifikasi Jenis Berkas",
                      klas["kategori"], "kategori", klas, penuh=True, filter_bulan=True),
                tabel("jenis", "Total berkas per jenis", "Jenis", js["jenis"]["kolom"], "nilai",
                      js["jenis"], filter_bulan=True),
                tabel("sifat", "Total berkas per sifat", "Sifat", js["sifat"]["kolom"], "nilai",
                      js["sifat"], filter_bulan=True),
            ],
            "rekap_stats": rekap_stats,
            "rekap_tahun": tahun,
            "rekap_pilihan_tahun": pilihan_tahun,
            "rekap_bulan": bulan,
            "rekap_nama_bulan": [b.title() for b in BULAN],
        }

    def get_urls(self):
        custom = [
            path("dashboard/", self.admin_site.admin_view(self.dashboard_view),
                 name="arsip_arsip_dashboard"),
            path("import/", self.admin_site.admin_view(self.import_view),
                 name="arsip_arsip_import"),
        ]
        return custom + super().get_urls()

    def dashboard_view(self, request):
        if not self.has_view_permission(request):
            raise PermissionDenied
        context = {**self.admin_site.each_context(request), "title": "Dashboard",
                   **self._rekap(request)}
        return TemplateResponse(request, "admin/dashboard/index.html", context)

    def import_view(self, request):
        return _import_dari_admin(self, request, "admin/aktif/_hasil_import.html", proses_import,
                                  ("galat", "belum_nomor"))

    def changelist_view(self, request, extra_context=None):
        if "o" in request.GET:
            q = request.GET.copy()
            q.pop("o")
            return redirect(f"{request.path}?{q.urlencode()}" if q else request.path)

        batas = Arsip.objects.aggregate(a=Min("tanggal"), b=Max("tanggal"))
        th = request.GET.get("tanggal__year", "")
        tm = request.GET.get("tanggal__month", "")
        extra_context = {
            **(extra_context or {}),
            "export_units": UnitKerja.objects.order_by("id"),
            "export_dari": f"{batas['a']:%Y-%m}" if batas["a"] else "",
            "export_sampai": f"{batas['b']:%Y-%m}" if batas["b"] else "",
            "pa_kategori": Kategori.objects.all(),
            "pa_q": request.GET.get("q", ""),
            "pa_kat": request.GET.get("kategori__kode", ""),
            "pa_bulan": f"{th}-{int(tm):02d}" if th.isdigit() and tm.isdigit() else "",
            "pa_unit": request.GET.get("unit_kerja", ""),
        }
        response = super().changelist_view(request, extra_context=extra_context)
        cl = (getattr(response, "context_data", None) or {}).get("cl")
        if cl is not None:
            response.context_data["grup"] = susun_tabel(cl.result_list)
        return response

    def save_model(self, request, obj, form, change):
        if not change:
            obj.created_by = request.user
        super().save_model(request, obj, form, change)

    def get_exclude(self, request, obj=None):
        return ("created_by",)

@admin.register(ArsipInaktif)
class ArsipInaktifAdmin(AuditMixin, ModelAdmin):
    nama_objek = "ArsipInaktif"
    list_display = (
        "no_berkas_", "no_urut_", "kode", "indeks", "uraian", "tahun",
        "jumlah_", "asli_copy", "box", "keamanan", "lokasi_simpan_", "bagian",
    )
    list_before_template = "admin/inaktif/panel.html"
    ordering = ("no_berkas", "no_urut", "unit_kerja_id", "kode", "id")
    list_select_related = ("unit_kerja",)
    change_list_template = "admin/inaktif/change_list.html"

    def get_search_results(self, request, queryset, search_term):
        term = search_term.strip()
        if term:
            queryset = queryset.filter(
                Q(uraian__icontains=term) | Q(kode__icontains=term) | Q(indeks__icontains=term)
            )
        return queryset, False

    def get_urls(self):
        custom = [
            path("import/", self.admin_site.admin_view(self.import_view),
                 name="arsip_arsipinaktif_import"),
        ]
        return custom + super().get_urls()

    def import_view(self, request):
        return _import_dari_admin(self, request, "admin/inaktif/_hasil_import.html", proses_import_inaktif,
                                  ("galat",))

    def changelist_view(self, request, extra_context=None):
        extra_context = {
            **(extra_context or {}),
            "export_units": UnitKerja.objects.order_by("id"),
            "export_tahun": ArsipInaktif.objects.order_by("-tahun").values_list("tahun", flat=True).distinct(),
            "pa_q": request.GET.get("q", ""),
            "pa_unit": request.GET.get("unit_kerja", ""),
            "pa_tahun": request.GET.get("tahun", ""),
        }
        return super().changelist_view(request, extra_context=extra_context)

    @display(description="No. berkas", ordering="no_berkas")
    def no_berkas_(self, obj):
        return obj.no_berkas

    @display(description="No. urut", ordering="no_urut")
    def no_urut_(self, obj):
        return obj.no_urut

    @display(description="Jumlah", ordering="jumlah")
    def jumlah_(self, obj):
        return f"{obj.jumlah} berkas"

    @display(description="Asli/Copy", ordering="keterangan")
    def asli_copy(self, obj):
        return obj.get_keterangan_display()

    @display(description="Lokasi simpan", ordering="lokasi_simpan")
    def lokasi_simpan_(self, obj):
        return obj.lokasi_simpan

    @display(description="Bagian", ordering="unit_kerja__singkatan")
    def bagian(self, obj):
        return obj.unit_kerja.singkatan

class SuratChangeList(ChangeList):
    def __init__(self, request, model, list_display, list_display_links, list_filter, date_hierarchy,
                 search_fields, list_select_related, list_per_page, *args, **kwargs):
        """?per= mengatur jumlah data per halaman, sama seperti di web."""
        per = request.GET.get("per", "")
        if per.isdigit() and int(per) in PER_HALAMAN:
            list_per_page = int(per)
        super().__init__(request, model, list_display, list_display_links, list_filter, date_hierarchy,
                         search_fields, list_select_related, list_per_page, *args, **kwargs)

    def get_filters_params(self, params=None):
        p = super().get_filters_params(params)
        p.pop("per", None)    # bukan filter data
        return p


class SuratAdminBase(AuditMixin, ModelAdmin):
    """Register Surat Masuk/Keluar Kasekwan di admin. Tampilannya mengikuti halaman web."""
    jenis = ""            
    kolom_cari = ()
    proses_import = None
    actions = None
    list_per_page = 25
    list_display = ("nomor_lengkap", "tanggal_surat", "sifat", "isi_ringkas")
    list_before_template = "admin/surat/panel.html"
    change_list_template = "admin/surat/change_list.html"
    list_select_related = ("kategori",)
    ordering = ("tanggal_surat", "id")
    exclude = ("created_by",)
    formfield_overrides = {models.FileField: {"widget": BerkasAdminWidget}}

    def _boleh(self, request):
        return request.user.is_active and request.user.bisa_surat_kasekwan

    def has_module_permission(self, request):
        return self._boleh(request)

    def has_view_permission(self, request, obj=None):
        return self._boleh(request)

    def has_add_permission(self, request):
        return self._boleh(request)

    def has_change_permission(self, request, obj=None):
        return self._boleh(request)

    def has_delete_permission(self, request, obj=None):
        return self._boleh(request)

    def save_model(self, request, obj, form, change):
        if not change:
            obj.created_by = request.user
        super().save_model(request, obj, form, change)

    def get_changelist(self, request, **kwargs):
        return SuratChangeList

    def lookup_allowed(self, lookup, value, *args, **kwargs):
        if lookup == "kategori__kode":
            return True
        return super().lookup_allowed(lookup, value, *args, **kwargs)

    def get_search_results(self, request, queryset, search_term):
        term = search_term.strip()
        if term:
            cari = Q()
            for kolom in self.kolom_cari:
                cari |= Q(**{f"{kolom}__icontains": term})
            queryset = queryset.filter(cari)
        return queryset, False

    def get_urls(self):
        custom = [
            path("import/", self.admin_site.admin_view(self.import_view),
                 name=f"arsip_surat{self.jenis}_import"),
        ]
        return custom + super().get_urls()

    def import_view(self, request):
        """Cek file (simpan=0) atau simpan (simpan=1). Hasilnya potongan HTML untuk modal import."""
        if request.method != "POST" or not self.has_add_permission(request):
            raise PermissionDenied
        templat = "admin/surat/_hasil_import.html"
        konteks = {"jenis": self.jenis}
        form = ImportExcelForm(request.POST, request.FILES)
        if not form.is_valid():
            return render(request, templat, {**konteks, "error": form.errors["file"][0]})
        simpan = request.POST.get("simpan") == "1"
        try:
            hasil = self.proses_import(form.cleaned_data["file"], request.user, simpan=simpan)
        except ImportGagal as e:
            return render(request, templat, {**konteks, "error": str(e)})
        if simpan and hasil["diimpor"]:
            catat(request, "import", self.nama_objek, "", f"{hasil['diimpor']} surat {self.jenis}")
        return render(request, templat, {**konteks, "hasil": hasil, "simpan": simpan})

    def changelist_view(self, request, extra_context=None):
        th = request.GET.get("tanggal_surat__year", "")
        tm = request.GET.get("tanggal_surat__month", "")
        j = self.jenis
        extra_context = {
            **(extra_context or {}),
            "jenis": j,
            "url_export": f"surat_{j}_export",
            "url_berkas": f"surat_{j}_berkas",
            "url_import": f"admin:arsip_surat{j}_import",
            "url_tambah": f"admin:arsip_surat{j}_add",
            "url_ubah": f"admin:arsip_surat{j}_change",
            "url_hapus": f"admin:arsip_surat{j}_delete",
            "tahun_ini": date.today().year,
            "per_opsi": PER_HALAMAN,
            "kategori_list": Kategori.objects.all(),
            "sifat_list": self.model.Sifat.choices,
            "sp_q": request.GET.get("q", ""),
            "sp_bulan": f"{th}-{int(tm):02d}" if th.isdigit() and tm.isdigit() else "",
            "sp_sifat": request.GET.get("sifat", ""),
            "sp_kat": request.GET.get("kategori__kode", ""),
            "sp_per": request.GET.get("per", ""),
        }
        response = super().changelist_view(request, extra_context=extra_context)
        cl = (getattr(response, "context_data", None) or {}).get("cl")
        if cl is not None:
            per = cl.paginator.per_page
            awal = (cl.page_num - 1) * per
            response.context_data.update({
                "nomor_awal": awal,
                "rentang_awal": awal + 1 if cl.result_count else 0,
                "rentang_akhir": min(awal + per, cl.result_count),
            })
        return response


@admin.register(SuratMasuk)
class SuratMasukAdmin(SuratAdminBase):
    nama_objek = "SuratMasuk"
    jenis = "masuk"
    kolom_cari = ("isi_ringkas", "dari", "kepada", "tembusan", "keterangan", "nomor_urut", "sub_kode",
                  "kode_asal", "kategori__kode")
    proses_import = staticmethod(proses_import_surat_masuk)


@admin.register(SuratKeluar)
class SuratKeluarAdmin(SuratAdminBase):
    nama_objek = "SuratKeluar"
    jenis = "keluar"
    kolom_cari = ("isi_ringkas", "kepada", "tembusan", "keterangan", "nomor_urut", "sub_kode",
                  "kategori__kode")
    proses_import = staticmethod(proses_import_surat_keluar)

@admin.register(AuditLog)
class AuditLogAdmin(ModelAdmin):
    """Jejak aktivitas, hanya untuk Super Admin. Tidak bisa ditambah, diubah, atau dihapus lewat sini."""

    list_display = ("waktu", "username", "aksi", "objek", "objek_id", "keterangan")
    list_filter = ("aksi", "objek", ("user", admin.RelatedOnlyFieldListFilter))
    search_fields = ("username", "keterangan", "objek_id")
    ordering = ("-waktu",)
    list_before_template = "admin/log/panel.html"
    change_list_template = "admin/log/change_list.html"

    def changelist_view(self, request, extra_context=None):
        extra_context = {**(extra_context or {}), "log_hari": getattr(settings, "AUDIT_RETENTION_DAYS", 90)}
        return super().changelist_view(request, extra_context=extra_context)
    
    def has_module_permission(self, request):
        return request.user.is_active and request.user.is_superuser

    def has_view_permission(self, request, obj=None):
        return self.has_module_permission(request)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
