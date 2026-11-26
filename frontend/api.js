async function api(path, options = {}) {
  const headers = new Headers(options.headers || {});
  if (options.token) {
    headers.set("Authorization", `Bearer ${options.token}`);
  }
  if (options.reviewerKey) {
    headers.set("X-Reviewer-Key", options.reviewerKey);
  }
  let body = options.body;
  if (options.json !== undefined) {
    headers.set("Content-Type", "application/json");
    body = JSON.stringify(options.json);
  }
  let response;
  try {
    response = await fetch(path, { method: options.method || "GET", headers, body });
  } catch (_error) {
    throw new Error("The API is unavailable.");
  }
  if (!response.ok) {
    let message = "The request could not be completed.";
    try {
      message = (await response.json()).error.message || message;
    } catch (_error) {
      /* The body was not the error envelope. */
    }
    throw new Error(message);
  }
  if (response.status === 204) {
    return null;
  }
  const type = response.headers.get("content-type") || "";
  if (type.includes("application/json")) {
    return response.json();
  }
  return response.blob();
}

function el(tag, text, className) {
  const node = document.createElement(tag);
  if (text) {
    node.textContent = text;
  }
  if (className) {
    node.className = className;
  }
  return node;
}

function field(labelText, control) {
  const label = el("label", labelText);
  label.append(control);
  return label;
}
