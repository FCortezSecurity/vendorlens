"""SPF check.

SPF (Sender Policy Framework) is a DNS record in which a domain lists the mail
servers allowed to send email for it. Receiving mail servers compare the sending
server against that list. Without a good SPF record, anyone can send email that
claims to come from the domain, which is how fake "we changed our bank account"
messages are made.

check_spf() tests six rules and returns one Finding per rule:

  SPF-001  An SPF record is published
  SPF-002  Only one SPF record exists (two records break SPF completely)
  SPF-003  The record ends with a strong default rule (-all)
  SPF-004  The record stays within the 10 DNS-lookup limit
  SPF-005  The record does not use the outdated "ptr" mechanism
  SPF-006  Every include: points at a domain that has an SPF record

Limits of this check (also listed in docs/email-authentication-checks.md):
  - The "mx" and "a" mechanisms can trigger extra hidden lookups that are not
    counted here, so the lookup count is a minimum, not an exact figure.
  - It reads the record. It does not test real mail delivery.
"""

import re
from dataclasses import dataclass, field

from .dns_source import DnsLookupError
from .findings import Finding

MAX_LOOKUPS = 10      # the limit set by the SPF standard (RFC 7208)
MAX_DEPTH = 10        # how many include/redirect levels we follow before giving up

_SPF_START = re.compile(r"^v=spf1(\s|$)", re.IGNORECASE)
_MECHANISM = re.compile(r"^[+\-~?]?([a-z0-9_]+)", re.IGNORECASE)
_ALL_TERM = re.compile(r"^([+\-~?]?)all$")


def find_spf_records(txt_records: list) -> list:
    """From all TXT records at a name, keep only the ones that are SPF records."""
    return [r.strip() for r in txt_records if _SPF_START.match(r.strip())]


def _terms(record: str) -> list:
    """Split an SPF record into its parts, dropping the leading "v=spf1"."""
    return record.split()[1:]


def _mechanism_name(term: str) -> str:
    """The keyword at the start of an SPF term, without any +, -, ~ or ? in front.

    "-all" gives "all", "include:x.com" gives "include", "ip4:1.2.3.4" gives "ip4".
    Returns an empty string if the term does not look like a mechanism.
    """
    match = _MECHANISM.match(term.lower())
    return match.group(1) if match else ""


def _target(term: str) -> str:
    """The domain named by "include:domain" or "redirect=domain"."""
    for separator in (":", "="):
        if separator in term:
            return term.split(separator, 1)[1].strip().lower().rstrip(".")
    return ""


def all_qualifier(record: str, dns, depth: int = 0):
    """Return the symbol in front of "all" ("+", "-", "~", "?"), or None if there is no "all".

    "-all" means reject anything not listed. If the record has no "all" but has
    redirect=other.domain, the other domain's record decides, so we follow it.
    """
    redirect = None
    for term in _terms(record):
        low = term.lower()
        match = _ALL_TERM.match(low)
        if match:
            return match.group(1) or "+"     # plain "all" means "+all"
        if low.startswith("redirect="):
            redirect = _target(low)
    if redirect and depth < 5:
        records = find_spf_records(dns.get_txt(redirect))
        if len(records) == 1:
            return all_qualifier(records[0], dns, depth + 1)
    return None


@dataclass
class LookupCount:
    """Result of counting the DNS lookups an SPF record causes."""
    total: int = 0
    unresolved: list = field(default_factory=list)   # targets we could not read (DNS error)
    broken: list = field(default_factory=list)       # targets with no usable SPF record


def count_lookups(record: str, dns, stack: tuple = (), result: LookupCount = None) -> LookupCount:
    """Count the DNS lookups needed to evaluate an SPF record.

    Mechanisms that cost one lookup: include, a, mx, ptr, exists, redirect.
    Mechanisms that cost none: ip4, ip6, all.
    An include or redirect also costs whatever the record it points to costs,
    so we follow them. `stack` holds the domains on the current path so that a
    loop (A includes B includes A) cannot run forever.
    """
    if result is None:
        result = LookupCount()

    for term in _terms(record):
        low = term.lower()
        kind = _mechanism_name(low)

        if kind in ("a", "mx", "ptr", "exists"):
            result.total += 1
        elif kind in ("include", "redirect"):
            result.total += 1
            target = _target(low)
            if not target or "%" in target or target in stack or len(stack) >= MAX_DEPTH:
                result.unresolved.append(target or term)   # macro, loop, or too deep
                continue
            try:
                records = find_spf_records(dns.get_txt(target))
            except DnsLookupError:
                result.unresolved.append(target)
                continue
            if len(records) != 1:
                result.broken.append(target)               # none, or more than one
                continue
            count_lookups(records[0], dns, stack + (target,), result)
    return result


def check_spf(domain: str, dns) -> list:
    """Run every SPF rule against a domain and return the findings."""

    def finding(rule, status, severity, title, detail, recommendation=""):
        return Finding(rule, "SPF", domain, status, severity, title, detail, recommendation)

    try:
        records = find_spf_records(dns.get_txt(domain))
    except DnsLookupError as exc:
        return [finding("SPF-001", "ERROR", "none", "Could not check SPF",
                        f"The DNS lookup failed ({exc}), so SPF status is unknown.",
                        "Run the check again later.")]

    # SPF-001: is there a record at all?
    if not records:
        return [finding("SPF-001", "FAIL", "high", "No SPF record published",
                        "Nothing tells receiving servers which machines may send email for this "
                        "domain, so anyone can send email that appears to come from it.",
                        "Publish an SPF record. If the domain never sends email, use: v=spf1 -all")]
    results = [finding("SPF-001", "PASS", "none", "SPF record published", records[0])]

    # SPF-002: more than one SPF record makes receivers reject the whole thing.
    if len(records) > 1:
        results.append(finding("SPF-002", "FAIL", "high", "Multiple SPF records published",
                               f"Found {len(records)} SPF records. The standard says receivers must "
                               "treat this as an error, so SPF effectively does not work.",
                               "Merge everything into a single SPF record."))
        return results     # we cannot judge a record when there are several
    results.append(finding("SPF-002", "PASS", "none", "Exactly one SPF record",
                           "One SPF record found."))

    record = records[0]

    # SPF-003: how does the record end?
    try:
        qualifier = all_qualifier(record, dns)
    except DnsLookupError as exc:
        results.append(finding("SPF-003", "ERROR", "none", "Could not read the redirect target",
                               f"The record uses redirect= and the lookup failed ({exc}).",
                               "Run the check again later."))
    else:
        if qualifier == "-":
            results.append(finding("SPF-003", "PASS", "none", "Strong default rule (-all)",
                                   "Mail from servers that are not listed is rejected."))
        elif qualifier == "~":
            results.append(finding("SPF-003", "WARN", "low", "Soft fail default rule (~all)",
                                   "Mail from unlisted servers is accepted but marked suspicious. "
                                   "This is acceptable when DMARC is enforced, but -all is stronger.",
                                   "Change ~all to -all once the sender list is complete."))
        elif qualifier == "?":
            results.append(finding("SPF-003", "FAIL", "medium", "Neutral default rule (?all)",
                                   "The record says it has no opinion about unlisted servers, "
                                   "so it gives no protection against spoofing.",
                                   "Change ?all to -all."))
        elif qualifier == "+":
            results.append(finding("SPF-003", "FAIL", "critical", "Allows every server (+all)",
                                   "The record authorizes the entire internet to send email for "
                                   "this domain. This is worse than having no record.",
                                   "Replace +all with -all immediately."))
        else:
            results.append(finding("SPF-003", "FAIL", "medium", "No default rule",
                                   "The record does not end with an 'all' rule, so unlisted "
                                   "servers are neither accepted nor rejected.",
                                   "End the record with -all."))

    # SPF-004 and SPF-006 both come from walking the include chain once.
    counted = count_lookups(record, dns, stack=(domain.lower(),))

    if counted.total > MAX_LOOKUPS:
        results.append(finding("SPF-004", "FAIL", "medium", "Too many DNS lookups",
                               f"The record needs at least {counted.total} lookups and the limit is "
                               f"{MAX_LOOKUPS}. Receivers treat this as an error, so SPF stops working "
                               "and legitimate mail can be rejected.",
                               "Remove unused includes or replace some with ip4: ranges."))
    elif counted.unresolved and not counted.broken:
        results.append(finding("SPF-004", "WARN", "low", "Lookup count incomplete",
                               f"Counted {counted.total} lookups so far, but could not read: "
                               f"{', '.join(counted.unresolved)}.",
                               "Run the check again later."))
    else:
        results.append(finding("SPF-004", "PASS", "none", "Within the lookup limit",
                               f"Needs at least {counted.total} of {MAX_LOOKUPS} allowed lookups."))

    # SPF-005: the "ptr" mechanism is slow, unreliable, and discouraged by the standard.
    uses_ptr = any(_mechanism_name(term) == "ptr" for term in _terms(record))
    if uses_ptr:
        results.append(finding("SPF-005", "WARN", "low", "Uses the deprecated ptr mechanism",
                               "The standard tells domain owners not to use ptr because it is "
                               "slow and unreliable.",
                               "Replace ptr with explicit ip4: or include: entries."))
    else:
        results.append(finding("SPF-005", "PASS", "none", "No deprecated mechanisms",
                               "The record does not use ptr."))

    # SPF-006: an include that points at nothing breaks SPF, and an abandoned
    # domain can sometimes be registered by an attacker.
    if counted.broken:
        results.append(finding("SPF-006", "FAIL", "medium", "Include points to a domain with no SPF record",
                               f"No usable SPF record at: {', '.join(counted.broken)}. Receivers treat "
                               "this as an error, and an abandoned domain can be taken over by an attacker.",
                               "Remove the broken include, or fix the record it points to."))
    else:
        results.append(finding("SPF-006", "PASS", "none", "All includes resolve",
                               "Every include or redirect points to a domain with an SPF record."))

    return results
