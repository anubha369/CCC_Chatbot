from datetime import date, datetime

from sqlalchemy import (
    String, Text, Boolean, Date, DateTime,
    ForeignKey, Table, Column
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.database.connection import Base


# Member-Domain relationship
member_domains = Table(
    "member_domains",
    Base.metadata,
    Column("member_id", ForeignKey("members.id"), primary_key=True),
    Column("domain_id", ForeignKey("domains.id"), primary_key=True),
    Column("is_primary", Boolean, default=False, nullable=False),
)


# Event-Member relationship
event_members = Table(
    "event_members",
    Base.metadata,
    Column("event_id", ForeignKey("events.id"), primary_key=True),
    Column("member_id", ForeignKey("members.id"), primary_key=True),
)


# Project-Member relationship
project_members = Table(
    "project_members",
    Base.metadata,
    Column("project_id", ForeignKey("projects.id"), primary_key=True),
    Column("member_id", ForeignKey("members.id"), primary_key=True),
)


# Event-Domain relationship
event_domains = Table(
    "event_domains",
    Base.metadata,
    Column("event_id", ForeignKey("events.id"), primary_key=True),
    Column("domain_id", ForeignKey("domains.id"), primary_key=True),
)


class Member(Base):
    __tablename__ = "members"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    member_code: Mapped[str] = mapped_column(String(20), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    college: Mapped[str | None] = mapped_column(String(150))
    branch: Mapped[str | None] = mapped_column(String(100))
    year: Mapped[str | None] = mapped_column(String(20))
    designation: Mapped[str | None] = mapped_column(String(100))
    department: Mapped[str | None] = mapped_column(String(100))
    technical_skills: Mapped[str | None] = mapped_column(Text)
    skill_level: Mapped[str | None] = mapped_column(String(50))
    github_url: Mapped[str | None] = mapped_column(String(300))
    linkedin_url: Mapped[str | None] = mapped_column(String(300))
    portfolio_url: Mapped[str | None] = mapped_column(String(300))
    bio: Mapped[str | None] = mapped_column(Text)
    sharing_consent: Mapped[bool] = mapped_column(Boolean, default=False)
    verified_by: Mapped[str | None] = mapped_column(String(100))
    last_updated: Mapped[datetime | None] = mapped_column(DateTime)

    domains: Mapped[list["Domain"]] = relationship(
        secondary=member_domains,
        back_populates="members"
    )

    led_domains: Mapped[list["Domain"]] = relationship(
        back_populates="lead",
        foreign_keys="Domain.lead_id"
    )

    events: Mapped[list["Event"]] = relationship(
        secondary=event_members,
        back_populates="members"
    )

    projects: Mapped[list["Project"]] = relationship(
        secondary=project_members,
        back_populates="members"
    )


class Domain(Base):
    __tablename__ = "domains"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    domain_code: Mapped[str] = mapped_column(String(20), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    key_technologies: Mapped[str | None] = mapped_column(Text)
    prerequisites: Mapped[str | None] = mapped_column(Text)
    learning_roadmap: Mapped[str | None] = mapped_column(Text)
    useful_resources: Mapped[str | None] = mapped_column(Text)
    last_updated: Mapped[datetime | None] = mapped_column(DateTime)

    lead_id: Mapped[int | None] = mapped_column(
        ForeignKey("members.id"), nullable=True
    )

    lead: Mapped["Member | None"] = relationship(
        back_populates="led_domains",
        foreign_keys=[lead_id]
    )

    members: Mapped[list["Member"]] = relationship(
        secondary=member_domains,
        back_populates="domains"
    )

    events: Mapped[list["Event"]] = relationship(
        secondary=event_domains,
        back_populates="domains"
    )

    projects: Mapped[list["Project"]] = relationship(
        back_populates="domain"
    )


class SocietyInfo(Base):
    __tablename__ = "society_info"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    info_code: Mapped[str] = mapped_column(String(20), unique=True, nullable=False)
    category: Mapped[str] = mapped_column(String(100), nullable=False)
    question: Mapped[str] = mapped_column(Text, nullable=False)
    approved_answer: Mapped[str] = mapped_column(Text, nullable=False)
    relevant_link: Mapped[str | None] = mapped_column(String(300))
    visibility: Mapped[str] = mapped_column(String(30), default="Public")
    verified_by: Mapped[str | None] = mapped_column(String(100))
    last_updated: Mapped[datetime | None] = mapped_column(DateTime)


class Event(Base):
    __tablename__ = "events"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    event_code: Mapped[str] = mapped_column(String(20), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    event_type: Mapped[str | None] = mapped_column(String(100))
    event_date: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str | None] = mapped_column(String(50))
    description: Mapped[str | None] = mapped_column(Text)
    registration_url: Mapped[str | None] = mapped_column(String(300))
    outcome: Mapped[str | None] = mapped_column(Text)
    last_updated: Mapped[datetime | None] = mapped_column(DateTime)

    members: Mapped[list["Member"]] = relationship(
        secondary=event_members,
        back_populates="events"
    )

    domains: Mapped[list["Domain"]] = relationship(
        secondary=event_domains,
        back_populates="events"
    )


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    project_code: Mapped[str] = mapped_column(String(20), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    tech_stack: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str | None] = mapped_column(String(50))
    github_url: Mapped[str | None] = mapped_column(String(300))
    outcome: Mapped[str | None] = mapped_column(Text)
    last_updated: Mapped[datetime | None] = mapped_column(DateTime)

    domain_id: Mapped[int | None] = mapped_column(
        ForeignKey("domains.id"), nullable=True
    )

    lead_member_id: Mapped[int | None] = mapped_column(
        ForeignKey("members.id"), nullable=True
    )

    domain: Mapped["Domain | None"] = relationship(back_populates="projects")
    lead: Mapped["Member | None"] = relationship()

    members: Mapped[list["Member"]] = relationship(
        secondary=project_members,
        back_populates="projects"
    )


class TeamStructure(Base):
    __tablename__ = "team_structure"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    structure_code: Mapped[str] = mapped_column(
        String(20), unique=True, nullable=False
    )
    department: Mapped[str] = mapped_column(String(100), nullable=False)
    designation: Mapped[str] = mapped_column(String(100), nullable=False)
    role_description: Mapped[str | None] = mapped_column(Text)
    responsibilities: Mapped[str | None] = mapped_column(Text)
    reports_to: Mapped[str | None] = mapped_column(String(100))
    official_link: Mapped[str | None] = mapped_column(String(300))
    last_updated: Mapped[datetime | None] = mapped_column(DateTime)

    current_holder_id: Mapped[int | None] = mapped_column(
        ForeignKey("members.id"), nullable=True
    )

    current_holder: Mapped["Member | None"] = relationship()
