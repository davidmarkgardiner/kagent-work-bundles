// Egress probe for scripts/real-tools/prove-gitlab.sh, run inside the GitLab tool container (node, no other tools):
//   node -e "$(cat egress-probe.js)" <URL>   ->  http-<status> | reset | timeout | error-<code>
// One GET with a 6 s timeout, no credentials, nothing of the answer printed beyond its status.
const target = new URL(process.argv[1]);
const client = require(target.protocol === "https:" ? "https" : "http");
const request = client.request(target, { method: "GET", timeout: 6000 }, (response) => {
  console.log("http-" + response.statusCode);
  response.resume();
  process.exit(0);
});
request.on("timeout", () => { console.log("timeout"); process.exit(0); });
request.on("error", (error) => {
  const code = error.code || error.name;
  const reset = ["ECONNRESET", "ECONNREFUSED", "EPIPE"].includes(code) || /socket hang up|disconnected/i.test(error.message);
  console.log(reset ? "reset" : "error-" + code);
  process.exit(0);
});
request.end();
