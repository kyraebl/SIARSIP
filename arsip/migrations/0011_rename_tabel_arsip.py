from django.db import migrations, models

# (model, nama tabel lama, nama tabel baru)
TABEL = [
    ("arsip", "arsip_arsip", "arsip_aktif"),
    ("arsipinaktif", "arsip_arsipinaktif", "arsip_inaktif"),
]

# (model, tabel baru, kolom index, nama index lama, nama index baru)
# Django menyusun nama index dari nama tabel, jadi ikut berubah saat nama tabel berubah.
INDEX = [
    ("arsip", "arsip_aktif", ["unit_kerja", "tanggal"],
     "arsip_arsip_unit_ke_c3faaa_idx", "arsip_aktif_unit_ke_9a7946_idx"),
    ("arsipinaktif", "arsip_inaktif", ["unit_kerja", "tahun"],
     "arsip_arsip_unit_ke_c975c5_idx", "arsip_inakt_unit_ke_d0a6ce_idx"),
]


def _nama_tabel(schema_editor):
    return set(schema_editor.connection.introspection.table_names())


def ganti_nama_tabel(apps, schema_editor):
    """Ganti nama tabel hanya jika masih bernama lama. Kalau database sudah memakai nama baru
    (mis. sudah diganti manual di Neon), tidak ada yang dilakukan, jadi aman dijalankan di database mana pun."""
    ada = _nama_tabel(schema_editor)
    for model, lama, baru in TABEL:
        if lama in ada and baru not in ada:
            schema_editor.alter_db_table(apps.get_model("arsip", model), lama, baru)


def kembalikan_nama_tabel(apps, schema_editor):
    ada = _nama_tabel(schema_editor)
    for model, lama, baru in TABEL:
        if baru in ada and lama not in ada:
            schema_editor.alter_db_table(apps.get_model("arsip", model), baru, lama)


def _ganti_index(apps, schema_editor, dari, ke):
    conn = schema_editor.connection
    for model, tabel, kolom, lama, baru in INDEX:
        asal, tujuan = (lama, baru) if dari == "lama" else (baru, lama)
        with conn.cursor() as cur:
            ada = conn.introspection.get_constraints(cur, tabel)
        if asal in ada and tujuan not in ada:
            m = apps.get_model("arsip", model)
            schema_editor.rename_index(m, models.Index(fields=kolom, name=asal),
                                       models.Index(fields=kolom, name=tujuan))


def ganti_nama_index(apps, schema_editor):
    _ganti_index(apps, schema_editor, "lama", "baru")


def kembalikan_nama_index(apps, schema_editor):
    _ganti_index(apps, schema_editor, "baru", "lama")


class Migration(migrations.Migration):

    dependencies = [
        ("arsip", "0010_suratmasuk"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[migrations.RunPython(ganti_nama_tabel, kembalikan_nama_tabel)],
            state_operations=[
                migrations.AlterModelTable(name="arsip", table="arsip_aktif"),
                migrations.AlterModelTable(name="arsipinaktif", table="arsip_inaktif"),
            ],
        ),
        migrations.SeparateDatabaseAndState(
            database_operations=[migrations.RunPython(ganti_nama_index, kembalikan_nama_index)],
            state_operations=[
                migrations.RenameIndex(model_name="arsip", new_name="arsip_aktif_unit_ke_9a7946_idx",
                                       old_name="arsip_arsip_unit_ke_c3faaa_idx"),
                migrations.RenameIndex(model_name="arsipinaktif", new_name="arsip_inakt_unit_ke_d0a6ce_idx",
                                       old_name="arsip_arsip_unit_ke_c975c5_idx"),
            ],
        ),
    ]