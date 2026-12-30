import logging
import re

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from backend.database.import_excel import normalize_domain_name
from backend.database.models import (
    Domain,
    Event,
    Member,
    Project,
    SocietyInfo,
    TeamStructure,
    member_domains,
    project_members,
)

logger = logging.getLogger(__name__)

# Extra lookup-only shorthand aliases mapped to canonical names stored in PostgreSQL.
EXTRA_DOMAIN_ALIASES: dict[str, str] = {
    "app": "App Development",
    "apps": "App Development",
    "mobile": "App Development",
    "flutter": "App Development",
    "android": "App Development",
    "web": "Web Development",
    "web dev": "Web Development",
    "frontend dev": "Frontend",
    "front-end": "Frontend",
    "backend dev": "Backend",
    "back-end": "Backend",
    "cloud dev": "Cloud Computing",
    "aws": "Cloud Computing",
    "docker": "Cloud Computing",
    "ui": "UI/UX",
    "ux": "UI/UX",
    "design": "UI/UX",
    "designer": "UI/UX",
    "ai/ml": "AI/ML",
    "aiml": "AI/ML",
    "ml": "AI/ML",
    "ai": "AI/ML",
    "machine learning": "AI/ML",
    "artificial intelligence": "AI/ML",
}

# Umbrella domain groups expanded for member/count lookups so broad queries include sub-domains.
DOMAIN_GROUPS: dict[str, tuple[str, ...]] = {
    "Web Development": ("Web Development", "Frontend", "Backend"),
}
DOMAIN_GROUPS: dict[str, tuple[str, ...]] = {
    "Web Development": ("Web Development", "Frontend", "Backend"),
}


YEAR_PATTERNS: list[tuple[str, str]] = [
    (r"\b(1st|first)[\s-]*year?\b|\b1st\b", "1st year"),
    (r"\b(2nd|second)[\s-]*year?\b|\b2nd\b", "2nd year"),
    (r"\b(3rd|third)[\s-]*year?\b|\b3rd\b", "3rd year"),
    (r"\b(4th|fourth|final)[\s-]*year?\b|\b4th\b", "4th year"),
]

NOISE_WORDS = {
    "in", "of", "from", "the", "and", "or", "is", "are", "was", "were",
    "ccc", "xcc", "cell", "cloud", "computing", "domain", "domains",
    "member", "members", "student", "students", "people", "person",
    "for", "their", "his", "her", "him", "she", "he", "them",
    "give", "share", "show", "tell", "me", "my", "please", "pls", "plz",
    "yes", "yeah", "yep", "sure", "ok", "okay", "haan", "han", "ha",
    "link", "links", "github", "git", "linkedin", "portfolio", "contact",
    "contacts", "profile", "profiles", "detail", "details", "info", "url", "urls",
    "ka", "ki", "ke", "ko", "se", "par", "pe", "mein", "me", "kaun", "kon",
    "hai", "hain", "he", "kitne", "kitna", "log", "batao", "bata", "bhejo",
    "dede", "dedo", "de", "do", "bhi", "kya", "kaisa", "kaisi", "kaise",
    "insaan", "uska", "uski", "uske", "unka", "unki", "unke", "aur", "more",
    "about", "know", "who", "what", "which", "how", "many", "all", "list",
    "project", "projects", "repo", "skill", "skills", "bio", "built", "worked",
}


def resolve_domain_alias(raw_name: str) -> str:
    cleaned = raw_name.strip()
    if not cleaned:
        return ""
    low = cleaned.lower()
    if low in EXTRA_DOMAIN_ALIASES:
        return EXTRA_DOMAIN_ALIASES[low]
    return normalize_domain_name(cleaned)


def expand_domain_patterns(raw_name: str) -> list[str]:
    """Return ILIKE patterns for a domain name, expanding umbrella groups like Web Development."""
    cleaned = raw_name.strip()
    if not cleaned:
        return []
    canonical = resolve_domain_alias(cleaned)
    patterns = [f"%{cleaned}%"]
    if canonical:
        for group_domain in DOMAIN_GROUPS.get(canonical, (canonical,)):
            if group_domain.lower() != cleaned.lower():
                patterns.append(f"%{group_domain}%")
    return list(dict.fromkeys(patterns))


def _extract_year_filter(text: str) -> tuple[str | None, str]:
    for pattern, canonical in YEAR_PATTERNS:
        if re.search(pattern, text, re.IGNORECASE):
            remainder = re.sub(pattern, " ", text, flags=re.IGNORECASE)
            return canonical, " ".join(remainder.split()).strip()
    return None, text.strip()


def _normalize_compact(text: str) -> str:
    return re.sub(r"[\s()/-]+", "", text).lower()


def _row_matches_token(member: Member, token: str) -> bool:
    t_low = token.lower()
    t_norm = _normalize_compact(token)
    canonical_domain = resolve_domain_alias(token)
    canonical_low = canonical_domain.lower()
    group_domains = [d.lower() for d in DOMAIN_GROUPS.get(canonical_domain, ())]
    if group_domains:
        domain_names = " ".join(d.name for d in member.domains).lower()
        if any(gd in domain_names for gd in group_domains):
            return True

    fields = [
        member.name or "",
        member.year or "",
        member.branch or "",
        member.department or "",
        member.college or "",
        member.designation or "",
        member.technical_skills or "",
        " ".join(d.name for d in member.domains),
    ]
    for field in fields:
        f_low = field.lower()
        if t_low in f_low:
            return True
        if canonical_low and canonical_low != t_low and canonical_low in f_low:
            return True
        if t_norm and t_norm in _normalize_compact(field):
            return True
    return False


def _domain_query_patterns(domain_query: str) -> list[str]:
    raw = domain_query.strip()
    if not raw:
        return []
    canonical = resolve_domain_alias(raw)
    if canonical in DOMAIN_GROUPS or raw.lower() in EXTRA_DOMAIN_ALIASES or canonical in EXTRA_DOMAIN_ALIASES.values():
        return expand_domain_patterns(raw)

    patterns = expand_domain_patterns(raw)
    tokens = [
        tok
        for tok in re.findall(r"[a-zA-Z0-9/&+-]+", raw)
        if tok.lower() not in NOISE_WORDS and tok.lower() != "development"
    ]
    for tok in tokens:
        patterns.extend(expand_domain_patterns(tok))
    return list(dict.fromkeys(patterns))


def get_domain_member_counts(
    db: Session,
    domain_query: str | None = None,
    only_consented: bool = True,
) -> list[dict[str, str | int]]:
    """Return exact SQL-aggregated member counts per domain."""
    member_join_cond = Member.id == member_domains.c.member_id
    if only_consented:
        member_join_cond = member_join_cond & Member.sharing_consent.is_(True)

    stmt = (
        select(
            Domain.domain_code,
            Domain.name,
            func.count(func.distinct(Member.id)).label("member_count"),
        )
        .outerjoin(member_domains, member_domains.c.domain_id == Domain.id)
        .outerjoin(Member, member_join_cond)
        .group_by(Domain.id, Domain.domain_code, Domain.name)
        .order_by(Domain.name)
    )

    if domain_query:
        unique_patterns = _domain_query_patterns(domain_query)
        stmt = stmt.where(or_(*[Domain.name.ilike(p) for p in unique_patterns]))

    rows = db.execute(stmt).all()
    return [
        {
            "domain_code": code,
            "name": name,
            "member_count": int(cnt),
        }
        for code, name, cnt in rows
    ]


def count_unique_members_by_domain(
    db: Session,
    domain_query: str,
    only_consented: bool = True,
) -> int:
    """Return exact SQL COUNT(DISTINCT Member.id) across matching/grouped domains."""
    unique_patterns = _domain_query_patterns(domain_query)
    if not unique_patterns:
        return 0
    stmt = (
        select(func.count(func.distinct(Member.id)))
        .join(member_domains, member_domains.c.member_id == Member.id)
        .join(Domain, Domain.id == member_domains.c.domain_id)
        .where(or_(*[Domain.name.ilike(p) for p in unique_patterns]))
    )
    if only_consented:
        stmt = stmt.where(Member.sharing_consent.is_(True))
    return int(db.scalar(stmt) or 0)


def search_members(
    db: Session, query: str, only_consented: bool = True
) -> list[Member]:
    raw = query.strip()
    stmt = (
        select(Member)
        .options(selectinload(Member.domains))
        .order_by(Member.name)
    )
    if only_consented:
        stmt = stmt.where(Member.sharing_consent.is_(True))

    members = list(db.scalars(stmt).all())
    if not raw:
        return members

    # Handle comma-separated names (e.g. from follow-up pronoun resolution)
    if "," in raw:
        parts = [p.strip() for p in raw.split(",") if p.strip()]
        if len(parts) > 1:
            matched: dict[int, Member] = {}
            for part in parts:
                part_low = part.lower()
                for m in members:
                    if part_low in (m.name or "").lower():
                        matched[m.id] = m
            if matched:
                return sorted(matched.values(), key=lambda m: m.name)

    year_filter, remainder = _extract_year_filter(raw)
    if year_filter:
        members = [m for m in members if year_filter.lower() in (m.year or "").lower()]

    if not remainder:
        return members

    # Preserve "cloud" only when it looks like a Cloud domain query, not "Cloud Computing Cell"
    raw_low = remainder.lower()
    wants_cloud_domain = bool(
        re.search(r"\bcloud\b(?!\s+computing\s+cell)", raw_low)
    )

    tokens = [
        tok
        for tok in re.findall(r"[a-zA-Z0-9/&+-]+", remainder)
        if tok.lower() not in NOISE_WORDS or (tok.lower() == "cloud" and wants_cloud_domain)
    ]
    if not tokens:
        return members

    cleaned_remainder = " ".join(tokens)
    # Try exact phrase / alias match first
    if _normalize_compact(cleaned_remainder):
        exact = [m for m in members if _row_matches_token(m, cleaned_remainder)]
        if exact:
            return exact

    # Singularize common role words ("developers" -> "developer", "designers" -> "designer")
    cleaned_tokens = [
        tok[:-1]
        if tok.lower().endswith("s") and len(tok) > 4 and tok.lower() not in {"ds"}
        else tok
        for tok in tokens
    ]
    return [m for m in members if all(_row_matches_token(m, tok) for tok in cleaned_tokens)]


def get_member_stats(db: Session) -> dict[str, int]:
    total = db.scalar(select(func.count(Member.id))) or 0
    consented = (
        db.scalar(
            select(func.count(Member.id)).where(Member.sharing_consent.is_(True))
        )
        or 0
    )
    return {
        "total_records": int(total),
        "consented_members": int(consented),
        "pending_consent": max(int(total) - int(consented), 0),
    }


def get_all_domains(db: Session) -> list[Domain]:
    stmt = (
        select(Domain)
        .options(selectinload(Domain.lead), selectinload(Domain.members))
        .order_by(Domain.name)
    )
    return list(db.scalars(stmt).all())


def get_domains_by_query(db: Session, query: str | None = None) -> list[Domain]:
    if not query or not query.strip():
        return get_all_domains(db)

    raw = query.strip()
    canonical = resolve_domain_alias(raw)
    patterns = [f"%{raw}%"]
    if canonical and canonical.lower() != raw.lower():
        patterns.append(f"%{canonical}%")

    # Also check non-noise tokens so "machine learning domain" matches "AI/ML"
    tokens = [
        tok
        for tok in re.findall(r"[a-zA-Z0-9/&+-]+", raw)
        if tok.lower() not in NOISE_WORDS or tok.lower() == "cloud"
    ]
    for tok in tokens:
        t_canon = resolve_domain_alias(tok)
        patterns.append(f"%{tok}%")
        if t_canon.lower() != tok.lower():
            patterns.append(f"%{t_canon}%")
    # Check multi-word alias like "machine learning" inside raw query
    for alias_key, alias_val in EXTRA_DOMAIN_ALIASES.items():
        if re.search(rf"\b{re.escape(alias_key)}\b", raw.lower()):
            patterns.append(f"%{alias_val}%")

    unique_patterns = list(dict.fromkeys(patterns))
    stmt = (
        select(Domain)
        .options(selectinload(Domain.lead), selectinload(Domain.members))
        .where(
            or_(
                *[Domain.name.ilike(p) for p in unique_patterns],
                *[Domain.description.ilike(p) for p in unique_patterns],
                *[Domain.key_technologies.ilike(p) for p in unique_patterns],
            )
        )
        .order_by(Domain.name)
    )
    return list(db.scalars(stmt).all())


def get_members_by_domain(
    db: Session, domain_query: str, only_consented: bool = True
) -> list[Member]:
    patterns = expand_domain_patterns(domain_query)

    stmt = (
        select(Member)
        .join(member_domains, member_domains.c.member_id == Member.id)
        .join(Domain, Domain.id == member_domains.c.domain_id)
        .options(selectinload(Member.domains))
        .where(or_(*[Domain.name.ilike(p) for p in patterns]))
        .order_by(Member.name)
    )
    if only_consented:
        stmt = stmt.where(Member.sharing_consent.is_(True))
    return list(db.scalars(stmt).unique().all())


def get_members_by_skill(
    db: Session, skill: str, only_consented: bool = True
) -> list[Member]:
    stmt = (
        select(Member)
        .options(selectinload(Member.domains))
        .where(Member.technical_skills.ilike(f"%{skill.strip()}%"))
        .order_by(Member.name)
    )
    if only_consented:
        stmt = stmt.where(Member.sharing_consent.is_(True))
    return list(db.scalars(stmt).all())


# Canonical CCC event names mapped to search aliases (matches PostgreSQL events & society_info).
EVENT_ALIASES: dict[str, tuple[str, ...]] = {
    "NIMBUS": ("nimbus",),
    "DevClash": ("devclash", "dev clash", "dev-clash"),
    "TechBuzz": ("techbuzz", "tech buzz", "tech-buzz", "rohit negi"),
    "React-ion": ("react-ion", "reaction", "react ion", "react workshop"),
    "SPOCC": ("spocc", "spocc'24", "spocc 24", "spocc24", "spocc'19", "spocc 19", "spocc19"),
    "CloudSplore": ("cloudsplore", "cloud splore", "cloud-splore", "cloudsplore 2022"),
    "Erudition'20": ("erudition'20", "erudition 20", "erudition20", "erudition"),
    "Quizard": ("quizard",),
    "Flutter & Firebase Workshop": ("flutter & firebase", "flutter and firebase", "flutter workshop"),
    "AWS with Alexa Workshop": ("aws with alexa", "alexa workshop", "alexa"),
    "Cloud Essentials & Linux": ("cloud essentials", "cloud essentials & linux", "cloud essentials and linux"),
    "3rd Inception Day": ("3rd inception day", "inception day", "inception"),
}

# Bilingual Hinglish/English synonym expansion for FAQ retrieval scoring.
FAQ_SYNONYMS: dict[str, tuple[str, ...]] = {
    "fee": ("fee", "fees", "registration", "cost", "price", "paisa", "paise", "charge", "150"),
    "fees": ("fee", "fees", "registration", "cost", "price", "paisa", "paise", "150"),
    "date": ("date", "dates", "kab", "when", "day", "days", "schedule", "time", "timing", "conducted", "organized", "2024", "2023", "2022", "2019", "2018", "2017"),
    "kab": ("date", "dates", "when", "schedule", "time", "may", "june", "april", "october", "march", "november", "2024", "2023", "2022", "2019", "2018", "2017"),
    "schedule": ("schedule", "time", "timing", "date", "dates", "10 am", "4 pm", "hall", "two-day", "five-day", "nine-hour"),
    "venue": ("venue", "where", "kahan", "kaha", "place", "location", "hall", "lab", "seminar"),
    "kahan": ("venue", "where", "hall", "lab", "seminar"),
    "eligible": ("eligible", "eligibility", "kaun", "who", "first-year", "second-year", "first", "second", "attend", "apply", "participate"),
    "eligibility": ("eligible", "eligibility", "first-year", "second-year", "participate", "apply", "year"),
    "quiz": ("quiz", "mega", "online", "quizard", "interview"),
    "round": ("round", "rounds", "phase", "phases", "first", "final", "second", "elimination", "aptitude", "30-question"),
    "rounds": ("round", "rounds", "phase", "phases", "first", "final", "second", "elimination", "aptitude", "30-question"),
    "phase": ("phase", "phases", "round", "rounds", "coding", "interview"),
    "phases": ("phase", "phases", "round", "rounds", "coding", "interview"),
    "team": ("team", "members", "two", "size", "how many"),
    "prize": ("prize", "prizes", "award", "awards", "reward", "money", "inaam", "1,000", "800", "500"),
    "prizes": ("prize", "prizes", "award", "awards", "reward", "money", "inaam", "1,000", "800", "500"),
    "winner": ("winner", "winners", "position", "first", "second", "third", "jeeta", "atul", "archas", "malika"),
    "winners": ("winner", "winners", "position", "first", "second", "third", "atul", "archas", "malika"),
    "guest": ("guest", "speaker", "rohit", "negi", "founder", "coing"),
    "speaker": ("guest", "speaker", "rohit", "negi"),
    "topic": ("topic", "topics", "covered", "sikhaya", "taught", "teach", "discussed", "technologies", "html", "css", "react", "aws", "docker", "python", "linux", "iot"),
    "topics": ("topic", "topics", "covered", "sikhaya", "taught", "teach", "discussed", "technologies"),
    "sikhaya": ("covered", "topics", "taught", "technologies", "introduced"),
    "sikhate": ("covered", "topics", "technologies", "workshop", "workshops", "aws"),
    "participant": ("participant", "participants", "registered", "forty", "40", "students", "selected", "thirty-five", "35", "fifteen", "15"),
    "participants": ("participant", "participants", "registered", "forty", "40", "students", "selected"),
    "select": ("selected", "selection", "trainees", "permanent", "thirty-five", "fifteen", "process", "quiz"),
    "selection": ("selected", "selection", "trainees", "permanent", "process", "round", "quiz"),
    "interview": ("interview", "interviews", "domains", "web", "cloud", "machine", "direct"),
    "join": ("join", "recruitment", "spocc", "apply", "announcement", "official"),
    "non-coding": ("quiz", "quizzes", "interactive", "awareness", "techbuzz", "quizard"),
    "coding": ("coding", "competition", "competitions", "devclash", "front-end", "development"),
    "upcoming": ("upcoming", "latest", "current", "official", "website", "announcements"),
    "recent": ("2024", "nimbus", "spocc'24", "devclash", "techbuzz", "official", "announcements"),
    "latest": ("upcoming", "latest", "official", "website", "announcements", "2024"),
    "aws": ("aws", "amazon", "cloudsplore", "erudition", "alexa", "cloud"),
    "workshop": ("workshop", "workshops", "hands-on", "first-year", "nimbus", "react-ion", "cloudsplore", "erudition", "flutter", "alexa", "linux"),
    "workshops": ("workshop", "workshops", "hands-on", "first-year", "nimbus", "react-ion", "cloudsplore", "erudition", "flutter", "alexa", "linux"),
    "established": ("established", "february", "2016", "founded", "started"),
}

FAQ_STOP_WORDS = {
    "a", "an", "the", "is", "are", "was", "were", "in", "on", "at", "of", "to",
    "for", "and", "or", "by", "with", "about", "what", "who", "how", "where",
    "when", "why", "does", "do", "did", "can", "tell", "me", "give", "ccc",
    "akgec", "kya", "tha", "thi", "the", "hai", "hain", "ke", "ka", "ki", "ko",
    "mein", "me", "kitna", "kitni", "kitne", "bhi", "batao", "bata", "kaun",
    "kon", "hua", "hui", "hote", "hota", "hoti", "wale", "kar", "sakte", "sakhte",
    "there", "any", "this", "that", "it", "please", "pls",
}


def extract_event_name(text: str | None) -> str | None:
    """Return canonical CCC event name if mentioned in text, else None."""
    if not text:
        return None
    low = text.lower()
    # Check longest alias first so "spocc'24" / "aws with alexa" match cleanly before shorter substrings.
    candidates: list[tuple[int, str, str]] = []
    for canonical, aliases in EVENT_ALIASES.items():
        for alias in aliases:
            candidates.append((len(alias), alias, canonical))
    candidates.sort(key=lambda item: item[0], reverse=True)

    for _, alias, canonical in candidates:
        if re.search(rf"(?<![a-z0-9]){re.escape(alias)}(?![a-z0-9])", low):
            return canonical
    return None


def _faq_tokens(text: str) -> set[str]:
    tokens = set(re.findall(r"[a-z0-9₹,'-]+", text.lower()))
    expanded: set[str] = set()
    for tok in tokens:
        clean = tok.strip(".,?!:;()[]\"'")
        if not clean or clean in FAQ_STOP_WORDS or len(clean) < 2:
            continue
        expanded.add(clean)
        # Light suffix trim for plural/tense matching
        for suffix in ("ings", "ing", "ed", "es", "s"):
            if len(clean) > len(suffix) + 3 and clean.endswith(suffix):
                expanded.add(clean[: -len(suffix)])
                break
    return expanded


def search_event_faqs(
    db: Session,
    question: str | None = None,
    event_name: str | None = None,
    limit: int = 8,
) -> list[SocietyInfo]:
    """Search public SocietyInfo FAQs by event name and/or natural-language query."""
    all_faqs = list(
        db.scalars(
            select(SocietyInfo)
            .where(func.lower(SocietyInfo.visibility) == "public")
            .order_by(SocietyInfo.info_code)
        ).all()
    )
    if not all_faqs:
        return []

    target_event = event_name or extract_event_name(question)
    if target_event:
        ev_low = target_event.lower()
        event_faqs = [
            f
            for f in all_faqs
            if ev_low in (f.category or "").lower()
            or ev_low in (f.question or "").lower()
            or ev_low in (f.approved_answer or "").lower()
        ]
        # Rank within the matched event's FAQs by relevance to the latest question
        if event_faqs:
            if not question:
                return event_faqs
            q_raw = _faq_tokens(question)
            q_expanded = set(q_raw)
            for tok in list(q_raw):
                q_expanded.update(FAQ_SYNONYMS.get(tok, ()))

            def _ev_score(item: SocietyInfo) -> tuple[int, str]:
                hay = f"{item.question} {item.approved_answer}".lower()
                score = sum(2 for tok in q_raw if tok in hay)
                score += sum(1 for tok in q_expanded if tok in hay)
                # Prefer exact category match (e.g. "Event: NIMBUS" over cross-references)
                if ev_low in (item.category or "").lower():
                    score += 3
                return (score, item.info_code)

            event_faqs.sort(key=lambda x: (-_ev_score(x)[0], _ev_score(x)[1]))
            return event_faqs[:max(limit, len(event_faqs))]

    if not question:
        return all_faqs[:limit]

    q_raw = _faq_tokens(question)
    q_expanded = set(q_raw)
    for tok in list(q_raw):
        q_expanded.update(FAQ_SYNONYMS.get(tok, ()))

    if not q_expanded:
        return all_faqs[:limit]

    scored: list[tuple[int, str, SocietyInfo]] = []
    for item in all_faqs:
        cat_low = (item.category or "").lower()
        q_low = (item.question or "").lower()
        a_low = (item.approved_answer or "").lower()
        score = 0
        for tok in q_raw:
            if tok in q_low:
                score += 4
            if tok in cat_low:
                score += 3
            if tok in a_low:
                score += 2
        for tok in q_expanded - q_raw:
            if tok in q_low:
                score += 2
            if tok in a_low or tok in cat_low:
                score += 1
        if score > 0:
            scored.append((score, item.info_code, item))

    scored.sort(key=lambda x: (-x[0], x[1]))
    return [item for _, _, item in scored[:limit]]


def get_events(db: Session, query: str | None = None) -> list[Event]:
    stmt = (
        select(Event)
        .options(selectinload(Event.domains), selectinload(Event.members))
        .order_by(Event.event_date.desc().nulls_last(), Event.name)
    )
    if query and query.strip():
        raw = query.strip()
        canonical = extract_event_name(raw)
        patterns = [f"%{raw}%"]
        if canonical and canonical.lower() != raw.lower():
            patterns.append(f"%{canonical}%")
        if canonical and canonical in EVENT_ALIASES:
            for alias in EVENT_ALIASES[canonical]:
                patterns.append(f"%{alias}%")
        unique_patterns = list(dict.fromkeys(patterns))
        stmt = stmt.where(
            or_(
                *[Event.name.ilike(p) for p in unique_patterns],
                *[Event.event_type.ilike(p) for p in unique_patterns],
                *[Event.status.ilike(p) for p in unique_patterns],
                *[Event.description.ilike(p) for p in unique_patterns],
            )
        )
    return list(db.scalars(stmt).all())


def get_projects(
    db: Session,
    query: str | None = None,
    member_query: str | None = None,
    domain_query: str | None = None,
) -> list[Project]:
    """Retrieve projects with optional filtering by text, member name, or domain."""
    stmt = (
        select(Project)
        .outerjoin(Domain, Domain.id == Project.domain_id)
        .outerjoin(project_members, project_members.c.project_id == Project.id)
        .options(
            selectinload(Project.domain),
            selectinload(Project.lead),
            selectinload(Project.members),
        )
        .order_by(Project.name)
    )

    conditions = []
    if query and query.strip():
        pattern = f"%{query.strip()}%"
        conditions.append(
            or_(
                Project.name.ilike(pattern),
                Project.description.ilike(pattern),
                Project.tech_stack.ilike(pattern),
                Project.status.ilike(pattern),
                Domain.name.ilike(pattern),
            )
        )

    if domain_query and domain_query.strip():
        d_canon = resolve_domain_alias(domain_query)
        d_patterns = [f"%{domain_query.strip()}%"]
        if d_canon and d_canon.lower() != domain_query.strip().lower():
            d_patterns.append(f"%{d_canon}%")
        conditions.append(or_(*[Domain.name.ilike(p) for p in d_patterns]))

    if member_query and member_query.strip():
        m_ids = [
            m.id for m in search_members(db, member_query, only_consented=True)
        ]
        if not m_ids:
            return []
        conditions.append(
            or_(
                Project.lead_member_id.in_(m_ids),
                project_members.c.member_id.in_(m_ids),
            )
        )

    if conditions:
        stmt = stmt.where(*conditions)

    return list(db.scalars(stmt).unique().all())


def get_member_projects(
    db: Session, member_query: str, only_consented: bool = True
) -> tuple[list[Member], list[Project]]:
    """Return matching members and their linked projects (lead or team member)."""
    matched_members = search_members(db, member_query, only_consented=only_consented)
    if not matched_members:
        return [], []

    member_ids = [m.id for m in matched_members]
    stmt = (
        select(Project)
        .outerjoin(project_members, project_members.c.project_id == Project.id)
        .options(
            selectinload(Project.domain),
            selectinload(Project.lead),
            selectinload(Project.members),
        )
        .where(
            or_(
                Project.lead_member_id.in_(member_ids),
                project_members.c.member_id.in_(member_ids),
            )
        )
        .order_by(Project.name)
    )
    projects = list(db.scalars(stmt).unique().all())
    return matched_members, projects


def get_society_info(db: Session, query: str | None = None) -> list[SocietyInfo]:
    stmt = (
        select(SocietyInfo)
        .where(func.lower(SocietyInfo.visibility) == "public")
        .order_by(SocietyInfo.category, SocietyInfo.info_code)
    )
    if query and query.strip():
        pattern = f"%{query.strip()}%"
        stmt = stmt.where(
            or_(
                SocietyInfo.category.ilike(pattern),
                SocietyInfo.question.ilike(pattern),
                SocietyInfo.approved_answer.ilike(pattern),
            )
        )
    return list(db.scalars(stmt).all())


def get_team_structure(db: Session, query: str | None = None) -> list[TeamStructure]:
    stmt = (
        select(TeamStructure)
        .options(selectinload(TeamStructure.current_holder))
        .order_by(TeamStructure.department, TeamStructure.designation)
    )
    if query and query.strip():
        pattern = f"%{query.strip()}%"
        stmt = stmt.where(
            or_(
                TeamStructure.department.ilike(pattern),
                TeamStructure.designation.ilike(pattern),
                TeamStructure.role_description.ilike(pattern),
                TeamStructure.responsibilities.ilike(pattern),
            )
        )
    return list(db.scalars(stmt).all())


def get_public_stats(db: Session) -> dict[str, int]:
    member_stats = get_member_stats(db)
    return {
        "consented_members": member_stats["consented_members"],
        "pending_consent_members": member_stats["pending_consent"],
        "domains": int(db.scalar(select(func.count(Domain.id))) or 0),
        "events": int(db.scalar(select(func.count(Event.id))) or 0),
        "projects": int(db.scalar(select(func.count(Project.id))) or 0),
        "society_info": int(
            db.scalar(
                select(func.count(SocietyInfo.id)).where(
                    func.lower(SocietyInfo.visibility) == "public"
                )
            )
            or 0
        ),
        "team_roles": int(db.scalar(select(func.count(TeamStructure.id))) or 0),
    }
