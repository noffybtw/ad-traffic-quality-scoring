"""The traffic sources the scorer knows, and the hosting fixture.

Every network name is invented for this repo: the word "Network" followed by a plant name. The
hosting list is a FIXTURE: it marks parts of the documentation ranges (RFC 5737, RFC 3849) as
"hosting" so the synthetic data has a datacenter pattern; a real deployment loads a real list.
"""

from __future__ import annotations

import ipaddress

SOURCES: dict[str, str] = {
    "S01": "Network Alder",
    "S02": "Network Birch",
    "S03": "Network Cedar",
    "S04": "Network Burdock",
    "S05": "Network Tansy",
    "S06": "Network Larch",
    "S07": "Network Rowan",
    "S08": "Network Sorrel",
    "S09": "Network Teasel",
    "S10": "Network Yarrow",
}

# Fixture, not real data: documentation ranges labelled "hosting" for the synthetic patterns.
HOSTING_RANGES = tuple(ipaddress.ip_network(n) for n in ("203.0.113.0/24", "2001:db8:fe00::/40"))

# The only ranges the synthetic data and the tests use.
DOCUMENTATION_RANGES = tuple(
    ipaddress.ip_network(n)
    for n in ("192.0.2.0/24", "198.51.100.0/24", "203.0.113.0/24", "2001:db8::/32")
)


def is_hosting(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return any(ip.version == net.version and ip in net for net in HOSTING_RANGES)
