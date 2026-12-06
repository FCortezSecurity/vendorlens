"""Review rules taken from the program policy (docs/program-overview.md, section 5).

Keeping them in one place means the questionnaire scoring and the review
tracker always agree about who must answer what, and how long an answer stays valid.
"""

# What each tier must complete, and how often.
#   level "full"  = all 25 questions
#   level "short" = the 9 core questions
#   level "none"  = no questionnaire (a basic information check at renewal)
REVIEW_POLICY = {
    "Critical": {"level": "full", "interval_days": 365},
    "High": {"level": "full", "interval_days": 365},
    "Medium": {"level": "short", "interval_days": 730},
    "Low": {"level": "none", "interval_days": 1095},
}

DUE_SOON_DAYS = 60          # a review due within this many days is flagged "due soon"
RESPONSE_WAIT_DAYS = 30     # how long we wait for a vendor to reply before chasing
RENEWAL_WARNING_DAYS = 90   # flag contracts that renew within this many days


def _policy(tier: str) -> dict:
    try:
        return REVIEW_POLICY[tier]
    except KeyError:
        raise ValueError(f"Unknown tier {tier!r}. Expected one of {sorted(REVIEW_POLICY)}") from None


def required_level(tier: str) -> str:
    """"full", "short", or "none": how much of the questionnaire this tier must complete."""
    return _policy(tier)["level"]


def review_interval_days(tier: str) -> int:
    """How many days a completed review stays valid for this tier."""
    return _policy(tier)["interval_days"]
