"""Catat login berhasil/gagal ke AuditLog."""
from django.contrib.auth.signals import user_logged_in, user_login_failed
from django.dispatch import receiver

from arsip.audit import catat


@receiver(user_logged_in)
def _login_sukses(sender, request, user, **kwargs):
    catat(request, "login", user=user)


@receiver(user_login_failed)
def _login_gagal(sender, credentials, request, **kwargs):
    if request is not None:
        username = credentials.get("username", "")
        catat(request, "login_gagal", keterangan=f"username: {username}")