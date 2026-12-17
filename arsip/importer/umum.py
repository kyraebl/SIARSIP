"""Helper bersama untuk semua jenis import Excel."""
import re
from datetime import date, datetime

from django.db import transaction
from openpyxl import load_workbook

from ..models import Arsip

MAKS_BARIS = 5000

BULAN = {
    "januari": 1, "january": 1, "jan": 1,
    "februari": 2, "february": 2, "feb": 2,
    "maret": 3, "march": 3, "mar": 3,
    "april": 4, "apr": 4,
    "mei": 5, "may": 5,
    "juni": 6, "june": 6, "jun": 6,
    "juli": 7, "july": 7, "jul": 7,
    "agustus": 8, "august": 8, "agu": 8, "agt": 8, "aug": 8,
    "september": 9, "sep": 9, "sept": 9,
    "oktober": 10, "october": 10, "okt": 10, "oct": 10,
    "november": 11, "nov": 11,
    "desember": 12, "december": 12, "des": 12, "dec": 12,
}

class ImportGagal(Exception):
    """Kesalahan yang pesannya boleh ditampilkan langsung ke pengguna."""

def _teks(v):
    return " ".join(str(v).split()) if v is not None else ""

def _norm(v):
    return _teks(v).lower()

def _ambil(row, idx):
    if idx is None or idx >= len(row):
        return None
    return row[idx]

def _tanggal(v):
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    s = _norm(v)
    if not s:
        return None
    try:
        m = re.match(r"^(\d{1,2})\s+([a-z]+)\.?\s+(\d{4})$", s)
        if m and m.group(2) in BULAN:
            return date(int(m.group(3)), BULAN[m.group(2)], int(m.group(1)))
        m = re.match(r"^(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{4})$", s)
        if m:
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        m = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})", s)
        if m:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None
    return None


def _tampil_tanggal(v):
    """Teks tanggal untuk tabel preview. Kalau tidak terbaca, tampilkan apa adanya."""
    d = _tanggal(v)
    return d.strftime("%d/%m/%Y") if d else _teks(v)


def _jumlah(v):
    m = re.search(r"\d+", _teks(v))
    return max(int(m.group()), 1) if m else 1

def _bentuk_keterangan(v, pilihan):
    """Asli, Copy, atau keduanya. Kosong dianggap Asli. Teks lain tidak dikenali (None)."""
    s = _norm(v)
    ada_asli = "asli" in s
    ada_copy = any(k in s for k in ("copy", "copi", "salinan", "fotokopi"))
    if not s or (ada_asli and not ada_copy):
        return pilihan.ASLI
    if ada_asli and ada_copy:
        return pilihan.ASLI_COPY
    if ada_copy:
        return pilihan.COPY
    return None

def _keamanan(v):
    s = _norm(v)
    if not s:
        return Arsip.Keamanan.TERBUKA
    if "rahasia" in s:
        return Arsip.Keamanan.RAHASIA
    if "terbatas" in s:
        return Arsip.Keamanan.TERBATAS
    if any(k in s for k in ("biasa", "umum", "terbuka")):
        return Arsip.Keamanan.TERBUKA
    return None

def _sel(v):
    """Teks sel untuk tampilan dan input koreksi. Angka bulat dari Excel (12.0) ditulis 12."""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return _teks(v)

FIELD_KOREKSI = ("kode", "no_berkas", "no_urut", "tahun", "jumlah", "keterangan", "keamanan", "box")
FIELD_KOREKSI_AKTIF = ("kode", "uraian", "tanggal", "jumlah", "keterangan", "keamanan")
FIELD_KOREKSI_SURAT_MASUK = ("terima", "nomor", "tgl", "sifat", "isi", "dari", "kepada", "tembusan", "ket")
FIELD_KOREKSI_SURAT_KELUAR = ("terima", "nomor", "tgl", "sifat", "isi", "kepada", "tembusan", "ket")
FIELD_PANJANG = {"isi", "dari", "kepada", "tembusan", "ket"}

def baca_koreksi(post, field_boleh):
    """Ambil perbaikan dari tabel preview. Nama input: fix|<tab>|<baris>|<field>."""
    hasil = {}
    for nama, nilai in post.items():
        if not nama.startswith("fix|"):
            continue
        bagian = nama.split("|")
        if len(bagian) < 4 or not bagian[-2].isdigit() or bagian[-1] not in field_boleh:
            continue
        if len(hasil) > MAKS_BARIS:
            break
        tab = "|".join(bagian[1:-2])
        batas = 5000 if bagian[-1] in FIELD_PANJANG else 1000 if bagian[-1] == "uraian" else 200
        hasil.setdefault((tab, int(bagian[-2])), {})[bagian[-1]] = nilai[:batas]
    return hasil


def buka_workbook(file):
    try:
        return load_workbook(file, data_only=True)
    except Exception:
        raise ImportGagal("File tidak bisa dibaca. Pastikan formatnya .xlsx, tidak rusak, dan tidak diberi password.")


def cek_batas_baris(total):
    if total > MAKS_BARIS:
        raise ImportGagal(f"Terlalu banyak baris (maksimal {MAKS_BARIS} per file). Pecah file-nya dulu.")


def simpan_data(model, baru, hasil, simpan):
    """Tutup proses import: hitung ringkasan dan simpan kalau diminta."""
    hasil["perlu_dicek"] = len(hasil["galat"]) + hasil.get("belum_nomor", 0)
    hasil["bisa_impor"] = hasil["siap"] + hasil.get("belum_nomor", 0)
    if simpan and baru:
        with transaction.atomic():
            model.objects.bulk_create(baru, batch_size=500)
        hasil["diimpor"] = len(baru)
    return hasil
