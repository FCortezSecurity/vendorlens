"""Tests for how LiveDnsSource handles DNS answers and errors.

These use a fake resolver, so no real DNS traffic is sent.
"""

from types import SimpleNamespace

import dns.exception
import dns.resolver
import pytest

from src.checks.dns_source import DnsLookupError, LiveDnsSource


class FakeResolver:
    """Stands in for dnspython's resolver. Returns an answer or raises an error."""

    def __init__(self, answer=None, error=None):
        self._answer = answer
        self._error = error

    def resolve(self, name, record_type):
        if self._error:
            raise self._error
        return self._answer


def txt(*chunks: bytes):
    """Build a fake TXT answer made of the given byte chunks."""
    return [SimpleNamespace(strings=chunks)]


def test_long_txt_records_arriving_in_chunks_are_joined():
    source = LiveDnsSource(resolver=FakeResolver(answer=txt(b"v=spf1 ip4:192.0.2.1 ", b"-all")))
    assert source.get_txt("vendor.example") == ["v=spf1 ip4:192.0.2.1 -all"]


@pytest.mark.parametrize("error", [dns.resolver.NXDOMAIN(), dns.resolver.NoAnswer()])
def test_missing_name_or_no_txt_records_is_an_empty_list_not_an_error(error):
    source = LiveDnsSource(resolver=FakeResolver(error=error))
    assert source.get_txt("vendor.example") == []


@pytest.mark.parametrize("error", [dns.exception.Timeout(), dns.resolver.NoNameservers()])
def test_timeouts_and_server_failures_raise_a_lookup_error(error):
    source = LiveDnsSource(resolver=FakeResolver(error=error))
    with pytest.raises(DnsLookupError):
        source.get_txt("vendor.example")


# ---- does the domain exist at all? -------------------------------------

def test_name_exists_is_true_when_the_domain_has_an_address():
    assert LiveDnsSource(resolver=FakeResolver(answer=["192.0.2.1"])).name_exists("vendor.example")


def test_name_exists_is_false_for_a_name_that_does_not_exist():
    source = LiveDnsSource(resolver=FakeResolver(error=dns.resolver.NXDOMAIN()))
    assert source.name_exists("vendor.example") is False


def test_name_exists_is_true_when_the_name_exists_but_has_no_address_record():
    source = LiveDnsSource(resolver=FakeResolver(error=dns.resolver.NoAnswer()))
    assert source.name_exists("vendor.example") is True


def test_name_exists_raises_on_timeout_instead_of_guessing():
    source = LiveDnsSource(resolver=FakeResolver(error=dns.exception.Timeout()))
    with pytest.raises(DnsLookupError):
        source.name_exists("vendor.example")
