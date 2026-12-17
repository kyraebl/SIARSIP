"""Export Daftar Isi Berkas (arsip aktif) ke Excel dan PDF."""
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font
from reportlab.lib.units import cm
from reportlab.platypus import KeepTogether, Paragraph, Spacer, Table, TableStyle
from xml.sax.saxutils import escape

from .style import (ATAS, G_HEAD, G_JUDUL, G_TENGAH, KIRI, KOTAK, TENGAH, atur_cetak, bangun_pdf, p,
                   simpan_workbook, skala, tabel_pdf, tanggal_id, tinggi_uraian)

HEADER = ["NO. BERKAS", "NO. ITEM ARSIP", "KODE KLASIFIKASI", "URAIAN INFORMASI",
          "TANGGAL", "JUMLAH", "KETERANGAN", "KET. KLASIFIKASI KEAMANAN DAN AKSES ARSIP"]
LEBAR = [12, 13, 17, 70, 18, 11, 14, 26]


def _isi_sheet(ws, item):
    """Isi satu tab. item: dict dengan kunci unit_label, bulan, tahun, grup, pengesah, gabungan."""
    gabungan = item["gabungan"]   
    header = HEADER + (["BAGIAN"] if gabungan else [])
    lebar = LEBAR + ([12] if gabungan else [])
    n = len(header)
    for i, w in enumerate(lebar, start=1):
        ws.column_dimensions[chr(64 + i)].width = w

    ws.merge_cells(f"A1:{chr(64 + n)}1")
    ws["A1"] = "DAFTAR ISI BERKAS"
    ws["A1"].font = Font(bold=True, size=12)
    ws["A1"].alignment = Alignment(horizontal="center")

    info = [("UNIT KERJA", item["unit_label"]),
            ("TAHUN", item["tahun"]),
            ("BULAN", item["bulan"])]
    for baris, (label, isi) in enumerate(info, start=2):
        ws.cell(baris, 1, label)
        ws.cell(baris, 3, f": {isi}")

    for kol, teks in enumerate(header, start=1):
        c = ws.cell(5, kol, teks)
        c.font = Font(bold=True)
        c.alignment = TENGAH
        c.border = KOTAK
    ws.row_dimensions[5].height = 48

    gabung = []
    r = 6
    for g in item["grup"]:
        for k in range(1, n + 1):
            ws.cell(r, k).border = KOTAK
        ws.cell(r, 1, g["kategori"].nama or g["kategori"].kode)
        gabung.append((r, r, 1, n))
        r += 1
        for b in g["berkas"]:
            mulai = r
            for no_item, a in b["baris"]:
                for k in range(1, n + 1):
                    ws.cell(r, k).border = KOTAK
                ws.cell(r, 2, no_item).alignment = TENGAH
                ws.cell(r, 4, a.uraian).alignment = KIRI
                t = ws.cell(r, 5, a.tanggal)
                t.number_format = "d mmmm yyyy"
                t.alignment = TENGAH
                ws.cell(r, 6, a.jumlah_tampil).alignment = TENGAH
                ws.cell(r, 7, a.get_keterangan_display()).alignment = TENGAH
                ws.cell(r, 8, a.get_keamanan_display()).alignment = TENGAH
                if gabungan:
                    ws.cell(r, 9, a.unit_kerja.singkatan).alignment = TENGAH
                ws.row_dimensions[r].height = tinggi_uraian(a.uraian)
                r += 1
            ws.cell(mulai, 1, b["no"]).alignment = ATAS
            ws.cell(mulai, 3, b["kode"]).alignment = ATAS
            if r - mulai > 1:
                gabung.append((mulai, r - 1, 1, 1))
                gabung.append((mulai, r - 1, 3, 3))

    for r1, r2, c1, c2 in gabung:
        ws.merge_cells(start_row=r1, end_row=r2, start_column=c1, end_column=c2)

    if not gabungan:
        pengesah = item["pengesah"]
        r += 1
        jabatan = f"{pengesah.jabatan}," if pengesah and pengesah.jabatan else "Kepala Bagian,"
        blok = [
            (r, "Mengetahui,", None),
            (r + 1, jabatan, None),
            (r + 5, pengesah.nama if pengesah and pengesah.nama else "Nama", "single"),
            (r + 6, f"NIP. {pengesah.nip}" if pengesah and pengesah.nip else "NIP.", None),
        ]
        for baris, teks, garis in blok:
            ws.merge_cells(start_row=baris, end_row=baris, start_column=7, end_column=8)
            c = ws.cell(baris, 7, teks)
            c.alignment = Alignment(horizontal="center", vertical="top", wrap_text=True)
            if garis:
                c.font = Font(underline=garis)
        if len(jabatan) > 40:   
            ws.row_dimensions[r + 1].height = 30

    atur_cetak(ws)


def buat_excel(lembar):
    """lembar: daftar dict (nama, unit_label, bulan, tahun, grup, pengesah, gabungan)."""
    wb = Workbook()
    wb.remove(wb.active)
    for item in lembar:
        ws = wb.create_sheet(item["nama"][:31])
        _isi_sheet(ws, item)

    return simpan_workbook(wb)


def _cerita_aktif(item):
    gabungan = item["gabungan"]
    header = HEADER + (["BAGIAN"] if gabungan else [])
    lebar = skala(LEBAR + ([12] if gabungan else []))
    n = len(header)

    info = Table([["UNIT KERJA", f": {item['unit_label']}"], ["TAHUN", f": {item['tahun']}"],
                  ["BULAN", f": {item['bulan']}"]], colWidths=[3.5 * cm, 15 * cm], hAlign="LEFT")
    info.setStyle(TableStyle([("FONTNAME", (0, 0), (-1, -1), "Helvetica"), ("FONTSIZE", (0, 0), (-1, -1), 8.5),
                              ("TOPPADDING", (0, 0), (-1, -1), 1), ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
                              ("LEFTPADDING", (0, 0), (-1, -1), 0)]))

    rows = [[p(h, G_HEAD) for h in header]]
    spans, tanpa, atas = [], set(), []
    for g in item["grup"]:
        r = len(rows)
        rows.append([p(g["kategori"].nama or g["kategori"].kode)] + [""] * (n - 1))
        spans.append(((0, r), (n - 1, r)))
        for b in g["berkas"]:
            mulai = len(rows)
            for i, (no_item, a) in enumerate(b["baris"]):
                baris = [p(b["no"], G_TENGAH) if i == 0 else "", p(no_item, G_TENGAH),
                         p(b["kode"], G_TENGAH) if i == 0 else "", p(a.uraian),
                         p(tanggal_id(a.tanggal), G_TENGAH), p(a.jumlah_tampil, G_TENGAH),
                         p(a.get_keterangan_display(), G_TENGAH), p(a.get_keamanan_display(), G_TENGAH)]
                if gabungan:
                    baris.append(p(a.unit_kerja.singkatan, G_TENGAH))
                rows.append(baris)
            akhir = len(rows) - 1
            atas += [(0, mulai), (2, mulai)]
            tanpa |= {(c, r) for c in (0, 2) for r in range(mulai, akhir)}

    cerita = [p("DAFTAR ISI BERKAS", G_JUDUL), Spacer(1, 6), info, Spacer(1, 8),
              tabel_pdf(rows, lebar, spans, 1, tanpa, atas)]

    if not gabungan:
        pengesah = item["pengesah"]
        jabatan = f"{pengesah.jabatan}," if pengesah and pengesah.jabatan else "Kepala Bagian,"
        nama = pengesah.nama if pengesah and pengesah.nama else "Nama"
        nip = f"NIP. {pengesah.nip}" if pengesah and pengesah.nip else "NIP."
        ttd = Table([[p("Mengetahui,", G_TENGAH)], [p(jabatan, G_TENGAH)], [Spacer(1, 40)],
                     [Paragraph(f"<u>{escape(nama)}</u>", G_TENGAH)], [p(nip, G_TENGAH)]],
                    colWidths=[lebar[6] + lebar[7]], hAlign="RIGHT")
        ttd.setStyle(TableStyle([("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0)]))
        cerita += [Spacer(1, 14), KeepTogether(ttd)]
    return cerita


def buat_pdf(lembar):
    """lembar sama dengan buat_excel. Satu bagian halaman per tab."""
    return bangun_pdf([_cerita_aktif(item) for item in lembar], "Daftar Isi Berkas")
