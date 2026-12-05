"""DMARC check.

DMARC is a DNS record, published at _dmarc.<domain>, that sits on top of SPF
and DKIM. It tells receiving mail servers what to do with email that claims to
come from the domain but fails the checks:

  p=none        do nothing, just report (monitoring only)
  p=quarantine  send it to spam
  p=reject      refuse it

SPF alone does not stop the kind of spoofing that fools people, because the
address a person sees is not the one SPF checks. DMARC closes that gap, and
p=reject is what actually stops a spoofed email from reaching an inbox. It is
the most important single control for wire-fraud risk.

check_dmarc() tests six rules and returns one Finding per rule:

  DMARC-001  A DMARC record is published
  DMARC-002  Only one DMARC record exists
  DMARC-003  The policy is enforcing (quarantine or reject), not just monitoring
  DMARC-004  The policy applies to 100% of mail (pct)
  DMARC-005  Reports are requested (rua), so the domain owner can see abuse
  DMARC-006  Subdomains are not left with a weaker policy than the main domain

Limits (also listed in docs/email-authentication-checks.md):
  - It checks the exact domain given. It does not fall back to a parent domain.
  - It reads the record. It does not test real mail delivery.
"""

import re

from .dns_source import DnsLookupError
from .findings import Finding

_DMARC_START = re.compile(r"^v=DMARC1\s*(;|$)", re.IGNORECASE)

# Higher number = stricter policy.
POLICY_STRENGTH = {"none": 0, "quarantine": 1, "reject": 2}
ENFORCING = ("quarantine", "reject")


def find_dmarc_records(txt_records: list) -> list:
    """From all TXT records at _dmarc.<domain>, keep only the DMARC records."""
    return [r.strip() for r in txt_records if _DMARC_START.match(r.strip())]


def parse_tags(record: str) -> dict:
    """Turn "v=DMARC1; p=reject; pct=100" into {"v": "DMARC1", "p": "reject", "pct": "100"}.

    Tag names are lowercased. If a tag appears twice, the first one wins.
    """
    tags = {}
    for part in record.split(";"):
        part = part.strip()
        if "=" not in part:
            continue
        name, value = part.split("=", 1)
        tags.setdefault(name.strip().lower(), value.strip())
    return tags


def check_dmarc(domain: str, dns) -> list:
    """Run every DMARC rule against a domain and return the findings."""

    def finding(rule, status, severity, title, detail, recommendation=""):
        return Finding(rule, "DMARC", domain, status, severity, title, detail, recommendation)

    name = f"_dmarc.{domain}"
    try:
        records = find_dmarc_records(dns.get_txt(name))
    except DnsLookupError as exc:
        return [finding("DMARC-001", "ERROR", "none", "Could not check DMARC",
                        f"The DNS lookup failed ({exc}), so DMARC status is unknown.",
                        "Run the check again later.")]

    # DMARC-001: is there a record at all?
    if not records:
        return [finding("DMARC-001", "FAIL", "high", "No DMARC record published",
                        f"Nothing is published at {name}. Receivers have no instruction for "
                        "email that fakes this domain, so spoofed messages are delivered normally.",
                        "Publish a DMARC record, starting with p=none and a rua address, "
                        "then move to p=quarantine and p=reject.")]
    results = [finding("DMARC-001", "PASS", "none", "DMARC record published", records[0])]

    # DMARC-002: two records make the whole thing invalid.
    if len(records) > 1:
        results.append(finding("DMARC-002", "FAIL", "medium", "Multiple DMARC records published",
                               f"Found {len(records)} DMARC records. Receivers ignore DMARC when "
                               "more than one is present.",
                               "Keep a single DMARC record."))
        return results
    results.append(finding("DMARC-002", "PASS", "none", "Exactly one DMARC record",
                           "One DMARC record found."))

    tags = parse_tags(records[0])
    policy = tags.get("p", "").lower()

    # DMARC-003: monitoring is not protection.
    if policy in ENFORCING:
        results.append(finding("DMARC-003", "PASS", "none", f"Enforcing policy (p={policy})",
                               "Email that fails DMARC is "
                               + ("rejected." if policy == "reject" else "sent to spam.")))
    elif policy == "none":
        results.append(finding("DMARC-003", "WARN", "medium", "Monitoring only (p=none)",
                               "The domain asks for reports but tells receivers to deliver "
                               "spoofed email anyway, so it gives no protection yet.",
                               "Move to p=quarantine, then p=reject, once the reports look clean."))
    else:
        results.append(finding("DMARC-003", "FAIL", "medium", "Missing or invalid policy",
                               f"The p= tag is missing or has an invalid value ({policy or 'empty'}). "
                               "Receivers will not apply the record.",
                               "Set p=none, p=quarantine, or p=reject."))

    enforcing = policy in ENFORCING

    # DMARC-004: pct below 100 means only a share of failing mail is handled.
    if enforcing:
        raw_pct = tags.get("pct", "100")
        try:
            pct = int(raw_pct)
        except ValueError:
            results.append(finding("DMARC-004", "WARN", "low", "Invalid pct value",
                                   f"pct={raw_pct!r} is not a number.",
                                   "Set pct to a whole number from 0 to 100, or remove it."))
        else:
            if pct < 100:
                results.append(finding("DMARC-004", "WARN", "low", f"Policy applies to only {pct}% of mail",
                                       f"Only {pct}% of failing messages are handled. The rest is "
                                       "delivered normally.",
                                       "Raise pct to 100 once the rollout is stable."))
            else:
                results.append(finding("DMARC-004", "PASS", "none", "Policy applies to all mail",
                                       "pct is 100 or not set (the default is 100)."))

    # DMARC-005: without rua, the domain owner is blind to abuse.
    rua = tags.get("rua", "")
    if any(uri.strip().lower().startswith("mailto:") for uri in rua.split(",")):
        results.append(finding("DMARC-005", "PASS", "none", "Aggregate reports requested",
                               f"Reports go to {rua}."))
    else:
        results.append(finding("DMARC-005", "WARN", "low", "No reporting address (rua)",
                               "The domain owner does not receive reports, so spoofing attempts "
                               "against this domain go unseen.",
                               "Add rua=mailto:<address> to the record."))

    # DMARC-006: attackers can spoof a subdomain if it has a weaker policy.
    if enforcing:
        subdomain_policy = tags.get("sp", "").lower()
        if subdomain_policy and POLICY_STRENGTH.get(subdomain_policy, 0) < POLICY_STRENGTH[policy]:
            results.append(finding("DMARC-006", "WARN", "low",
                                   f"Subdomains have a weaker policy (sp={subdomain_policy})",
                                   f"The main domain uses p={policy}, but subdomains use "
                                   f"sp={subdomain_policy}, so mail faking a subdomain is treated more leniently.",
                                   f"Set sp={policy}, or remove sp so subdomains inherit p."))
        else:
            results.append(finding("DMARC-006", "PASS", "none", "Subdomains covered",
                                   "Subdomains follow the main policy or one that is just as strict."))

    return results
