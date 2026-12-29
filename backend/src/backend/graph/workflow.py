from langgraph.graph import END, START, StateGraph

from backend.graph.nodes import (
    domain_node,
    event_node,
    format_response_node,
    general_node,
    member_node,
    project_node,
    society_node,
    team_node,
    understand_query,
)
from backend.graph.routing import route_query
from backend.graph.state import ChatState

graph_builder = StateGraph(ChatState)

graph_builder.add_node("understand_query", understand_query)
graph_builder.add_node("member", member_node)
graph_builder.add_node("domain", domain_node)
graph_builder.add_node("event", event_node)
graph_builder.add_node("project", project_node)
graph_builder.add_node("team", team_node)
graph_builder.add_node("society", society_node)
graph_builder.add_node("general", general_node)
graph_builder.add_node("format_response", format_response_node)

graph_builder.add_edge(START, "understand_query")

graph_builder.add_conditional_edges(
    "understand_query",
    route_query,
    {
        "member": "member",
        "domain": "domain",
        "event": "event",
        "project": "project",
        "team": "team",
        "society": "society",
        "general": "general",
    },
)

for node_name in ("member", "domain", "event", "project", "team", "society", "general"):
    graph_builder.add_edge(node_name, "format_response")

graph_builder.add_edge("format_response", END)

chatbot = graph_builder.compile()
