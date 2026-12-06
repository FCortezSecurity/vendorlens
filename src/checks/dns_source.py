"""Where DNS answers come from.

The checks never talk to the internet directly. They ask a "DNS source" for the
TXT records of a name, and the source decides where the answer comes from:

  SimulatedDnsSource  reads answers from a JSON file or a Python dictionary.
                      Used for the demo and for every test, so results are the
                      same every time and nothing touches the network.

  LiveDnsSource       asks real DNS servers using dnspython. Used only when
                      you run the runner with --live. It performs ordinary
                      public TXT lookups, the same kind any mail server makes.

Both sources have one method, get_txt(name), which returns a list of strings.
If the name has no TXT records the list is empty. If DNS itself fails (timeout,
server error) the source raises DnsLookupError so the check can report "could
not check" instead of wrongly reporting "no record".
"""

import json
from pathlib import Path


class DnsLookupError(Exception):
    """DNS failed in a way that means we cannot tell whether a record exists."""


def _clean(name: str) -> str:
    """Lowercase a DNS name and remove a trailing dot, so names compare reliably."""
    return name.strip().lower().rstrip(".")


class SimulatedDnsSource:
    """DNS answers from a dictionary like {"name": ["TXT record", ...]}."""

    def __init__(self, records: dict):
        self._records = {_clean(name): list(values) for name, values in records.items()}

    @classmethod
    def from_file(cls, path) -> "SimulatedDnsSource":
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        # Keys starting with "_comment" are notes for humans, not DNS names.
        return cls({k: v for k, v in data.items() if not k.startswith("_comment")})

    def get_txt(self, name: str) -> list:
        return list(self._records.get(_clean(name), []))

    def records(self) -> dict:
        """A copy of every record, so a scenario can change some and build a new source."""
        return {name: list(values) for name, values in self._records.items()}


class LiveDnsSource:
    """DNS answers from real DNS servers (TXT lookups only)."""

    def __init__(self, timeout: float = 5.0, resolver=None):
        try:
            import dns.exception
            import dns.resolver
        except ImportError as exc:  # pragma: no cover - only if dnspython is missing
            raise RuntimeError("Live mode needs dnspython: pip install dnspython") from exc

        self._dns = dns
        if resolver is None:
            resolver = dns.resolver.Resolver()
            resolver.timeout = timeout
            resolver.lifetime = timeout
        # Tests pass in a fake resolver here so no real network traffic is needed.
        self._resolver = resolver

    def name_exists(self, name: str) -> bool:
        """Does this domain exist in DNS at all?

        Without this, a mistyped domain, or a network that blocks DNS, would look
        like "no SPF and no DMARC" and produce a false finding.
        """
        dns = self._dns
        try:
            self._resolver.resolve(_clean(name), "A")
        except dns.resolver.NXDOMAIN:
            return False                 # the name itself does not exist
        except dns.resolver.NoAnswer:
            return True                  # it exists, it just has no address record
        except dns.exception.DNSException as exc:
            raise DnsLookupError(f"{type(exc).__name__} while looking up {name}") from exc
        return True

    def get_txt(self, name: str) -> list:
        dns = self._dns
        try:
            answer = self._resolver.resolve(_clean(name), "TXT")
        except (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer):
            # The name does not exist, or exists with no TXT records.
            # That is a real answer, not a failure.
            return []
        except dns.exception.DNSException as exc:
            # Timeout, server failure, and so on. We cannot tell what the truth is.
            raise DnsLookupError(f"{type(exc).__name__} while looking up {name}") from exc

        records = []
        for rdata in answer:
            # A long TXT record arrives split into chunks. Join them back together.
            records.append(b"".join(rdata.strings).decode("utf-8", errors="replace"))
        return records


DEFAULT_SIMULATED_FILE = Path(__file__).resolve().parents[2] / "data" / "simulated_dns.json"
