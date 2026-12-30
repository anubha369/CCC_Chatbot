from dataclasses import dataclass, field
import json
import logging
import re
from typing import Any
import urllib.error
import urllib.request

from backend.config import settings
from backend.database.models import (
    Domain,
    Event,
    Member,
    Project,
    SocietyInfo,
    TeamStructure,
)
from backend.database.queries import extract_event_name

logger = logging.getLogger(__name__)

VALID_INTENTS = {
    "MEMBER_LOOKUP",
    "DOMAIN_INFO",
    "EVENT_INFO",
    "PROJECT_INFO",
    "TEAM_STRUCTURE",
    "SOCIETY_INFO",
    "GENERAL_QUERY",
}

VALID_QUERY_TYPES = {
    "profile",
    "links",
    "list",
    "count",
    "projects",
    "domain_info",
    "event",
    "team",
    "society",
    "general",
}

DOMAIN_KEYWORDS = {
    "machine learning": "AI/ML",
    "artificial intelligence": "AI/ML",
    "ai/ml": "AI/ML",
    "aiml": "AI/ML",
    "ai": "AI/ML",
    "ml": "AI/ML",
    "frontend": "Frontend",
    "front-end": "Frontend",
    "backend": "Backend",
    "back-end": "Backend",
    "ui/ux": "UI/UX",
    "ui": "UI/UX",
    "ux": "UI/UX",
    "design": "UI/UX",
    "app": "App Development",
    "apps": "App Development",
    "flutter": "App Development",
    "android": "App Development",
    "web": "Web Development",
    "cloud": "Cloud Computing",
    "aws": "Cloud Computing",
    "docker": "Cloud Computing",
}

# Patterns with explicit word boundaries so "he" never matches "the" or "there".
PRONOUN_PATTERN = re.compile(
    r"\b(his|her|him|she|he|their|them|they|uska|uski|uske|unka|unki|unke|iska|iski|iske)\b",
    re.IGNORECASE,
)

AFFIRMATIVE_FOLLOWUP_PATTERN = re.compile(
    r"^\s*(yes|yeah|yep|yup|sure|ok|okay|haan|han|ha|dede|dedo|de\s*do|batao|bata|bhejo|do|aur\??|more\??|details?\??|links?\??|kaun\s+kaun\??|kon\s+kon\??|who\s+all\??)\s*[.!?]*\s*$",
    re.IGNORECASE,
)

COUNT_PATTERN = re.compile(
    r"\b(how\s+many|kitne|kitna|kitni|count|number\s+of|total)\b",
    re.IGNORECASE,
)

LIST_FOLLOWUP_PATTERN = re.compile(
    r"\b(kaun\s+kaun|kon\s+kon|who\s+all|list\s+them|name\s+them|names?|all\s+of\s+them)\b",
    re.IGNORECASE,
)

SPECIFIC_LINK_PATTERNS: dict[str, re.Pattern[str]] = {
    "github": re.compile(r"\b(github|git\s*hub|git\s+profile)\b", re.IGNORECASE),
    "linkedin": re.compile(r"\b(linkedin|linked\s*in)\b", re.IGNORECASE),
    "portfolio": re.compile(r"\b(portfolio|personal\s+website|personal\s+site)\b", re.IGNORECASE),
}

GENERAL_LINK_PATTERN = re.compile(
    r"\b(contact|contacts|connect|links?|urls?|social|handles?|reach\s+out|profiles?\s+links?)\b",
    re.IGNORECASE,
)

AFFIRMATIVE_OFFER_PATTERN = re.compile(
    r"^\s*(yes|yeah|yep|yup|sure|ok|okay|haan|han|ha|dede|dedo|de\s*do|bhejo|share(\s+it|\s+them)?|please|pls|plz)\b",
    re.IGNORECASE,
)

DETAILS_PATTERN = re.compile(
    r"\b(skills?|tech|stack|bio|about|details?|detail|more|aur|kaisa|kaisi|kaise|insaan|describe|info|information|profile)\b",
    re.IGNORECASE,
)

PROJECT_PATTERN = re.compile(
    r"\b(projects?|repos?|repositories|built|worked\s+on)\b",
    re.IGNORECASE,
)

EVENT_PATTERN = re.compile(
    r"\b(events?|workshops?|hackathons?|webinars?|sessions?|organise|organize|upcoming|next\s+event|competition|competitions|coding\s+competition|non-coding|quizard|quiz|prizes?|prize|awards?|recruitment|drive|most\s+recent|latest\s+event)\b",
    re.IGNORECASE,
)

OTHER_EVENTS_PATTERN = re.compile(
    r"\b(ke\s+alawa|alawa|besides|apart\s+from|other\s+than|except|other\s+events?|more\s+events?|aur\s+(koi\s+|kya\s+|kaun\s*se?\s+|kon\s*se?\s+)?events?|baaki\s+events?|all\s+events?|saare\s+events?|sare\s+events?|list\s+all|aur\s+kya\s+hua|kya\s+kya\s+events?)\b",
    re.IGNORECASE,
)

EVENT_FOLLOWUP_PATTERN = re.compile(
    r"\b(kab|when|date|dates|schedule|time|timing|fees?|fee|cost|price|paisa|eligible|eligibility|participate|attend|quiz|rounds?|phase|phases|first\s+round|final\s+round|second\s+round|team\s+size|how\s+many\s+students|prizes?|prize|money|winners?|winner|jeeta|guest|speaker|topics?|technologies?|technology|tech|discussed|sikhaya|taught|covered|benefit|participants?|registered|venue|where|kahan|kaha|hall|lab|interview\s+domains?|selection|selected|trainees?|permanent|format|apply|process)\b",
    re.IGNORECASE,
)

TEAM_PATTERN = re.compile(
    r"\b(team\s+structure|hierarchy|reports\s+to|designation|designations|department|president|secretary|coordinator|leadership|roles?)\b",
    re.IGNORECASE,
)

SOCIETY_PATTERN = re.compile(
    r"\b(join|apply|recruitment|recruit|rule|rules|faq|faqs|about\s+ccc|society\s+info|how\s+to\s+join|official|established|founded|what\s+is\s+(the\s+)?(cloud\s+computing\s+cell|ccc)|ccc\s+kya\s+hai)\b",
    re.IGNORECASE,
)

PERSON_QUESTION_PATTERN = re.compile(
    r"\b(who\s+is|kaun\s+hai|kon\s+hai|kaun\s+he|kon\s+he|member|members|students?|developers?|designers?|people|log)\b",
    re.IGNORECASE,
)

GREETING_ONLY_PATTERN = re.compile(
    r"^\s*(hi+|hii+|hello+|hey+|heyy+|namaste|hola|good\s+(morning|afternoon|evening)|yo)\s*[!.,?]*\s*$",
    re.IGNORECASE,
)

STOP_NAME_TOKENS = {
    "who", "is", "are", "the", "of", "in", "at", "for", "to", "tell", "me",
    "about", "what", "does", "do", "list", "all", "ccc", "xcc", "cloud",
    "computing", "cell", "member", "members", "domain", "domains", "event",
    "events", "project", "projects", "role", "roles", "structure", "organise",
    "organize", "show", "find", "kaun", "kon", "hai", "hain", "ke", "ka", "ki",
    "ko", "mein", "me", "kitne", "kitna", "log", "batao", "bata", "dede", "dedo",
    "de", "bhi", "kya", "kaisa", "kaisi", "kaise", "insaan", "uska", "uski",
    "uske", "unka", "unki", "unke", "his", "her", "their", "them", "she", "he",
    "github", "linkedin", "portfolio", "link", "links", "contact", "details",
    "detail", "info", "profile", "share", "give", "send", "please", "yes", "haan",
    "aur", "more", "next", "upcoming", "many", "how", "number", "total", "count",
    "sabhi", "every", "each", "skills", "skill", "bio", "worked", "on", "built",
    "hi", "hii", "hiii", "hello", "hey", "heyy", "namaste", "hola", "yo",
}


@dataclass
class QueryAnalysis:
    intent: str
    search_term: str = ""
    query_type: str = "general"
    requested_links: list[str] = field(default_factory=list)
    requested_member: str = ""
    include_details: bool = False


def _get_llm():
    from langchain_google_genai import ChatGoogleGenerativeAI

    return ChatGoogleGenerativeAI(
        model=settings.gemini_model,
        google_api_key=settings.google_api_key,
    )


def _invoke_openai_compatible(
    url: str,
    api_key: str,
    model: str,
    prompt: str,
    timeout: int = 20,
) -> str:
    payload = json.dumps(
        {
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.2,
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "User-Agent": "CCC-Chatbot/0.1",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    choices = data.get("choices") or []
    if not choices:
        return ""
    message = choices[0].get("message") or {}
    return _content_to_text(message.get("content", "")).strip()


def _invoke_llm(prompt: str) -> str:
    """Try configured LLM providers in order (Gemini -> Groq -> OpenRouter)."""
    last_error: Exception | None = None
    for provider in settings.configured_llm_providers:
        try:
            if provider == "gemini":
                response = _get_llm().invoke(prompt)
                text = _content_to_text(response.content).strip()
            elif provider == "groq":
                text = _invoke_openai_compatible(
                    url="https://api.groq.com/openai/v1/chat/completions",
                    api_key=settings.groq_api_key or "",
                    model=settings.groq_model,
                    prompt=prompt,
                )
            elif provider == "openrouter":
                text = _invoke_openai_compatible(
                    url="https://openrouter.ai/api/v1/chat/completions",
                    api_key=settings.openrouter_api_key or "",
                    model=settings.openrouter_model,
                    prompt=prompt,
                )
            else:
                continue

            if text:
                return text
            logger.warning("LLM provider '%s' returned empty response; trying next.", provider)
        except urllib.error.HTTPError as exc:
            last_error = exc
            logger.warning(
                "LLM provider '%s' failed with HTTP %s; trying next provider.",
                provider,
                exc.code,
            )
        except Exception as exc:
            last_error = exc
            logger.warning(
                "LLM provider '%s' failed (%s); trying next provider.",
                provider,
                type(exc).__name__,
            )

    if last_error is not None:
        raise last_error
    raise RuntimeError("No LLM provider is configured or returned text.")


def _content_to_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and item.get("type") == "text":
                text = item.get("text", "")
                if text:
                    parts.append(str(text))
        return "\n".join(parts)
    return str(content)


def _extract_json(text: str) -> dict[str, Any] | None:
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if not match:
        return None
    raw = match.group(0)
    for candidate in (raw, re.sub(r'[\r\n]+', '', raw)):
        try:
            data = json.loads(candidate, strict=False)
            if isinstance(data, dict):
                return {str(k).strip(): v for k, v in data.items()}
        except Exception:
            continue
    return None


def _format_history(history: list[dict[str, str]] | None) -> str:
    if not history:
        return ""
    lines = []
    for msg in history[-12:]:
        label = "User" if msg.get("role") == "user" else "Ira"
        text = (msg.get("text") or "").strip()
        if text:
            lines.append(f"{label}: {text}")
    return "\n".join(lines)


def detect_requested_links(
    question: str, history: list[dict[str, str]] | None = None
) -> list[str]:
    """Return specific link types requested, ['all'] for generic link requests, or []."""
    specific = [
        name for name, pat in SPECIFIC_LINK_PATTERNS.items() if pat.search(question)
    ]
    if specific:
        return specific

    if GENERAL_LINK_PATTERN.search(question):
        return ["all"]

    # If user replied affirmatively ("yes", "dede", "haan") to an assistant offer mentioning links
    if AFFIRMATIVE_OFFER_PATTERN.search(question) and history:
        last_assistant = next(
            (m.get("text", "") for m in reversed(history) if m.get("role") != "user"),
            "",
        )
        offered_specific = [
            name
            for name, pat in SPECIFIC_LINK_PATTERNS.items()
            if pat.search(last_assistant)
        ]
        if offered_specific:
            return offered_specific
        if re.search(r"\b(links?|profiles?|contact|connect)\b", last_assistant, re.IGNORECASE):
            return ["all"]

    return []


def wants_links(
    question: str, history: list[dict[str, str]] | None = None
) -> bool:
    """Backwards-compatible boolean helper."""
    return bool(detect_requested_links(question, history))


def _extract_domain_keyword(text: str) -> str | None:
    low = text.lower()
    # Check longest keys first (e.g. "machine learning" before "ai")
    for kw in sorted(DOMAIN_KEYWORDS, key=len, reverse=True):
        if kw == "cloud" and re.search(r"\bcloud\s+computing\s+cell\b", low):
            continue
        if re.search(rf"\b{re.escape(kw)}\b", low):
            return DOMAIN_KEYWORDS[kw]
    return None


def _extract_simple_term(question: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9/+&\s-]", " ", question)
    tokens = [
        tok
        for tok in cleaned.split()
        if tok.lower() not in STOP_NAME_TOKENS and len(tok) > 1
    ]
    return " ".join(tokens).strip()


def _extract_all_event_names(text: str) -> list[str]:
    """Return unique canonical event names mentioned in text."""
    found: list[str] = []
    from backend.database.queries import EVENT_ALIASES

    low = text.lower()
    for canonical, aliases in EVENT_ALIASES.items():
        if any(
            re.search(rf"(?<![a-z0-9]){re.escape(alias)}(?![a-z0-9])", low)
            for alias in aliases
        ):
            found.append(canonical)
    return found


def _infer_active_event_from_history(
    history: list[dict[str, str]] | None,
) -> str | None:
    """Recover the most recently discussed single CCC event name from recent conversation."""
    if not history:
        return None
    for msg in reversed(history[-10:]):
        text = (msg.get("text") or "").strip()
        if not text:
            continue
        events_found = _extract_all_event_names(text)
        # Only treat an event as "active" when the user asked about it OR the assistant focused on a single event
        if msg.get("role") == "user" and len(events_found) == 1:
            return events_found[0]
        if msg.get("role") != "user" and len(events_found) == 1:
            return events_found[0]
        if msg.get("role") == "user" and len(events_found) == 0 and EVENT_PATTERN.search(text):
            # User asked about general events (e.g., "What events does CCC organize?") — don't lock onto a list item
            return None
    return None


def _is_recent_topic_event(history: list[dict[str, str]] | None) -> bool:
    if not history:
        return False
    for msg in reversed(history[-4:]):
        text = (msg.get("text") or "").strip()
        if not text:
            continue
        if extract_event_name(text):
            return True
        if msg.get("role") == "user" and (
            EVENT_PATTERN.search(text) or SOCIETY_PATTERN.search(text)
        ):
            return True
        if msg.get("role") == "user" and re.search(
            r"\b(kaun\s+hai|who\s+is|github|linkedin|portfolio|members?)\b",
            text,
            re.IGNORECASE,
        ):
            return False
    return False


def _infer_active_member_from_history(
    history: list[dict[str, str]] | None,
) -> str:
    """Recover the most recently discussed member name from recent turns."""
    if not history:
        return ""

    # First check assistant messages for bolded single-member profile headers like "**Shubham Pandey**"
    for msg in reversed(history[-8:]):
        text = (msg.get("text") or "").strip()
        role = msg.get("role", "")
        if role != "user":
            bold_matches = re.findall(r"\*\*([A-Z][a-zA-Z]+(?:\s+[A-Z][a-zA-Z]+){0,3})\*\*", text)
            # Filter out label words
            name_candidates = [
                m.strip()
                for m in bold_matches
                if m.strip().lower()
                not in {
                    "name", "role", "domain", "domains", "skills", "bio", "github",
                    "linkedin", "portfolio", "links", "year & branch", "ai/ml",
                    "app development", "backend", "frontend", "ui/ux",
                    "web development", "cloud computing",
                }
            ]
            # If the assistant discussed a single member, return that exact full name
            unique_names = list(dict.fromkeys(name_candidates))
            if len(unique_names) == 1:
                return unique_names[0]
            # If assistant listed multiple members, keep scanning for a user-named member or return comma list
            if len(unique_names) > 1 and not re.search(
                r"\b(domains?|exciting domains)\b", text, re.IGNORECASE
            ):
                return ", ".join(unique_names)
        else:
            # Skip pure greetings and follow-up user messages
            if (
                GREETING_ONLY_PATTERN.match(text)
                or AFFIRMATIVE_FOLLOWUP_PATTERN.match(text)
                or PRONOUN_PATTERN.search(text)
            ):
                continue
            domain_kw = _extract_domain_keyword(text)
            if domain_kw:
                return domain_kw
            term = _extract_simple_term(text)
            if term:
                return term
    return ""


def _infer_previous_domain_or_filter(
    history: list[dict[str, str]] | None,
) -> tuple[str, str]:
    """Recover previous (intent, term) from recent user turns."""
    if not history:
        return "GENERAL_QUERY", ""
    for msg in reversed(history[-8:]):
        if msg.get("role") != "user":
            continue
        text = (msg.get("text") or "").strip()
        if not text or AFFIRMATIVE_FOLLOWUP_PATTERN.match(text) or PRONOUN_PATTERN.search(text):
            continue
        prev = _keyword_classify_structured(text, history=None)
        if prev.intent != "GENERAL_QUERY":
            return prev.intent, prev.search_term or prev.requested_member
    return "GENERAL_QUERY", ""


def _keyword_classify_structured(
    question: str, history: list[dict[str, str]] | None = None
) -> QueryAnalysis:
    q = question.strip()
    q_low = q.lower()

    if GREETING_ONLY_PATTERN.match(q):
        return QueryAnalysis(intent="GENERAL_QUERY", query_type="general")

    req_links = detect_requested_links(q, history)
    include_details = bool(DETAILS_PATTERN.search(q))
    is_count = bool(COUNT_PATTERN.search(q))
    is_list_followup = bool(LIST_FOLLOWUP_PATTERN.search(q))
    has_pronoun = bool(PRONOUN_PATTERN.search(q))
    is_affirmative = bool(AFFIRMATIVE_FOLLOWUP_PATTERN.match(q))
    domain_kw = _extract_domain_keyword(q)
    term = _extract_simple_term(q)
    explicit_event = extract_event_name(q)
    wants_all_or_other_events = bool(OTHER_EVENTS_PATTERN.search(q_low))

    # -1. Asking for all / other events ("NIMBUS ke alawa", "aur kaunse events?", "other events", "saare events")
    if wants_all_or_other_events and (
        EVENT_PATTERN.search(q_low) or explicit_event or (history and _is_recent_topic_event(history))
    ):
        return QueryAnalysis(
            intent="EVENT_INFO",
            search_term="all_events",
            query_type="event",
        )

    # 0. Explicit CCC event / workshop / recruitment drive ("NIMBUS kya tha?", "DevClash rounds", "SPOCC'24")
    if explicit_event:
        return QueryAnalysis(
            intent="EVENT_INFO",
            search_term=explicit_event,
            query_type="event",
        )

    # 0b. Event-specific short follow-up ("Kab hua tha?", "Fees?", "Kaun eligible tha?", "Quiz bhi tha?", "Winners?", "Venue?", "Technologies?")
    if history and _is_recent_topic_event(history) and EVENT_FOLLOWUP_PATTERN.search(q_low) and not (
        req_links or PROJECT_PATTERN.search(q_low)
    ):
        active_event = _infer_active_event_from_history(history)
        return QueryAnalysis(
            intent="EVENT_INFO",
            search_term=active_event or q,
            query_type="event",
        )

    # 0c. General FAQ questions about workshops/AWS/prizes/joining/non-coding/recent events
    if re.search(r"\b(aws\s+sikhate|teach\s+aws|does\s+ccc\s+teach|workshops?\s+attend|first[\s-]*year.*workshop|non-coding|coding\s+competition|most\s+recent\s+event|latest\s+event)\b", q_low):
        return QueryAnalysis(
            intent="EVENT_INFO",
            search_term=q,
            query_type="event",
        )

    # 1. Domain count question ("CCC mein kitne domains hain?")
    if is_count and re.search(r"\bdomains?\b", q_low) and not domain_kw and not re.search(r"\b(members?|log|people|students?)\b", q_low):
        return QueryAnalysis(
            intent="DOMAIN_INFO",
            search_term="all",
            query_type="count",
        )

    # 2. All-domain member counts ("Sabhi domains mein kitne members hain?")
    if is_count and re.search(r"\b(sabhi|all|each|every|har)\b", q_low) and re.search(r"\bdomains?\b", q_low):
        return QueryAnalysis(
            intent="MEMBER_LOOKUP",
            search_term="all_domains",
            query_type="count",
        )

    # 3. Domain-specific member count ("ML mein kitne members/log hain?", "Backend mein kitne members hain?")
    if is_count and domain_kw:
        return QueryAnalysis(
            intent="MEMBER_LOOKUP",
            search_term=domain_kw,
            query_type="count",
        )

    # 4. General member count ("CCC mein kitne members hain?")
    if is_count and re.search(r"\b(members?|log|people|students?|developers?|designers?)\b", q_low):
        return QueryAnalysis(
            intent="MEMBER_LOOKUP",
            search_term=term,
            query_type="count",
        )

    # 5. Short list follow-up ("Kaun kaun?", "who all?")
    if is_list_followup and history:
        prev_intent, prev_term = _infer_previous_domain_or_filter(history)
        if prev_term:
            return QueryAnalysis(
                intent="MEMBER_LOOKUP",
                search_term=prev_term,
                query_type="list",
            )
        return QueryAnalysis(intent=prev_intent, search_term="", query_type="list")

    # 6. Project queries ("Shubham ke projects?", "Uske projects?", "AI/ML projects")
    if PROJECT_PATTERN.search(q_low) and not req_links:
        if has_pronoun and history:
            active = _infer_active_member_from_history(history)
            return QueryAnalysis(
                intent="PROJECT_INFO",
                search_term=active,
                query_type="projects",
                requested_member=active if active and active not in DOMAIN_KEYWORDS.values() else "",
            )
        # Check if a specific person name was given (not just a domain)
        person_term = "" if (term and domain_kw and term.lower() in domain_kw.lower()) else term
        return QueryAnalysis(
            intent="PROJECT_INFO",
            search_term=domain_kw or term,
            query_type="projects",
            requested_member=person_term if not domain_kw else "",
        )

    # 7. Link requests ("Shubham ka GitHub?", "GitHub?", "Uska LinkedIn do", "dede")
    if req_links:
        # Resolve member from current message or history
        candidate_term = term
        if (not candidate_term or has_pronoun or is_affirmative) and history:
            active = _infer_active_member_from_history(history)
            if active:
                candidate_term = active
        return QueryAnalysis(
            intent="MEMBER_LOOKUP",
            search_term=candidate_term,
            query_type="links",
            requested_links=req_links,
            requested_member=candidate_term,
            include_details=include_details,
        )

    # 8. Pronoun or short affirmative follow-up ("Kaisa insaan hai?", "aur?", "more", "yes")
    if (has_pronoun or is_affirmative) and history and not domain_kw:
        active = _infer_active_member_from_history(history)
        if active:
            return QueryAnalysis(
                intent="MEMBER_LOOKUP",
                search_term=active,
                query_type="profile",
                requested_links=[],
                requested_member=active,
                include_details=True,
            )

    # 9. Events
    if EVENT_PATTERN.search(q_low):
        return QueryAnalysis(intent="EVENT_INFO", search_term=term or q, query_type="event")

    # 10. Team structure / leadership
    if TEAM_PATTERN.search(q_low):
        return QueryAnalysis(intent="TEAM_STRUCTURE", search_term=term, query_type="team")

    # 11. Domain + member query ("ML domain ke members kaun hain?", "2nd year backend developers")
    has_year = bool(re.search(r"\b(1st|2nd|3rd|4th|first|second|third|fourth|final)[\s-]*year?\b", q_low))
    if domain_kw:
        if has_year or PERSON_QUESTION_PATTERN.search(q_low):
            return QueryAnalysis(
                intent="MEMBER_LOOKUP",
                search_term=f"{q}" if has_year else domain_kw,
                query_type="list",
            )
        return QueryAnalysis(
            intent="DOMAIN_INFO",
            search_term=domain_kw,
            query_type="domain_info",
        )

    # 12. Year-based or person-based member lookup ("Shubham kaun hai?", "2nd year members")
    if has_year or PERSON_QUESTION_PATTERN.search(q_low):
        search = q if has_year else term
        return QueryAnalysis(
            intent="MEMBER_LOOKUP",
            search_term=search,
            query_type="list" if has_year or re.search(r"\b(members?|students?|developers?|designers?|log|people)\b", q_low) else "profile",
            requested_member=term if not has_year else "",
            include_details=include_details,
        )

    # 13. General domain info ("domains kya hain?", "roadmap")
    if re.search(r"\b(domains?|tracks?|roadmap|learn)\b", q_low):
        return QueryAnalysis(
            intent="DOMAIN_INFO",
            search_term=term,
            query_type="domain_info",
        )

    # 14. Society info / FAQs
    if SOCIETY_PATTERN.search(q_low):
        return QueryAnalysis(
            intent="SOCIETY_INFO",
            search_term=q,
            query_type="society",
        )

    # 15. Bare unknown domain/topic question like "Tell me about Blockchain domain" handled above; fallback general
    return QueryAnalysis(
        intent="GENERAL_QUERY",
        search_term=q,
        query_type="general",
    )


def _keyword_classify(
    question: str, history: list[dict[str, str]] | None = None
) -> tuple[str, str]:
    analysis = _keyword_classify_structured(question, history)
    return analysis.intent, analysis.search_term


def classify_query_structured(
    question: str, history: list[dict[str, str]] | None = None
) -> QueryAnalysis:
    """Classify query using Gemini when available, with strict deterministic fallback and post-validation."""
    # Compute rule-based hints so specific link requests, counts, and follow-ups are always reliable.
    fallback = _keyword_classify_structured(question, history)
    if GREETING_ONLY_PATTERN.match(question):
        return fallback

    history_text = _format_history(history)
    if settings.llm_configured:
        history_block = (
            f"Recent conversation:\n{history_text}\n\n"
            if history_text
            else ""
        )
        prompt = (
            "You are the intent classifier for Cloud Computing Cell (CCC) college society chatbot (Ira).\n"
            "Classify the LATEST user message using the COMPLETE conversation history.\n\n"
            "INTENTS:\n"
            "- MEMBER_LOOKUP: Questions about a person's profile, skills, bio, designation, year, branch, domain member lists, domain member counts, LinkedIn, GitHub, portfolio, or contact details.\n"
            "- DOMAIN_INFO: Technical domains, 'what is ML', roadmaps, or how many domains CCC has.\n"
            "- EVENT_INFO: Events, workshops, hackathons, next/upcoming event.\n"
            "- PROJECT_INFO: Society projects, projects by a specific member, or projects in a domain.\n"
            "- TEAM_STRUCTURE: Leadership, roles, designations, hierarchy.\n"
            "- SOCIETY_INFO: Society FAQs, joining/recruitment info, official society contact.\n"
            "- GENERAL_QUERY: Greetings or general questions.\n\n"
            "QUERY TYPES (query_type):\n"
            "- profile: Single member intro/info ('Shubham kaun hai?', 'Kaisa insaan hai?')\n"
            "- links: Asking for GitHub, LinkedIn, portfolio, or links ('GitHub?', 'Uska LinkedIn do', 'dede')\n"
            "- list: Listing multiple members ('ML domain ke members kaun hain?', 'Kaun kaun?')\n"
            "- count: Counting members or domains ('ML mein kitne members hain?', 'Sabhi domains mein kitne members hain?', 'CCC mein kitne domains hain?')\n"
            "- projects: Projects lookup ('Shubham ke projects?', 'Uske projects?')\n"
            "- domain_info: Domain explanation/info ('ML kya hai?', 'Tell me about Blockchain domain')\n"
            "- event, team, society, general\n\n"
            "CRITICAL RULES:\n"
            "1. Resolve pronouns (his, her, their, uska, uski, uske, unka) and short follow-ups ('yes', 'haan', 'dede', 'GitHub?', 'LinkedIn bhi do', 'kaun kaun?', 'aur?', 'more') using the conversation history.\n"
            "2. Put the EXACT member name (or domain name / year+domain filter) in `search_term`.\n"
            "3. For 'Sabhi domains mein kitne members hain?' set intent='MEMBER_LOOKUP', query_type='count', search_term='all_domains'.\n"
            "4. For 'CCC mein kitne domains hain?' set intent='DOMAIN_INFO', query_type='count', search_term='all'.\n"
            "5. A member's GitHub/LinkedIn request MUST be MEMBER_LOOKUP (query_type='links'), NEVER PROJECT_INFO.\n"
            "6. For requested_links, list ONLY the specific links asked: ['github'], ['linkedin'], ['portfolio'], ['all'] (for generic 'links'/'dede'), or [].\n"
            "7. For 'Uske projects?' or 'Shubham ke projects?', set intent='PROJECT_INFO', query_type='projects', requested_member='<exact member name>'.\n"
            "8. Never invent a member name. If not identifiable, leave search_term empty.\n"
            "9. Support English, Hindi, and Hinglish seamlessly.\n"
            "10. ALL questions about CCC events, workshops, competitions, recruitment drives, quizzes, prizes, eligibility, fees, or schedules (including NIMBUS, DevClash, TechBuzz, React-ion, SPOCC, CloudSplore, Erudition'20, Quizard, Flutter & Firebase, AWS with Alexa, Cloud Essentials & Linux, 3rd Inception Day) MUST be classified as EVENT_INFO with the exact event name in `search_term`.\n"
            "11. Follow-up questions during an event discussion (e.g., 'Kab hua tha?', 'Fees?', 'Kaun eligible tha?', 'Quiz bhi tha?', 'Rounds?', 'First round?', 'Final round?', 'Team size?', 'Prizes?', 'Guest kaun tha?', 'Topics?', 'Venue?', 'Participants?', 'Phases?', 'Interview domains?', 'Selection numbers?', 'Winners?', 'Format?') MUST stay EVENT_INFO with the active event name in `search_term`.\n"
            "12. Questions like 'CCC mein AWS sikhate hain?', 'First year wale workshops attend kar sakte hain?', 'Does CCC organize non-coding events?', 'What is the most recent event?' MUST be EVENT_INFO (NOT MEMBER_LOOKUP or DOMAIN_INFO).\n\n"
            "Return ONLY valid JSON:\n"
            '{"intent":"MEMBER_LOOKUP","query_type":"links","search_term":"Shubham Pandey","requested_member":"Shubham Pandey","requested_links":["github"],"include_details":false}\n\n'
            f"{history_block}"
            f"Latest message: {question}"
        )
        try:
            content = _invoke_llm(prompt)
            parsed = _extract_json(content)
            if parsed and parsed.get("intent") in VALID_INTENTS:
                intent = str(parsed["intent"])
                query_type = str(parsed.get("query_type") or fallback.query_type)
                if query_type not in VALID_QUERY_TYPES:
                    query_type = fallback.query_type
                search_term = str(parsed.get("search_term") or "").strip()
                req_member = str(parsed.get("requested_member") or "").strip()
                raw_links = parsed.get("requested_links")
                if isinstance(raw_links, list):
                    req_links = [
                        str(x).lower().strip()
                        for x in raw_links
                        if str(x).lower().strip() in {"github", "linkedin", "portfolio", "all"}
                    ]
                else:
                    req_links = fallback.requested_links

                # Guardrail: if user explicitly named a specific link (e.g. "GitHub?"), enforce exact match.
                explicit_links = [
                    name
                    for name, pat in SPECIFIC_LINK_PATTERNS.items()
                    if pat.search(question)
                ]
                if explicit_links:
                    req_links = explicit_links
                    if not PROJECT_PATTERN.search(question):
                        intent = "MEMBER_LOOKUP"
                        query_type = "links"
                elif not req_links and fallback.requested_links:
                    req_links = fallback.requested_links

                # Guardrail: asking for all / other events ("ke alawa", "other events", "aur kaunse events")
                if OTHER_EVENTS_PATTERN.search(question) and (
                    EVENT_PATTERN.search(question)
                    or extract_event_name(question)
                    or (history and _is_recent_topic_event(history))
                ):
                    intent = "EVENT_INFO"
                    query_type = "event"
                    search_term = "all_events"
                # Guardrail: preserve explicit CCC event name / event follow-up routing
                elif (explicit_ev := extract_event_name(question)):
                    intent = "EVENT_INFO"
                    query_type = "event"
                    search_term = explicit_ev
                elif fallback.intent == "EVENT_INFO" and fallback.search_term and (
                    extract_event_name(fallback.search_term)
                    and history
                    and _is_recent_topic_event(history)
                    and EVENT_FOLLOWUP_PATTERN.search(question)
                ):
                    intent = "EVENT_INFO"
                    query_type = "event"
                    search_term = fallback.search_term

                # Guardrail: preserve count intent when question asks "kitne / how many / count"
                if COUNT_PATTERN.search(question) and query_type != "count":
                    query_type = "count"
                    if not search_term and fallback.search_term:
                        search_term = fallback.search_term

                # Guardrail: if follow-up returned empty search_term, recover from fallback history scan
                if not search_term and fallback.search_term:
                    search_term = fallback.search_term
                if not req_member and fallback.requested_member:
                    req_member = fallback.requested_member

                include_details = bool(parsed.get("include_details")) or bool(
                    DETAILS_PATTERN.search(question)
                )

                return QueryAnalysis(
                    intent=intent,
                    search_term=search_term,
                    query_type=query_type,
                    requested_links=req_links,
                    requested_member=req_member,
                    include_details=include_details,
                )
            logger.warning("LLM classifier returned invalid JSON/intent: %s", content[:200])
        except Exception as exc:
            logger.warning("LLM classification failed (%s); using fallback.", type(exc).__name__)

    return fallback


def classify_query(
    question: str, history: list[dict[str, str]] | None = None
) -> tuple[str, str]:
    """Backwards-compatible wrapper returning (intent, search_term)."""
    analysis = classify_query_structured(question, history)
    return analysis.intent, analysis.search_term


def format_member(
    member: Member,
    include_links: bool = False,
    requested_links: list[str] | None = None,
    include_skills: bool = False,
) -> str:
    """Format only fields that exist on the member record and were requested."""
    domain_names = ", ".join(d.name for d in member.domains) if member.domains else "Not listed"
    meta = [x for x in (member.designation, member.year, member.branch, member.college) if x]
    line = f"- **{member.name}**"
    if meta:
        line += f" — {' | '.join(meta)}"
    parts = [line, f"  Domains: {domain_names}"]
    if include_skills:
        if member.technical_skills:
            parts.append(f"  Skills: {member.technical_skills}")
        if member.bio:
            parts.append(f"  Bio: {member.bio}")

    # Determine exact link fields to include
    if requested_links is None:
        selected = ["all"] if include_links else []
    else:
        selected = requested_links

    if selected:
        allow_all = "all" in selected
        links = []
        missing = []
        if allow_all or "github" in selected:
            if member.github_url:
                links.append(f"GitHub: {member.github_url}")
            elif "github" in selected:
                missing.append("GitHub")
        if allow_all or "linkedin" in selected:
            if member.linkedin_url:
                links.append(f"LinkedIn: {member.linkedin_url}")
            elif "linkedin" in selected:
                missing.append("LinkedIn")
        if allow_all or "portfolio" in selected:
            if member.portfolio_url:
                links.append(f"Portfolio: {member.portfolio_url}")
            elif "portfolio" in selected:
                missing.append("Portfolio")
        if links:
            parts.append(f"  Links: {' | '.join(links)}")
        if missing:
            parts.append(f"  Not in records: {', '.join(missing)}")
    return "\n".join(parts)


def format_domain(domain: Domain, member_count: int | None = None) -> str:
    parts = [f"- **{domain.name}**"]
    if member_count is not None:
        parts.append(f"  Members (publicly listed): {member_count}")
    else:
        consented_count = sum(1 for m in domain.members if m.sharing_consent)
        parts.append(f"  Members (publicly listed): {consented_count}")
    if domain.description:
        parts.append(f"  Description: {domain.description}")
    if domain.key_technologies:
        parts.append(f"  Key Technologies: {domain.key_technologies}")
    if domain.prerequisites:
        parts.append(f"  Prerequisites: {domain.prerequisites}")
    if domain.learning_roadmap:
        parts.append(f"  Roadmap: {domain.learning_roadmap}")
    if domain.useful_resources:
        parts.append(f"  Resources: {domain.useful_resources}")
    if domain.lead and domain.lead.sharing_consent:
        parts.append(f"  Lead: {domain.lead.name}")
    return "\n".join(parts)


def format_event(event: Event) -> str:
    parts = [f"- **{event.name}**"]
    meta = [x for x in (event.event_type, str(event.event_date) if event.event_date else None, event.status) if x]
    if meta:
        parts.append(f"  Details: {' | '.join(meta)}")
    if event.description:
        parts.append(f"  Description: {event.description}")
    if event.domains:
        parts.append(f"  Domains: {', '.join(d.name for d in event.domains)}")
    if event.outcome:
        parts.append(f"  Highlights: {event.outcome}")
    if event.registration_url:
        parts.append(f"  Link: {event.registration_url}")
    return "\n".join(parts)


def format_project(project: Project) -> str:
    parts = [f"- **{project.name}**"]
    if project.domain:
        parts.append(f"  Domain: {project.domain.name}")
    if project.status:
        parts.append(f"  Status: {project.status}")
    if project.description:
        parts.append(f"  Description: {project.description}")
    if project.tech_stack:
        parts.append(f"  Tech Stack: {project.tech_stack}")
    if project.lead and project.lead.sharing_consent:
        parts.append(f"  Lead: {project.lead.name}")
    consented_team = [m.name for m in project.members if m.sharing_consent]
    if consented_team:
        parts.append(f"  Team: {', '.join(consented_team)}")
    if project.outcome:
        parts.append(f"  Outcome: {project.outcome}")
    if project.github_url:
        parts.append(f"  Link: {project.github_url}")
    return "\n".join(parts)


def format_society_info(info: SocietyInfo) -> str:
    parts = [f"- **[{info.category}] {info.question}**", f"  {info.approved_answer}"]
    if info.relevant_link:
        parts.append(f"  Link: {info.relevant_link}")
    return "\n".join(parts)


def format_team_role(role: TeamStructure) -> str:
    parts = [f"- **{role.designation}** — {role.department}"]
    if role.current_holder and role.current_holder.sharing_consent:
        parts.append(f"  Current Holder: {role.current_holder.name}")
    if role.reports_to:
        parts.append(f"  Reports To: {role.reports_to}")
    if role.role_description:
        parts.append(f"  Description: {role.role_description}")
    if role.responsibilities:
        parts.append(f"  Responsibilities: {role.responsibilities}")
    if role.official_link:
        parts.append(f"  Link: {role.official_link}")
    return "\n".join(parts)


def generate_answer(
    question: str,
    intent: str,
    context: str,
    has_data: bool,
    history: list[dict[str, str]] | None = None,
    db_error: bool = False,
) -> tuple[str, bool]:
    # Never let Gemini rewrite or mask a database outage.
    if db_error:
        return context, False

    if GREETING_ONLY_PATTERN.match(question) and not settings.llm_configured:
        return (
            "Hi! I'm Ira, the Cloud Computing Cell (CCC) assistant. "
            "Ask me about our domains, members, events, workshops, or SPOCC recruitment!",
            False,
        )

    if not settings.llm_configured:
        return context, False

    history_text = _format_history(history)
    greeting_rule = (
        "9. This is a continuing conversation — do NOT greet again ('Hi/Hello/Welcome')! "
        "Directly answer the follow-up naturally.\n"
        if history_text
        else "9. Keep any greeting brief and natural.\n"
    )
    system_instructions = (
        "You are Ira, the official assistant for Cloud Computing Cell (CCC), a college technical society.\n"
        "Strict rules:\n"
        "1. Speak naturally to students/visitors — NEVER mention internal files, Excel sheets, databases, "
        "table names, internal IDs/codes (like D-AI-ML or M001), draft counts, or re-importing.\n"
        "2. For CCC-specific facts (members, counts, roles, events, projects, dates, links, policies), use ONLY the provided context. "
        "NEVER invent, estimate, or recalculate numbers, member names, dates, links, contact details, or policies.\n"
        "3. When asked 'kaisa hai' / 'kaisi hai' / 'how is <member>' / 'tell me about <member>' without a bio, "
        "reply in a warm, positive, natural society tone (phrases like 'talented', 'active part of the team', 'focusing on <domain>', "
        "'skilled in <skills>' are welcome — keep it friendly and grounded in their actual role/year/branch/domain/skills). "
        "Do NOT invent specific unverified facts (such as fake awards, internships, projects, hobbies, GPA, or hometown).\n"
        "4. Do NOT claim a matched result is 'the only' item in CCC when other items exist in the context. "
        "When the context includes multiple grouped domains (for example Web Development along with Frontend and Backend) "
        "or a 'Combined unique total', include ALL listed domains, ALL listed members, and the combined unique total — "
        "never drop or filter out domains/members that are present in the context.\n"
        "5. If the user asks about a general tech concept/domain (like ML, Frontend, Cloud) and CCC hasn't "
        "published its official description yet, briefly explain the concept in 2-3 simple sentences and clearly note "
        "that CCC's official roadmap/details aren't published yet.\n"
        "6. Keep answers concise, accurate, and well-structured. Match the user's language (English, Hindi, or Hinglish).\n"
        "7. Return ONLY the links present in the context. If the context lists only GitHub, return only GitHub. "
        "When the context notes which link types are available on request, only mention those exact link types — never mention portfolio, email, or phone if not listed.\n"
        "8. If a requested field (such as bio, project, portfolio, event, or unknown member/domain) is not in the records, state that clearly and honestly.\n"
        "10. HISTORICAL EVENT RULES: Preserve all event dates, fees (e.g. ₹150), prizes (e.g. ₹1,000, ₹800, ₹500), winner names, speaker names, counts, and spellings EXACTLY as given in the context. "
        "Treat past/historical events (such as NIMBUS, DevClash, TechBuzz, React-ion, SPOCC'24, CloudSplore 2022, Erudition'20, Quizard, etc.) as historical — NEVER imply registration is currently open. "
        "NEVER claim which event is the most recent unless chronology is explicitly verified in context; for current/upcoming event announcements, direct users to the official CCC website.\n"
        f"{greeting_rule}"
    )
    history_block = f"Recent conversation:\n{history_text}\n\n" if history_text else ""
    prompt = (
        f"{system_instructions}\n"
        f"{history_block}"
        f"Intent: {intent}\n"
        f"Context available: {has_data}\n"
        f"Context:\n{context}\n\n"
        f"Latest User Message: {question}"
    )

    try:
        answer = _invoke_llm(prompt)
        if answer:
            return answer, True
    except Exception as exc:
        logger.warning("LLM answer generation failed (%s); returning grounded context.", type(exc).__name__)
        if GREETING_ONLY_PATTERN.match(question):
            return (
                "Hi! I'm Ira, the Cloud Computing Cell (CCC) assistant. "
                "Ask me about our domains, members, events, workshops, or SPOCC recruitment!",
                False,
            )

    return context, False
