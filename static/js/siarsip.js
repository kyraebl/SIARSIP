/* Komponen Alpine untuk modal form dan upload berkas. */

function pengunggah(jenis) {
  return {
    mengunggah: false,
    status: '',
    galat: '',
    hapusBerkas: false,
    adaFile: false,
    init() { this.hapusBerkas = this.$root.dataset.hapus === '1'; },
    kosongkanFile() {
      const input = this.$refs.form.querySelector('input[type=file][name=berkas]');
      if (input) input.value = '';
      this.adaFile = false;
      this.galat = '';
    },
    async unggah(e) {
      const root = this.$root;
      const r2 = root.dataset.r2 === '1';
      const f = this.$refs.form;
      const input = f.querySelector('input[type=file][name=berkas]');
      let file = input && input.files[0];
      if (!file) return;                                  // tidak ada file baru: simpan biasa
      const maxBytes = (parseFloat(root.dataset.maxMb) || 10) * 1024 * 1024;
      if (!r2 && file.size <= maxBytes) return;           // local + file kecil: upload biasa
      e.preventDefault();
      this.galat = '';
      this.mengunggah = true;
      try {
        if (file.size > maxBytes) {
          throw new Error('File terlalu besar (maksimal ' + Math.round(maxBytes / 1048576) + ' MB).');
        }
        this.status = 'Mengunggah berkas…';
        const fd = new FormData();
        fd.append('jenis', jenis);
        fd.append('nama', file.name);
        fd.append('ukuran', file.size);
        const kat = f.querySelector('[name=kategori]');
        const unit = f.querySelector('[name=unit]');
        if (kat) fd.append('kategori', kat.value);
        if (unit) fd.append('unit', unit.value);
        if (root.dataset.obj) fd.append('arsip', root.dataset.obj);
        const token = f.querySelector('[name=csrfmiddlewaretoken]').value;
        const r = await fetch(root.dataset.presign, { method: 'POST', body: fd, headers: { 'X-CSRFToken': token } });
        const j = await r.json();
        if (!r.ok) throw new Error(j.error || 'Gagal menyiapkan upload.');
        const put = await fetch(j.url, { method: 'PUT', headers: { 'Content-Type': 'application/pdf' }, body: file });
        if (!put.ok) throw new Error('Upload ke penyimpanan gagal (' + put.status + ').');
        this.$refs.kunci.value = j.kunci;
        input.value = '';
        this.mengunggah = false;
        e.detail.issueRequest(true);
      } catch (err) {
        this.mengunggah = false;
        this.galat = err.message || 'Upload gagal.';
      }
    },
  };
}

// Perilaku dasar modal form: tutup dan kembalikan fokus ke tombol pembuka.
function modal() {
  return {
    opener: document.activeElement,
    close() { document.getElementById('modal-root').innerHTML = ''; this.opener?.focus(); },
  };
}

function arsipForm() {
  const tujuan = JSON.parse(document.getElementById('tujuan-map').textContent);
  const kategori = JSON.parse(document.getElementById('kategori-map').textContent);
  return {
    ...pengunggah('arsip'),
    preview: '', kode: '', jumlah: '',
    ...modal(),
    update() {
      const d = new FormData(this.$refs.form);
      const t = tujuan[d.get('kode_tujuan')];
      const k = kategori[d.get('kategori')];
      const sub = d.get('sub_kode') || '';
      const bebas = !d.has('kode_tujuan');
      this.kode = k ? (bebas && sub ? k + ' ' + sub : k + sub) : '';
      this.jumlah = d.get('jumlah') ? d.get('jumlah') + ' bks' : '';
      if (bebas) { this.preview = (d.get('perihal') || '').trim(); return; }
      if (!t || !k) { this.preview = ''; return; }
      const nomor = d.get('nomor_surat') || '…';
      const hal = (d.get('perihal') || '…').trim();
      this.preview = `Surat ${t.jabatan} Nomor: ${k}${sub}-${t.kode}/${nomor} Hal ${hal}`;
    }
  };
}

// Perbedaan form surat masuk dan keluar hanya cara merangkai nomor surat.
const RANGKAI_NOMOR = {
  keluar(d, isi, kat) {
    const jenis = { biasa: 'B', terbatas: 'T', rahasia: 'R' }[d.get('sifat')] || '…';
    const tgl = d.get('tanggal_surat') || '';
    const tahun = /^\d{4}/.test(tgl) ? tgl.slice(0, 4) : '…';
    const urut = (d.get('nomor_urut') || '').trim();
    return `${kat}${isi('sub_kode')}/${jenis}/${isi('kode_unit')}/${tahun}/${urut ? urut.padStart(3, '0') : '…'}`;
  },
  masuk(d, isi, kat) {
    const tgl = (d.get('tanggal_surat') || '').replace('T', ' ');
    return `${kat}${isi('sub_kode')}-${isi('kode_asal')}/${isi('nomor_urut')}` + (tgl ? ` - ${tgl}` : '');
  },
};

function suratForm(jenis) {
  const kategori = JSON.parse(document.getElementById('surat-kategori-map').textContent);
  return {
    ...pengunggah(`surat_${jenis}`),
    ...modal(),
    nomor: '',
    update() {
      const d = new FormData(this.$refs.form);
      const isi = (nama) => (d.get(nama) || '').trim() || '…';
      this.nomor = RANGKAI_NOMOR[jenis](d, isi, kategori[d.get('kategori')] || '…');
    },
  };
}
