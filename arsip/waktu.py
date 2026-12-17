"""Helper tanggal yang dipakai model, view, dan export."""
from datetime import date


def bulan_berikut(d):
    """Tanggal 1 pada bulan setelah d."""
    return date(d.year + (d.month == 12), d.month % 12 + 1, 1)
