import smtplib
import socket

from django.conf import settings


def _classify_socket_error(exc: Exception) -> str:
    if isinstance(exc, (socket.timeout, TimeoutError)):
        return "timeout"
    if isinstance(exc, smtplib.SMTPAuthenticationError):
        return "auth_failed"
    if isinstance(exc, (smtplib.SMTPException,)):
        return "tls_or_smtp_error"
    err_no = getattr(exc, "errno", None)
    if err_no in (101, 113, 10051, 10065):
        return "network_unreachable"
    if err_no in (111, 10061) or isinstance(exc, ConnectionRefusedError):
        return "connection_refused"
    return "error"


def diagnose_email_configuration(*, live_probe: bool = False) -> dict:
    """Return safe, non-secret runtime email diagnostics and optional SMTP handshake probe."""
    backend = getattr(settings, "EMAIL_BACKEND", "")
    provider = getattr(settings, "EMAIL_PROVIDER", "django")
    host = getattr(settings, "EMAIL_HOST", "")
    port = getattr(settings, "EMAIL_PORT", 587)
    use_tls = getattr(settings, "EMAIL_USE_TLS", True)
    use_ssl = getattr(settings, "EMAIL_USE_SSL", False)
    force_ipv4 = getattr(settings, "EMAIL_FORCE_IPV4", True)
    timeout = getattr(settings, "EMAIL_TIMEOUT", 10)
    from_email = getattr(settings, "DEFAULT_FROM_EMAIL", "")
    user_set = bool(getattr(settings, "EMAIL_HOST_USER", ""))
    pass_set = bool(getattr(settings, "EMAIL_HOST_PASSWORD", ""))
    api_key_set = bool(getattr(settings, "EMAIL_API_KEY", ""))

    misconfigurations = []
    if not settings.DEBUG and not getattr(settings, "RUNNING_TESTS", False):
        if provider == "django" and backend.endswith("console.EmailBackend"):
            misconfigurations.append(
                "EMAIL_BACKEND defaults to console.EmailBackend in production (DEBUG=False); no real emails can leave the server."
            )
    if provider == "django" and backend.endswith("EmailBackend") and "smtp" in backend.lower():
        if not host:
            misconfigurations.append("EMAIL_HOST is empty.")
        if use_tls and use_ssl:
            misconfigurations.append("EMAIL_USE_TLS and EMAIL_USE_SSL cannot both be True.")
        if port == 465 and use_tls and not use_ssl:
            misconfigurations.append("Port 465 typically requires EMAIL_USE_SSL=True with EMAIL_USE_TLS=False.")
    elif provider in ("resend", "brevo") and not api_key_set:
        misconfigurations.append(f"EMAIL_PROVIDER={provider} requires EMAIL_API_KEY to be set.")

    report = {
        "email_provider": provider,
        "email_backend": backend,
        "debug_mode": bool(settings.DEBUG),
        "host_configured": bool(host),
        "port": port,
        "use_tls": bool(use_tls),
        "use_ssl": bool(use_ssl),
        "force_ipv4": bool(force_ipv4),
        "timeout_seconds": timeout,
        "from_email": from_email,
        "credentials_configured": {
            "username": user_set,
            "password": pass_set,
            "api_key": api_key_set,
        },
        "misconfigurations": misconfigurations,
        "probe": None,
    }

    if not live_probe or provider != "django" or "smtp" not in backend.lower() or not host:
        return report

    probe = {
        "dns_ipv4_available": False,
        "dns_ipv6_available": False,
        "tcp_connect": "not_run",
        "tls_handshake": "not_run",
        "smtp_auth": "not_run",
        "failure_category": None,
        "error": None,
    }
    try:
        try:
            v4 = socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM)
            probe["dns_ipv4_available"] = bool(v4)
        except OSError:
            probe["dns_ipv4_available"] = False
        try:
            v6 = socket.getaddrinfo(host, port, socket.AF_INET6, socket.SOCK_STREAM)
            probe["dns_ipv6_available"] = bool(v6)
        except OSError:
            probe["dns_ipv6_available"] = False

        from config.email_backend import IPv4PreferredSMTP, IPv4PreferredSMTPSSL

        client_cls = IPv4PreferredSMTPSSL if use_ssl else IPv4PreferredSMTP
        client = client_cls(host, port, timeout=timeout)
        try:
            probe["tcp_connect"] = "ok"
            client.ehlo()
            if not use_ssl and use_tls:
                client.starttls()
                client.ehlo()
                probe["tls_handshake"] = "ok"
            elif use_ssl:
                probe["tls_handshake"] = "ok_ssl"
            else:
                probe["tls_handshake"] = "skipped"

            if user_set and pass_set:
                client.login(settings.EMAIL_HOST_USER, settings.EMAIL_HOST_PASSWORD)
                probe["smtp_auth"] = "ok"
            else:
                probe["smtp_auth"] = "skipped_no_credentials"
        finally:
            try:
                client.quit()
            except Exception:
                pass
    except Exception as exc:
        probe["failure_category"] = _classify_socket_error(exc)
        probe["error"] = f"{type(exc).__name__}: {str(exc)[:180]}"

    report["probe"] = probe
    return report
