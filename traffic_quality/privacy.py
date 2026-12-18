"""IP addresses are reduced at intake: the /24 (IPv4) or /48 (IPv6) prefix plus a salted sha256.

The raw address is used once, here, and never stored, logged or returned. The salt comes from the
environment (ATQ_SALT) in the CLI and the API; tests pass a fixed test salt.
"""

from __future__ import annotations

import hashlib
import ipaddress
import os
from collections.abc import Mapping
from dataclasses import dataclass

from .sources import is_hosting

SALT_ENV = "ATQ_SALT"
MIN_SALT_CHARS = 16


class MissingSalt(RuntimeError):
    """ATQ_SALT is not set or too short."""


def salt_from_env(env: Mapping[str, str] | None = None) -> bytes:
    value = (os.environ if env is None else env).get(SALT_ENV, "")
    if len(value) < MIN_SALT_CHARS:
        raise MissingSalt(
            f"set {SALT_ENV} to a random value of at least {MIN_SALT_CHARS} characters, "
            "for example: export ATQ_SALT=$(python -c "
            "'import secrets; print(secrets.token_hex(16))')"
        )
    return value.encode("utf-8")


@dataclass(frozen=True)
class MaskedIp:
    prefix: str
    ip_hash: str
    version: int
    hosting: bool


def prefix_of(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> str:
    bits = 24 if ip.version == 4 else 48
    return str(ipaddress.ip_network(f"{ip}/{bits}", strict=False))


def mask_ip(text: str, salt: bytes) -> MaskedIp:
    """ValueError when text is not an IP address.

    An IPv4-mapped IPv6 address (`::ffff:192.0.2.7`, as dual-stack servers log IPv4 clients) is
    the IPv4 address, and an IPv6 zone id (`fe80::1%eth0`) is dropped, so prefix, hash and the
    hosting check do not depend on how the address is written.
    """
    ip = ipaddress.ip_address(text)
    if ip.version == 6:
        ip = ip.ipv4_mapped or ipaddress.IPv6Address(ip.packed)
    digest = hashlib.sha256(salt + b"|" + ip.packed).hexdigest()
    return MaskedIp(prefix_of(ip), digest, ip.version, is_hosting(ip))
