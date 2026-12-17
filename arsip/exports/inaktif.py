"""Export Daftar Arsip Inaktif ke Excel dan PDF."""
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font
from openpyxl.utils import get_column_letter
from reportlab.platypus import Spacer

from .style import (G_HEAD, G_JUDUL, G_TENGAH, KIRI, KOTAK, PDF_LEBAR, TENGAH, atur_cetak, bangun_pdf, p,
                   simpan_workbook, tabel_pdf, tinggi_uraian)

HEADER_INAKTIF = ["NO BERKAS", "NO URUT", "KODE", "INDEK/JUDUL", "URAIAN MASALAH / KEGIATAN", "TAHUN", "JUMLAH"]
LEBAR_INAKTIF = [10, 10, 12, 28, 70, 9, 12, 12, 8, 14, 32]


def buat_excel_inaktif(lembar):
    """lembar: list (nama tab, unit, daftar ArsipInaktif). unit None = gabungan semua bagian."""
    wb = Workbook()
    wb.remove(wb.active)
    for nama, unit, daftar in lembar:
        gabungan = unit is None
        n = len(LEBAR_INAKTIF)
        ws = wb.create_sheet(nama[:31])
        for i, w in enumerate(LEBAR_INAKTIF, start=1):
            ws.column_dimensions[get_column_letter(i)].width = w

        for baris, teks in ((1, "DAFTAR ARSIP INAKTIF"), (2, "SEMUA BAGIAN" if gabungan else unit.nama.upper())):
            ws.merge_cells(start_row=baris, end_row=baris, start_column=1, end_column=n)
            ws.cell(baris, 1, teks).font = Font(bold=True, size=12)
            ws.cell(baris, 1).alignment = Alignment(horizontal="center")

        for k, teks in enumerate(HEADER_INAKTIF, start=1):
            ws.merge_cells(start_row=4, end_row=5, start_column=k, end_column=k)
            ws.cell(4, k, teks)
        ws.merge_cells(start_row=4, end_row=4, start_column=8, end_column=n)
        ws.cell(4, 8, "KETERANGAN")
        for k, teks in enumerate(["ASLI/COPY", "BOX", "SKKAAD", "LOKASI SIMPAN"], start=8):
            ws.cell(5, k, teks)
        for r in (4, 5):
            for k in range(1, n + 1):
                c = ws.cell(r, k)
                c.font = Font(bold=True)
                c.alignment = TENGAH
                c.border = KOTAK

        r = 6
        kode_lalu = None
        for a in daftar:
            nilai = [a.no_berkas, a.no_urut, a.kode if (a.kode, a.unit_kerja.singkatan) != kode_lalu else "", a.indeks,
                     a.uraian, a.tahun, f"{a.jumlah} berkas", a.get_keterangan_display(),
                     a.box, a.get_keamanan_display(), a.lokasi_simpan]
            kode_lalu = (a.kode, a.unit_kerja.singkatan)
            for k, v in enumerate(nilai, start=1):
                c = ws.cell(r, k, v)
                c.border = KOTAK
                c.alignment = KIRI if k in (4, 5, 11) else TENGAH
            ws.row_dimensions[r].height = tinggi_uraian(a.uraian)
            r += 1

        atur_cetak(ws)

    return simpan_workbook(wb)


def _lebar_inaktif():
    """Lebar kolom (pt). Kolom uraian mengambil sisa halaman."""
    tetap = [38, 32, 44, 100, None, 36, 42, 48, 30, 88, 110]
    sisa = PDF_LEBAR - sum(w for w in tetap if w)
    return [w or sisa for w in tetap]


def _cerita_inaktif(unit, daftar):
    lebar = _lebar_inaktif()
    n = len(lebar)
    rows = [[p(h, G_HEAD) for h in HEADER_INAKTIF] + [p("KETERANGAN", G_HEAD)] + [""] * 3,
            [""] * 7 + [p(h, G_HEAD) for h in ["ASLI/COPY", "BOX", "SKKAAD", "LOKASI SIMPAN"]]]
    spans = [((k, 0), (k, 1)) for k in range(7)] + [((7, 0), (n - 1, 0))]
    tanpa = {(k, 0) for k in range(7)}

    kode_lalu = None
    for a in daftar:
        rows.append([p(a.no_berkas, G_TENGAH), p(a.no_urut, G_TENGAH),
                     p(a.kode if (a.kode, a.unit_kerja.singkatan) != kode_lalu else "", G_TENGAH), p(a.indeks),
                     p(a.uraian), p(a.tahun, G_TENGAH), p(f"{a.jumlah} berkas", G_TENGAH),
                     p(a.get_keterangan_display(), G_TENGAH), p(a.box, G_TENGAH),
                     p(a.get_keamanan_display(), G_TENGAH), p(a.lokasi_simpan)])
        kode_lalu = (a.kode, a.unit_kerja.singkatan)
    return [p("DAFTAR ARSIP INAKTIF", G_JUDUL), Spacer(1, 2),
            p("SEMUA BAGIAN" if unit is None else unit.nama.upper(), G_JUDUL),
            Spacer(1, 10), tabel_pdf(rows, lebar, spans, 2, tanpa)]


def buat_pdf_inaktif(lembar):
    """lembar sama dengan buat_excel_inaktif: list (nama tab, unit, daftar)."""
    return bangun_pdf([_cerita_inaktif(unit, daftar) for _, unit, daftar in lembar], "Daftar Arsip Inaktif")
