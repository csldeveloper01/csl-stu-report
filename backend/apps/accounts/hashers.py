from django.contrib.auth.hashers import Argon2PasswordHasher


class TunedArgon2PasswordHasher(Argon2PasswordHasher):
    """OWASP ASVS Argon2id parameters tuned to avoid 512MB container OOM and worker timeouts."""

    time_cost = 2
    memory_cost = 19456  # 19 MiB
    parallelism = 1
