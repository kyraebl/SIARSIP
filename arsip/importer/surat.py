"""Import Excel Surat Masuk dan Surat Keluar Kasekwan."""
import re
from datetime import date, datetime

from django.utils import timezone

from master.models import Kategori
from ..models import SuratKeluar, SuratMasuk
from .umum import (FIELD_PANJANG, _ambil, _norm, _sel, _tanggal, _teks, buka_workbook, cek_batas_baris,
                   simpan_data)

POLA_NOMOR_MASUK = re.compile(r"^(?P<kat>[A-Za-z]{2})(?P<sub>\d+)\s*-\s*(?P<asal>[A-Za-z0-9]+)\s*/\s*(?P<urut>\d+)$")
POLA_NOMOR_KELUAR = re.compile(
    r"^(?P<kat>[A-Za-z]{2})(?P<sub>\d+)\s*/\s*(?P<jenis>[A-Za-z])\s*/\s*(?P<unit>[A-Za-z0-9]+)"
    r"\s*/\s*(?P<tahun>\d{4})\s*/\s*(?P<urut>\d+)$")
POLA_WAKTU = re.compile(
    r"^(?:(?P<y>\d{4})-(?P<m>\d{1,2})-(?P<d>\d{1,2})|(?P<d2>\d{1,2})[/.\-](?P<m2>\d{1,2})[/.\-](?P<y2>\d{4}))"
    r"(?:[ T](?P<jam>\d{1,2}):(?P<mnt>\d{2})(?::(?P<dtk>\d{2}))?)?$")
FORMAT_WAKTU_TAMPIL = "%Y-%m-%d %H:%M:%S"


def _blok(v):
    """Teks sel yang baris barunya dipertahankan (isi ringkas, dari, kepada, dst)."""
    if v is None:
        return ""
    return str(v).replace("\r\n", "\n").replace("\r", "\n").strip()


def _waktu(v):
    """Tanggal + jam dari sel Excel atau teks. Hasilnya datetime naive, atau None kalau tidak terbaca."""
    if isinstance(v, datetime):
        return v.replace(tzinfo=None, microsecond=0)
    if isinstance(v, date):
        return datetime(v.year, v.month, v.day)
    s = _teks(v)
    m = POLA_WAKTU.match(s)
    try:
        if m:
            y, mo, d = (m["y"], m["m"], m["d"]) if m["y"] else (m["y2"], m["m2"], m["d2"])
            return datetime(int(y), int(mo), int(d), int(m["jam"] or 0), int(m["mnt"] or 0), int(m["dtk"] or 0))
        tgl = _tanggal(s)
        return datetime(tgl.year, tgl.month, tgl.day) if tgl else None
    except ValueError:
        return None


def _tampil_waktu(v):
    w = _waktu(v)
    return w.strftime(FORMAT_WAKTU_TAMPIL) if w else _teks(v)


def _sifat_surat(v):
    s = _norm(v)
    if not s or any(k in s for k in ("biasa", "umum", "terbuka")):
        return "biasa"
    if "terbatas" in s:
        return "terbatas"
    if "rahasia" in s:
        return "rahasia"
    return None


def _cari_header_surat(rows, masuk):
    """Cari baris judul kolom surat. Kembalikan (nomor baris header, {nama: nomor kolom})."""
    for i, row in enumerate(rows[:25]):
        teks = [_norm(c) for c in row]
        if "isi ringkas" not in teks or not any("penerimaan" in t for t in teks):
            continue
        kol = {}
        for j, t in enumerate(teks):
            if "penerimaan" in t:
                kol.setdefault("terima", j)
            elif "nomor" in t:
                kol.setdefault("nomor", j)
            elif "tanggal surat" in t:
                kol.setdefault("tgl", j)
            elif "sifat" in t:
                kol.setdefault("sifat", j)
            elif t == "isi ringkas":
                kol.setdefault("isi", j)
            elif t == "dari":
                kol.setdefault("dari", j)
            elif t == "kepada":
                kol.setdefault("kepada", j)
            elif "tembusan" in t:
                kol.setdefault("tembusan", j)
            elif t in ("ket", "keterangan"):
                kol.setdefault("ket", j)
        wajib = {"terima", "nomor", "isi"} | (set() if masuk else {"tgl"})
        if wajib <= set(kol):
            return i, kol
    return None, None


def _proses_import_surat(jenis, file, user, simpan=False, koreksi=None):
    """Baca file Excel Surat Masuk atau Surat Keluar. simpan=False hanya mengecek tanpa menyimpan.

    koreksi: {(nama tab, nomor baris): {field: nilai}} berisi perbaikan dari pengguna di tabel preview.
    Nilai itu menimpa isi sel Excel sebelum baris dicek, jadi file aslinya tidak berubah.
    Berkas PDF tidak ikut diimpor, bisa diunggah belakangan lewat tombol ubah."""
    masuk = jenis == "masuk"
    koreksi = koreksi or {}
    hasil = {"lembar": [], "dilewati": [], "total": 0, "siap": 0, "duplikat": 0,
             "galat": [], "diimpor": 0, "baris": []}

    wb = buka_workbook(file)

    kategori = {k.kode.upper(): k for k in Kategori.objects.all()}
    if masuk:
        ada = set(SuratMasuk.objects.values_list(
            "kategori_id", "sub_kode", "kode_asal", "nomor_urut", "tanggal_surat"))
    else:
        ada = {(k, sk, jn, ku, nu, timezone.localtime(t).year) for k, sk, jn, ku, nu, t in
               SuratKeluar.objects.values_list(
                   "kategori_id", "sub_kode", "kode_jenis", "kode_unit", "nomor_urut", "tanggal_surat")}
    baru = []

    def selesai(item, status, alasan=""):
        item.update(status=status, alasan=alasan)
        hasil["baris"].append(item)
        if status == "galat":
            hasil["galat"].append({"lembar": item["lembar"], "baris": item["baris"], "alasan": alasan})
        elif status == "duplikat":
            hasil["duplikat"] += 1
        else:
            hasil["siap"] += 1

    for ws in wb.worksheets:
        rows = list(ws.iter_rows(values_only=True))
        idx, kol = _cari_header_surat(rows, masuk)
        if idx is None:
            hasil["dilewati"].append(ws.title)
            continue

        jumlah_baris = 0
        for n, row in enumerate(rows[idx + 1:], start=idx + 2):
            mentah = {f: _ambil(row, kol.get(f)) for f in kol}
            if not _teks(mentah.get("isi")) and not _teks(mentah.get("nomor")):
                continue
            jumlah_baris += 1
            hasil["total"] += 1
            cek_batas_baris(hasil["total"])

            nomor = _teks(mentah.get("nomor"))
            if masuk:
                pisah = re.match(r"^(\S+)\s+-\s+(.+)$", nomor)
                nomor, tgl = (pisah[1], _tampil_waktu(pisah[2])) if pisah else (nomor, "")
            else:
                tgl = _tampil_waktu(mentah.get("tgl"))
            nilai = {
                "terima": _tampil_waktu(mentah.get("terima")), "nomor": nomor, "tgl": tgl,
                "sifat": _sel(mentah.get("sifat")), "isi": _blok(mentah.get("isi")),
                "dari": _blok(mentah.get("dari")), "kepada": _blok(mentah.get("kepada")),
                "tembusan": _blok(mentah.get("tembusan")), "ket": _blok(mentah.get("ket")),
            }

            diubah = {}
            for f, v in koreksi.get((ws.title, n), {}).items():
                if f not in nilai:
                    continue
                baru_v = _blok(v) if f in FIELD_PANJANG else _teks(v)
                if baru_v != nilai[f]:
                    nilai[f] = diubah[f] = baru_v

            item = {"lembar": ws.title, "baris": n, "baris_str": str(n), **nilai, "koreksi": diubah}

            m = (POLA_NOMOR_MASUK if masuk else POLA_NOMOR_KELUAR).match(nilai["nomor"])
            kat = kategori.get(m["kat"].upper()) if m else None
            tgl_surat, tgl_terima = _waktu(nilai["tgl"]), _waktu(nilai["terima"])
            sifat = _sifat_surat(nilai["sifat"])
            penerima = nilai["dari"] if masuk else nilai["kepada"]

            if not m:
                selesai(item, "galat", "Nomor surat harus berbentuk seperti "
                        + ("PA0106-DK/1015." if masuk else "UM0102/B/Aa/2026/042."))
                continue
            if not kat:
                selesai(item, "galat", f"Kategori {m['kat'].upper()} belum ada di data master.")
                continue
            if not tgl_surat:
                selesai(item, "galat", "Tanggal surat kosong atau formatnya tidak terbaca. Contoh: 2026-03-04 10:00:00.")
                continue
            if not tgl_terima:
                selesai(item, "galat", "Tanggal penerimaan kosong atau formatnya tidak terbaca. Contoh: 2026-03-04 10:00:00.")
                continue
            if sifat is None:
                selesai(item, "galat", "Sifat surat harus Biasa, Terbatas, atau Rahasia.")
                continue
            if not nilai["isi"]:
                selesai(item, "galat", "Isi ringkas tidak boleh kosong.")
                continue
            if not penerima:
                selesai(item, "galat", "Kolom Dari tidak boleh kosong." if masuk else "Kolom Kepada tidak boleh kosong.")
                continue

            if masuk:
                asal, urut = m["asal"], m["urut"]
                if len(m["sub"]) > 6 or len(asal) > 20 or len(urut) > 10:
                    selesai(item, "galat", "Sub-kode, kode asal, atau nomor urut terlalu panjang.")
                    continue
                kunci = (kat.id, m["sub"], asal, urut, timezone.make_aware(tgl_surat))
            else:
                unit, urut = m["unit"], m["urut"].zfill(3)
                if len(m["sub"]) > 6 or len(unit) > 10 or len(urut) > 6:
                    selesai(item, "galat", "Sub-kode, kode unit, atau nomor urut terlalu panjang.")
                    continue
                if int(m["tahun"]) != tgl_surat.year:
                    selesai(item, "galat", f"Tahun di nomor ({m['tahun']}) beda dengan tahun tanggal surat ({tgl_surat.year}).")
                    continue
                if m["jenis"].upper() != SuratKeluar.KODE_SIFAT[sifat]:
                    selesai(item, "galat", f"Kode jenis {m['jenis'].upper()} di nomor tidak cocok dengan sifat surat {sifat}.")
                    continue
                kunci = (kat.id, m["sub"], SuratKeluar.KODE_SIFAT[sifat], unit, urut, tgl_surat.year)

            if kunci in ada:
                selesai(item, "duplikat", "Sudah ada di sistem, tidak diimpor lagi.")
                continue
            ada.add(kunci)

            dasar = dict(
                tanggal_penerimaan=timezone.make_aware(tgl_terima), kategori=kat, sub_kode=m["sub"],
                nomor_urut=urut, tanggal_surat=timezone.make_aware(tgl_surat), sifat=sifat,
                isi_ringkas=nilai["isi"], tembusan=nilai["tembusan"], keterangan=nilai["ket"], created_by=user)
            if masuk:
                baru.append(SuratMasuk(kode_asal=asal, dari=nilai["dari"], kepada=nilai["kepada"], **dasar))
            else:
                baru.append(SuratKeluar(kode_jenis=SuratKeluar.KODE_SIFAT[sifat], kode_unit=unit,
                                        kepada=nilai["kepada"], **dasar))
            selesai(item, "siap")

        hasil["lembar"].append((ws.title, jumlah_baris))

    return simpan_data(SuratMasuk if masuk else SuratKeluar, baru, hasil, simpan)


def proses_import_surat_masuk(file, user, simpan=False, koreksi=None):
    return _proses_import_surat("masuk", file, user, simpan, koreksi)


def proses_import_surat_keluar(file, user, simpan=False, koreksi=None):
    return _proses_import_surat("keluar", file, user, simpan, koreksi)
