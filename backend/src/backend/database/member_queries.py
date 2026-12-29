from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from backend.database.models import Member


def get_member_by_name(db: Session, name: str, only_consented: bool = True):
    statement = (
        select(Member)
        .options(selectinload(Member.domains))
        .where(Member.name.ilike(f"%{name.strip()}%"))
        .order_by(Member.name)
    )
    if only_consented:
        statement = statement.where(Member.sharing_consent.is_(True))

    return db.scalars(statement).all()


def get_members_by_role(db: Session, role: str, only_consented: bool = True):
    statement = (
        select(Member)
        .options(selectinload(Member.domains))
        .where(Member.designation.ilike(f"%{role.strip()}%"))
        .order_by(Member.name)
    )
    if only_consented:
        statement = statement.where(Member.sharing_consent.is_(True))

    return db.scalars(statement).all()


def get_all_members(db: Session, only_consented: bool = True):
    statement = (
        select(Member)
        .options(selectinload(Member.domains))
        .order_by(Member.name)
    )
    if only_consented:
        statement = statement.where(Member.sharing_consent.is_(True))

    return db.scalars(statement).all()
