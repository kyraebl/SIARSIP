from django.contrib import admin
from django.core.exceptions import PermissionDenied
from django.db.models import Max, Min, Q
from django.shortcuts import render
from django.template.response import TemplateResponse
from django.urls import path
from unfold.admin import ModelAdmin
from urllib3 import request

from accounts.models import UnitKerja
from .exports import BULAN
from .forms import ImportExcelForm
from .importer import ImportGagal, proses_import
from .models import Arsip, ArsipInaktif, AuditLog
from .views.dashboard import _tahun, rekap_bagian, rekap_jenis_sifat, rekap_klasifikasi
from unfold.decorators import display
from .importer import ImportGagal, proses_import, proses_import_inaktif
from datetime import date
from django.utils.formats import date_format
from master.models import Kategori
from django.shortcuts import redirect, render
from .views.umum import URUTAN, susun_tabel
from .audit import catat
from django.conf import settings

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

@admin.register(Arsip)
class ArsipAdmin(AuditMixin, ModelAdmin):
    nama_objek = "Arsip"
    list_display = ("kode_klasifikasi", "uraian", "tanggal", "jumlah",
                    "keterangan", "keamanan", "unit_kerja")
    readonly_fields = ("uraian",)
    list_before_template = "admin/arsip/panel_aktif.html"
    ordering = URUTAN
    list_select_related = ("kategori", "kode_tujuan", "unit_kerja")
    change_list_template = "admin/arsip/arsip_change_list.html"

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
        tahun, pilihan_tahun = _tahun(request, semua)
        bulan = request.GET.get("bulan", "")
        bulan = int(bulan) if bulan.isdigit() and 1 <= int(bulan) <= 12 else None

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
        return TemplateResponse(request, "admin/arsip/dashboard.html", context)

    def import_view(self, request):
        """Import Excel dari halaman admin. Bagian tujuan dipilih manual karena superadmin tidak punya unit kerja."""
        if request.method != "POST" or not self.has_add_permission(request):
            raise PermissionDenied
        tmpl = "admin/arsip/_hasil_import.html"
        uid = request.POST.get("unit", "")
        unit = UnitKerja.objects.filter(pk=uid).first() if uid.isdigit() else None
        if not unit:
            return render(request, tmpl, {"error": "Pilih bagian tujuan dulu."})
        form = ImportExcelForm(request.POST, request.FILES)
        if not form.is_valid():
            return render(request, tmpl, {"error": form.errors["file"][0]})
        simpan = request.POST.get("simpan") == "1"
        try:
            hasil = proses_import(form.cleaned_data["file"], request.user, simpan=simpan, unit=unit)
        except ImportGagal as e:
            return render(request, tmpl, {"error": str(e)})
        if simpan and hasil["diimpor"]:
            catat(request, "import", "Arsip", "", f"{hasil['diimpor']} arsip ke bagian {unit.nama}")
        return render(request, tmpl, {
            "hasil": hasil, "simpan": simpan, "unit": unit,
            "cek_awal": bool(hasil["galat"] or hasil["belum_nomor"]),
        })

    def changelist_view(self, request, extra_context=None):
        if "o" in request.GET:
            q = request.GET.copy()
            q.pop("o")
            return redirect(f"{request.path}?{q.urlencode()}" if q else request.path)

        batas = Arsip.objects.aggregate(a=Min("tanggal"), b=Max("tanggal"))
        th = request.GET.get("tanggal__year", "")
        tm = request.GET.get("tanggal__month", "")
        if "o" in request.GET:
            q = request.GET.copy()
            q.pop("o")
            return redirect(f"{request.path}?{q.urlencode()}" if q else request.path)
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
    list_before_template = "admin/arsip/panel_inaktif.html"
    ordering = ("unit_kerja_id", "kode", "no_berkas", "no_urut", "id")
    list_select_related = ("unit_kerja",)
    change_list_template = "admin/arsip/arsipinaktif_change_list.html"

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
        """Import Excel arsip inaktif dari admin. Bagian tujuan dipilih manual."""
        if request.method != "POST" or not self.has_add_permission(request):
            raise PermissionDenied
        tmpl = "admin/arsip/_hasil_import_inaktif.html"
        uid = request.POST.get("unit", "")
        unit = UnitKerja.objects.filter(pk=uid).first() if uid.isdigit() else None
        if not unit:
            return render(request, tmpl, {"error": "Pilih bagian tujuan dulu."})
        form = ImportExcelForm(request.POST, request.FILES)
        if not form.is_valid():
            return render(request, tmpl, {"error": form.errors["file"][0]})
        simpan = request.POST.get("simpan") == "1"
        try:
            hasil = proses_import_inaktif(form.cleaned_data["file"], request.user, simpan=simpan, unit=unit)
        except ImportGagal as e:
            return render(request, tmpl, {"error": str(e)})
        if simpan and hasil["diimpor"]:
            catat(request, "import", "ArsipInaktif", "", f"{hasil['diimpor']} arsip ke bagian {unit.nama}")
        return render(request, tmpl, {
            "hasil": hasil, "simpan": simpan, "unit": unit, "cek_awal": bool(hasil["galat"]),
        })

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


@admin.register(AuditLog)
class AuditLogAdmin(ModelAdmin):
    """Jejak aktivitas, hanya untuk Super Admin. Tidak bisa ditambah, diubah, atau dihapus lewat sini."""

    list_display = ("waktu", "username", "aksi", "objek", "objek_id", "keterangan", "ip")
    list_filter = ("aksi", "objek", ("user", admin.RelatedOnlyFieldListFilter))
    search_fields = ("username", "keterangan", "objek_id", "ip")
    ordering = ("-waktu",)
    list_before_template = "admin/arsip/panel_log.html"
    change_list_template = "admin/arsip/auditlog_change_list.html"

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