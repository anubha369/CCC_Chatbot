from backend.graph.workflow import chatbot

questions = [
    "Who are the members of CCC?",
    "Tell me about AI domain",
    "What events does CCC organise?",
    "What projects has CCC built?",
    "Explain the team structure and roles",
    "How do I join CCC?",
    "What is CCC?",
]

for question in questions:
    result = chatbot.invoke(
        {
            "question": question,
            "history": [],
            "intent": "",
            "search_term": "",
            "context": "",
            "sources": [],
            "has_data": False,
            "answer": "",
            "llm_used": False,
        }
    )

    print(f"\nQuestion: {question}")
    print(f"Intent: {result['intent']} | LLM used: {result['llm_used']} | Sources: {result['sources']}")
    print(f"Answer:\n{result['answer']}")
