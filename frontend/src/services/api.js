const DEFAULT_API_BASE = (import.meta.env.VITE_API_URL || "").replace(/\/$/, "");

function resolveBase(apiBaseUrl) {
  return (apiBaseUrl ?? DEFAULT_API_BASE).replace(/\/$/, "");
}

export async function checkHealth(apiBaseUrl) {
  const response = await fetch(`${resolveBase(apiBaseUrl)}/health`);
  if (!response.ok) {
    throw new Error(`Health check failed (${response.status})`);
  }
  return response.json();
}

export async function askIra(question, history = [], apiBaseUrl) {
  const response = await fetch(`${resolveBase(apiBaseUrl)}/chat`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question, history }),
  });

  if (!response.ok) {
    let detail = `Server returned error ${response.status}`;
    try {
      const data = await response.json();
      if (data?.detail) detail = data.detail;
    } catch {
      // Ignore JSON parse errors
    }
    const err = new Error(detail);
    err.status = response.status;
    throw err;
  }

  return response.json();
}
