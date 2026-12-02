"""Pencatat jejak aktivitas (AuditLog). Dipakai dari views dan signals login."""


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