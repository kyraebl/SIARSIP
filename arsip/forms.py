from django import forms
from django.conf import settings
from django.core.files.uploadedfile import UploadedFile
from .validators import cek_berkas_r2
from .models import Arsip, ArsipInaktif, SuratKeluar, SuratMasuk

INPUT = ("w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm "
         "text-slate-800 placeholder-slate-400 focus:border-blue-500 "
         "focus:outline-none focus:ring-2 focus:ring-blue-100")

FILE_INPUT = ("block w-full text-sm text-slate-600 file:mr-3 file:rounded-lg file:border-0 "
              "file:bg-blue-50 file:px-4 file:py-2 file:text-sm file:font-medium "
              "file:text-blue-700 hover:file:bg-blue-100")

class ArsipForm(forms.ModelForm):
    class Meta:
        model = Arsip
        fields = ["kode_tujuan", "kategori", "sub_kode", "nomor_surat",
                  "perihal", "tanggal", "jumlah", "keterangan", "keamanan", "berkas"]
        labels = {
            "kode_tujuan": "Pejabat Penandatanganan",
            "kategori": "Kategori Utama",
            "sub_kode": "Sub-kode",
            "nomor_surat": "Nomor Surat (kosongkan jika belum keluar)",
            "perihal": "Perihal",
            "tanggal": "Tanggal",
            "jumlah": "Jumlah",
            "keterangan": "Keterangan",
            "keamanan": "Klasifikasi Keamanan",
            "berkas": "Berkas (PDF)",
        }
        widgets = {
            "sub_kode": forms.TextInput(attrs={"inputmode": "numeric", "maxlength": 6, "placeholder": "0101"}),
            "nomor_surat": forms.TextInput(attrs={"placeholder": "29"}),
            "perihal": forms.Textarea(attrs={"rows": 3, "placeholder": "Tanggapan atas penyusunan ..."}),
            "tanggal": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "jumlah": forms.TextInput(attrs={"inputmode": "numeric", "class": "pr-12"}),
            "keterangan": forms.RadioSelect(attrs={"class": "accent-blue-600"}),
            "berkas": forms.FileInput(attrs={"accept": "application/pdf", "class": FILE_INPUT}),
        }

    def __init__(self, *args, unit=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.bebas = bool(unit and unit.uraian_bebas)
        for name, f in self.fields.items():
            if name not in ("keterangan", "berkas"):
                extra = f.widget.attrs.get("class", "")
                f.widget.attrs["class"] = f"{INPUT} {extra}".strip()
        self.fields["kategori"].empty_label = "Pilih kategori"
        if self.bebas:
            del self.fields["kode_tujuan"]
            del self.fields["nomor_surat"]
            self.fields["perihal"].label = "Uraian Informasi"
            self.fields["perihal"].widget.attrs["placeholder"] = "SPM NO. 01 Pembayaran Belanja Barang ..."
            self.fields["sub_kode"].widget.attrs["placeholder"] = "03"
        else:
            self.fields["kode_tujuan"].required = True
            self.fields["kode_tujuan"].empty_label = "Pilih pejabat penandatanganan"
            self.fields["nomor_surat"].required = False

    def clean_berkas(self):
        f = self.cleaned_data.get("berkas")
        if isinstance(f, UploadedFile):   
            if f.size > settings.MAX_UPLOAD_MB * 1024 * 1024:
                raise forms.ValidationError(f"Ukuran file maksimal {settings.MAX_UPLOAD_MB} MB.")
            kepala = f.read(5)
            f.seek(0)
            if kepala != b"%PDF-":
                raise forms.ValidationError("File harus berupa PDF yang valid.")
        return f

    def clean(self):
        data = super().clean()
        kunci_r2 = self.data.get("berkas_kunci", "").strip()
        if kunci_r2:
            try:
                cek_berkas_r2(kunci_r2, "berkas")
                data["berkas"] = kunci_r2
            except forms.ValidationError as e:
                self.add_error("berkas", e)
        return data

    def clean_nomor_surat(self):
        return self.cleaned_data["nomor_surat"].strip().upper()    

class ArsipInaktifForm(forms.ModelForm):
    class Meta:
        model = ArsipInaktif
        fields = ["no_berkas", "no_urut", "kode", "indeks", "uraian", "tahun",
                  "jumlah", "keterangan", "box", "keamanan", "lokasi_simpan"]
        labels = {
            "no_berkas": "No. Berkas", "no_urut": "No. Urut", "kode": "Kode",
            "indeks": "Indeks/Judul", "uraian": "Uraian Masalah/Kegiatan", "tahun": "Tahun",
            "jumlah": "Jumlah (berkas)", "keterangan": "Asli/Copy", "box": "Box",
            "keamanan": "SKKAAD", "lokasi_simpan": "Lokasi Simpan",
        }
        widgets = {
            "kode": forms.TextInput(attrs={"placeholder": "HK0101"}),
            "uraian": forms.Textarea(attrs={"rows": 3}),
            "keterangan": forms.RadioSelect(attrs={"class": "accent-blue-600"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name, f in self.fields.items():
            if name != "keterangan":
                f.widget.attrs["class"] = INPUT

    def clean_kode(self):
        return self.cleaned_data["kode"].strip().upper()
    

class SuratKeluarForm(forms.ModelForm):
    """Form surat keluar Kasekwan. Nomor surat diisi per bagian, bukan satu kolom panjang."""

    FORMAT_TGL = "%Y-%m-%dT%H:%M:%S"

    class Meta:
        model = SuratKeluar
        fields = ["kategori", "sub_kode", "sifat", "kode_unit", "nomor_urut",
                  "tanggal_surat", "tanggal_penerimaan", "sifat", "isi_ringkas",
                  "kepada", "tembusan", "keterangan", "berkas"]
        labels = {
            "kategori": "Kategori Utama",
            "sub_kode": "Sub-kode",
            "kode_unit": "Kode Unit",
            "nomor_urut": "Nomor Urut",
            "tanggal_surat": "Tanggal Surat",
            "tanggal_penerimaan": "Tanggal Penerimaan Surat",
            "sifat": "Sifat Surat",
            "isi_ringkas": "Isi Ringkas",
            "kepada": "Kepada",
            "tembusan": "Tembusan",
            "keterangan": "Ket",
            "berkas": "Berkas (PDF)",
        }
        widgets = {
            "sub_kode": forms.TextInput(attrs={"inputmode": "numeric", "maxlength": 6, "placeholder": "0102"}),
            "kode_unit": forms.TextInput(attrs={"maxlength": 10, "placeholder": "Aa"}),
            "nomor_urut": forms.TextInput(attrs={"inputmode": "numeric", "maxlength": 6, "placeholder": "042"}),
            "isi_ringkas": forms.Textarea(attrs={"rows": 3, "placeholder": "Finalisasi Perumusan Rekomendasi ..."}),
            "kepada": forms.Textarea(attrs={"rows": 2}),
            "tembusan": forms.Textarea(attrs={"rows": 2}),
            "keterangan": forms.Textarea(attrs={"rows": 2}),
            "berkas": forms.FileInput(attrs={"accept": "application/pdf", "class": FILE_INPUT}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for nama in ("tanggal_surat", "tanggal_penerimaan"):
            self.fields[nama].widget = forms.DateTimeInput(
                attrs={"type": "datetime-local", "step": 1}, format=self.FORMAT_TGL)
            self.fields[nama].input_formats = [self.FORMAT_TGL, "%Y-%m-%dT%H:%M"]
        for nama, f in self.fields.items():
            if nama != "berkas":
                extra = f.widget.attrs.get("class", "")
                f.widget.attrs["class"] = f"{INPUT} {extra}".strip()
        self.fields["kategori"].empty_label = "Pilih kategori"
        if not self.instance.pk and not self.is_bound:
            from django.utils import timezone
            sekarang = timezone.localtime().replace(microsecond=0)
            self.initial.setdefault("tanggal_surat", sekarang)
            self.initial.setdefault("tanggal_penerimaan", sekarang)

    def clean_kode_unit(self):
        return self.cleaned_data["kode_unit"].strip()

    def clean_nomor_urut(self):
        # 42 -> 042, supaya seragam dengan penulisan di register
        return self.cleaned_data["nomor_urut"].strip().zfill(3)

    def clean_berkas(self):
        f = self.cleaned_data.get("berkas")
        if isinstance(f, UploadedFile):
            if f.size > settings.MAX_UPLOAD_MB * 1024 * 1024:
                raise forms.ValidationError(f"Ukuran file maksimal {settings.MAX_UPLOAD_MB} MB.")
            kepala = f.read(5)
            f.seek(0)
            if kepala != b"%PDF-":
                raise forms.ValidationError("File harus berupa PDF yang valid.")
        return f

    def clean(self):
        data = super().clean()
        kunci_r2 = self.data.get("berkas_kunci", "").strip()
        if kunci_r2:
            try:
                cek_berkas_r2(kunci_r2, "surat_keluar")
                data["berkas"] = kunci_r2
            except forms.ValidationError as e:
                self.add_error("berkas", e)
        kunci = ("kategori", "sub_kode", "sifat", "kode_unit", "nomor_urut", "tanggal_surat")
        if all(data.get(k) for k in kunci):
            from django.utils import timezone
            tahun = timezone.localtime(data["tanggal_surat"]).year
            kembar = SuratKeluar.objects.filter(
                kategori=data["kategori"], sub_kode=data["sub_kode"], kode_jenis=SuratKeluar.KODE_SIFAT[data["sifat"]],
                kode_unit=data["kode_unit"], nomor_urut=data["nomor_urut"], tanggal_surat__year=tahun,
            ).exclude(pk=self.instance.pk)
            if kembar.exists():
                self.add_error("nomor_urut", "Nomor surat ini sudah dipakai di tahun yang sama.")
        return data


class SuratMasukForm(forms.ModelForm):
    """Form surat masuk Kasekwan. Nomor dari pengirim diisi per bagian: kategori+sub-kode, kode asal, nomor urut."""

    FORMAT_TGL = "%Y-%m-%dT%H:%M:%S"

    class Meta:
        model = SuratMasuk
        fields = ["kategori", "sub_kode", "kode_asal", "nomor_urut", "tanggal_surat",
                  "tanggal_penerimaan", "sifat", "isi_ringkas", "dari", "kepada",
                  "tembusan", "keterangan", "berkas"]
        labels = {
            "kategori": "Kategori Utama",
            "sub_kode": "Sub-kode",
            "kode_asal": "Kode Asal",
            "nomor_urut": "Nomor Urut",
            "tanggal_surat": "Tanggal Surat",
            "tanggal_penerimaan": "Tanggal Penerimaan Surat",
            "sifat": "Sifat Surat",
            "isi_ringkas": "Isi Ringkas",
            "dari": "Dari",
            "kepada": "Kepada",
            "tembusan": "Tembusan",
            "keterangan": "Ket",
            "berkas": "Berkas (PDF)",
        }
        widgets = {
            "sub_kode": forms.TextInput(attrs={"inputmode": "numeric", "maxlength": 6, "placeholder": "0106"}),
            "kode_asal": forms.TextInput(attrs={"maxlength": 20, "placeholder": "DK", "autocapitalize": "off"}),
            "nomor_urut": forms.TextInput(attrs={"inputmode": "numeric", "maxlength": 10, "placeholder": "1015"}),
            "isi_ringkas": forms.Textarea(attrs={"rows": 3, "placeholder": "Pelaksanaan Proses Kurasi ..."}),
            "dari": forms.Textarea(attrs={"rows": 2, "placeholder": "Direktorat Jenderal Bina Konstruksi"}),
            "kepada": forms.Textarea(attrs={"rows": 2}),
            "tembusan": forms.Textarea(attrs={"rows": 2}),
            "keterangan": forms.Textarea(attrs={"rows": 2}),
            "berkas": forms.FileInput(attrs={"accept": "application/pdf", "class": FILE_INPUT}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for nama in ("tanggal_surat", "tanggal_penerimaan"):
            self.fields[nama].widget = forms.DateTimeInput(
                attrs={"type": "datetime-local", "step": 1}, format=self.FORMAT_TGL)
            self.fields[nama].input_formats = [self.FORMAT_TGL, "%Y-%m-%dT%H:%M"]
        for nama, f in self.fields.items():
            if nama != "berkas":
                extra = f.widget.attrs.get("class", "")
                f.widget.attrs["class"] = f"{INPUT} {extra}".strip()
        self.fields["kategori"].empty_label = "Pilih kategori"
        if not self.instance.pk and not self.is_bound:
            from django.utils import timezone
            sekarang = timezone.localtime().replace(microsecond=0)
            self.initial.setdefault("tanggal_surat", sekarang)
            self.initial.setdefault("tanggal_penerimaan", sekarang)

    def clean_kode_asal(self):
        return self.cleaned_data["kode_asal"].strip()

    def clean_nomor_urut(self):
        return self.cleaned_data["nomor_urut"].strip()

    def clean_berkas(self):
        f = self.cleaned_data.get("berkas")
        if isinstance(f, UploadedFile):
            if f.size > settings.MAX_UPLOAD_MB * 1024 * 1024:
                raise forms.ValidationError(f"Ukuran file maksimal {settings.MAX_UPLOAD_MB} MB.")
            kepala = f.read(5)
            f.seek(0)
            if kepala != b"%PDF-":
                raise forms.ValidationError("File harus berupa PDF yang valid.")
        return f

    def clean(self):
        data = super().clean()
        kunci_r2 = self.data.get("berkas_kunci", "").strip()
        if kunci_r2:
            try:
                cek_berkas_r2(kunci_r2, "surat_masuk")
                data["berkas"] = kunci_r2
            except forms.ValidationError as e:
                self.add_error("berkas", e)
        return data


class ImportExcelForm(forms.Form):
    file = forms.FileField(
        label="File Excel (.xlsx)",
        widget=forms.FileInput(attrs={"accept": ".xlsx", "class": FILE_INPUT}),
    )

    def clean_file(self):
        f = self.cleaned_data["file"]
        if not f.name.lower().endswith(".xlsx"):
            raise forms.ValidationError("File harus berformat .xlsx.")
        if f.size > settings.MAX_UPLOAD_MB * 1024 * 1024:
            raise forms.ValidationError(f"Ukuran file maksimal {settings.MAX_UPLOAD_MB} MB.")
        kepala = f.read(4)
        f.seek(0)
        if kepala != b"PK\x03\x04":
            raise forms.ValidationError("File bukan Excel (.xlsx) yang valid.")
        return f