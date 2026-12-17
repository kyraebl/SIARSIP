import uuid
import os
import re

from django.conf import settings
from django.core.validators import RegexValidator
from django.db import models
from django.utils import timezone

from accounts.models import UnitKerja
from master.models import Kategori, KodeTujuan
from .validators import validasi_pdf
from .waktu import bulan_berikut

def generate_file_path(instance, filename):
    """
    Fungsi ini akan menghasilkan struktur folder:
    berkas/<Singkatan_Unit_Kerja>/<Kode_Klasifikasi>/<Nama_File_Asli>
    Contoh: berkas/PI/KP/Surat_Cuti.pdf
    """
    
    try:
        nama_unit = instance.unit_kerja.singkatan.strip().upper()
    except AttributeError:
        nama_unit = "UMUM"

    try:
        klasifikasi = instance.kategori.kode.strip().upper()
    except AttributeError:
        klasifikasi = "LAINNYA"

    dasar, ext = os.path.splitext(os.path.basename(filename))
    file_path = os.path.join('berkas', str(nama_unit), str(klasifikasi), dasar[:60] + ext)    
    return file_path

def _nama_aman(filename, default):
    """Pisahkan nama file jadi (nama yang sudah dibersihkan, ekstensi)."""
    dasar, ext = os.path.splitext(os.path.basename(filename))
    return re.sub(r"[^\w\s().\-]", "", dasar).strip()[:45] or default, ext


def path_berkas(instance, filename):
    """Dipakai migrasi lama, jangan dihapus."""
    dasar, ext = _nama_aman(filename, "berkas")
    return f"berkas/{instance.unit_kerja_id}/{dasar}{ext}"


def _path_surat(folder, filename):
    """<folder>/<kode acak>-<nama asli>.pdf (kode acak mencegah nama bentrok)."""
    dasar, ext = _nama_aman(filename, "surat")
    return f"{folder}/{uuid.uuid4().hex[:8]}-{dasar}{ext.lower()}"


def path_surat_keluar(instance, filename):
    return _path_surat("surat_keluar", filename)


def path_surat_masuk(instance, filename):
    return _path_surat("surat_masuk", filename)


class BerkasMixin:
    """Perilaku bersama model yang punya field `berkas`."""

    def _berkas_ada(self):
        """True kalau soft file tersedia. Di R2 cukup cek field berkas terisi."""
        if not self.berkas:
            return False
        if getattr(settings, "USE_R2", False):
            return True
        return os.path.exists(os.path.join(settings.MEDIA_ROOT, self.berkas.name))

    @property
    def file_fisik_ada(self):
        return self._berkas_ada()

    @property
    def warna_baris(self):
        """Kelas warna latar baris di tabel. Kosong kalau berkas sudah ada."""
        return "" if self._berkas_ada() else "bg-sky-50"

    def delete(self, *args, **kwargs):
        berkas = self.berkas
        super().delete(*args, **kwargs)
        if berkas:
            berkas.delete(save=False)


class SifatSurat(models.TextChoices):
    BIASA = "biasa", "Biasa"
    TERBATAS = "terbatas", "Terbatas"
    RAHASIA = "rahasia", "Rahasia"


class ArsipQuerySet(models.QuerySet):
    def untuk(self, user):
        """Filter wewenang: admin lihat semua, staf hanya unitnya sendiri."""
        if user.is_atasan:
            return self.none()
        if user.lihat_semua_bagian:
            return self
        return self.filter(unit_kerja=user.unit_kerja)

    def periode(self, bulan_awal, bulan_akhir=None):
        """bulan_awal/bulan_akhir berupa date tanggal 1. Satu bulan jika akhir kosong."""
        batas = bulan_berikut(bulan_akhir or bulan_awal)
        return self.filter(tanggal__gte=bulan_awal, tanggal__lt=batas)


class Arsip(BerkasMixin, models.Model):
    class Keterangan(models.TextChoices):
        ASLI = "asli", "Asli"
        COPY = "copy", "Copy"
        ASLI_COPY = "asli_copy", "Asli dan Copy"

    class Keamanan(models.TextChoices):
        TERBUKA = "terbuka", "Biasa/Umum/Terbuka"
        TERBATAS = "terbatas", "Terbatas"
        RAHASIA = "rahasia", "Rahasia"

    unit_kerja = models.ForeignKey(UnitKerja, on_delete=models.PROTECT, related_name="arsip")
    kode_tujuan = models.ForeignKey(KodeTujuan, on_delete=models.PROTECT, null=True, blank=True)   
    kategori = models.ForeignKey(Kategori, on_delete=models.PROTECT)
    sub_kode = models.CharField(
        max_length=6, blank=True,
        validators=[RegexValidator(r"^\d*$", "Sub-kode hanya boleh angka.")],
    )  
    nomor_surat = models.CharField(max_length=30, blank=True)   
    perihal = models.TextField()
    uraian = models.TextField(editable=False)   
    tanggal = models.DateField()
    jumlah = models.PositiveIntegerField(default=1)
    keterangan = models.CharField(max_length=10, choices=Keterangan.choices, default=Keterangan.ASLI)
    keamanan = models.CharField(max_length=10, choices=Keamanan.choices, default=Keamanan.TERBUKA)
    berkas = models.FileField(upload_to=generate_file_path, null=True, blank=True, validators=[validasi_pdf])
    created_by = models.ForeignKey("accounts.User", on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = ArsipQuerySet.as_manager()

    class Meta:
        db_table = "arsip_aktif"
        verbose_name_plural = "Daftar Arsip Aktif"
        ordering = ["kategori__kode", "sub_kode", "tanggal"]
        indexes = [models.Index(fields=["unit_kerja", "tanggal"])]

    @property
    def kode_klasifikasi(self):
        if self.kode_tujuan_id is None:   
            return f"{self.kategori.kode} {self.sub_kode}".strip()
        return f"{self.kategori.kode}{self.sub_kode}"

    @property
    def catatan(self):
        """Daftar kekurangan data arsip: list of (kode, teks)."""
        c = []
        if self.kode_tujuan_id and not self.nomor_surat:
            c.append(("nomor", "Nomor surat belum keluar"))

        if not self._berkas_ada():
            c.append(("berkas", "Soft file belum diunggah"))

        return c

    @property
    def warna_baris(self):
        """Kelas warna latar baris di tabel. Kosong kalau data sudah lengkap."""
        kode = [k for k, _ in self.catatan]
        if "nomor" in kode:
            return "bg-amber-50"
        if "berkas" in kode:
            return "bg-sky-50"
        return ""

    @property
    def jumlah_tampil(self):
        return f"{self.jumlah} bks"

    def rangkai_uraian(self):
        if self.kode_tujuan_id is None:   
            return self.perihal.strip()
        return (
            f"Surat {self.kode_tujuan.nama_jabatan} "
            f"Nomor: {self.kode_klasifikasi}-{self.kode_tujuan.kode}/{self.nomor_surat} "
            f"Hal {self.perihal.strip()}"
        )

    def save(self, *args, **kwargs):
        self.uraian = self.rangkai_uraian()
        super().save(*args, **kwargs)

    def __str__(self):
        return self.uraian[:80]

class ArsipInaktif(models.Model):
    class Keterangan(models.TextChoices):
        ASLI = "asli", "Asli"
        COPY = "copy", "Copy"
        ASLI_COPY = "asli_copy", "Asli dan Copy"

    unit_kerja = models.ForeignKey(UnitKerja, on_delete=models.PROTECT, related_name="arsip_inaktif")
    no_berkas = models.PositiveBigIntegerField()
    no_urut = models.PositiveBigIntegerField()
    kode = models.CharField(max_length=20)
    indeks = models.CharField("Indeks/Judul", max_length=150, blank=True)
    uraian = models.TextField("Uraian masalah/kegiatan")
    tahun = models.PositiveSmallIntegerField()
    jumlah = models.PositiveIntegerField(default=1)
    keterangan = models.CharField(max_length=10, choices=Keterangan.choices, default=Keterangan.ASLI)
    box = models.CharField(max_length=20, blank=True)
    keamanan = models.CharField("SKKAAD", max_length=10, choices=Arsip.Keamanan.choices, default=Arsip.Keamanan.TERBUKA)
    lokasi_simpan = models.CharField(max_length=200, blank=True)

    objects = ArsipQuerySet.as_manager()

    class Meta:
        db_table = "arsip_inaktif"
        verbose_name_plural = "Daftar Arsip Inaktif"
        ordering = ["kode", "no_urut", "id"]
        indexes = [models.Index(fields=["unit_kerja", "tahun"])]

    def __str__(self):
        return f"{self.kode} {self.uraian[:60]}"


class SuratQuerySet(models.QuerySet):
    def periode(self, bulan_awal, bulan_akhir=None):
        """Filter berdasarkan tanggal surat. bulan_awal/bulan_akhir berupa date tanggal 1."""
        batas = bulan_berikut(bulan_akhir or bulan_awal)
        return self.filter(tanggal_surat__date__gte=bulan_awal, tanggal_surat__date__lt=batas)


class SuratKeluar(BerkasMixin, models.Model):
    """Register surat keluar Kasekwan. Nomor surat disimpan per bagian, lalu dirangkai
    menjadi KATEGORI+SUBKODE/KODE JENIS/KODE UNIT/TAHUN/NOMOR URUT (contoh: UM0102/B/Aa/2026/042)."""

    Sifat = SifatSurat

    KODE_SIFAT = {"biasa": "B", "terbatas": "T", "rahasia": "R"}

    tanggal_penerimaan = models.DateTimeField("Tanggal penerimaan surat")
    kategori = models.ForeignKey(Kategori, on_delete=models.PROTECT, related_name="surat_keluar")
    sub_kode = models.CharField(
        max_length=6,
        validators=[RegexValidator(r"^\d+$", "Sub-kode hanya boleh angka.")],
    )
    kode_jenis = models.CharField(max_length=3, default="B")
    kode_unit = models.CharField(max_length=10, default="Aa")
    nomor_urut = models.CharField(
        max_length=6,
        validators=[RegexValidator(r"^\d+$", "Nomor urut hanya boleh angka.")],
    )
    tanggal_surat = models.DateTimeField("Tanggal surat")
    sifat = models.CharField("Sifat surat", max_length=10, choices=Sifat.choices, default=Sifat.BIASA)
    isi_ringkas = models.TextField("Isi ringkas")
    kepada = models.TextField()
    tembusan = models.TextField(blank=True)
    keterangan = models.TextField("Ket", blank=True)
    berkas = models.FileField(upload_to=path_surat_keluar, null=True, blank=True, validators=[validasi_pdf])
    created_by = models.ForeignKey("accounts.User", on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = SuratQuerySet.as_manager()

    class Meta:
        verbose_name = "Surat keluar Kasekwan"
        verbose_name_plural = "Surat keluar Kasekwan"
        ordering = ["tanggal_surat", "id"]
        indexes = [models.Index(fields=["tanggal_surat"])]

    @property
    def tahun(self):
        return timezone.localtime(self.tanggal_surat).year

    @property
    def kode_klasifikasi(self):
        return f"{self.kategori.kode}{self.sub_kode}"

    @property
    def nomor_lengkap(self):
        return "/".join([self.kode_klasifikasi, self.kode_jenis, self.kode_unit,
                         str(self.tahun), self.nomor_urut])

    def save(self, *args, **kwargs):
        self.kode_jenis = self.KODE_SIFAT.get(self.sifat, "B")
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.nomor_lengkap} - {self.isi_ringkas[:60]}"


class SuratMasuk(BerkasMixin, models.Model):
    """Register surat masuk Kasekwan. Nomor surat dari pengirim disimpan per bagian, lalu dirangkai
    menjadi KATEGORI+SUBKODE-KODE ASAL/NOMOR URUT (contoh: PA0106-DK/1015)."""

    Sifat = SifatSurat

    tanggal_penerimaan = models.DateTimeField("Tanggal penerimaan surat")
    kategori = models.ForeignKey(Kategori, on_delete=models.PROTECT, related_name="surat_masuk")
    sub_kode = models.CharField(
        max_length=6,
        validators=[RegexValidator(r"^\d+$", "Sub-kode hanya boleh angka.")],
    )
    kode_asal = models.CharField(
        "Kode asal", max_length=20,
        validators=[RegexValidator(r"^[A-Za-z0-9]+$", "Kode asal hanya boleh huruf dan angka, tanpa spasi.")],
    )
    nomor_urut = models.CharField(
        max_length=10,
        validators=[RegexValidator(r"^\d+$", "Nomor urut hanya boleh angka.")],
    )
    tanggal_surat = models.DateTimeField("Tanggal surat")
    sifat = models.CharField("Sifat surat", max_length=10, choices=Sifat.choices, default=Sifat.BIASA)
    isi_ringkas = models.TextField("Isi ringkas")
    dari = models.TextField()
    kepada = models.TextField(blank=True)
    tembusan = models.TextField(blank=True)
    keterangan = models.TextField("Ket", blank=True)
    berkas = models.FileField(upload_to=path_surat_masuk, null=True, blank=True, validators=[validasi_pdf])
    created_by = models.ForeignKey("accounts.User", on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = SuratQuerySet.as_manager()

    class Meta:
        verbose_name = "Surat masuk Kasekwan"
        verbose_name_plural = "Surat masuk Kasekwan"
        ordering = ["tanggal_surat", "id"]
        indexes = [models.Index(fields=["tanggal_surat"])]

    @property
    def kode_klasifikasi(self):
        return f"{self.kategori.kode}{self.sub_kode}"

    @property
    def nomor_lengkap(self):
        return f"{self.kode_klasifikasi}-{self.kode_asal}/{self.nomor_urut}"

    @property
    def nomor_dan_tanggal(self):
        tgl = timezone.localtime(self.tanggal_surat).strftime("%Y-%m-%d %H:%M:%S")
        return f"{self.nomor_lengkap} - {tgl}"

    def __str__(self):
        return f"{self.nomor_lengkap} - {self.isi_ringkas[:60]}"


class AuditLog(models.Model):
    """Jejak aktivitas: siapa melakukan apa, kapan, dari mana. Hanya dibaca lewat admin, tidak pernah diubah."""

    class Aksi(models.TextChoices):
        LOGIN = "login", "Login berhasil"
        LOGIN_GAGAL = "login_gagal", "Login gagal"
        LIHAT_BERKAS = "lihat_berkas", "Lihat berkas"
        TAMBAH = "tambah", "Tambah arsip"
        UBAH = "ubah", "Ubah arsip"
        HAPUS = "hapus", "Hapus arsip"
        IMPORT = "import", "Import Excel"

    waktu = models.DateTimeField(auto_now_add=True)
    user = models.ForeignKey(
        "accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
    )
    username = models.CharField(max_length=150, blank=True)  
    aksi = models.CharField(max_length=20, choices=Aksi.choices)
    objek = models.CharField(max_length=20, blank=True)       
    objek_id = models.CharField(max_length=20, blank=True)
    keterangan = models.CharField(max_length=255, blank=True)
    ip = models.GenericIPAddressField(null=True, blank=True)

    class Meta:
        ordering = ["-waktu"]
        verbose_name = "Log aktivitas"
        verbose_name_plural = "Log aktivitas"

    def __str__(self):
        return f"{self.waktu:%d-%m-%Y %H:%M} · {self.username or '-'} · {self.get_aksi_display()}"
