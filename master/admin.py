from django.contrib import admin
from django.db.models import Max
from unfold.admin import ModelAdmin

from .models import Kategori, KodeTujuan, Pengesah

@admin.register(Kategori)
class KategoriAdmin(ModelAdmin):
    change_list_template = "admin/pengaturan/kategori_change_list.html"
    list_display = ("kode", "nama")
    list_display_links = ("kode",)
    sortable_by = ()          
    list_per_page = 1000
    exclude = ("urutan",)

    def save_model(self, request, obj, form, change):
        if not change:   
            obj.urutan = (Kategori.objects.aggregate(Max("urutan"))["urutan__max"] or -1) + 1
        super().save_model(request, obj, form, change)


@admin.register(KodeTujuan)
class KodeTujuanAdmin(ModelAdmin):
    change_list_template = "admin/pengaturan/kodetujuan_change_list.html"
    list_display = ("kode", "nama_jabatan")


@admin.register(Pengesah)
class PengesahAdmin(ModelAdmin):
    change_list_template = "admin/pengaturan/pengesah_change_list.html"
    list_display = ("unit_kerja", "jabatan", "nama", "nip")