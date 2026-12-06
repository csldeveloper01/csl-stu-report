import smtplib
import socket

from django.conf import settings
from django.core.mail.backends.smtp import EmailBackend


class IPv4PreferredSMTP(smtplib.SMTP):
    """SMTP client that prefers IPv4 addresses while preserving the original hostname for TLS SNI."""

    def _get_socket(self, host, port, timeout):
        if getattr(settings, "EMAIL_FORCE_IPV4", True):
            try:
                infos = socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM)
                if infos:
                    last_exc = None
                    for family, socktype, proto, _, sockaddr in infos:
                        sock = None
                        try:
                            sock = socket.socket(family, socktype, proto)
                            if timeout is not None and timeout is not socket._GLOBAL_DEFAULT_TIMEOUT:
                                sock.settimeout(timeout)
                            sock.connect(sockaddr)
                            return sock
                        except OSError as exc:
                            last_exc = exc
                            if sock is not None:
                                sock.close()
                    if last_exc is not None:
                        raise last_exc
            except OSError:
                pass
        return super()._get_socket(host, port, timeout)


class IPv4PreferredSMTPSSL(smtplib.SMTP_SSL):
    """SMTP_SSL client that prefers IPv4 addresses while preserving the original hostname for TLS SNI."""

    def _get_socket(self, host, port, timeout):
        if getattr(settings, "EMAIL_FORCE_IPV4", True):
            try:
                infos = socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM)
                if infos:
                    last_exc = None
                    for family, socktype, proto, _, sockaddr in infos:
                        plain_sock = None
                        try:
                            plain_sock = socket.socket(family, socktype, proto)
                            if timeout is not None and timeout is not socket._GLOBAL_DEFAULT_TIMEOUT:
                                plain_sock.settimeout(timeout)
                            plain_sock.connect(sockaddr)
                            return self.context.wrap_socket(plain_sock, server_hostname=host)
                        except OSError as exc:
                            last_exc = exc
                            if plain_sock is not None:
                                plain_sock.close()
                    if last_exc is not None:
                        raise last_exc
            except OSError:
                pass
        return super()._get_socket(host, port, timeout)


class SafeSMTPEmailBackend(EmailBackend):
    """Django SMTP backend enforcing bounded timeout and IPv4-first socket creation."""

    def __init__(self, *args, **kwargs):
        if kwargs.get("timeout") is None:
            kwargs["timeout"] = getattr(settings, "EMAIL_TIMEOUT", 10)
        super().__init__(*args, **kwargs)

    @property
    def connection_class(self):
        return IPv4PreferredSMTPSSL if self.use_ssl else IPv4PreferredSMTP
