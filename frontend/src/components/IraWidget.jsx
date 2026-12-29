import { useEffect, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import { ArrowUp, RotateCcw, X } from "lucide-react";
import { askIra, checkHealth } from "../services/api.js";
import "./IraWidget.css";

const INITIAL_MESSAGE = {
  id: "welcome",
  role: "bot",
  text: "Hi! I'm Ira. What would you like to know about CCC?",
};

const QUICK_PROMPTS = [
  "What domains are in CCC?",
  "Who are the AI/ML members?",
  "Show 2nd year members",
  "Tell me about Cloud Computing",
];

function createMessage(role, text, extra = {}) {
  return {
    id: `${role}-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
    role,
    text,
    ...extra,
  };
}

export default function IraWidget({
  defaultOpen = true,
  apiBaseUrl,
  subtitle = "Ask about the cell and Nimbus 3.0",
}) {
  const [isOpen, setIsOpen] = useState(defaultOpen);
  const [messages, setMessages] = useState([INITIAL_MESSAGE]);
  const [input, setInput] = useState("");
  const [isLoading, setIsLoading] = useState(false);
  const [status, setStatus] = useState("checking"); // "online" | "offline" | "checking"

  const endRef = useRef(null);
  const inputRef = useRef(null);

  useEffect(() => {
    let active = true;
    checkHealth(apiBaseUrl)
      .then((data) => {
        if (active) setStatus(data?.db_connected ? "online" : "offline");
      })
      .catch((err) => {
        console.error("Ira health check error:", err);
        if (active) setStatus("offline");
      });
    return () => {
      active = false;
    };
  }, [apiBaseUrl]);

  useEffect(() => {
    if (isOpen) {
      endRef.current?.scrollIntoView({ behavior: "smooth" });
      inputRef.current?.focus();
    }
  }, [messages, isLoading, isOpen]);

  async function handleSend(rawText) {
    const question = (rawText ?? input).trim();
    if (!question || isLoading) return;

    const history = messages
      .filter((m) => m.id !== "welcome" && !m.isError)
      .slice(-12)
      .map((m) => ({
        role: m.role === "user" ? "user" : "assistant",
        text: m.text.slice(0, 3500),
      }));

    setInput("");
    setMessages((prev) => [...prev, createMessage("user", question)]);
    setIsLoading(true);

    try {
      const data = await askIra(question, history, apiBaseUrl);
      setStatus("online");
      setMessages((prev) => [
        ...prev,
        createMessage(
          "bot",
          data.answer || "I couldn't generate a response right now.",
          { intent: data.intent }
        ),
      ]);
    } catch (error) {
      console.error("Ira chat error:", error);
      if (!error.status) {
        setStatus("offline");
      }
      const message = error.status
        ? `Sorry, something went wrong (${error.message}).`
        : "I couldn't reach the CCC backend right now. Please make sure the FastAPI server is running on port 8000.";
      setMessages((prev) => [
        ...prev,
        createMessage("bot", message, { isError: true }),
      ]);
    } finally {
      setIsLoading(false);
    }
  }

  function handleSubmit(event) {
    event.preventDefault();
    handleSend();
  }

  function handleReset() {
    if (isLoading) return;
    setMessages([INITIAL_MESSAGE]);
    setInput("");
    inputRef.current?.focus();
  }

  const showQuickPrompts = messages.length === 1 && !isLoading;

  return (
    <div className="ira-root">
      {isOpen && (
        <section
          className="ira-panel"
          role="dialog"
          aria-label="Ira — CCC Chatbot"
        >
          <header className="ira-header">
            <div className="ira-brand">
              <div className="ira-avatar" aria-hidden="true">
                <span>CC</span>
              </div>
              <div className="ira-brand-text">
                <div className="ira-title-row">
                  <h2 className="ira-title">Ira</h2>
                  <span
                    className={`ira-status-dot ${status}`}
                    title={
                      status === "online"
                        ? "Connected to CCC backend"
                        : status === "offline"
                          ? "Backend offline"
                          : "Connecting..."
                    }
                  />
                </div>
                <p className="ira-subtitle">{subtitle}</p>
              </div>
            </div>

            <div className="ira-header-actions">
              {messages.length > 1 && (
                <button
                  type="button"
                  className="ira-icon-btn"
                  onClick={handleReset}
                  title="New chat"
                  aria-label="Start new chat"
                >
                  <RotateCcw size={15} />
                </button>
              )}
              <button
                type="button"
                className="ira-icon-btn"
                onClick={() => setIsOpen(false)}
                title="Close chat"
                aria-label="Close Ira chat"
              >
                <X size={17} />
              </button>
            </div>
          </header>

          <div className="ira-messages" role="log" aria-live="polite">
            {messages.map((msg) => (
              <div
                key={msg.id}
                className={`ira-msg-row ${msg.role === "user" ? "user" : "bot"}`}
              >
                <div
                  className={`ira-bubble ${msg.role === "user" ? "user" : "bot"} ${
                    msg.isError ? "error" : ""
                  }`}
                >
                  {msg.role === "bot" ? (
                    <ReactMarkdown
                      components={{
                        a: ({ node, ...props }) => (
                          <a
                            {...props}
                            target="_blank"
                            rel="noopener noreferrer"
                          />
                        ),
                      }}
                    >
                      {msg.text}
                    </ReactMarkdown>
                  ) : (
                    msg.text
                  )}
                </div>
              </div>
            ))}

            {isLoading && (
              <div className="ira-msg-row bot">
                <div
                  className="ira-bubble bot ira-typing"
                  aria-label="Ira is typing"
                >
                  <span />
                  <span />
                  <span />
                </div>
              </div>
            )}

            <div ref={endRef} />
          </div>

          {showQuickPrompts && (
            <div className="ira-chips" aria-label="Suggested questions">
              {QUICK_PROMPTS.map((prompt) => (
                <button
                  key={prompt}
                  type="button"
                  className="ira-chip"
                  onClick={() => handleSend(prompt)}
                >
                  {prompt}
                </button>
              ))}
            </div>
          )}

          <form className="ira-composer" onSubmit={handleSubmit}>
            <input
              ref={inputRef}
              type="text"
              className="ira-input"
              placeholder="Type your question..."
              value={input}
              onChange={(e) => setInput(e.target.value)}
              disabled={isLoading}
              maxLength={1000}
              aria-label="Message Ira"
            />
            <button
              type="submit"
              className="ira-send-btn"
              disabled={isLoading || !input.trim()}
              aria-label="Send message"
            >
              <ArrowUp size={18} strokeWidth={2.5} />
            </button>
          </form>
        </section>
      )}

      <button
        type="button"
        className={`ira-launcher ${isOpen ? "open" : ""}`}
        onClick={() => setIsOpen((prev) => !prev)}
        aria-label={isOpen ? "Close Ira assistant" : "Ask Ira"}
        aria-expanded={isOpen}
      >
        <span className="ira-launcher-ring" aria-hidden="true" />
        <span className="ira-launcher-label">Ask</span>
      </button>
    </div>
  );
}
