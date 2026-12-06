import os
from datetime import date

from django.test import TestCase
from django.urls import reverse

from accounts.models import UnitKerja, User
from master.models import Kategori

from .models import Arsip, AuditLog


class RekapBagianTests(TestCase):
    """Tabel "Total berkas per bagian" di dashboard: jumlah berkas (bks) per bagian per bulan."""

    @classmethod
    def setUpTestData(cls):
        cls.tu = UnitKerja.objects.create(nama="Tata Usaha", singkatan="TU")
        cls.pi = UnitKerja.objects.create(nama="Pelayanan Informasi", singkatan="PI")
        cls.pp = UnitKerja.objects.create(nama="Penyusunan Program", singkatan="PP")
        cls.satker = UnitKerja.objects.create(nama="Satuan Kerja", singkatan="Satker")
        cls.kategori = Kategori.objects.create(kode="HK", nama="Hukum")
        cls.admin = User.objects.create_user("admin1", password="x", role=User.Role.ADMIN)
        cls.staf_tu = User.objects.create_user("staf_tu", password="x", unit_kerja=cls.tu)

        # 2026: TU Jan 2+1, TU Mar 1, PI Jan 1, PI Des 4, Satker Okt 2, PP kosong
        cls.buat(cls.tu, date(2026, 1, 5), 2)
        cls.buat(cls.tu, date(2026, 1, 20), 1)
        cls.buat(cls.tu, date(2026, 3, 1), 1)
        cls.buat(cls.pi, date(2026, 1, 31), 1)
        cls.buat(cls.pi, date(2026, 12, 31), 4)
        cls.buat(cls.satker, date(2026, 10, 15), 2)
        # 2025: tidak boleh ikut terhitung di tahun 2026
        cls.buat(cls.tu, date(2025, 1, 10), 5)

    @classmethod
    def buat(cls, unit, tanggal, jumlah):
        return Arsip.objects.create(
            unit_kerja=unit, kategori=cls.kategori, perihal="Contoh",
            tanggal=tanggal, jumlah=jumlah, created_by=cls.admin,
        )

    def rekap(self, user, **params):
        self.client.force_login(user)
        response = self.client.get(reverse("dashboard"), params)
        self.assertEqual(response.status_code, 200)
        return response.context["rekap"], response

    @staticmethod
    def per_unit(rekap):
        return {b["unit"].singkatan: b["bulan"] for b in rekap["baris"]}

    def test_admin_melihat_semua_bagian_per_bulan(self):
        rekap, _ = self.rekap(self.admin, tahun=2026)

        self.assertEqual(self.per_unit(rekap), {
            "TU":     [3, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0],
            "PI":     [1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 4],
            "PP":     [0] * 12,
            "Satker": [0, 0, 0, 0, 0, 0, 0, 0, 0, 2, 0, 0],
        })

    def test_urutan_bagian_mengikuti_id(self):
        rekap, _ = self.rekap(self.admin, tahun=2026)

        self.assertEqual([b["unit"].singkatan for b in rekap["baris"]], ["TU", "PI", "PP", "Satker"])

    def test_jumlah_per_bulan_dan_total_kumulatif(self):
        rekap, _ = self.rekap(self.admin, tahun=2026)

        self.assertEqual(rekap["jumlah"], [4, 0, 1, 0, 0, 0, 0, 0, 0, 2, 0, 4])
        self.assertEqual(rekap["total"], [4, 4, 5, 5, 5, 5, 5, 5, 5, 7, 7, 11])

    def test_dua_belas_bulan_termasuk_oktober(self):
        rekap, response = self.rekap(self.admin, tahun=2026)

        self.assertTrue(all(len(b["bulan"]) == 12 for b in rekap["baris"]))
        self.assertContains(response, "Oktober")

    def test_hanya_tahun_yang_dipilih_yang_dihitung(self):
        rekap, _ = self.rekap(self.admin, tahun=2025)

        self.assertEqual(self.per_unit(rekap)["TU"], [5] + [0] * 11)
        self.assertEqual(rekap["total"][-1], 5)

    def test_tahun_tidak_valid_memakai_tahun_ini(self):
        for nilai in ["abc", "99999", "-1", "", "2026.5", "1900", "²", "٢٠٢٦"]:
            with self.subTest(tahun=nilai):
                self.client.force_login(self.admin)
                response = self.client.get(reverse("dashboard"), {"tahun": nilai})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.context["tahun"], date.today().year)

    def test_pilihan_tahun_berasal_dari_data_ditambah_tahun_ini(self):
        self.client.force_login(self.admin)
        response = self.client.get(reverse("dashboard"))

        self.assertEqual(
            response.context["pilihan_tahun"],
            sorted({2025, 2026, date.today().year}),
        )

    def test_staf_melihat_rekap_semua_bagian(self):
        rekap, _ = self.rekap(self.staf_tu, tahun=2026)

        self.assertEqual(self.per_unit(rekap), {
            "TU": [3, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0],
            "PI": [1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 4],
            "PP": [0] * 12,
            "Satker": [0, 0, 0, 0, 0, 0, 0, 0, 0, 2, 0, 0],
        })
        self.assertEqual(rekap["total"][-1], 11)

    def test_staf_tanpa_unit_kerja_tidak_error(self):
        tanpa_unit = User.objects.create_user("tanpa_unit", password="x")

        rekap, _ = self.rekap(tanpa_unit, tahun=2026)

        self.assertEqual(len(rekap["baris"]), 4)
        self.assertEqual(rekap["total"][-1], 11)

    def test_filter_bagian_daftar_isi_tidak_mengubah_rekap(self):
        rekap, _ = self.rekap(self.admin, tahun=2026, bagian=self.pi.pk)

        self.assertEqual(len(rekap["baris"]), 4)
        self.assertEqual(rekap["total"][-1], 11)

    def test_wajib_login(self):
        response = self.client.get(reverse("dashboard"), {"tahun": 2026})

        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("login"), response.url)

    def test_form_daftar_isi_membawa_tahun_terpilih(self):
        _, response = self.rekap(self.admin, tahun=2025)

        self.assertContains(response, '<input type="hidden" name="tahun" value="2025">', html=True)

import shutil
import tempfile
from io import BytesIO
from zoneinfo import ZoneInfo
from datetime import datetime

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from openpyxl import load_workbook

from .models import SuratKeluar

WIB = ZoneInfo("Asia/Jakarta")
PDF = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF"
HX = {"HTTP_HX_REQUEST": "true"}


class SuratKeluarTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.um = Kategori.objects.create(kode="UM", nama="Umum")
        cls.hk = Kategori.objects.create(kode="HK", nama="Hukum")
        cls.tu = UnitKerja.objects.create(nama="Tata Usaha", singkatan="TU", akses_surat_kasekwan=True)
        cls.staf = User.objects.create_user("staf", password="x", unit_kerja=cls.tu)
        cls.atasan = User.objects.create_user("bos", password="x", role=User.Role.ATASAN)

    def setUp(self):
        self.media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.media, True)
        self._ov = override_settings(MEDIA_ROOT=self.media)
        self._ov.enable()
        self.addCleanup(self._ov.disable)
        self.client.force_login(self.staf)

    def buat(self, **kw):
        data = dict(
            tanggal_penerimaan=datetime(2026, 3, 30, 18, 51, 43, tzinfo=WIB),
            kategori=self.um, sub_kode="0102", kode_jenis="B", kode_unit="Aa", nomor_urut="042",
            tanggal_surat=datetime(2026, 3, 30, 18, 47, 21, tzinfo=WIB),
            sifat="biasa", isi_ringkas="Finalisasi Perumusan Rekomendasi DSDAN",
            kepada="Direktur Kebijakan Lingkungan Hidup", tembusan="Direktur Jenderal SDA",
            created_by=self.staf,
        )
        data.update(kw)
        return SuratKeluar.objects.create(**data)

    def isian(self, **kw):
        data = {
            "kategori": self.um.pk, "sub_kode": "0102", "kode_unit": "Aa",
            "nomor_urut": "42", "tanggal_surat": "2026-03-30T18:47:21",
            "tanggal_penerimaan": "2026-03-30T18:51:43", "sifat": "biasa",
            "isi_ringkas": "Finalisasi Perumusan Rekomendasi DSDAN",
            "kepada": "Direktur Kebijakan Lingkungan Hidup", "tembusan": "", "keterangan": "",
        }
        data.update(kw)
        return data

    def test_nomor_dirangkai_per_bagian(self):
        s = self.buat()
        self.assertEqual(s.nomor_lengkap, "UM0102/B/Aa/2026/042")

    def test_kode_jenis_otomatis_mengikuti_sifat(self):
        for sifat, kode in [("biasa", "B"), ("terbatas", "T"), ("rahasia", "R")]:
            SuratKeluar.objects.all().delete()
            r = self.client.post(reverse("surat_keluar_tambah"), self.isian(sifat=sifat), **HX)
            self.assertEqual(r["HX-Refresh"], "true")
            self.assertEqual(SuratKeluar.objects.get().nomor_lengkap, f"UM0102/{kode}/Aa/2026/042")
        s = SuratKeluar.objects.get()
        self.client.post(reverse("surat_keluar_ubah", args=[s.pk]), self.isian(sifat="biasa"), **HX)
        s.refresh_from_db()
        self.assertEqual(s.kode_jenis, "B")   # ganti sifat -> kode ikut berubah

    def test_halaman_list_dan_judul_tengah(self):
        self.buat()
        r = self.client.get(reverse("surat_keluar_list"))
        self.assertContains(r, "UM0102/B/Aa/2026/042")
        self.assertContains(r, "text-center text-base font-bold uppercase")
        self.assertContains(r, "Tanggal penerimaan surat")

    def test_tambah_lewat_form(self):
        r = self.client.post(reverse("surat_keluar_tambah"), self.isian(), **HX)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r["HX-Refresh"], "true")
        s = SuratKeluar.objects.get()
        self.assertEqual(s.nomor_lengkap, "UM0102/B/Aa/2026/042")   # 42 -> 042, b -> B
        self.assertEqual(s.created_by, self.staf)

    def test_tambah_dengan_berkas_pdf(self):
        f = SimpleUploadedFile("Surat Cuti.pdf", PDF, content_type="application/pdf")
        self.client.post(reverse("surat_keluar_tambah"), {**self.isian(), "berkas": f}, **HX)
        s = SuratKeluar.objects.get()
        self.assertTrue(s.berkas.name.startswith("surat_keluar/"))
        self.assertTrue(s.file_fisik_ada)
        r = self.client.get(reverse("surat_keluar_berkas", args=[s.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r["Content-Type"], "application/pdf")

    def test_berkas_bukan_pdf_ditolak(self):
        f = SimpleUploadedFile("x.pdf", b"bukan pdf", content_type="application/pdf")
        r = self.client.post(reverse("surat_keluar_tambah"), {**self.isian(), "berkas": f}, **HX)
        self.assertContains(r, "File harus berupa PDF yang valid.")
        self.assertEqual(SuratKeluar.objects.count(), 0)

    def test_nomor_kembar_ditolak_tapi_beda_tahun_boleh(self):
        self.buat()
        r = self.client.post(reverse("surat_keluar_tambah"), self.isian(), **HX)
        self.assertContains(r, "sudah dipakai")
        self.assertEqual(SuratKeluar.objects.count(), 1)
        self.client.post(reverse("surat_keluar_tambah"),
                         self.isian(tanggal_surat="2027-01-05T09:00:00"), **HX)
        self.assertEqual(SuratKeluar.objects.count(), 2)

    def test_ubah_tidak_dianggap_kembar_dengan_dirinya_sendiri(self):
        s = self.buat()
        r = self.client.post(reverse("surat_keluar_ubah", args=[s.pk]),
                             self.isian(kepada="Kepala Biro Hukum"), **HX)
        self.assertEqual(r.status_code, 200)
        s.refresh_from_db()
        self.assertEqual(s.kepada, "Kepala Biro Hukum")

    def test_ganti_berkas_menghapus_berkas_lama(self):
        self.client.post(reverse("surat_keluar_tambah"),
                         {**self.isian(), "berkas": SimpleUploadedFile("a.pdf", PDF)}, **HX)
        s = SuratKeluar.objects.get()
        lama = s.berkas.path
        self.client.post(reverse("surat_keluar_ubah", args=[s.pk]),
                         {**self.isian(), "berkas": SimpleUploadedFile("b.pdf", PDF)}, **HX)
        s.refresh_from_db()
        self.assertNotEqual(s.berkas.path, lama)
        self.assertFalse(os.path.exists(lama))
        self.assertTrue(os.path.exists(s.berkas.path))

    def test_hapus_ikut_menghapus_berkas(self):
        self.client.post(reverse("surat_keluar_tambah"),
                         {**self.isian(), "berkas": SimpleUploadedFile("a.pdf", PDF)}, **HX)
        s = SuratKeluar.objects.get()
        path = s.berkas.path
        self.client.post(reverse("surat_keluar_hapus", args=[s.pk]))
        self.assertEqual(SuratKeluar.objects.count(), 0)
        self.assertFalse(os.path.exists(path))

    def test_filter_cari_bulan_sifat_kategori(self):
        self.buat()
        self.buat(kategori=self.hk, sub_kode="0101", nomor_urut="016", sifat="rahasia",
                  isi_ringkas="Penyampaian Rancangan Keputusan Menteri",
                  tanggal_surat=datetime(2026, 9, 3, 10, 29, 19, tzinfo=WIB))
        url = reverse("surat_keluar_list")
        def nomor(**p):
            r = self.client.get(url, p, **HX)
            return [s.nomor_lengkap for s in r.context["daftar"]]
        self.assertEqual(len(nomor()), 2)
        self.assertEqual(nomor(q="Rancangan"), ["HK0101/R/Aa/2026/016"])
        self.assertEqual(nomor(bulan="2026-03"), ["UM0102/B/Aa/2026/042"])
        self.assertEqual(nomor(sifat="rahasia"), ["HK0101/R/Aa/2026/016"])
        self.assertEqual(nomor(kat="UM"), ["UM0102/B/Aa/2026/042"])

    def test_export_excel_judul_tengah_dan_kolom_terpisah(self):
        self.buat()
        r = self.client.get(reverse("surat_keluar_export"), {"dari": "2026-03", "sampai": "2026-03"})
        self.assertEqual(r.status_code, 200)
        ws = load_workbook(BytesIO(r.content)).active
        self.assertEqual(ws["A1"].value, "SURAT KELUAR")
        self.assertEqual(ws["A1"].alignment.horizontal, "center")
        self.assertIn("A1:I1", [str(m) for m in ws.merged_cells.ranges])
        self.assertEqual([c.value for c in ws[4]][:4],
                         ["NO.", "TANGGAL PENERIMAAN SURAT", "NOMOR SURAT", "TANGGAL SURAT"])
        self.assertEqual(ws["C5"].value, "UM0102/B/Aa/2026/042")
        self.assertEqual(ws["B5"].value, datetime(2026, 3, 30, 18, 51, 43))
        self.assertEqual(ws["D5"].value, datetime(2026, 3, 30, 18, 47, 21))

    def test_export_pdf_dan_periode_kosong(self):
        self.buat()
        r = self.client.get(reverse("surat_keluar_export"),
                            {"dari": "2026-03", "sampai": "2026-03", "tipe": "pdf"})
        self.assertEqual(r["Content-Type"], "application/pdf")
        self.assertTrue(r.content.startswith(b"%PDF"))
        r = self.client.get(reverse("surat_keluar_export"), {"dari": "2025-01", "sampai": "2025-01"})
        self.assertEqual(r.status_code, 302)

    def test_export_gabung_satu_tab(self):
        self.buat()
        self.buat(nomor_urut="043", tanggal_surat=datetime(2026, 5, 2, 8, 0, 0, tzinfo=WIB))
        r = self.client.get(reverse("surat_keluar_export"),
                            {"dari": "2026-01", "sampai": "2026-12", "mode": "gabung"})
        wb = load_workbook(BytesIO(r.content))
        self.assertEqual(wb.sheetnames, ["Surat Keluar"])
        self.assertEqual(wb.active.max_row, 6)

    def test_atasan_tidak_boleh_akses(self):
        s = self.buat()
        self.client.force_login(self.atasan)
        for nama, args in [("surat_keluar_list", []), ("surat_keluar_tambah", []),
                           ("surat_keluar_export", []), ("surat_keluar_berkas", [s.pk])]:
            self.assertEqual(self.client.get(reverse(nama, args=args), **HX).status_code, 403, nama)
        self.assertEqual(self.client.post(reverse("surat_keluar_hapus", args=[s.pk])).status_code, 403)

    def test_tambah_masuk_log_aktivitas(self):
        self.client.post(reverse("surat_keluar_tambah"), self.isian(), **HX)
        log = AuditLog.objects.get(aksi="tambah")
        self.assertEqual(log.objek, "SuratKeluar")