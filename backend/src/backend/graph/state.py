from typing import TypedDict


class ChatState(TypedDict, total=False):
    question: str
    history: list[dict[str, str]]
    intent: str
    query_type: str
    search_term: str
    requested_links: list[str]
    requested_member: str
    include_details: bool
    context: str
    sources: list[str]
    has_data: bool
    db_error: bool
    answer: str
    llm_used: bool
