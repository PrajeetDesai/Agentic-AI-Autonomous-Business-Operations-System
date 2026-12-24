"""Deterministic heuristic analysis engine ("Mock AI mode").

Used when no LLM provider is configured, and as a validated fallback when an LLM call
fails. Every function returns the same Pydantic schemas an LLM must produce.
"""
from __future__ import annotations

import calendar
import re
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Iterable, Optional, cast

from app.core.constants import CATEGORY_DEPARTMENT, DEPARTMENT_KEYWORDS
from app.schemas.ai import (
    ActionItem, AgentStepLiteral, Deadline, DocumentAnalysis, DocumentEntities, DocumentTypeLiteral, EmailAnalysis,
    EmailCategoryLiteral, OrchestrationPlan, PriorityLiteral, ReportNarrative, SentimentLiteral,
)

# --------------------------------------------------------------------------- text utilities
GREETING_RE = re.compile(r"^(hi|hello|hey|dear|good (morning|afternoon|evening)|greetings|team)\b[^.!?]{0,40}[,!]?$", re.I)
SIGNOFF_RE = re.compile(r"^(thanks|thank you|many thanks|regards|best|cheers|sincerely|kind regards|warm regards|"
                        r"best regards|br\b|sent from|--)", re.I)
BULLET_RE = re.compile(r"^\s*(?:[-*•▪◦]|\d+[.)]|\[ ?\]|[a-z][.)])\s+")
SECTION_ACTION_RE = re.compile(r"^\s*(action items?|next steps|to-?dos?|tasks|follow[- ]ups?|deliverables|"
                               r"required actions?|open items)\s*:?\s*$", re.I)


def split_sentences(text: str) -> list[str]:
    sentences: list[str] = []
    for line in (text or "").splitlines():
        line = line.strip()
        if not line:
            continue
        if BULLET_RE.match(line):
            sentences.append(line)
            continue
        for part in re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])", line):
            part = part.strip()
            if part:
                sentences.append(part)
    return sentences


def clip(text: str, limit: int) -> str:
    text = re.sub(r"\s+", " ", text or "").strip()
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0]
    return cut.rstrip(",;:-") + "…"


def _contains_any(text: str, keywords: Iterable[str]) -> list[str]:
    found = []
    for kw in keywords:
        pattern = r"(?<![a-z])" + re.escape(kw) + r"(?![a-z])" if kw[0].isalnum() else re.escape(kw)
        if re.search(pattern, text):
            found.append(kw)
    return found


# --------------------------------------------------------------------------- date extraction
MONTHS = {m.lower(): i for i, m in enumerate(calendar.month_abbr) if m}
WEEKDAYS = {d.lower(): i for i, d in enumerate(calendar.day_name)}
MONTH_PATTERN = (r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|"
                 r"sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)")


@dataclass
class DateMatch:
    phrase: str
    value: datetime
    start: int
    end: int


def _eod(dt: datetime) -> datetime:
    return dt.replace(hour=17, minute=0, second=0, microsecond=0)


def _safe_date(year: int, month: int, day: int) -> Optional[datetime]:
    try:
        return datetime(year, month, day, 17, 0)
    except ValueError:
        return None


def _roll_year(dt: datetime, ref: datetime) -> datetime:
    if dt < ref - timedelta(days=60):
        try:
            return dt.replace(year=dt.year + 1)
        except ValueError:
            return dt
    return dt


def _add_business_days(start: datetime, days: int) -> datetime:
    current = start
    added = 0
    while added < days:
        current += timedelta(days=1)
        if current.weekday() < 5:
            added += 1
    return current


def extract_dates(text: str, ref: datetime) -> list[DateMatch]:
    """Find explicit and relative date expressions and resolve them against ``ref``."""
    lower = (text or "").lower()
    matches: list[DateMatch] = []
    taken: list[tuple[int, int]] = []

    def add(start: int, end: int, value: Optional[datetime]) -> None:
        if value is None:
            return
        if any(not (end <= s or start >= e) for s, e in taken):
            return
        taken.append((start, end))
        matches.append(DateMatch(text[start:end], value, start, end))

    for m in re.finditer(r"\b(20\d{2})-(\d{1,2})-(\d{1,2})\b", lower):
        add(m.start(), m.end(), _safe_date(int(m.group(1)), int(m.group(2)), int(m.group(3))))
    for m in re.finditer(r"\b(\d{1,2})[/.](\d{1,2})[/.](20\d{2})\b", lower):
        a, b, year = int(m.group(1)), int(m.group(2)), int(m.group(3))
        day, month = (a, b) if a > 12 else (b, a)
        add(m.start(), m.end(), _safe_date(year, month, day))
    for m in re.finditer(rf"\b{MONTH_PATTERN}\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?(?:,?\s+(20\d{{2}}))?\b", lower):
        month = MONTHS[m.group(1)[:3]]
        year = int(m.group(3)) if m.group(3) else ref.year
        value = _safe_date(year, month, int(m.group(2)))
        add(m.start(), m.end(), _roll_year(value, ref) if value and not m.group(3) else value)
    for m in re.finditer(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?{MONTH_PATTERN}\.?(?:,?\s+(20\d{{2}}))?\b", lower):
        month = MONTHS[m.group(2)[:3]]
        year = int(m.group(3)) if m.group(3) else ref.year
        value = _safe_date(year, month, int(m.group(1)))
        add(m.start(), m.end(), _roll_year(value, ref) if value and not m.group(3) else value)

    relative: list[tuple[str, Any]] = [
        (r"\bday after tomorrow\b", lambda m: _eod(ref + timedelta(days=2))),
        (r"\b(?:today|tonight|end of (?:the )?day|eod|cob|close of business)\b",
         lambda m: _eod(ref) if ref.hour < 17 else ref + timedelta(hours=2)),
        (r"\btomorrow\b", lambda m: _eod(ref + timedelta(days=1))),
        (r"\b(?:end of (?:the )?week|eow|this week)\b",
         lambda m: _eod(ref + timedelta(days=(4 - ref.weekday()) % 7 or (7 if ref.weekday() > 4 else 0)))),
        (r"\bnext week\b", lambda m: _eod(ref + timedelta(days=7))),
        (r"\b(?:end of (?:the )?month|eom|this month)\b",
         lambda m: _eod(ref.replace(day=calendar.monthrange(ref.year, ref.month)[1]))),
        (r"\bnext month\b", lambda m: _eod(ref + timedelta(days=30))),
        (r"\b(?:within|in|next)\s+(\d{1,3})\s+(?:business|working)\s+days?\b",
         lambda m: _eod(_add_business_days(ref, int(m.group(1))))),
        (r"\b(?:within|in|next)\s+(\d{1,3})\s+days?\b", lambda m: _eod(ref + timedelta(days=int(m.group(1))))),
        (r"\b(?:within|in|next)\s+(\d{1,3})\s+hours?\b", lambda m: ref + timedelta(hours=int(m.group(1)))),
        (r"\b(?:within|in|next)\s+(\d{1,2})\s+weeks?\b", lambda m: _eod(ref + timedelta(weeks=int(m.group(1))))),
    ]
    for pattern, resolver in relative:
        for m in re.finditer(pattern, lower):
            add(m.start(), m.end(), resolver(m))

    for m in re.finditer(r"\b(?:(next|this|on|by|before|until|coming)\s+)?(monday|tuesday|wednesday|thursday|friday|"
                         r"saturday|sunday)\b", lower):
        target = WEEKDAYS[m.group(2)]
        delta = (target - ref.weekday()) % 7 or 7
        if m.group(1) == "next" and delta <= 3:
            delta += 7
        add(m.start(), m.end(), _eod(ref + timedelta(days=delta)))

    matches.sort(key=lambda d: d.start)
    return matches


def parse_date_value(value: Any, ref: datetime) -> Optional[datetime]:
    """Parse a single cell / field value into a datetime."""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value
    text = str(value).strip()
    for fmt in ("%Y-%m-%d", "%Y-%m-%d %H:%M:%S", "%d/%m/%Y", "%m/%d/%Y", "%d-%m-%Y", "%b %d %Y", "%B %d %Y",
                "%d %b %Y", "%d %B %Y"):
        try:
            return _eod(datetime.strptime(text, fmt))
        except ValueError:
            continue
    found = extract_dates(text, ref)
    return found[0].value if found else None


DEADLINE_CUES = re.compile(r"\b(by|due|deadline|before|no later than|until|expires?|expiry|submit|deliver|"
                           r"complete|eod|end of|latest|cut-?off|renewal)\b", re.I)


def extract_deadlines(text: str, ref: datetime) -> list[Deadline]:
    deadlines: list[Deadline] = []
    seen: set[str] = set()
    for sentence in split_sentences(text):
        found = extract_dates(sentence, ref)
        if not found:
            continue
        is_deadline = bool(DEADLINE_CUES.search(sentence)) or any(d.value >= ref for d in found)
        if not is_deadline:
            continue
        for match in found:
            key = match.value.strftime("%Y-%m-%d")
            if key in seen:
                continue
            seen.add(key)
            deadlines.append(Deadline(description=clip(BULLET_RE.sub("", sentence), 220), due_date=key))
    return deadlines


# --------------------------------------------------------------------------- action items
STRONG_REQUEST_RE = re.compile(
    r"^(please|kindly|could you|can you|would you|will you|we need|i need|you need|need to|make sure|ensure|"
    r"remember to|don't forget|do not forget|action required|let's|lets|we must|you must|it is required)\b", re.I)
REQUEST_RE = re.compile(r"\b(please|kindly|need(?:s)? to|must|required to|action required|asap|"
                        r"as soon as possible|make sure|let me know)\b", re.I)
IMPERATIVE_VERBS = (
    "review", "prepare", "update", "submit", "schedule", "approve", "confirm", "fix", "resolve", "complete",
    "provide", "share", "investigate", "process", "arrange", "organize", "organise", "book", "sign", "renew",
    "pay", "send", "follow", "draft", "finalize", "finalise", "check", "verify", "contact", "call", "email",
    "coordinate", "set", "create", "upload", "order", "escalate", "reconcile", "audit", "deploy", "restore",
    "reset", "onboard", "hire", "train", "migrate", "assign", "notify", "collect", "file", "issue", "plan",
)
IMPERATIVE_RE = re.compile(r"^(" + "|".join(IMPERATIVE_VERBS) + r")\b", re.I)
TITLE_PREFIX_RE = re.compile(
    r"^(?:(?:could|can|would|will) you(?: please)?|please|kindly|i need you to|we need you to|we need to|"
    r"i need to|you need to|need to|we must|you must|make sure (?:to|that)?|remember to|don't forget to|"
    r"do not forget to|let's|lets|ensure that|ensure|it is required to|action required:?|todo:?|to do:?|"
    r"task:?)\s+", re.I)
URGENT_CUES = re.compile(r"\b(urgent|asap|as soon as possible|immediately|critical|emergency|today|eod|"
                         r"right away|high priority|blocker|outage)\b", re.I)


def make_task_title(sentence: str) -> str:
    s = BULLET_RE.sub("", sentence).strip()
    s = re.sub(r"^(hi|hello|hey|dear)\b[^,]{0,40},\s*", "", s, flags=re.I)
    for _ in range(3):
        new = TITLE_PREFIX_RE.sub("", s)
        if new == s:
            break
        s = new
    s = re.sub(r"^(also|and|then|additionally|finally)\s+", "", s, flags=re.I)
    s = re.sub(r"\s+(please|asap|thanks|thank you)[.!?]*$", "", s, flags=re.I)
    s = s.strip(" .!?;:,-\"'")
    if len(s) > 110:
        s = s[:110].rsplit(" ", 1)[0].rstrip(",;:-")
    return (s[0].upper() + s[1:]) if s else ""


def _is_action_sentence(sentence: str, in_action_section: bool) -> bool:
    plain = BULLET_RE.sub("", sentence).strip()
    if len(plain) < 8 or GREETING_RE.match(plain) or SIGNOFF_RE.match(plain):
        return False
    words = plain.split()
    if len(words) < 3:
        return False
    if in_action_section:
        return True
    if STRONG_REQUEST_RE.match(plain) or IMPERATIVE_RE.match(plain):
        return True
    if REQUEST_RE.search(plain) and not plain.lower().startswith(("if ", "when ", "as ")):
        return True
    return False


def extract_action_items(text: str, ref: datetime, *, default_due: Optional[str] = None,
                         urgent: bool = False, limit: int = 10) -> list[ActionItem]:
    items: list[ActionItem] = []
    seen_titles: set[str] = set()
    in_section = False
    for raw_line in (text or "").splitlines():
        line = raw_line.strip()
        if not line:
            in_section = in_section and False
            continue
        if SECTION_ACTION_RE.match(line):
            in_section = True
            continue
        candidates = [line] if BULLET_RE.match(line) else split_sentences(line)
        for sentence in candidates:
            section_item = in_section and bool(BULLET_RE.match(sentence) or len(sentence.split()) >= 3)
            if not _is_action_sentence(sentence, section_item):
                continue
            title = make_task_title(sentence)
            key = re.sub(r"[^a-z0-9 ]", "", title.lower())
            if len(title) < 6 or key in seen_titles:
                continue
            seen_titles.add(key)
            dates = extract_dates(sentence, ref)
            due = dates[0].value.strftime("%Y-%m-%d") if dates else default_due
            if URGENT_CUES.search(sentence):
                priority = "critical" if urgent else "high"
            else:
                priority = "high" if urgent else "medium"
            items.append(ActionItem(title=title, description=clip(BULLET_RE.sub("", sentence), 500),
                                    due_date=due, priority=priority))
            if len(items) >= limit:
                return items
    return items


# --------------------------------------------------------------------------- classification
CATEGORY_KEYWORDS: dict[str, tuple[float, list[str]]] = {
    "finance": (1.0, ["invoice", "payment", "billing", "refund", "budget", "expense", "reimburse", "purchase order",
                      "quote", "accounts payable", "receipt", "wire", "remittance", "overdue payment", "tax"]),
    "support": (1.0, ["issue", "problem", "not working", "broken", "error", "bug", "outage", "down", "complaint",
                      "unable to", "can't access", "cannot access", "crash", "ticket", "support", "failing", "failed"]),
    "meeting": (1.0, ["meeting", "schedule a call", "calendar", "agenda", "invite", "availability", "reschedule",
                      "sync up", "catch up", "call on", "workshop", "zoom", "teams call"]),
    "sales": (1.0, ["proposal", "deal", "lead", "demo", "renewal", "rfp", "quotation", "prospect", "partnership",
                    "pricing", "purchase", "contract value", "upsell"]),
    "hr": (1.0, ["leave", "vacation", "onboarding", "hiring", "candidate", "interview", "payroll", "benefits",
                 "resignation", "new hire", "training", "performance review", "pto"]),
    "legal": (1.0, ["contract", "agreement", "nda", "compliance", "legal", "terms", "gdpr", "lawsuit", "regulation",
                    "audit", "liability", "clause"]),
    "marketing": (0.9, ["newsletter", "unsubscribe", "promotion", "webinar", "campaign", "special offer", "% off",
                        "limited time", "discount", "subscribe"]),
    "spam": (1.5, ["lottery", "winner", "claim your prize", "bitcoin", "free money", "you have won", "crypto giveaway",
                   "act now", "nigerian prince"]),
    "information": (0.6, ["fyi", "for your information", "announcement", "heads up", "just letting you know",
                          "no action needed", "for reference", "update:"]),
    "request": (0.5, ["please", "could you", "can you", "request", "need", "would you", "kindly", "require"]),
}


def classify_email(subject: str, body: str) -> tuple[str, dict[str, float]]:
    subject_l, body_l = (subject or "").lower(), (body or "").lower()
    scores: dict[str, float] = {}
    for category, (weight, keywords) in CATEGORY_KEYWORDS.items():
        score = 2.0 * len(_contains_any(subject_l, keywords)) + len(_contains_any(body_l, keywords))
        if score:
            scores[category] = round(score * weight, 2)
    if not scores:
        return "other", {}
    best = max(scores, key=lambda c: (scores[c], c != "request"))
    return best, scores


URGENCY_SIGNALS: list[tuple[str, int]] = [
    ("emergency", 30), ("urgent", 25), ("asap", 25), ("as soon as possible", 25), ("immediately", 25),
    ("critical", 25), ("outage", 25), ("production down", 30), ("high priority", 20), ("time-sensitive", 20),
    ("time sensitive", 20), ("action required", 15), ("escalat", 15), ("overdue", 15), ("end of day", 15),
    ("eod", 15), ("right away", 20), ("blocker", 20), ("deadline", 10), ("today", 12), ("tomorrow", 8),
    ("final notice", 25), ("legal action", 25), ("penalty", 15),
]


def score_urgency(subject: str, body: str, deadlines: list[Deadline], ref: datetime) -> tuple[int, list[str]]:
    text = f"{subject}\n{body}".lower()
    score, reasons = 0, []
    for signal, points in URGENCY_SIGNALS:
        if signal in text:
            score += points * (2 if signal in (subject or "").lower() else 1)
            reasons.append(f"mentions '{signal}'")
    soonest = None
    for d in deadlines:
        if d.due_date:
            due = datetime.strptime(d.due_date, "%Y-%m-%d").replace(hour=17)
            soonest = due if soonest is None or due < soonest else soonest
    if soonest is not None:
        hours = (soonest - ref).total_seconds() / 3600
        if hours <= 48:
            score += 25
            reasons.append("deadline within 48 hours")
        elif hours <= 120:
            score += 10
            reasons.append("deadline within 5 days")
    if "!!" in text:
        score += 5
    return max(0, min(100, score)), reasons


POSITIVE_WORDS = ("thank", "great", "appreciate", "happy", "excellent", "pleased", "glad", "wonderful", "love",
                  "fantastic", "congratulations")
NEGATIVE_WORDS = ("unhappy", "disappointed", "frustrated", "angry", "complaint", "unacceptable", "poor", "terrible",
                  "problem", "delay", "issue", "broken", "worst", "cancel", "refund", "failed", "concern")


def detect_sentiment(text: str) -> str:
    lower = (text or "").lower()
    pos = sum(lower.count(w) for w in POSITIVE_WORDS)
    neg = sum(lower.count(w) for w in NEGATIVE_WORDS)
    if neg >= pos + 1:
        return "negative"
    if pos >= neg + 2:
        return "positive"
    return "neutral"


def suggest_department(category: str | None, text: str) -> str:
    lower = (text or "").lower()
    scores = {dept: len(_contains_any(lower, kws)) for dept, kws in DEPARTMENT_KEYWORDS.items()}
    best = max(scores, key=lambda d: scores[d]) if scores else None
    mapped = CATEGORY_DEPARTMENT.get(category or "other")
    if best and scores[best] >= 2 and (mapped is None or scores[best] > scores.get(mapped, 0)):
        return best
    return mapped or (best if best and scores[best] else "Operations")


# --------------------------------------------------------------------------- summarisation
def summarize(text: str, max_sentences: int = 3, limit: int = 420) -> str:
    sentences = [s for s in split_sentences(text)
                 if not GREETING_RE.match(BULLET_RE.sub("", s)) and not SIGNOFF_RE.match(s) and len(s.split()) >= 4]
    if not sentences:
        return clip(text, limit)
    parts = []
    for sentence in sentences[:max_sentences]:
        sentence = BULLET_RE.sub("", sentence).strip()
        parts.append(sentence if sentence[-1:] in ".!?:" else sentence + ".")
    return clip(" ".join(parts), limit)


def _first_name(name: str | None, email: str | None) -> str:
    if name and name.strip():
        return name.strip().split()[0]
    if email:
        return email.split("@")[0].split(".")[0].capitalize()
    return "there"


REPLY_OPENERS = {
    "request": "Thank you for your request regarding \"{subject}\". We have logged it with our operations team",
    "support": "Thank you for reporting this, and we're sorry for the inconvenience. We have opened a support case "
               "for \"{subject}\" and our team is investigating",
    "finance": "Thank you for your message about \"{subject}\". Our finance team has received it and is reviewing "
               "the details",
    "meeting": "Thank you for the meeting request regarding \"{subject}\". We are checking availability and will "
               "confirm a time",
    "sales": "Thank you for your interest and for reaching out about \"{subject}\". Our sales team is preparing "
             "a response",
    "hr": "Thank you for your message regarding \"{subject}\". Our HR team has received it and will follow up",
    "legal": "Thank you for sending \"{subject}\". Our legal team will review the documents",
    "information": "Thank you for the update on \"{subject}\". We have noted the information",
    "other": "Thank you for your email regarding \"{subject}\". We have received it",
}


def draft_reply(category: str, sender_name: str | None, sender_email: str | None, subject: str,
                actions: list[ActionItem], deadlines: list[Deadline], urgent: bool) -> str:
    if category in ("spam", "marketing"):
        return ""
    opener = REPLY_OPENERS.get(category, REPLY_OPENERS["other"]).format(subject=clip(subject, 80))
    lines = [f"Hi {_first_name(sender_name, sender_email)},", ""]
    lines.append(opener + ".")
    if actions:
        lines.append(f"We have created {len(actions)} follow-up item{'s' if len(actions) != 1 else ''} "
                     f"to track this.")
    if deadlines and deadlines[0].due_date:
        due = datetime.strptime(deadlines[0].due_date, "%Y-%m-%d").strftime("%A, %B %d")
        lines.append(f"We have noted the deadline of {due} and will keep you updated on progress.")
    elif urgent:
        lines.append("We understand this is time-sensitive and have prioritized it accordingly.")
    else:
        lines.append("We will get back to you shortly with an update.")
    lines += ["", "Best regards,", "OpsPilot Operations Team"]
    return "\n".join(lines)


def analyze_email(subject: str, body: str, sender_name: str | None, sender_email: str | None,
                  received_at: datetime) -> EmailAnalysis:
    text = f"{subject}\n{body}"
    category, _ = classify_email(subject, body)
    deadlines = extract_deadlines(text, received_at)
    urgency, reasons = score_urgency(subject, body, deadlines, received_at)
    is_urgent = urgency >= 50
    default_due = deadlines[0].due_date if deadlines else None
    actions = [] if category in ("spam", "marketing") else extract_action_items(
        body, received_at, default_due=default_due, urgent=is_urgent)
    requires_action = bool(actions) or category in ("request", "support", "finance", "meeting", "sales", "hr", "legal")
    if category in ("spam", "marketing", "information") and not actions:
        requires_action = False
    if requires_action and not actions:
        who = sender_name or sender_email or "sender"
        actions = [ActionItem(title=clip(f"Respond to {who}: {subject}", 120), description=summarize(body, 2, 300),
                              due_date=default_due, priority="high" if is_urgent else "medium")]
    label = category.replace("_", " ").capitalize()
    summary_body = summarize(body, 2, 360)
    summary = f"{label} from {sender_name or sender_email}: {summary_body}" if summary_body else f"{label}: {subject}"
    return EmailAnalysis(
        category=cast(EmailCategoryLiteral, category),
        is_urgent=is_urgent,
        urgency_score=urgency,
        urgency_reason="; ".join(reasons[:5]) if reasons else "No urgency signals detected",
        summary=summary,
        action_items=actions,
        deadlines=deadlines,
        sentiment=cast(SentimentLiteral, detect_sentiment(text)),
        suggested_department=suggest_department(category, text),
        requires_action=requires_action,
        reply_draft=draft_reply(category, sender_name, sender_email, subject, actions, deadlines, is_urgent),
    )


# --------------------------------------------------------------------------- documents
DOC_TYPE_KEYWORDS: dict[str, list[str]] = {
    "invoice": ["invoice", "amount due", "bill to", "invoice number", "subtotal", "total due", "payment terms",
                "remit to"],
    "contract": ["agreement", "hereinafter", "terms and conditions", "termination", "governing law", "party",
                 "parties", "indemnif", "effective date", "witness whereof"],
    "report": ["report", "executive summary", "findings", "quarter", "kpi", "analysis", "results", "performance",
               "overview", "metrics"],
    "proposal": ["proposal", "scope of work", "deliverables", "timeline", "budget estimate", "pricing", "we propose",
                 "objectives"],
    "policy": ["policy", "procedure", "must adhere", "guidelines", "employees must", "effective immediately",
               "applies to", "violation"],
    "request": ["request", "requisition", "approval needed", "please approve", "requesting", "kindly"],
    "meeting_notes": ["minutes", "attendees", "action items", "agenda", "meeting notes", "next meeting", "discussed"],
}
DOC_TYPE_DEPARTMENT = {"invoice": "Finance", "contract": "Legal", "policy": "Legal", "proposal": "Sales",
                       "report": "Operations", "request": "Operations", "meeting_notes": "Operations"}

AMOUNT_RE = re.compile(r"(?:[$€£₹]\s?\d[\d,]*(?:\.\d{1,2})?(?:\s?(?:k|m|million|thousand))?|"
                       r"\b\d[\d,]*(?:\.\d{1,2})?\s?(?:USD|EUR|GBP|INR|dollars|euros)\b)", re.I)
EMAIL_ADDR_RE = re.compile(r"[\w.+'-]+@[\w-]+\.[\w.-]+")
ORG_RE = re.compile(r"\b((?:[A-Z][A-Za-z&]+\s){0,3}[A-Z][A-Za-z&]+\s(?:Corporation|Technologies|Solutions|Partners|"
                    r"Limited|Company|Group|Corp|Inc|LLC|Ltd|GmbH|PLC|LLP|Co)\b\.?)")
ATTENDEES_RE = re.compile(r"(?:attendees|participants|present|team members)\s*:\s*([^\n]+)", re.I)
PERSON_RE = re.compile(r"(?:(?:Mr|Ms|Mrs|Dr|Prof)\.?\s|(?:Prepared by|Signed by|Contact|Attn|Attention|Owner|"
                       r"Approved by|Requested by|Name)\s*:?\s*)([A-Z][a-z]+(?:\s[A-Z][a-z]+){1,2})")


def _clean_org(name: str) -> str:
    name = name.strip()
    return name if name.endswith(("Inc.", "Co.", "Corp.", "Ltd.")) else name.rstrip(".")


def extract_entities(text: str, ref: datetime) -> DocumentEntities:
    dates = [d.value.strftime("%Y-%m-%d") for d in extract_dates(text, ref)]
    people = [m.group(1) for m in PERSON_RE.finditer(text)]
    for m in ATTENDEES_RE.finditer(text):
        for name in re.split(r",|;|\band\b", m.group(1)):
            name = name.strip(" .")
            if re.fullmatch(r"[A-Z][a-z]+(?:\s[A-Z][a-z'-]+){1,2}", name):
                people.append(name)
    return DocumentEntities(
        people=people,
        organizations=[_clean_org(m.group(1)) for m in ORG_RE.finditer(text)],
        amounts=[m.group(0).strip() for m in AMOUNT_RE.finditer(text)],
        dates=list(dict.fromkeys(dates)),
        emails=EMAIL_ADDR_RE.findall(text),
    )


def classify_document(text: str, filename: str, file_type: str, has_tables: bool) -> str:
    lower = f"{filename}\n{text[:20000]}".lower()
    scores = {doc: len(_contains_any(lower, kws)) for doc, kws in DOC_TYPE_KEYWORDS.items()}
    best = max(scores, key=lambda d: scores[d])
    if scores[best] >= 2:
        return best
    if file_type in ("csv", "xlsx") or has_tables:
        return "spreadsheet"
    return best if scores[best] == 1 else "other"


def key_points(text: str, limit: int = 5) -> list[str]:
    sentences = [s for s in split_sentences(text) if 5 <= len(s.split()) <= 60]
    scored = []
    for idx, sentence in enumerate(sentences):
        score = 0.0
        if AMOUNT_RE.search(sentence):
            score += 2
        if re.search(r"\d", sentence):
            score += 1
        if DEADLINE_CUES.search(sentence):
            score += 1.5
        if re.search(r"\b(must|required|important|key|critical|total|increase|decrease|risk|recommend)\b",
                     sentence, re.I):
            score += 1.5
        if BULLET_RE.match(sentence):
            score += 0.5
        scored.append((score, idx, sentence))
    top = sorted(scored, key=lambda t: (-t[0], t[1]))[:limit]
    return [clip(BULLET_RE.sub("", s), 260) for _, _, s in sorted(top, key=lambda t: t[1])]


TABLE_COLUMNS = {
    "task": ("task", "action", "item", "description", "activity", "todo", "to do", "deliverable", "title"),
    "due": ("due", "deadline", "date", "target", "by when", "eta"),
    "owner": ("owner", "assignee", "assigned", "responsible", "person"),
    "priority": ("priority", "severity", "urgency"),
    "status": ("status", "state"),
}


def _column_index(header: list[str], names: tuple[str, ...]) -> Optional[int]:
    for idx, cell in enumerate(header):
        cell_l = str(cell or "").strip().lower()
        if any(name in cell_l for name in names):
            return idx
    return None


def table_action_items(tables: list[list[list[Any]]], ref: datetime, limit: int = 25) -> list[ActionItem]:
    items: list[ActionItem] = []
    for table in tables:
        if len(table) < 2:
            continue
        header = [str(c or "") for c in table[0]]
        task_col = _column_index(header, TABLE_COLUMNS["task"])
        if task_col is None:
            continue
        due_col = _column_index(header, TABLE_COLUMNS["due"])
        owner_col = _column_index(header, TABLE_COLUMNS["owner"])
        prio_col = _column_index(header, TABLE_COLUMNS["priority"])
        status_col = _column_index(header, TABLE_COLUMNS["status"])
        for row in table[1:]:
            if task_col >= len(row) or not str(row[task_col] or "").strip():
                continue
            if status_col is not None and status_col < len(row) and \
                    str(row[status_col] or "").strip().lower() in ("done", "complete", "completed", "closed", "resolved"):
                continue
            title = make_task_title(str(row[task_col]))
            if len(title) < 3:
                continue
            due = parse_date_value(row[due_col], ref) if due_col is not None and due_col < len(row) else None
            priority = "medium"
            if prio_col is not None and prio_col < len(row):
                raw = str(row[prio_col] or "").strip().lower()
                priority = {"urgent": "critical", "critical": "critical", "high": "high", "low": "low",
                            "p1": "critical", "p2": "high", "p3": "medium", "p4": "low"}.get(raw, "medium")
            description = f"Imported from table row: {', '.join(str(c) for c in row if c not in (None, ''))}"
            if owner_col is not None and owner_col < len(row) and row[owner_col]:
                description += f". Suggested owner: {row[owner_col]}"
            items.append(ActionItem(title=title, description=clip(description, 500),
                                    due_date=due.strftime("%Y-%m-%d") if due else None,
                                    priority=cast(PriorityLiteral, priority)))
            if len(items) >= limit:
                return items
    return items


def analyze_document(text: str, filename: str, file_type: str, tables: list[list[list[Any]]] | None,
                     ref: datetime, page_count: int = 0) -> DocumentAnalysis:
    tables = tables or []
    doc_type = classify_document(text, filename, file_type, bool(tables))
    deadlines = extract_deadlines(text, ref)
    actions = table_action_items(tables, ref)
    # Prose extraction ignores tabular lines (already handled above) to avoid duplicate items.
    prose = "" if file_type in ("csv", "xlsx") else "\n".join(
        line for line in text.splitlines() if line.count("|") < 2 and line.count("\t") < 2)
    if len(actions) < 15:
        existing = {a.title.lower() for a in actions}
        for item in extract_action_items(prose, ref, default_due=None, limit=15 - len(actions)):
            if item.title.lower() not in existing:
                actions.append(item)
    words = len(text.split())
    label = doc_type.replace("_", " ")
    details = f"{words:,} words" + (f", {page_count} page{'s' if page_count != 1 else ''}" if page_count else "")
    if tables:
        rows = sum(max(0, len(t) - 1) for t in tables)
        details += f", {len(tables)} table{'s' if len(tables) != 1 else ''} with {rows} data rows"
    body = summarize(text, 3, 600)
    summary = f"This {label} document ({details}). {body}" if body else f"This {label} document ({details})."
    if actions:
        summary += f" {len(actions)} actionable item{'s' if len(actions) != 1 else ''} identified."
    return DocumentAnalysis(
        document_type=cast(DocumentTypeLiteral, doc_type),
        summary=summary,
        key_points=key_points(text),
        entities=extract_entities(text, ref),
        deadlines=deadlines,
        action_items=actions,
        suggested_department=DOC_TYPE_DEPARTMENT.get(doc_type) or suggest_department(None, text),
    )


# --------------------------------------------------------------------------- reports & planning
def report_narrative(metrics: dict[str, Any], period_label: str) -> ReportNarrative:
    tasks = metrics.get("tasks", {})
    emails = metrics.get("emails", {})
    workflows = metrics.get("workflows", {})
    approvals = metrics.get("approvals", {})
    documents = metrics.get("documents", {})
    rate = tasks.get("completion_rate", 0)
    headline = (f"{period_label}: {tasks.get('completed', 0)} tasks completed "
                f"({rate}% completion rate), {tasks.get('overdue', 0)} overdue")
    summary = (
        f"During this period {tasks.get('created', 0)} tasks were created and {tasks.get('completed', 0)} completed. "
        f"The AI agents processed {emails.get('processed', 0)} emails ({emails.get('urgent', 0)} urgent) and "
        f"{documents.get('processed', 0)} documents. {workflows.get('completed', 0)} workflow runs completed and "
        f"{workflows.get('failed', 0)} failed. {approvals.get('pending', 0)} approval requests are awaiting a decision."
    )
    highlights, risks, recommendations = [], [], []
    if tasks.get("completed"):
        highlights.append(f"{tasks['completed']} tasks completed with an average cycle time of "
                          f"{tasks.get('avg_completion_hours') or 0} hours")
    if emails.get("processed"):
        highlights.append(f"{emails['processed']} emails triaged automatically, "
                          f"{emails.get('tasks_created', 0)} converted into tasks")
    if documents.get("processed"):
        highlights.append(f"{documents['processed']} documents analysed by the Document Agent")
    top_dept = metrics.get("top_department")
    if top_dept:
        highlights.append(f"{top_dept['name']} led with {top_dept['completed']} completed tasks")
    if tasks.get("overdue"):
        risks.append(f"{tasks['overdue']} open tasks are overdue")
        recommendations.append("Review overdue tasks with department managers and rebalance assignments")
    if workflows.get("failed"):
        risks.append(f"{workflows['failed']} workflow runs failed")
        recommendations.append("Inspect failed workflow runs in Workflow Automation and retry them")
    if approvals.get("pending"):
        risks.append(f"{approvals['pending']} approvals are pending")
        recommendations.append("Clear the Approval Center queue to unblock paused workflows")
    if tasks.get("unassigned"):
        risks.append(f"{tasks['unassigned']} open tasks have no assignee")
        recommendations.append("Run the Automatic Task Assignment workflow")
    if rate and rate < 50:
        recommendations.append("Completion rate is below 50% – consider reprioritising the backlog")
    if not recommendations:
        recommendations.append("Operations are healthy – maintain current automation settings")
    return ReportNarrative(headline=headline, summary=summary, highlights=highlights, risks=risks,
                           recommendations=recommendations)


GOAL_STEPS = {
    "full_cycle": ["email", "document", "task", "priority", "workflow", "monitoring"],
    "process_inbox": ["email", "task", "priority"],
    "process_documents": ["document", "task", "priority"],
    "prioritize": ["priority", "monitoring"],
    "daily_report": ["priority", "reporting"],
    "health_check": ["monitoring"],
}


def plan_operations(goal: str, snapshot: dict[str, int], include_report: bool = False) -> OrchestrationPlan:
    steps = list(GOAL_STEPS.get(goal, GOAL_STEPS["full_cycle"]))
    reasons = []
    if goal == "full_cycle":
        if not snapshot.get("unprocessed_emails"):
            steps.remove("email")
            reasons.append("no unprocessed emails")
        else:
            reasons.append(f"{snapshot['unprocessed_emails']} unprocessed emails")
        if not snapshot.get("unprocessed_documents"):
            steps.remove("document")
            reasons.append("no unprocessed documents")
        else:
            reasons.append(f"{snapshot['unprocessed_documents']} unprocessed documents")
        if not snapshot.get("pending_task_sources") and "email" not in steps and "document" not in steps \
                and not snapshot.get("unassigned_tasks"):
            steps.remove("task")
            reasons.append("no new task sources")
        if not snapshot.get("due_workflow_items"):
            steps.remove("workflow")
            reasons.append("no due workflow work")
        reasons.append(f"{snapshot.get('open_tasks', 0)} open tasks to re-prioritise")
    if include_report and "reporting" not in steps:
        steps.append("reporting")
    return OrchestrationPlan(steps=cast(list[AgentStepLiteral], steps), reasoning=f"Heuristic plan for '{goal}': " + ", ".join(reasons)
                             if reasons else f"Standard plan for '{goal}'")


def word_frequencies(text: str, limit: int = 10) -> list[tuple[str, int]]:
    words = re.findall(r"[a-z]{4,}", (text or "").lower())
    stop = {"this", "that", "with", "from", "have", "will", "your", "they", "their", "there", "been", "were",
            "which", "would", "about", "could", "should", "please", "thanks"}
    return Counter(w for w in words if w not in stop).most_common(limit)
