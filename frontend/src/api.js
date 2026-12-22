export const API_URL = import.meta.env.VITE_API_URL || "http://127.0.0.1:8000";

async function request(path, options) {
  let res;
  try {
    res = await fetch(API_URL + path, options); // no timeout on purpose
  } catch {
    throw {
      status: null,
      message: `Could not reach the backend at ${API_URL}. Is uvicorn running?`,
    };
  }

  let data = null;
  try {
    data = await res.json();
  } catch {
    // non-JSON body
  }

  if (!res.ok) {
    let message = res.statusText || "Request failed.";
    if (data && data.detail !== undefined) {
      message =
        typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail);
    }
    throw { status: res.status, message };
  }
  return data;
}

export function extractConversation(files, leftName, rightName, orderMode = "auto") {
  const form = new FormData();
  files.forEach((f) => form.append("files", f));
  form.append("left_name", leftName);
  form.append("right_name", rightName);
  form.append("chat_app", "auto");
  form.append("order_mode", orderMode);
  return request("/extract", { method: "POST", body: form });
}

export function analyzeConversation(conversation, speakers, uploader) {
  return request("/analyze", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      conversation: conversation.map(({ id, speaker, text }) => ({ id, speaker, text })),
      speakers,
      uploader,
    }),
  });
}
