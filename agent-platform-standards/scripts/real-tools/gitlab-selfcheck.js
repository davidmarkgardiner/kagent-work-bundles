// Self-check for scripts/real-tools/prove-gitlab.sh, run inside the GitLab tool container on loopback:
//   node -e "$(cat gitlab-selfcheck.js)"
// Prints one JSON line: the HTTP status without the gateway bearer and with a wrong one (both must be 401), and the
// server's own tools/list (names, and whether every tool is annotated readOnlyHint true). The bearer is read from the
// container's environment and never printed; no GitLab call is made (tools/list only).
const url = "http://127.0.0.1:3002/mcp";
const init = { jsonrpc: "2.0", id: 1, method: "initialize",
  params: { protocolVersion: "2025-06-18", capabilities: {}, clientInfo: { name: "uk8s-gitlab-selfcheck", version: "1" } } };
async function post(body, bearer, session) {
  const headers = { "content-type": "application/json", accept: "application/json, text/event-stream" };
  if (bearer) headers.authorization = "Bearer " + bearer;
  if (session) headers["mcp-session-id"] = session;
  const response = await fetch(url, { method: "POST", headers, body: JSON.stringify(body) });
  const text = await response.text();
  let message = text;
  for (const line of text.split("\n")) if (line.startsWith("data:")) { message = line.slice(5); break; }
  let json = null;
  try { json = JSON.parse(message); } catch { json = null; }
  return { status: response.status, session: response.headers.get("mcp-session-id"), json };
}
(async () => {
  const bearer = process.env.STREAMABLE_HTTP_AUTH_TOKEN || "";
  const none = await post(init, "");
  const wrong = await post(init, "not-the-gateway-bearer");
  const ok = await post(init, bearer);
  await post({ jsonrpc: "2.0", method: "notifications/initialized" }, bearer, ok.session);
  const list = await post({ jsonrpc: "2.0", id: 2, method: "tools/list" }, bearer, ok.session);
  const tools = (list.json && list.json.result && list.json.result.tools) || [];
  console.log(JSON.stringify({ no_bearer: none.status, wrong_bearer: wrong.status, list: list.status,
    tools: tools.map((t) => t.name).sort(), all_read_only: tools.length > 0 && tools.every((t) => t.annotations && t.annotations.readOnlyHint === true) }));
})().catch((error) => { console.log(JSON.stringify({ error: String(error && error.message) })); });
