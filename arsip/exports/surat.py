"""Export register Surat Masuk dan Surat Keluar Kasekwan.

lembar = list dict {"nama": nama tab, "bulan": str, "tahun": str, "daftar": [surat]}
Perbedaan antara surat masuk dan keluar cukup didefinisikan di SPEK_*.
"""
import math
from dataclasses import dataclass
from typing import Callable

from django.utils import timezone
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font
from openpyxl.utils import get_column_letter
from reportlab.platypus import Spacer

from .style import (G_HEAD, G_JUDUL, G_KIRI, G_TENGAH, KIRI, KOTAK, TENGAH, atur_cetak, bangun_pdf, p,
                   simpan_workbook, skala, tabel_pdf)

FORMAT_WAKTU = "yyyy-mm-dd hh:mm:ss"


@dataclass(frozen=True)
class SpekSurat:
    judul: str
    header: list
    lebar_excel: list
    lebar_pdf: list
    nilai: Callable           
    kolom_rata_kiri: int      
    lebar_teks: dict          


SPEK_KELUAR = SpekSurat(
    judul="Surat Keluar",
    header=["NO.", "TANGGAL PENERIMAAN SURAT", "NOMOR SURAT", "TANGGAL SURAT",
            "SIFAT SURAT", "ISI RINGKAS", "KEPADA", "TEMBUSAN", "KET"],
    lebar_excel=[6, 22, 26, 22, 12, 48, 48, 40, 18],
    lebar_pdf=[5, 14, 24, 14, 9, 31, 33, 27, 12],
    nilai=lambda s: [s.tanggal_penerimaan, s.nomor_lengkap, s.tanggal_surat, s.get_sifat_display(),
                     s.isi_ringkas, s.kepada, s.tembusan, s.keterangan],
    kolom_rata_kiri=6,
    lebar_teks={"isi_ringkas": 44, "kepada": 44, "tembusan": 36},
)

SPEK_MASUK = SpekSurat(
    judul="Surat Masuk",
    header=["NO.", "TANGGAL PENERIMAAN SURAT", "NOMOR DAN TANGGAL SURAT", "SIFAT SURAT",
            "ISI RINGKAS", "DARI", "KEPADA", "TEMBUSAN", "KET"],
    lebar_excel=[6, 22, 30, 12, 48, 36, 36, 40, 18],
    lebar_pdf=[5, 14, 24, 9, 31, 25, 25, 27, 12],
    nilai=lambda s: [s.tanggal_penerimaan, s.nomor_dan_tanggal, s.get_sifat_display(),
                     s.isi_ringkas, s.dari, s.kepada, s.tembusan, s.keterangan],
    kolom_rata_kiri=5,
    lebar_teks={"isi_ringkas": 44, "dari": 32, "kepada": 32, "tembusan": 36, "nomor_dan_tanggal": 26},
)


def _waktu_lokal(dt):
    """Datetime aware -> naive di zona waktu lokal (openpyxl tidak menerima datetime ber-zona)."""
    return timezone.localtime(dt).replace(tzinfo=None)


def _teks_waktu(dt):
    return _waktu_lokal(dt).strftime("%Y-%m-%d %H:%M:%S")


def _excel(spek, lembar):
    wb = Workbook()
    wb.remove(wb.active)
    n = len(spek.header)
    for item in lembar:
        ws = wb.create_sheet(item["nama"][:31])
        for i, w in enumerate(spek.lebar_excel, start=1):
            ws.column_dimensions[get_column_letter(i)].width = w

        ws.merge_cells(start_row=1, end_row=1, start_column=1, end_column=n)
        ws["A1"] = spek.judul.upper()
        ws["A1"].font = Font(bold=True, size=14)
        ws["A1"].alignment = Alignment(horizontal="center", vertical="center")
        ws.merge_cells(start_row=2, end_row=2, start_column=1, end_column=n)
        ws["A2"] = f"{item['bulan']} {item['tahun']}"
        ws["A2"].alignment = Alignment(horizontal="center")
        ws.row_dimensions[1].height = 24

        for k, teks in enumerate(spek.header, start=1):
            c = ws.cell(4, k, teks)
            c.font = Font(bold=True)
            c.alignment = TENGAH
            c.border = KOTAK
        ws.row_dimensions[4].height = 36

        for no, surat in enumerate(item["daftar"], start=1):
            r = no + 4
            for k, v in enumerate([no, *spek.nilai(surat)], start=1):
                waktu = hasattr(v, "tzinfo")
                c = ws.cell(r, k, _waktu_lokal(v) if waktu else v)
                c.border = KOTAK
                c.alignment = KIRI if k >= spek.kolom_rata_kiri else TENGAH
                if waktu:
                    c.number_format = FORMAT_WAKTU
            terpanjang = max(len(getattr(surat, a)) / l for a, l in spek.lebar_teks.items())
            ws.row_dimensions[r].height = max(30, 15 * math.ceil(terpanjang))

        ws.freeze_panes = "A5"
        atur_cetak(ws)
        ws.print_title_rows = "4:4"
    return simpan_workbook(wb)


def _cerita(spek, item):
    rows = [[p(h, G_HEAD) for h in spek.header]]
    for no, surat in enumerate(item["daftar"], start=1):
        baris = [p(no, G_TENGAH)]
        for k, v in enumerate(spek.nilai(surat), start=2):
            teks = _teks_waktu(v) if hasattr(v, "tzinfo") else v
            baris.append(p(teks, G_TENGAH if k < spek.kolom_rata_kiri else G_KIRI))
        rows.append(baris)
    return [p(spek.judul.upper(), G_JUDUL), Spacer(1, 2),
            p(f"{item['bulan']} {item['tahun']}", G_TENGAH), Spacer(1, 10),
            tabel_pdf(rows, skala(spek.lebar_pdf), [], 1)]


def _pdf(spek, lembar):
    return bangun_pdf([_cerita(spek, item) for item in lembar], spek.judul)


def buat_excel_surat_keluar(lembar):
    return _excel(SPEK_KELUAR, lembar)


def buat_excel_surat_masuk(lembar):
    return _excel(SPEK_MASUK, lembar)


def buat_pdf_surat_keluar(lembar):
    return _pdf(SPEK_KELUAR, lembar)


def buat_pdf_surat_masuk(lembar):
    return _pdf(SPEK_MASUK, lembar)
