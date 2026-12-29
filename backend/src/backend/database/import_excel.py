import argparse
import re
from datetime import date, datetime
from pathlib import Path

import pandas as pd
from sqlalchemy import delete, func, insert, select
from sqlalchemy.orm import Session

from backend.database.connection import Base, SessionLocal, engine
from backend.database.models import (
    Domain,
    Event,
    Member,
    Project,
    SocietyInfo,
    TeamStructure,
    member_domains,
)

DEFAULT_EXCEL_PATH = (
    Path(__file__).resolve().parents[4] / "data" / "CCC_Chatbot_Data.xlsx"
)

DOMAIN_ALIASES: dict[str, str] = {
    "frontend": "Frontend",
    "frontend developer": "Frontend",
    "frontend development": "Frontend",
    "backend": "Backend",
    "backend developer": "Backend",
    "backend development": "Backend",
    "ai/ml": "AI/ML",
    "ai & ml": "AI/ML",
    "ai": "AI/ML",
    "ml": "AI/ML",
    "machine learning": "AI/ML",
    "ui/ux": "UI/UX",
    "ui/ux designer": "UI/UX",
    "ui/ux design": "UI/UX",
    "app developer": "App Development",
    "app development": "App Development",
    "web developer": "Web Development",
    "web development": "Web Development",
    "cloud developer": "Cloud Computing",
    "cloud": "Cloud Computing",
    "cloud computing": "Cloud Computing",
}


def clean_str(value) -> str | None:
    if value is None or pd.isna(value):
        return None
    text = str(value).strip()
    return text if text else None


def clean_bool(value) -> bool:
    text = clean_str(value)
    if not text:
        return False
    return text.lower() in {"yes", "y", "true", "1", "approved"}


def clean_date(value) -> date | None:
    if value is None or pd.isna(value):
        return None
    parsed = pd.to_datetime(value, errors="coerce")
    return None if pd.isna(parsed) else parsed.date()


def clean_datetime(value) -> datetime | None:
    if value is None or pd.isna(value):
        return None
    parsed = pd.to_datetime(value, errors="coerce")
    return None if pd.isna(parsed) else parsed.to_pydatetime()


def split_list(value) -> list[str]:
    text = clean_str(value)
    if not text:
        return []
    return [item.strip() for item in re.split(r"[;,]", text) if item.strip()]


def normalize_domain_name(name: str) -> str:
    cleaned = name.strip()
    return DOMAIN_ALIASES.get(cleaned.lower(), cleaned)


def make_domain_code(canonical_name: str) -> str:
    slug = re.sub(r"[^A-Z0-9]+", "-", canonical_name.upper()).strip("-")
    return f"D-{slug}"[:20]


def read_sheet(excel_path: Path, sheet_name: str) -> pd.DataFrame:
    df = pd.read_excel(excel_path, sheet_name=sheet_name, dtype=object)
    return df.dropna(how="all")


def get_or_create_domain(
    db: Session,
    raw_name: str,
    domains_by_name: dict[str, Domain],
    domains_by_code: dict[str, Domain],
) -> Domain:
    canonical = normalize_domain_name(raw_name)
    key = canonical.lower()
    if key in domains_by_name:
        return domains_by_name[key]

    code = make_domain_code(canonical)
    existing = db.scalar(
        select(Domain).where(
            (Domain.domain_code == code) | (func.lower(Domain.name) == key)
        )
    )
    if existing:
        domains_by_name[existing.name.lower()] = existing
        domains_by_code[existing.domain_code] = existing
        return existing

    domain = Domain(domain_code=code, name=canonical)
    db.add(domain)
    db.flush()
    domains_by_name[key] = domain
    domains_by_code[code] = domain
    return domain


def import_excel(excel_path: Path = DEFAULT_EXCEL_PATH) -> dict[str, int]:
    if not excel_path.exists():
        raise FileNotFoundError(f"Excel file not found: {excel_path}")

    Base.metadata.create_all(bind=engine)
    counts: dict[str, int] = {}

    with SessionLocal() as db:
        members_df = read_sheet(excel_path, "01_Members")
        domains_df = read_sheet(excel_path, "02_Domains")
        society_df = read_sheet(excel_path, "03_Society_Info")
        events_df = read_sheet(excel_path, "04_Events")
        projects_df = read_sheet(excel_path, "05_Projects")
        team_df = read_sheet(excel_path, "06_Team_Structure")

        # 1. Upsert Members
        members_by_code: dict[str, Member] = {
            m.member_code: m for m in db.scalars(select(Member)).all()
        }
        member_domain_links: list[tuple[str, str | None, list[str]]] = []
        for _, row in members_df.iterrows():
            code = clean_str(row.get("Member ID"))
            name = clean_str(row.get("Full Name"))
            if not code or not name:
                continue

            member = members_by_code.get(code)
            if not member:
                member = Member(member_code=code, name=name)
                db.add(member)
                members_by_code[code] = member

            member.name = name
            member.college = clean_str(row.get("College"))
            member.branch = clean_str(row.get("Branch"))
            member.year = clean_str(row.get("Year"))
            member.designation = clean_str(row.get("Designation"))
            member.department = clean_str(row.get("Department / Team"))
            member.technical_skills = clean_str(row.get("Technical Skills"))
            member.skill_level = clean_str(row.get("Skill Level"))
            member.github_url = clean_str(row.get("GitHub URL"))
            member.linkedin_url = clean_str(row.get("LinkedIn URL"))
            member.portfolio_url = clean_str(row.get("Portfolio URL"))
            member.bio = clean_str(row.get("Bio / About"))
            member.sharing_consent = clean_bool(row.get("Sharing Consent"))
            member.verified_by = clean_str(row.get("Verified By"))
            member.last_updated = clean_datetime(row.get("Last Updated"))

            member_domain_links.append(
                (
                    code,
                    clean_str(row.get("Primary Domain")),
                    split_list(row.get("Other Domains")),
                )
            )
        db.flush()
        counts["members"] = len(member_domain_links)

        # 2. Upsert Domains from 02_Domains (match by code or normalized name)
        all_domains = db.scalars(select(Domain)).all()
        domains_by_code: dict[str, Domain] = {d.domain_code: d for d in all_domains}
        domains_by_name: dict[str, Domain] = {d.name.lower(): d for d in all_domains}

        explicit_domains = 0
        for _, row in domains_df.iterrows():
            code = clean_str(row.get("Domain ID"))
            raw_name = clean_str(row.get("Domain Name"))
            if not code or not raw_name:
                continue

            canonical = normalize_domain_name(raw_name)
            domain = domains_by_code.get(code) or domains_by_name.get(canonical.lower())
            if not domain:
                domain = Domain(domain_code=code, name=canonical)
                db.add(domain)
            else:
                old_code = domain.domain_code
                old_key = domain.name.lower()
                domains_by_code.pop(old_code, None)
                domains_by_name.pop(old_key, None)
                domain.domain_code = code
                domain.name = canonical

            domain.description = clean_str(row.get("Short Description"))
            domain.key_technologies = clean_str(row.get("Key Technologies"))
            domain.prerequisites = clean_str(row.get("Beginner Prerequisites"))
            domain.learning_roadmap = clean_str(row.get("Learning Roadmap / Steps"))
            domain.useful_resources = clean_str(row.get("Useful Resources / URLs"))
            domain.last_updated = clean_datetime(row.get("Last Updated"))

            lead_code = clean_str(row.get("Domain Lead Member ID"))
            domain.lead_id = (
                members_by_code[lead_code].id
                if lead_code and lead_code in members_by_code
                else None
            )

            domains_by_code[domain.domain_code] = domain
            domains_by_name[domain.name.lower()] = domain
            explicit_domains += 1
        db.flush()

        # 3. Link Member <-> Domain (creating normalized stub Domains if 02_Domains is empty)
        linked_pairs = 0
        for m_code, primary_raw, other_raws in member_domain_links:
            member = members_by_code[m_code]
            db.execute(
                delete(member_domains).where(member_domains.c.member_id == member.id)
            )
            seen_domain_ids: set[int] = set()

            if primary_raw:
                dom = get_or_create_domain(
                    db, primary_raw, domains_by_name, domains_by_code
                )
                db.execute(
                    insert(member_domains).values(
                        member_id=member.id, domain_id=dom.id, is_primary=True
                    )
                )
                seen_domain_ids.add(dom.id)
                linked_pairs += 1

            for other_raw in other_raws:
                dom = get_or_create_domain(
                    db, other_raw, domains_by_name, domains_by_code
                )
                if dom.id not in seen_domain_ids:
                    db.execute(
                        insert(member_domains).values(
                            member_id=member.id, domain_id=dom.id, is_primary=False
                        )
                    )
                    seen_domain_ids.add(dom.id)
                    linked_pairs += 1

        counts["domains_from_sheet"] = explicit_domains
        counts["domains_total"] = len(domains_by_name)
        counts["member_domain_links"] = linked_pairs

        # 4. Upsert SocietyInfo
        info_by_code: dict[str, SocietyInfo] = {
            s.info_code: s for s in db.scalars(select(SocietyInfo)).all()
        }
        info_count = 0
        for _, row in society_df.iterrows():
            code = clean_str(row.get("Info ID"))
            question = clean_str(row.get("Question / Topic"))
            answer = clean_str(row.get("Approved Answer"))
            if not code or not question or not answer:
                continue

            info = info_by_code.get(code)
            if not info:
                info = SocietyInfo(
                    info_code=code,
                    category=clean_str(row.get("Category")) or "General",
                    question=question,
                    approved_answer=answer,
                )
                db.add(info)
                info_by_code[code] = info

            info.category = clean_str(row.get("Category")) or "General"
            info.question = question
            info.approved_answer = answer
            info.relevant_link = clean_str(row.get("Relevant Link"))
            info.visibility = clean_str(row.get("Visibility")) or "Public"
            info.verified_by = clean_str(row.get("Verified By"))
            info.last_updated = clean_datetime(row.get("Last Updated"))
            info_count += 1
        counts["society_info"] = info_count

        # 5. Upsert Events
        events_by_code: dict[str, Event] = {
            e.event_code: e for e in db.scalars(select(Event)).all()
        }
        event_count = 0
        for _, row in events_df.iterrows():
            code = clean_str(row.get("Event ID"))
            name = clean_str(row.get("Event Name"))
            if not code or not name:
                continue

            event = events_by_code.get(code)
            if not event:
                event = Event(event_code=code, name=name)
                db.add(event)
                events_by_code[code] = event

            event.name = name
            event.event_type = clean_str(row.get("Event Type"))
            event.event_date = clean_date(row.get("Date"))
            event.status = clean_str(row.get("Status"))
            event.description = clean_str(row.get("Description"))
            event.registration_url = clean_str(row.get("Registration / Recap URL"))
            event.outcome = clean_str(row.get("Outcome / Highlights"))
            event.last_updated = clean_datetime(row.get("Last Updated"))

            event.domains = [
                get_or_create_domain(db, d_name, domains_by_name, domains_by_code)
                for d_name in split_list(row.get("Domain(s)"))
            ]
            event.members = [
                members_by_code[m_code]
                for m_code in split_list(row.get("Organising Team / Member IDs"))
                if m_code in members_by_code
            ]
            event_count += 1
        counts["events"] = event_count

        # 6. Upsert Projects
        projects_by_code: dict[str, Project] = {
            p.project_code: p for p in db.scalars(select(Project)).all()
        }
        project_count = 0
        for _, row in projects_df.iterrows():
            code = clean_str(row.get("Project ID"))
            name = clean_str(row.get("Project Name"))
            if not code or not name:
                continue

            project = projects_by_code.get(code)
            if not project:
                project = Project(project_code=code, name=name)
                db.add(project)
                projects_by_code[code] = project

            project.name = name
            project.description = clean_str(row.get("Description / Problem"))
            project.tech_stack = clean_str(row.get("Tech Stack"))
            project.status = clean_str(row.get("Status"))
            project.github_url = clean_str(row.get("GitHub / Demo URL"))
            project.outcome = clean_str(row.get("Outcome / Impact"))
            project.last_updated = clean_datetime(row.get("Last Updated"))

            dom_raw = clean_str(row.get("Domain"))
            project.domain = (
                get_or_create_domain(db, dom_raw, domains_by_name, domains_by_code)
                if dom_raw
                else None
            )

            lead_code = clean_str(row.get("Project Lead Member ID"))
            project.lead_member_id = (
                members_by_code[lead_code].id
                if lead_code and lead_code in members_by_code
                else None
            )
            project.members = [
                members_by_code[m_code]
                for m_code in split_list(row.get("Team Member IDs"))
                if m_code in members_by_code
            ]
            project_count += 1
        counts["projects"] = project_count

        # 7. Upsert TeamStructure
        team_by_code: dict[str, TeamStructure] = {
            t.structure_code: t for t in db.scalars(select(TeamStructure)).all()
        }
        team_count = 0
        for _, row in team_df.iterrows():
            code = clean_str(row.get("Structure ID"))
            department = clean_str(row.get("Department / Team"))
            designation = clean_str(row.get("Designation / Role"))
            if not code or not department or not designation:
                continue

            entry = team_by_code.get(code)
            if not entry:
                entry = TeamStructure(
                    structure_code=code,
                    department=department,
                    designation=designation,
                )
                db.add(entry)
                team_by_code[code] = entry

            entry.department = department
            entry.designation = designation
            entry.role_description = clean_str(row.get("Role Description"))
            entry.responsibilities = clean_str(row.get("Responsibilities"))
            entry.reports_to = clean_str(row.get("Reports To"))
            entry.official_link = clean_str(row.get("Contact Route / Official Link"))
            entry.last_updated = clean_datetime(row.get("Last Updated"))

            holder_code = clean_str(row.get("Current Holder Member ID"))
            entry.current_holder_id = (
                members_by_code[holder_code].id
                if holder_code and holder_code in members_by_code
                else None
            )
            team_count += 1
        counts["team_structure"] = team_count

        db.commit()

    return counts


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Import CCC_Chatbot_Data.xlsx into PostgreSQL."
    )
    parser.add_argument(
        "--file",
        type=Path,
        default=DEFAULT_EXCEL_PATH,
        help="Path to the CCC Excel workbook.",
    )
    args = parser.parse_args()

    counts = import_excel(args.file)
    print(f"Imported from {args.file}:")
    for key, value in counts.items():
        print(f"  {key}: {value}")


if __name__ == "__main__":
    main()
