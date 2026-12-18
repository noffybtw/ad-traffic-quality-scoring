from __future__ import annotations

import ipaddress
import json
import re

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from tests.helpers import TEST_SALT, click, client_for
from traffic_quality import cli
from traffic_quality.app import create_app
from traffic_quality.privacy import MissingSalt, mask_ip, salt_from_env


def test_ipv4_is_reduced_to_its_24_and_ipv6_to_its_48():
    assert mask_ip("192.0.2.77", TEST_SALT).prefix == "192.0.2.0/24"
    assert mask_ip("2001:db8:12:34::5", TEST_SALT).prefix == "2001:db8:12::/48"
    assert mask_ip("203.0.113.9", TEST_SALT).hosting is True
    assert mask_ip("198.51.100.9", TEST_SALT).hosting is False


def test_the_hash_is_salted_and_does_not_depend_on_the_notation():
    a = mask_ip("2001:db8:12:34::5", TEST_SALT).ip_hash
    b = mask_ip("2001:0db8:0012:0034:0000:0000:0000:0005", TEST_SALT).ip_hash
    c = mask_ip("2001:db8:12:34::5", b"another-test-salt-0000").ip_hash
    assert a == b != c and len(a) == 64


@pytest.mark.parametrize(
    ("written", "plain"),
    [
        ("::ffff:192.0.2.7", "192.0.2.7"),
        ("::FFFF:c000:207", "192.0.2.7"),
        ("0:0:0:0:0:ffff:203.0.113.5", "203.0.113.5"),
        ("fe80::1%eth0", "fe80::1"),
        ("2001:db8:12:34::5%7", "2001:db8:12:34::5"),
    ],
    ids=["mapped-dotted", "mapped-hex", "mapped-hosting", "zone-name", "zone-number"],
)
def test_a_mapped_or_zoned_address_is_the_same_address(written, plain):
    a, b = mask_ip(written, TEST_SALT), mask_ip(plain, TEST_SALT)
    assert (a.prefix, a.ip_hash, a.version, a.hosting) == (
        b.prefix,
        b.ip_hash,
        b.version,
        b.hosting,
    )
    assert "%" not in a.prefix


def test_a_mapped_ipv4_address_gets_its_24_and_the_hosting_check():
    assert mask_ip("::ffff:192.0.2.7", TEST_SALT).prefix == "192.0.2.0/24"
    assert mask_ip("::ffff:203.0.113.5", TEST_SALT).hosting is True


def test_an_unknown_field_named_by_an_address_is_rejected_without_the_name():
    from traffic_quality.schema import parse_event

    raw = click(1, 0)
    raw["192.0.2.55"] = 1
    ev, reasons = parse_event(raw)
    assert ev is None and reasons == ["event: unknown field"]


def test_the_salt_comes_from_the_environment_and_must_be_long_enough():
    with pytest.raises(MissingSalt):
        salt_from_env({})
    with pytest.raises(MissingSalt):
        salt_from_env({"ATQ_SALT": "short"})
    assert salt_from_env({"ATQ_SALT": "x" * 16}) == b"x" * 16


def test_the_cli_refuses_to_score_without_a_salt(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("ATQ_SALT", raising=False)
    f = tmp_path / "e.jsonl"
    f.write_text(json.dumps(click(1, 0)) + "\n")
    assert cli.main(["score", str(f), "--out", str(tmp_path / "out")]) == 2
    err = capsys.readouterr().err.strip().splitlines()
    assert len(err) == 1 and "ATQ_SALT" in err[0]
    assert not (tmp_path / "out").exists()


def _host(ip) -> bool:
    """A host address, not the network address its own prefix is written with."""
    bits = 8 if ip.version == 4 else 80
    return int(ip) & ((1 << bits) - 1) != 0


V4 = st.one_of(
    st.ip_addresses(v=4, network="192.0.2.0/24"),
    st.ip_addresses(v=4, network="198.51.100.0/24"),
    st.ip_addresses(v=4, network="203.0.113.0/24"),
).filter(_host)
# an IP as written in a log: plain IPv4, IPv6, or IPv4 written as IPv4-mapped IPv6 (dual stack)
IPS = st.one_of(
    V4.map(str),
    st.ip_addresses(v=6, network="2001:db8::/32").filter(_host).map(str),
    V4.map(lambda ip: f"::ffff:{ip}"),
)


def _raw_forms(text: str) -> list[re.Pattern]:
    ip = ipaddress.ip_address(text)
    forms = {text, str(ip), ip.exploded}
    if ip.version == 6 and ip.ipv4_mapped:
        forms.add(str(ip.ipv4_mapped))
    out = []
    for f in forms:
        edge = r"\d." if ipaddress.ip_address(f).version == 4 else "0-9a-f:."
        out.append(re.compile(rf"(?<![{edge}]){re.escape(f)}(?![{edge}])", re.I))
    return out


@settings(
    max_examples=25, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(ips=st.lists(IPS, min_size=1, max_size=6, unique=True))
def test_no_raw_ip_reaches_disk_a_log_or_a_response(ips, tmp_path_factory, monkeypatch, capsys):
    monkeypatch.setenv("ATQ_SALT", TEST_SALT.decode())
    events = []
    for i, ip in enumerate(ips):
        events.append(click(3 * i, i, ip=ip))
        events.append(click(3 * i + 1, i, ip=ip, source="S99"))  # rejected, ip still there
        named = click(3 * i + 2, i, ip=ip)
        named["event_id"] = ip  # rejected: an address is not an event id, and is not echoed
        named[ip] = 1  # and an unknown field named by the address
        events.append(named)
    work = tmp_path_factory.mktemp("privacy")
    src = work / "events.jsonl"
    src.write_text("".join(json.dumps(e) + "\n" for e in events))
    out = work / "out"
    assert cli.main(["score", str(src), "--out", str(out)]) == 0
    assert cli.main(["report", "--scored", str(out), "--out", str(work / "report")]) == 0
    texts = [p.read_text() for p in [*out.iterdir(), *(work / "report").iterdir()]]
    captured = capsys.readouterr()
    texts += [captured.out, captured.err]
    client = client_for(create_app(TEST_SALT))
    texts.append(client.post("/score", json={"events": events}).text)
    texts.append(client.get("/sources").text)
    for ip in ips:
        for rx in _raw_forms(ip):
            assert not any(rx.search(t) for t in texts), "a raw IP reached an output"
