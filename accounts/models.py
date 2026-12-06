from django.contrib.auth.models import AbstractUser
from django.db import models


class UnitKerja(models.Model):
    nama = models.CharField(max_length=100)
    singkatan = models.CharField(max_length=10, unique=True)

    class Meta:
        verbose_name_plural = "Unit kerja"

    def __str__(self):
        return self.singkatan

    uraian_bebas = models.BooleanField(
        "Uraian ditulis bebas", default=False,
        help_text="Centang untuk unit yang uraiannya tidak berformat surat (contoh: SPM NO. 01 Pembayaran ...). "
                  "Unit ini tidak memakai Pejabat Penandatanganan dan Nomor Surat.",
    )
    akses_surat_kasekwan = models.BooleanField(
        "Boleh akses Surat Kasekwan", default=False,
        help_text="Centang agar staf unit ini bisa membuka menu Surat Masuk dan Surat Keluar Kasekwan. "
                  "Admin selalu bisa.",
    )
    akses_arsip = models.BooleanField(
        "Boleh akses Arsip Aktif/Inaktif", default=True,
        help_text="Hilangkan centang untuk unit yang hanya memakai Surat Kasekwan (contoh: Sekretaris).",
    )
    akses_semua_bagian = models.BooleanField(
        "Boleh melihat dan mengelola semua bagian", default=False,
        help_text="Staf unit ini melihat arsip dan rekap semua bagian seperti Admin, tetapi tidak bisa masuk Kelola Sistem.",
    )


class User(AbstractUser):
    class Role(models.TextChoices):
        ADMIN = "admin", "Admin"
        STAF = "staf", "Staf"
        ATASAN = "atasan", "Atasan"

    unit_kerja = models.ForeignKey(
        UnitKerja, null=True, blank=True,
        on_delete=models.PROTECT, related_name="users",
    )
    role = models.CharField(max_length=10, choices=Role.choices, default=Role.STAF)

    @property
    def is_atasan(self):
        return self.role == self.Role.ATASAN and not self.is_superuser

    @property
    def is_admin_role(self):
        return self.role == self.Role.ADMIN or self.is_superuser

    @property
    def bisa_surat_kasekwan(self):
        """Boleh membuka Surat Masuk/Keluar Kasekwan: Admin, atau staf dari unit yang dicentang aksesnya."""
        if self.is_atasan:
            return False
        if self.is_admin_role:
            return True
        return bool(self.unit_kerja_id and self.unit_kerja.akses_surat_kasekwan)

    @property
    def bisa_arsip(self):
        """Boleh membuka Arsip Aktif/Inaktif, kecuali unitnya dimatikan aksesnya."""
        if self.is_admin_role or not self.unit_kerja_id:
            return True
        return self.unit_kerja.akses_arsip

    @property
    def lihat_semua_bagian(self):
        """Cakupan data: Admin, atau staf dari unit yang dicentang 'semua bagian'."""
        if self.is_admin_role:
            return True
        if self.is_atasan or not self.unit_kerja_id:
            return False
        return self.unit_kerja.akses_semua_bagian