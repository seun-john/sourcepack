"""Evidence freshness: which sources are due for another look?

Age is checked against the review interval you set. "Due" means "check it again", not
"it is wrong". Nothing here fetches a source or schedules a reminder.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from .core import InputError, coverage, finding, report, require


def _date(value: Any, field: str) -> date:
    """An ISO date, or the date part of an ISO timestamp such as 2026-11-01T09:30:00."""
    text = str(value).strip()
    try:
        if len(text) > 10 and text[10] in "Tt ":
            text = text.replace("Z", "+00:00").replace("z", "+00:00")
            return datetime.fromisoformat(text).date()
        return date.fromisoformat(text)
    except ValueError:
        raise InputError(f"{field} must be an ISO date (YYYY-MM-DD), got {value!r}") from None


def _ids(value: Any, field: str) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise InputError(f"{field} must be an array of ids")
    return value


def fresh(data: dict[str, Any], today: date | None = None) -> dict[str, Any]:
    as_of = _date(data["as_of"], "as_of") if "as_of" in data else (today or date.today())
    sources = require(data, "sources", list)
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    undecided = {
        "no_check_date_or_interval": 0,
        "check_date_after_assessment_date": 0,
        "invalid_check_date": 0,
    }
    for source in sources:
        ident = require(source, "id", str)
        if not ident or ident in seen:
            raise InputError("Source ids must be non-empty and unique")
        seen.add(ident)
        claims = _ids(source.get("claim_ids", []), "claim_ids")
        checked, interval = source.get("checked_at"), source.get("review_after_days")
        if not checked or interval is None:
            undecided["no_check_date_or_interval"] += 1
            out.append(
                finding(
                    "NEEDS_REVIEW",
                    "The check date or review interval is missing.",
                    source=ident,
                    affected_claims=claims,
                )
            )
            continue
        if type(interval) is not int or interval < 0:
            raise InputError(f"{ident}: review_after_days must be a non-negative integer")
        try:
            checked_on = _date(checked, "checked_at")
        except InputError as exc:
            # One bad date should not hide the rest of the report.
            undecided["invalid_check_date"] += 1
            out.append(
                finding(
                    "INVALID_DATE",
                    str(exc),
                    source=ident,
                    checked_at=checked,
                    affected_claims=claims,
                )
            )
            continue
        age = (as_of - checked_on).days
        if age < 0:
            undecided["check_date_after_assessment_date"] += 1
            out.append(
                finding(
                    "INVALID_DATE", "The check date is after the assessment date.", source=ident
                )
            )
            continue
        due = age >= interval
        out.append(
            finding(
                "REVIEW_DUE" if due else "WITHIN_REVIEW_WINDOW",
                "Check this source again." if due else "Still inside the review interval.",
                source=ident,
                checked_at=checked_on.isoformat(),
                age_days=age,
                review_after_days=interval,
                next_review=(checked_on + timedelta(days=interval)).isoformat(),
                affected_claims=claims,
            )
        )
        before, current = source.get("previous_fingerprint"), source.get("current_fingerprint")
        if before is not None and current is not None and before != current:
            out.append(
                finding(
                    "SOURCE_CHANGED",
                    "The source's fingerprint changed; the claims that rely on it need review.",
                    source=ident,
                    affected_claims=claims,
                )
            )
    if not sources:
        out.append(finding("NEEDS_REVIEW", "No evidence sources were supplied."))
    return report(
        "SourcePack Freshness",
        out,
        coverage=coverage(
            "sources",
            len(sources),
            len(sources) - sum(undecided.values()),
            undecided,
            notes=[
                "a source is judged only on the dates you supplied; whether its content "
                "is still correct is not checked"
            ],
        ),
        as_of=as_of.isoformat(),
        scope="your review policy applied to dates you supply; no live retrieval or reminders",
    )
