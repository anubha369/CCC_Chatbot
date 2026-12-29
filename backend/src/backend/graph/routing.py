from backend.graph.state import ChatState

INTENT_ROUTES = {
    "MEMBER_LOOKUP": "member",
    "DOMAIN_INFO": "domain",
    "EVENT_INFO": "event",
    "PROJECT_INFO": "project",
    "TEAM_STRUCTURE": "team",
    "SOCIETY_INFO": "society",
    "GENERAL_QUERY": "general",
}


def route_query(state: ChatState) -> str:
    return INTENT_ROUTES.get(state.get("intent", "GENERAL_QUERY"), "general")
