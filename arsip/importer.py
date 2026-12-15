import re
from collections import Counter
from datetime import date, datetime

from django.db import transaction
from django.utils import timezone
from openpyxl import load_workbook

from master.models import Kategori, KodeTujuan
from .models import Arsip, ArsipInaktif, SuratKeluar, SuratMasuk

MAKS_BARIS = 5000

POLA_URAIAN = re.compile(
    r"^Surat\s+.+?\s+No\s*:\s*"
    r"(?P<kategori>[A-Za-z]{2})(?P<sub>\d*)\s*-\s*(?P<tujuan>[A-Za-z]+\d*)\s*/\s*(?P<nomor>\S+)"
    r"\s+Hal\s+(?P<perihal>.+)$",
    re.IGNORECASE | re.DOTALL,
)

POLA_BELUM_NOMOR = re.compile(
    r"^Surat\s+.+?\s+No\s*:\s*"
    r"(?P<kategori>[A-Za-z]{2})(?P<sub>\d*)\s*-\s*(?P<tujuan>[A-Za-z]+\d*)\s*/\s*(?:Hal\s+(?P<perihal>.+))?$",
    re.IGNORECASE | re.DOTALL,
)

POLA_KODE = re.compile(r"^(?P<kategori>[A-Za-z]{2})\s*(?P<sub>\d*)$")

POLA_NOMOR_KOSONG = re.compile(r"^[-._?xX]*$")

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


def _keterangan(v):
    return _bentuk_keterangan(v, Arsip.Keterangan)


def _keterangan_inaktif(v):
    return _bentuk_keterangan(v, ArsipInaktif.Keterangan)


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


def _cari_header(rows):
    """Cari baris judul kolom, lalu petakan nama kolom ke nomor kolomnya."""
    for i, row in enumerate(rows[:25]):
        teks = [_norm(c) for c in row]
        if "uraian informasi" in teks and any("tanggal" in t for t in teks):
            kolom = {}
            for j, t in enumerate(teks):
                if "kode klasifikasi" in t:
                    kolom.setdefault("kode", j)
                elif "uraian" in t:
                    kolom.setdefault("uraian", j)
                elif "tanggal" in t:
                    kolom.setdefault("tanggal", j)
                elif "jumlah" in t:
                    kolom.setdefault("jumlah", j)
                elif t == "keterangan":
                    kolom.setdefault("keterangan", j)
                elif "keamanan" in t:
                    kolom.setdefault("keamanan", j)
            return i, kolom
    return None, None


def proses_import(file, user, simpan=False, unit=None, koreksi=None):
    """Baca file Excel Daftar Isi Berkas. simpan=False hanya mengecek tanpa menyimpan.

    koreksi: {(nama tab, nomor baris): {field: nilai}} berisi perbaikan dari pengguna di tabel preview."""
    koreksi = koreksi or {}
    unit = unit or user.unit_kerja
    bebas = unit.uraian_bebas
    hasil = {"lembar": [], "dilewati": [], "total": 0, "siap": 0,
             "duplikat": 0, "galat": [], "belum_nomor": 0, "diimpor": 0,
             "baris": [], "bebas": bebas}

    try:
        wb = load_workbook(file, data_only=True)
    except Exception:
        raise ImportGagal("File tidak bisa dibaca. Pastikan formatnya .xlsx, tidak rusak, dan tidak diberi password.")

    kategori = {k.kode.upper(): k for k in Kategori.objects.all()}
    tujuan = {t.kode.lower(): t for t in KodeTujuan.objects.all()}
    ada = set(Arsip.objects.filter(unit_kerja=unit).exclude(nomor_surat="").values_list(
        "kategori_id", "sub_kode", "kode_tujuan_id", "nomor_surat", "tanggal"))
    ada_kosong = {(k, sk, kt, t, _norm(pr)) for k, sk, kt, t, pr in Arsip.objects.filter(
        unit_kerja=unit, nomor_surat="").values_list(
        "kategori_id", "sub_kode", "kode_tujuan_id", "tanggal", "perihal")}
    ada_bebas = Counter((k, sk, t, _norm(pr)) for k, sk, t, pr in Arsip.objects.filter(
        unit_kerja=unit, kode_tujuan__isnull=True).values_list(
        "kategori_id", "sub_kode", "tanggal", "perihal"))
    lihat_bebas = Counter()
    baru = []

    def selesai(item, status, alasan="", kolom=()):
        """Simpan hasil cek satu baris untuk tabel preview."""
        item.update(status=status, alasan=alasan, kolom=list(kolom))
        hasil["baris"].append(item)
        if status == "galat":
            hasil["galat"].append({"lembar": item["lembar"], "baris": item["baris"],
                                   "uraian": item["uraian"][:90], "alasan": alasan})
        elif status == "belum":
            hasil["belum_nomor"] += 1
        elif status == "duplikat":
            hasil["duplikat"] += 1
        else:
            hasil["siap"] += 1

    for ws in wb.worksheets:
        rows = list(ws.iter_rows(values_only=True))
        idx, kol = _cari_header(rows)
        if idx is None:
            hasil["dilewati"].append(ws.title)
            continue

        # Satu arsip bisa punya beberapa baris uraian dengan sel tanggal, jumlah, keterangan, dan
        # keamanan digabung di Excel (hanya sel paling atas yang terisi). Baris lanjutan seperti itu
        # digabung ke uraian baris induknya, dipisah baris baru.
        kelompok = []
        for n, row in enumerate(rows[idx + 1:], start=idx + 2):
            teks = _teks(_ambil(row, kol.get("uraian")))
            if not teks:
                continue
            lanjutan = kelompok and not any(
                _teks(_ambil(row, kol.get(f))) for f in ("tanggal", "jumlah", "keterangan", "keamanan"))
            if lanjutan:
                kelompok[-1][2].append(teks)
                kelompok[-1][3] = n
            else:
                kelompok.append([n, row, [teks], n])

        jumlah_baris = 0
        kode_terakhir = ""
        for n, row, bagian_uraian, n_akhir in kelompok:
            uraian = "\n".join(bagian_uraian)
            jumlah_baris += 1
            hasil["total"] += 1
            if hasil["total"] > MAKS_BARIS:
                raise ImportGagal(f"Terlalu banyak baris (maksimal {MAKS_BARIS} per file). Pecah file-nya dulu.")

            # Nilai asal dari Excel, lalu ditimpa koreksi pengguna (hanya yang benar-benar beda).
            fix = koreksi.get((ws.title, n), {})
            diubah = {}

            def pakai(nama, tampil, asli):
                v = fix.get(nama)
                if v is not None and _teks(v) != tampil:
                    diubah[nama] = v.replace("\r\n", "\n").strip() if nama == "uraian" else _teks(v)
                    return diubah[nama]
                return asli

            uraian = pakai("uraian", _teks(uraian), uraian)
            raw_tgl = _ambil(row, kol.get("tanggal"))
            raw_tgl = pakai("tanggal", _tampil_tanggal(raw_tgl), raw_tgl)
            raw_jml = _ambil(row, kol.get("jumlah"))
            raw_jml = pakai("jumlah", _sel(raw_jml), raw_jml)
            raw_ket = _ambil(row, kol.get("keterangan"))
            raw_ket = pakai("keterangan", _sel(raw_ket), raw_ket)
            raw_kea = _ambil(row, kol.get("keamanan"))
            raw_kea = pakai("keamanan", _sel(raw_kea), raw_kea)
            uraian_t = _teks(uraian)

            item = {
                "lembar": ws.title, "baris": n, "baris_str": str(n), "gabung": len(bagian_uraian),
                "baris_akhir": n_akhir, "uraian": uraian,
                "tanggal": _tampil_tanggal(raw_tgl), "jumlah": _sel(raw_jml),
                "keterangan": _sel(raw_ket), "keamanan": _sel(raw_kea), "koreksi": diubah,
            }

            if bebas:
                kode_asal = _teks(_ambil(row, kol.get("kode"))) or kode_terakhir
                kode_terakhir = kode_asal
                item["kode"] = pakai("kode", kode_asal, kode_asal)
                mk = POLA_KODE.match(item["kode"])
                if not mk:
                    selesai(item, "galat", "Kode klasifikasi harus berbentuk seperti KU 03.", ["kode"])
                    continue
                kat = kategori.get(mk["kategori"].upper())
                if not kat:
                    selesai(item, "galat", f"Kategori {mk['kategori'].upper()} belum ada di data master.", ["kode"])
                    continue
                tgl = _tanggal(raw_tgl)
                if not tgl:
                    selesai(item, "galat", "Tanggal kosong atau formatnya tidak terbaca.", ["tanggal"])
                    continue
                ket = _keterangan(raw_ket)
                if ket is None:
                    selesai(item, "galat", "Kolom Keterangan harus Asli, Copy, atau Asli dan Copy.", ["keterangan"])
                    continue
                kea = _keamanan(raw_kea)
                if kea is None:
                    selesai(item, "galat", "Klasifikasi keamanan harus Biasa/Umum/Terbuka, Terbatas, atau Rahasia.", ["keamanan"])
                    continue
                kunci = (kat.id, mk["sub"], tgl, _norm(uraian))
                lihat_bebas[kunci] += 1
                if lihat_bebas[kunci] <= ada_bebas[kunci]:
                    selesai(item, "duplikat", "Sudah ada di sistem, tidak diimpor lagi.")
                    continue
                a = Arsip(
                    unit_kerja=unit, kode_tujuan=None, kategori=kat, sub_kode=mk["sub"],
                    nomor_surat="", perihal=uraian, tanggal=tgl,
                    jumlah=_jumlah(raw_jml),
                    keterangan=ket, keamanan=kea, created_by=user,
                )
                a.uraian = a.rangkai_uraian()
                baru.append(a)
                selesai(item, "siap")
                continue

            belum = False
            m = POLA_URAIAN.match(uraian_t)
            if m and POLA_NOMOR_KOSONG.match(m["nomor"]):
                belum = True
            if not m:
                m = POLA_BELUM_NOMOR.match(uraian_t)
                belum = bool(m)
            if not m:
                selesai(item, "galat", "Format uraian tidak dikenali. Harus berbentuk: Surat ... Nomor: KODE-Tujuan/Nomor Hal ...", ["uraian"])
                continue
            item["kode"] = f"{m['kategori'].upper()}{m['sub']}"
            kat = kategori.get(m["kategori"].upper())
            if not kat:
                selesai(item, "galat", f"Kategori {m['kategori'].upper()} belum ada di data master.", ["uraian"])
                continue
            tuj = tujuan.get(m["tujuan"].lower())
            if not tuj:
                selesai(item, "galat", f"Kode tujuan {m['tujuan']} belum ada di data master.", ["uraian"])
                continue
            tgl = _tanggal(raw_tgl)
            if not tgl:
                selesai(item, "galat", "Tanggal kosong atau formatnya tidak terbaca.", ["tanggal"])
                continue
            ket = _keterangan(raw_ket)
            if ket is None:
                selesai(item, "galat", "Kolom Keterangan harus Asli, Copy, atau Asli dan Copy.", ["keterangan"])
                continue
            kea = _keamanan(raw_kea)
            if kea is None:
                selesai(item, "galat", "Klasifikasi keamanan harus Biasa/Umum/Terbuka, Terbatas, atau Rahasia.", ["keamanan"])
                continue

            sub = m["sub"]
            nomor = "" if belum else m["nomor"].strip().upper()
            perihal = _teks(m["perihal"])
            if len(sub) > 6 or len(nomor) > 30 or not perihal:
                selesai(item, "galat", "Sub-kode, nomor surat, atau perihal tidak valid.", ["uraian"])
                continue

            if belum:
                kunci = (kat.id, sub, tuj.id, tgl, _norm(perihal))
                sudah, daftar = kunci in ada_kosong, ada_kosong
            else:
                kunci = (kat.id, sub, tuj.id, nomor, tgl)
                sudah, daftar = kunci in ada, ada
            if sudah:
                selesai(item, "duplikat", "Sudah ada di sistem, tidak diimpor lagi.")
                continue
            daftar.add(kunci)

            a = Arsip(
                unit_kerja=unit, kode_tujuan=tuj, kategori=kat, sub_kode=sub,
                nomor_surat=nomor, perihal=perihal, tanggal=tgl,
                jumlah=_jumlah(raw_jml),
                keterangan=ket, keamanan=kea, created_by=user,
            )
            a.uraian = a.rangkai_uraian()
            baru.append(a)
            if belum:
                selesai(item, "belum", "Nomor surat belum keluar. Tetap diimpor, nomornya bisa dilengkapi nanti lewat tombol ubah.", ["uraian"])
            else:
                selesai(item, "siap")

        hasil["lembar"].append((ws.title, jumlah_baris))

    hasil["perlu_dicek"] = len(hasil["galat"]) + hasil["belum_nomor"]
    hasil["bisa_impor"] = hasil["siap"] + hasil["belum_nomor"]
    if simpan and baru:
        with transaction.atomic():
            Arsip.objects.bulk_create(baru, batch_size=500)
        hasil["diimpor"] = len(baru)
    return hasil

KATA_INAKTIF = [("urut", "no_urut"), ("berkas", "no_berkas"), ("kode", "kode"), ("indek", "indeks"),
                ("uraian", "uraian"), ("tahun", "tahun"), ("jumlah", "jumlah"), ("asli", "keterangan"),
                ("box", "box"), ("skkaad", "keamanan"), ("keamanan", "keamanan"), ("lokasi", "lokasi")]
WAJIB_INAKTIF = {"kode", "uraian", "tahun", "no_berkas", "no_urut"}
SUB_HEADER = {"asli/copy", "box", "skkaad", "lokasi simpan"}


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


def _angka(v):
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    s = _teks(v)
    return int(s) if s.isdigit() else None


def _tahun_inaktif(v):
    if isinstance(v, (date, datetime)):
        return v.year
    m = re.search(r"\d{4}", _teks(v))
    return int(m.group()) if m else None


def _cari_header_inaktif(rows):
    """Header dua baris (judul kolom + sub-judul Keterangan). Kembalikan (baris header, kolom, baris data pertama)."""
    for i, row in enumerate(rows[:25]):
        teks = [_norm(c) for c in row]
        if not (any("uraian" in t for t in teks) and "tahun" in teks):
            continue
        baris = [row]
        mulai = i + 1
        if i + 1 < len(rows) and SUB_HEADER & {_norm(c) for c in rows[i + 1]}:
            baris.append(rows[i + 1])
            mulai = i + 2
        kol = {}
        for b in baris:
            for j, c in enumerate(b):
                t = _norm(c)
                for kata, nama in KATA_INAKTIF:
                    if kata in t:
                        kol.setdefault(nama, j)
                        break
        if WAJIB_INAKTIF <= set(kol):
            return i, kol, mulai
    return None, None, None


def proses_import_inaktif(file, user, simpan=False, unit=None, koreksi=None):
    """Baca file Excel Daftar Arsip Inaktif. simpan=False hanya mengecek tanpa menyimpan.

    koreksi: {(nama tab, nomor baris): {field: nilai}} berisi perbaikan dari pengguna di tabel preview.
    Nilai itu menimpa isi sel Excel sebelum baris dicek, jadi file aslinya tidak berubah."""
    koreksi = koreksi or {}
    unit = unit or user.unit_kerja
    hasil = {"lembar": [], "dilewati": [], "total": 0, "siap": 0, "duplikat": 0,
             "galat": [], "diimpor": 0, "baris": []}

    try:
        wb = load_workbook(file, data_only=True)
    except Exception:
        raise ImportGagal("File tidak bisa dibaca. Pastikan formatnya .xlsx, tidak rusak, dan tidak diberi password.")

    ada = {(k, b, u, t, _norm(ur)) for k, b, u, t, ur in ArsipInaktif.objects.filter(
        unit_kerja=unit).values_list("kode", "no_berkas", "no_urut", "tahun", "uraian")}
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
        idx, kol, mulai = _cari_header_inaktif(rows)
        if idx is None:
            hasil["dilewati"].append(ws.title)
            continue

        # Satu arsip bisa punya beberapa baris uraian dengan sel No. berkas, No. urut, dan Tahun
        # digabung di Excel (hanya sel paling atas yang terisi). Baris lanjutan seperti itu
        # digabung ke uraian baris induknya, dipisah baris baru.
        kelompok = []
        for n, row in enumerate(rows[mulai:], start=mulai + 1):
            teks = _teks(_ambil(row, kol["uraian"]))
            if not teks:
                continue
            lanjutan = kelompok and not any(
                _teks(_ambil(row, kol[f])) for f in ("no_berkas", "no_urut", "tahun"))
            if lanjutan:
                kelompok[-1][2].append(teks)
                kelompok[-1][3] = n
            else:
                kelompok.append([n, row, [teks], n])

        jumlah_baris = 0
        kode_lalu = indeks_lalu = ""
        for n, row, bagian_uraian, n_akhir in kelompok:
            uraian = "\n".join(bagian_uraian)
            jumlah_baris += 1
            hasil["total"] += 1
            if hasil["total"] > MAKS_BARIS:
                raise ImportGagal(f"Terlalu banyak baris (maksimal {MAKS_BARIS} per file). Pecah file-nya dulu.")

            kode = _teks(_ambil(row, kol["kode"])).upper().replace(" ", "") or kode_lalu
            if kode != kode_lalu:
                indeks_lalu = ""
            kode_lalu = kode
            indeks = _teks(_ambil(row, kol.get("indeks"))) or indeks_lalu
            indeks_lalu = indeks

            # Nilai asal dari Excel, lalu ditimpa koreksi pengguna (hanya yang benar-benar beda).
            nilai = {"kode": kode, "no_berkas": _ambil(row, kol["no_berkas"]),
                     "no_urut": _ambil(row, kol["no_urut"]), "tahun": _ambil(row, kol["tahun"]),
                     "jumlah": _ambil(row, kol.get("jumlah")), "keterangan": _ambil(row, kol.get("keterangan")),
                     "keamanan": _ambil(row, kol.get("keamanan")), "box": _ambil(row, kol.get("box"))}
            diubah = {}
            for f, v in koreksi.get((ws.title, n), {}).items():
                if f in nilai and _teks(v) != _sel(nilai[f]):
                    nilai[f] = _teks(v).upper().replace(" ", "") if f == "kode" else _teks(v)
                    diubah[f] = nilai[f]
            kode = nilai["kode"]

            item = {"lembar": ws.title, "baris": n, "baris_str": str(n), "gabung": len(bagian_uraian), "baris_akhir": n_akhir,
                    "kode": kode, "uraian": uraian,
                    "no_berkas": _sel(nilai["no_berkas"]), "no_urut": _sel(nilai["no_urut"]),
                    "tahun": _sel(nilai["tahun"]), "jumlah": _sel(nilai["jumlah"]),
                    "keterangan": _sel(nilai["keterangan"]), "keamanan": _sel(nilai["keamanan"]),
                    "box": _sel(nilai["box"]), "koreksi": diubah}

            no_berkas = _angka(nilai["no_berkas"])
            no_urut = _angka(nilai["no_urut"])
            tahun = _tahun_inaktif(nilai["tahun"])
            ket = _keterangan_inaktif(nilai["keterangan"])
            kea = _keamanan(nilai["keamanan"])
            box = item["box"]
            lokasi = _teks(_ambil(row, kol.get("lokasi")))

            if not kode:
                selesai(item, "galat", "Kode kosong.")
            elif no_berkas is None or no_urut is None:
                selesai(item, "galat", "No. berkas dan No. urut harus berupa angka.")
            elif tahun is None:
                selesai(item, "galat", "Tahun kosong atau formatnya tidak terbaca.")
            elif ket is None:
                selesai(item, "galat", "Kolom Asli/Copy harus Asli, Copy, atau Asli dan Copy.")
            elif kea is None:
                selesai(item, "galat", "SKKAAD harus Biasa/Umum/Terbuka, Terbatas, atau Rahasia.")
            elif len(kode) > 20 or len(indeks) > 150 or len(box) > 20 or len(lokasi) > 200:
                selesai(item, "galat", "Kode, indeks, box, atau lokasi simpan terlalu panjang.")
            else:
                k = (kode, no_berkas, no_urut, tahun, _norm(uraian))
                if k in ada:
                    selesai(item, "duplikat", "Sudah ada di sistem, tidak diimpor lagi.")
                    continue
                ada.add(k)
                baru.append(ArsipInaktif(
                    unit_kerja=unit, no_berkas=no_berkas, no_urut=no_urut, kode=kode, indeks=indeks,
                    uraian=uraian, tahun=tahun, jumlah=_jumlah(nilai["jumlah"]),
                    keterangan=ket, box=box, keamanan=kea, lokasi_simpan=lokasi))
                selesai(item, "siap")

        hasil["lembar"].append((ws.title, jumlah_baris))

    hasil["perlu_dicek"] = len(hasil["galat"])
    hasil["bisa_impor"] = hasil["siap"]
    if simpan and baru:
        with transaction.atomic():
            ArsipInaktif.objects.bulk_create(baru, batch_size=500)
        hasil["diimpor"] = len(baru)
    return hasil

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

    try:
        wb = load_workbook(file, data_only=True)
    except Exception:
        raise ImportGagal("File tidak bisa dibaca. Pastikan formatnya .xlsx, tidak rusak, dan tidak diberi password.")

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
            if hasil["total"] > MAKS_BARIS:
                raise ImportGagal(f"Terlalu banyak baris (maksimal {MAKS_BARIS} per file). Pecah file-nya dulu.")

            nomor = _teks(mentah.get("nomor"))
            if masuk:
                # Sel nomor surat masuk berisi "NOMOR - TANGGAL SURAT"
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

    hasil["perlu_dicek"] = len(hasil["galat"])
    hasil["bisa_impor"] = hasil["siap"]
    if simpan and baru:
        with transaction.atomic():
            (SuratMasuk if masuk else SuratKeluar).objects.bulk_create(baru, batch_size=500)
        hasil["diimpor"] = len(baru)
    return hasil


def proses_import_surat_masuk(file, user, simpan=False, koreksi=None):
    return _proses_import_surat("masuk", file, user, simpan, koreksi)


def proses_import_surat_keluar(file, user, simpan=False, koreksi=None):
    return _proses_import_surat("keluar", file, user, simpan, koreksi)