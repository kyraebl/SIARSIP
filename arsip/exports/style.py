"""Konstanta dan helper bersama untuk export Excel dan PDF."""
import math
from io import BytesIO
from xml.sax.saxutils import escape

from openpyxl.styles import Alignment, Border, Side
from openpyxl.worksheet.properties import PageSetupProperties
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Table, TableStyle

BULAN = ["Januari", "Februari", "Maret", "April", "Mei", "Juni", "Juli",
         "Agustus", "September", "Oktober", "November", "Desember"]
SISI = Side(style="thin")
KOTAK = Border(left=SISI, right=SISI, top=SISI, bottom=SISI)
TENGAH = Alignment(horizontal="center", vertical="center", wrap_text=True)
ATAS = Alignment(horizontal="center", vertical="top", wrap_text=True)
KIRI = Alignment(horizontal="left", vertical="center", wrap_text=True)


def label_periode(awal, akhir):
    """Teks untuk isian BULAN dan TAHUN di bagian atas sheet."""
    if awal == akhir:
        bulan = BULAN[awal.month - 1]
    else:
        bulan = f"{BULAN[awal.month - 1]} - {BULAN[akhir.month - 1]}"
    tahun = str(awal.year) if awal.year == akhir.year else f"{awal.year} - {akhir.year}"
    return bulan, tahun


def simpan_workbook(wb):
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def atur_cetak(ws):
    """Cetak landscape, pas selebar satu halaman."""
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True)


def tinggi_uraian(uraian):
    return max(30, 15 * sum(max(1, math.ceil(len(b) / 62)) for b in uraian.split("\n")))


PDF_MARGIN = 1 * cm
PDF_LEBAR = landscape(A4)[0] - 2 * PDF_MARGIN


def gaya_teks(ukuran=8, rata=TA_LEFT, tebal=False):
    return ParagraphStyle("pdf", fontName="Helvetica-Bold" if tebal else "Helvetica",
                          fontSize=ukuran, leading=ukuran + 2, alignment=rata)


G_JUDUL = gaya_teks(12, TA_CENTER, True)
G_KIRI = gaya_teks()
G_TENGAH = gaya_teks(rata=TA_CENTER)
G_HEAD = gaya_teks(7, TA_CENTER, True)


def p(teks, gaya=G_KIRI):
    return Paragraph(escape(str(teks)).replace("\n", "<br/>"), gaya)


def skala(lebar):
    total = sum(lebar)
    return [w / total * PDF_LEBAR for w in lebar]


class _TabelPotong(Table):
    """Tabel yang menutup garis bawah di tiap halaman saat terpotong (reportlab hanya melakukannya di potongan pertama)."""

    def split(self, lebar_tersedia, tinggi_tersedia):
        bagian = super().split(lebar_tersedia, tinggi_tersedia)
        if len(bagian) > 1:
            bagian[0].setStyle(TableStyle([("LINEBELOW", (0, -1), (-1, -1), 0.5, colors.black)]))
        return bagian


def tabel_pdf(rows, lebar, spans, baris_header, tanpa_garis=(), atas=()):
    """Tabel yang boleh terpotong antar halaman.

    spans: ((kolom1, baris1), (kolom2, baris2)). tanpa_garis: set (kolom, baris) yang tidak
    diberi garis bawah, dipakai supaya sel No. Berkas dan Kode tampak menyatu tanpa SPAN
    baris (SPAN baris tidak bisa dipotong antar halaman).
    """
    nk, nb = len(lebar), len(rows)
    gaya = [("BOX", (0, 0), (-1, -1), 0.5, colors.black),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3)]
    gaya += [("LINEAFTER", (c, 0), (c, -1), 0.5, colors.black) for c in range(nk - 1)]
    for r in range(nb - 1):
        c = 0
        while c < nk:
            if (c, r) in tanpa_garis:
                c += 1
                continue
            awal = c
            while c + 1 < nk and (c + 1, r) not in tanpa_garis:
                c += 1
            gaya.append(("LINEBELOW", (awal, r), (c, r), 0.5, colors.black))
            c += 1
    gaya += [("SPAN", a, b) for a, b in spans]
    gaya += [("VALIGN", a, a, "TOP") for a in atas]
    return _TabelPotong(rows, colWidths=lebar, repeatRows=baris_header, style=TableStyle(gaya))


def bangun_pdf(bagian_bagian, judul):
    cerita = []
    for i, bagian in enumerate(bagian_bagian):
        if i:
            cerita.append(PageBreak())
        cerita += bagian
    buf = BytesIO()
    SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=PDF_MARGIN, rightMargin=PDF_MARGIN,
                      topMargin=PDF_MARGIN, bottomMargin=PDF_MARGIN, title=judul).build(cerita)
    return buf.getvalue()


def tanggal_id(d):
    return f"{d.day} {BULAN[d.month - 1].title()} {d.year}"
