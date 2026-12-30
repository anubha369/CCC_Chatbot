import logging

from sqlalchemy.exc import SQLAlchemyError

from backend.database.connection import SessionLocal
from backend.database.member_queries import get_all_members
from backend.database.queries import (
    DOMAIN_GROUPS,
    count_unique_members_by_domain,
    extract_event_name,
    get_all_domains,
    get_domain_member_counts,
    get_domains_by_query,
    get_events,
    get_member_projects,
    get_member_stats,
    get_projects,
    get_society_info,
    get_team_structure,
    resolve_domain_alias,
    search_event_faqs,
    search_members,
)
from backend.graph.state import ChatState
from backend.rag.retrieval import retrieve_context
from backend.services.response import (
    classify_query_structured,
    format_domain,
    format_event,
    format_member,
    format_project,
    format_society_info,
    format_team_role,
    generate_answer,
)

logger = logging.getLogger(__name__)

DB_ERROR_MESSAGE = (
    "I'm having trouble accessing CCC's records right now. Please try again in a moment."
)


def _db_error_state(source: str) -> dict:
    return {
        "context": DB_ERROR_MESSAGE,
        "sources": [source],
        "has_data": False,
        "db_error": True,
    }


def _join_labels(labels: list[str]) -> str:
    if len(labels) == 1:
        return labels[0]
    if len(labels) == 2:
        return f"{labels[0]} and {labels[1]}"
    return ", ".join(labels[:-1]) + f", and {labels[-1]}"


def understand_query(state: ChatState) -> dict:
    analysis = classify_query_structured(state["question"], state.get("history"))
    return {
        "intent": analysis.intent,
        "query_type": analysis.query_type,
        "search_term": analysis.search_term,
        "requested_links": analysis.requested_links,
        "requested_member": analysis.requested_member,
        "include_details": analysis.include_details,
        "db_error": False,
    }


def member_node(state: ChatState) -> dict:
    term = (state.get("search_term") or "").strip()
    query_type = state.get("query_type") or "profile"
    requested_links = state.get("requested_links") or []
    include_details = bool(state.get("include_details"))

    try:
        with SessionLocal() as db:
            stats = get_member_stats(db)
            if stats["consented_members"] == 0:
                return {
                    "context": (
                        "Public member profiles are not available right now because member "
                        "sharing permissions are still pending verification. Once profiles are "
                        "approved, I can share their role, domain, skills, and available links."
                    ),
                    "sources": ["database:members"],
                    "has_data": False,
                    "db_error": False,
                }

            # Exact SQL-aggregated count queries
            if query_type == "count":
                if not term or term == "all_domains":
                    counts = get_domain_member_counts(db)
                    lines = [
                        f"Total publicly listed CCC members: {stats['consented_members']}",
                        "Member counts by domain (from current CCC records):",
                    ]
                    for row in counts:
                        lines.append(f"- {row['name']}: {row['member_count']} member(s)")
                    return {
                        "context": "\n".join(lines),
                        "sources": ["database:domains", "database:members"],
                        "has_data": True,
                        "db_error": False,
                    }

                domain_counts = get_domain_member_counts(db, domain_query=term)
                if domain_counts:
                    lines = ["Member count(s) from current CCC records:"]
                    for row in domain_counts:
                        lines.append(f"- {row['name']}: {row['member_count']} member(s)")
                    if len(domain_counts) > 1:
                        unique_total = count_unique_members_by_domain(db, term)
                        lines.append(
                            f"Combined unique total across these domains: {unique_total} member(s)"
                        )
                        lines.append(
                            "Note: Include ALL listed domain counts above AND the combined unique total in your answer."
                        )
                    return {
                        "context": "\n".join(lines),
                        "sources": ["database:domains", "database:members"],
                        "has_data": True,
                        "db_error": False,
                    }

                matched = search_members(db, term)
                return {
                    "context": (
                        f"According to current CCC records, {len(matched)} publicly listed member(s) "
                        f"matched '{term}'."
                    ),
                    "sources": ["database:members"],
                    "has_data": bool(matched),
                    "db_error": False,
                }

            # If a link follow-up couldn't identify a member, ask cleanly instead of dumping all 36 members
            if query_type == "links" and not term:
                return {
                    "context": "Which CCC member's links would you like me to share? Please mention their name.",
                    "sources": ["database:members"],
                    "has_data": False,
                    "db_error": False,
                }

            members = search_members(db, term) if term else list(get_all_members(db))

            if not members:
                msg = f"No publicly listed CCC member matched '{term}' in the current records."
                if stats["pending_consent"] > 0:
                    msg += " Some member profiles may still be pending sharing approval."
                return {
                    "context": msg,
                    "sources": ["database:members"],
                    "has_data": False,
                    "db_error": False,
                }

            show_links = requested_links if requested_links else []
            include_skills = (not show_links) and (
                len(members) == 1 or include_details
            )
            display_members = members[:40]
            lines = [f"Matching publicly listed CCC member(s) ({len(members)}):"]
            lines.extend(
                format_member(
                    m,
                    requested_links=show_links,
                    include_skills=include_skills,
                )
                for m in display_members
            )
            if len(members) > 40:
                lines.append(f"...and {len(members) - 40} more.")

            matched_domain_names = {d.name for m in display_members for d in m.domains}
            if len(matched_domain_names) > 1 and any(
                matched_domain_names.issubset(group_domains)
                for group_domains in DOMAIN_GROUPS.values()
            ):
                group_label = _join_labels(sorted(matched_domain_names))
                lines.append(
                    f"Note: ALL {len(display_members)} members above belong to this query (covering {group_label}) — "
                    "list EVERY one of them grouped clearly by domain. Do NOT omit any domain or member."
                )

            if not show_links:
                available_types = []
                if any(m.github_url for m in display_members):
                    available_types.append("GitHub")
                if any(m.linkedin_url for m in display_members):
                    available_types.append("LinkedIn")
                if any(m.portfolio_url for m in display_members):
                    available_types.append("portfolio")
                if available_types:
                    label = _join_labels(available_types)
                    lines.append(
                        f"Note: Profile links ({label}) were omitted because the user did not ask for them; "
                        f"only mention {label} as available on request. Do NOT mention any link type not listed here."
                    )

            return {
                "context": "\n".join(lines),
                "sources": ["database:members"],
                "has_data": True,
                "db_error": False,
            }
    except (SQLAlchemyError, RuntimeError):
        logger.exception("Database error in member_node for term=%r", term)
        return _db_error_state("database:members")


def domain_node(state: ChatState) -> dict:
    term = (state.get("search_term") or "").strip()
    query_type = state.get("query_type") or "domain_info"

    try:
        with SessionLocal() as db:
            all_domains = get_all_domains(db)
            counts_by_code = {
                row["domain_code"]: int(row["member_count"])
                for row in get_domain_member_counts(db)
            }
            if not all_domains:
                return {
                    "context": "No CCC domain details are published yet.",
                    "sources": ["database:domains"],
                    "has_data": False,
                    "db_error": False,
                }

            all_names = ", ".join(d.name for d in all_domains)

            if query_type == "count" or term.lower() == "all":
                lines = [f"CCC currently has {len(all_domains)} domains:"]
                for d in all_domains:
                    lines.append(format_domain(d, member_count=counts_by_code.get(d.domain_code, 0)))
                return {
                    "context": "\n".join(lines),
                    "sources": ["database:domains"],
                    "has_data": True,
                    "db_error": False,
                }

            domains = get_domains_by_query(db, term) if term else all_domains
            if not domains and term:
                canonical = resolve_domain_alias(term)
                return {
                    "context": (
                        f"CCC does not have a domain matching '{canonical or term}' in its current records. "
                        f"CCC currently has {len(all_domains)} domains: {all_names}."
                    ),
                    "sources": ["database:domains"],
                    "has_data": False,
                    "db_error": False,
                }

            heading = (
                f"Matched {len(domains)} of CCC's {len(all_domains)} domains "
                f"(all CCC domains: {all_names}):"
                if term
                else f"CCC has {len(all_domains)} domains:"
            )
            lines = [heading]
            for d in domains:
                lines.append(format_domain(d, member_count=counts_by_code.get(d.domain_code, 0)))
                has_details = any(
                    (d.description, d.key_technologies, d.prerequisites, d.learning_roadmap, d.useful_resources)
                )
                if not has_details:
                    lines.append(
                        "  Note: CCC has not published its official description or roadmap for this domain yet."
                    )
            return {
                "context": "\n".join(lines),
                "sources": ["database:domains"],
                "has_data": True,
                "db_error": False,
            }
    except (SQLAlchemyError, RuntimeError):
        logger.exception("Database error in domain_node for term=%r", term)
        return _db_error_state("database:domains")


def event_node(state: ChatState) -> dict:
    question = state["question"]
    term = (state.get("search_term") or "").strip()
    wants_all = term.lower() == "all_events"
    event_name = None if wants_all else (extract_event_name(term) or extract_event_name(question))

    try:
        with SessionLocal() as db:
            all_events = get_events(db)
            all_event_names = ", ".join(e.name for e in all_events)
            matched_events = (
                all_events
                if wants_all
                else (
                    get_events(db, event_name)
                    if event_name
                    else (get_events(db, term) if term else all_events)
                )
            )
            matched_faqs = (
                []
                if wants_all
                else search_event_faqs(
                    db,
                    question=question,
                    event_name=event_name,
                    limit=10,
                )
            )

            parts: list[str] = []
            sources: list[str] = []

            if wants_all:
                parts.append(
                    f"All {len(all_events)} documented historical CCC events (NOT currently open for registration):"
                )
                parts.extend(format_event(e) for e in all_events)
                sources.append("database:events")
            elif event_name:
                if matched_events:
                    parts.append(f"Historical CCC Event Record(s) for {event_name} (NOT currently open for registration):")
                    parts.extend(format_event(e) for e in matched_events[:5])
                    sources.append("database:events")
                if matched_faqs:
                    parts.append(f"Verified FAQs for {event_name} (preserve exact dates, amounts, names, and spellings):")
                    parts.extend(format_society_info(f) for f in matched_faqs)
                    sources.append("database:society_info")
                if all_events:
                    parts.append(
                        f"Other documented historical CCC events also in records ({len(all_events)} total): {all_event_names}."
                    )
            else:
                if matched_faqs:
                    parts.append("Relevant Verified CCC Event / Society FAQs:")
                    parts.extend(format_society_info(f) for f in matched_faqs[:10])
                    sources.append("database:society_info")
                if matched_events:
                    parts.append(f"Historical CCC Events ({len(matched_events)} matched of {len(all_events)} total — NOT currently open for registration):")
                    parts.extend(format_event(e) for e in matched_events[:13])
                    sources.append("database:events")
                elif all_events:
                    parts.append(
                        f"Documented historical CCC events ({len(all_events)} total — none are marked as currently open for registration): {all_event_names}."
                    )
                    sources.append("database:events")

            if not parts:
                return {
                    "context": (
                        "No matching CCC event details are present in the current records. "
                        "Students should check the official CCC website for current announcements."
                    ),
                    "sources": ["database:events"],
                    "has_data": False,
                    "db_error": False,
                }

            return {
                "context": "\n".join(parts),
                "sources": list(dict.fromkeys(sources)),
                "has_data": True,
                "db_error": False,
            }
    except (SQLAlchemyError, RuntimeError):
        logger.exception("Database error in event_node for term=%r event=%r", term, event_name)
        return _db_error_state("database:events")


def project_node(state: ChatState) -> dict:
    term = (state.get("search_term") or "").strip()
    requested_member = (state.get("requested_member") or "").strip()

    try:
        with SessionLocal() as db:
            # 1. Member-specific project lookup ("Shubham ke projects?", "Uske projects?")
            member_query = requested_member or ""
            if not member_query and term:
                # Check whether `term` actually matches a CCC member before treating it as a domain/project name
                potential_members = search_members(db, term)
                domain_matches = get_domains_by_query(db, term)
                if potential_members and not domain_matches:
                    member_query = term

            if member_query:
                matched_members, projects = get_member_projects(db, member_query)
                if not matched_members:
                    return {
                        "context": f"No publicly listed CCC member matched '{member_query}', so I could not check their projects.",
                        "sources": ["database:members", "database:projects"],
                        "has_data": False,
                        "db_error": False,
                    }
                names = ", ".join(m.name for m in matched_members[:5])
                if not projects:
                    return {
                        "context": (
                            f"No projects are currently linked to {names} in CCC's records. "
                            "Do NOT invent any projects."
                        ),
                        "sources": ["database:members", "database:projects"],
                        "has_data": False,
                        "db_error": False,
                    }
                lines = [f"Project(s) linked to {names} ({len(projects)}):"]
                lines.extend(format_project(p) for p in projects[:15])
                return {
                    "context": "\n".join(lines),
                    "sources": ["database:projects"],
                    "has_data": True,
                    "db_error": False,
                }

            # 2. Domain / general society project lookup
            all_projects = get_projects(db)
            if not all_projects:
                return {
                    "context": "No CCC projects are present in the current records yet. Please check back once project records are published.",
                    "sources": ["database:projects"],
                    "has_data": False,
                    "db_error": False,
                }

            domain_matches = get_domains_by_query(db, term) if term else []
            if domain_matches:
                projects = get_projects(db, domain_query=term)
            elif term:
                projects = get_projects(db, query=term)
            else:
                projects = all_projects

            if not projects:
                return {
                    "context": (
                        f"No CCC projects matched '{term}' in the current records. "
                        "Do NOT invent any projects."
                    ),
                    "sources": ["database:projects"],
                    "has_data": False,
                    "db_error": False,
                }

            lines = [f"Matched {len(projects)} of {len(all_projects)} CCC project(s):"]
            lines.extend(format_project(p) for p in projects[:15])
            return {
                "context": "\n".join(lines),
                "sources": ["database:projects"],
                "has_data": True,
                "db_error": False,
            }
    except (SQLAlchemyError, RuntimeError):
        logger.exception(
            "Database error in project_node for term=%r requested_member=%r",
            term,
            requested_member,
        )
        return _db_error_state("database:projects")


def team_node(state: ChatState) -> dict:
    term = (state.get("search_term") or "").strip()
    try:
        with SessionLocal() as db:
            all_roles = get_team_structure(db)
            if not all_roles:
                return {
                    "context": "CCC's team structure and leadership details aren't present in the current records yet.",
                    "sources": ["database:team_structure"],
                    "has_data": False,
                    "db_error": False,
                }

            roles = get_team_structure(db, term) if term else all_roles
            if not roles:
                return {
                    "context": f"No leadership role matched '{term}' in CCC's current team structure records.",
                    "sources": ["database:team_structure"],
                    "has_data": False,
                    "db_error": False,
                }

            lines = [f"Matched {len(roles)} of {len(all_roles)} CCC role(s):"]
            lines.extend(format_team_role(r) for r in roles)
            return {
                "context": "\n".join(lines),
                "sources": ["database:team_structure"],
                "has_data": True,
                "db_error": False,
            }
    except (SQLAlchemyError, RuntimeError):
        logger.exception("Database error in team_node for term=%r", term)
        return _db_error_state("database:team_structure")


def society_node(state: ChatState) -> dict:
    question = state["question"]
    term = (state.get("search_term") or "").strip()
    event_name = extract_event_name(term) or extract_event_name(question)
    parts: list[str] = []
    sources: list[str] = []

    try:
        with SessionLocal() as db:
            infos = search_event_faqs(
                db, question=question, event_name=event_name, limit=8
            )
            if not infos:
                infos = get_society_info(db, term) if term else get_society_info(db)
            if infos:
                parts.append("Approved Society Info & FAQs:")
                parts.extend(format_society_info(i) for i in infos[:8])
                sources.append("database:society_info")
    except (SQLAlchemyError, RuntimeError):
        logger.exception("Database error in society_node for term=%r", term)
        return _db_error_state("database:society_info")

    rag_hits = retrieve_context(question, top_k=3)
    if rag_hits:
        parts.append("From Society Documents:")
        for hit in rag_hits:
            parts.append(f"- [{hit['source']}] {hit['text']}")
            sources.append(f"doc:{hit['source']}")

    if not parts:
        return {
            "context": "Official CCC FAQ and society details aren't present in the current records yet. I can currently share CCC's technical domains and publicly listed members.",
            "sources": [],
            "has_data": False,
            "db_error": False,
        }

    return {
        "context": "\n".join(parts),
        "sources": list(dict.fromkeys(sources)),
        "has_data": True,
        "db_error": False,
    }


def general_node(state: ChatState) -> dict:
    question = state["question"]
    parts: list[str] = []
    sources: list[str] = []

    rag_hits = retrieve_context(question, top_k=3)
    if rag_hits:
        parts.append("Relevant Society Documents:")
        for hit in rag_hits:
            parts.append(f"- [{hit['source']}] {hit['text']}")
            sources.append(f"doc:{hit['source']}")

    try:
        with SessionLocal() as db:
            domains = get_all_domains(db)
            stats = get_member_stats(db)
            if domains:
                domain_names = ", ".join(d.name for d in domains)
                parts.append(
                    f"Cloud Computing Cell (CCC) is a college technical society with "
                    f"{len(domains)} domains ({domain_names}) and {stats['consented_members']} publicly listed members."
                )
                sources.append("database:domains")
            else:
                parts.append(
                    "Cloud Computing Cell (CCC) is a college technical society. "
                    "Ask me about domains, members, events, projects, team structure, or FAQs."
                )
    except (SQLAlchemyError, RuntimeError):
        logger.exception("Database error in general_node")
        if not parts:
            return _db_error_state("database:domains")

    return {
        "context": "\n".join(parts),
        "sources": list(dict.fromkeys(sources)),
        "has_data": bool(parts),
        "db_error": False,
    }


def format_response_node(state: ChatState) -> dict:
    answer, llm_used = generate_answer(
        question=state["question"],
        intent=state["intent"],
        context=state.get("context", ""),
        has_data=state.get("has_data", False),
        history=state.get("history"),
        db_error=bool(state.get("db_error")),
    )
    return {
        "answer": answer,
        "llm_used": llm_used,
    }
