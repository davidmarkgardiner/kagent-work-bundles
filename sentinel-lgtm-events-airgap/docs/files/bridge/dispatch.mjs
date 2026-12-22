#!/usr/bin/env node
import { randomUUID } from 'node:crypto';
import { writeFile } from 'node:fs/promises';
import { setTimeout } from 'node:timers/promises';

const endpoint = new URL(process.env.SENTINEL_EVENT_URL ?? 'http://127.0.0.1:18080/sentinel');
const token = process.env.LAB_EVENT_TOKEN;
const loopback = ['127.0.0.1', 'localhost', '[::1]'].includes(endpoint.hostname);
if (!token || (endpoint.protocol !== 'https:' && !(loopback && endpoint.protocol === 'http:')) ||
    endpoint.username || endpoint.password || endpoint.search || endpoint.hash || endpoint.pathname !== '/sentinel') {
  throw new Error('Set LAB_EVENT_TOKEN and use an HTTPS /sentinel endpoint or a loopback port-forward');
}
const targetNamespace = process.env.SENTINEL_TARGET_NAMESPACE ?? 'sentinel-event-lab';
const targetDeployment = process.env.SENTINEL_TARGET_DEPLOYMENT ?? 'whisky-app';

let input = '';
for await (const chunk of process.stdin) {
  input += chunk.toString();
  if (input.length > 16384) throw new Error('Event exceeds the lab size limit');
}
const event = JSON.parse(input);
const data = event.data;
if (event.name !== 'cluster.certification.failed' || typeof event.eventId !== 'string' ||
    data.cluster !== 'sentinel-lab' || data.namespace !== targetNamespace ||
    data.kind !== 'Deployment' || data.resource !== targetDeployment ||
    !['restarting', 'crashloop'].includes(data.finding)) {
  throw new Error('Event does not match the lab workload');
}
const finding = {
  incident_key: `demo/${data.cluster}/${data.namespace}/${data.kind}/${data.resource}/${data.finding}`,
  namespace: data.namespace, kind: data.kind, name: data.resource, finding_type: data.finding,
  source_event_id: event.eventId
};
const request = JSON.stringify({
  jsonrpc: '2.0', id: event.eventId, method: 'SendMessage',
  params: { message: {
    messageId: randomUUID(), role: 'ROLE_USER',
    parts: [{ text: 'Investigate this lab finding with live read-only Kubernetes tools.\n' + JSON.stringify(finding) }]
  } }
});

let receipt;
for (let attempt = 0; attempt < 3; attempt++) {
  const response = await fetch(endpoint, {
    method: 'POST',
    redirect: 'error',
    headers: { Authorization: `Bearer ${token}`, 'A2A-Version': '1.0', 'Content-Type': 'application/json' },
    body: request,
    signal: AbortSignal.timeout(185_000)
  });
  if (!response.ok) throw new Error(`Gateway returned HTTP ${response.status}`);
  receipt = await response.json();
  const notAccepted = receipt.error?.data?.some(item => item.metadata?.reason === 'KAGENT_SEND_NOT_ACCEPTED');
  if (!notAccepted || attempt === 2) break;
  await setTimeout(3000);
}
if (process.env.SENTINEL_RECEIPT_FILE) {
  await writeFile(process.env.SENTINEL_RECEIPT_FILE, JSON.stringify(receipt, null, 2), { flag: 'wx', mode: 0o600 });
}
const task = receipt.result?.task;
const state = task?.status?.state;
console.log(JSON.stringify({ proof: 'gateway-to-sentinel', state, taskId: task?.id, a2aError: receipt.error?.code }));
process.exitCode = state === 'TASK_STATE_COMPLETED' ? 0 : 1;
