"""Pencatat jejak aktivitas (AuditLog). Dipakai dari views dan signals login."""
from datetime import timedelta

from django.conf import settings
from django.utils import timezone

_terakhir_bersih = None


def bersihkan_log_lama():
    """Hapus log yang lebih tua dari AUDIT_RETENTION_DAYS (default 90 hari).
    Dijalankan paling sering 1x per hari per proses. Set AUDIT_RETENTION_DAYS = None untuk mematikan."""
    global _terakhir_bersih
    hari = getattr(settings, "AUDIT_RETENTION_DAYS", 90)
    sekarang = timezone.now()
    if not hari or (_terakhir_bersih and sekarang - _terakhir_bersih < timedelta(days=1)):
        return
    _terakhir_bersih = sekarang
    from .models import AuditLog

    AuditLog.objects.filter(waktu__lt=sekarang - timedelta(days=hari)).delete()

def ip_dari(request):
    """IP asli pengguna. Di belakang proxy (mis. Vercel), IP asli ada di X-Forwarded-For."""
    xff = request.META.get("HTTP_X_FORWARDED_FOR")
    if xff:
        return xff.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR")


def catat(request, aksi, objek="", objek_id="", keterangan="", user=None):
    """Simpan satu baris AuditLog. Tidak pernah melempar error ke pemanggil kalau gagal simpan."""
    from .models import AuditLog

    user = user or (request.user if request.user.is_authenticated else None)
    try:
        AuditLog.objects.create(
            user=user,
            username=getattr(user, "username", "") or "",
            aksi=aksi,
            objek=objek,
            objek_id=str(objek_id) if objek_id else "",
            keterangan=keterangan[:255],
            ip=ip_dari(request),
        )
    except Exception:
        pass
    try:
        bersihkan_log_lama()
    except Exception:
        pass