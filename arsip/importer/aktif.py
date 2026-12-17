"""Import Excel Daftar Isi Berkas (arsip aktif)."""
import re
from collections import Counter

from master.models import Kategori, KodeTujuan
from ..models import Arsip
from .umum import (_ambil, _bentuk_keterangan, _jumlah, _keamanan, _norm, _sel, _tampil_tanggal, _tanggal, _teks,
                   buka_workbook, cek_batas_baris, simpan_data)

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

def _keterangan(v):
    return _bentuk_keterangan(v, Arsip.Keterangan)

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

    wb = buka_workbook(file)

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
            cek_batas_baris(hasil["total"])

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

    return simpan_data(Arsip, baru, hasil, simpan)
