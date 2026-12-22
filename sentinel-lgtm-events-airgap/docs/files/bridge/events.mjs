import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import { once } from 'node:events';
import { spawn } from 'node:child_process';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

import { Client } from '@modelcontextprotocol/client';
import { EventsClientExtension } from '@modelcontextprotocol/client/ext/events';
import { getDefaultEnvironment, StdioClientTransport } from '@modelcontextprotocol/client/stdio';
import { McpServer } from '@modelcontextprotocol/server';
import { EventsExtension } from '@modelcontextprotocol/server/ext/events';
import { serveStdio } from '@modelcontextprotocol/server/stdio';
import * as z from 'zod/v4';

const eventName = 'cluster.certification.failed';
const targetNamespace = process.env.SENTINEL_TARGET_NAMESPACE ?? 'sentinel-event-lab';
const targetDeployment = process.env.SENTINEL_TARGET_DEPLOYMENT ?? 'whisky-app';
const check = z.object({
  cluster: z.enum(['sentinel-lab', 'other-lab']),
  namespace: z.literal(targetNamespace),
  kind: z.literal('Deployment'),
  resource: z.literal(targetDeployment),
  finding: z.enum(['restarting', 'crashloop'])
}).strict();

if (process.argv[2] === 'source') {
  const extension = new EventsExtension();
  let fixture = {
    cluster: 'sentinel-lab',
    namespace: targetNamespace,
    kind: 'Deployment',
    resource: targetDeployment,
    finding: 'restarting'
  };
  if (process.argv[3]) {
    const report = JSON.parse(readFileSync(process.argv[3], 'utf8'));
    const finding = report.findings.find(item => item.name === targetDeployment && item.namespace === targetNamespace);
    assert.ok(finding, 'Sentinel detector did not find the lab workload');
    fixture = check.parse({
      cluster: 'sentinel-lab', namespace: finding.namespace,
      kind: finding.kind, resource: finding.name, finding: finding.finding_type
    });
  }
  const notification = extension.registerEvent(eventName, {
    description: 'One synthetic certification finding for a lab deployment',
    inputSchema: z.object({ cluster: check.shape.cluster }),
    payloadSchema: check,
    delivery: { push: true, poll: false, webhook: false },
    emitOnly: true,
    replay: false,
    match: (_ctx, occurrence, args) => occurrence.data.cluster === args.cluster,
    onSubscribe: () => {
      setTimeout(async () => {
        try {
          await notification.emit({ eventId: randomUUID(), data: { ...fixture, cluster: 'other-lab' } });
          const event = { eventId: randomUUID(), data: fixture };
          await notification.emit(event);
          await notification.emit(event);
        } catch (error) {
          console.error(error.message);
          process.exitCode = 1;
        }
      }, 250);
    }
  });
  serveStdio(() => new McpServer({ name: 'sentinel-fixture', version: '1.0.0' }, { extensions: [extension] }));
} else {
  const extension = new EventsClientExtension();
  const client = new Client({ name: 'sentinel-subscriber', version: '1.0.0' }, {
    versionNegotiation: { mode: 'auto' }, extensions: [extension]
  });
  const transport = new StdioClientTransport({
    command: process.execPath,
    args: [fileURLToPath(import.meta.url), 'source', ...(process.env.SENTINEL_FINDING_FILE ? [process.env.SENTINEL_FINDING_FILE] : [])],
    env: { ...getDefaultEnvironment(), SENTINEL_TARGET_NAMESPACE: targetNamespace, SENTINEL_TARGET_DEPLOYMENT: targetDeployment },
    stderr: 'inherit'
  });
  if (process.argv[2] && !process.env.SENTINEL_FINDING_FILE) {
    throw new Error('Dispatch requires a detector report. Run without a dispatch program to use the fixture.');
  }
  const deadline = setTimeout(() => {
    console.error('Timed out waiting for the MCP Events proof');
    void client.close();
    process.exitCode = 1;
  }, 10_000);
  let event;
  try {
    await client.connect(transport);
    assert.equal(extension.supported, true);
    const catalog = await extension.list();
    assert.deepEqual(catalog.events.map(item => item.name), [eventName]);
    const subscription = await extension.subscribe({
      name: eventName, arguments: { cluster: 'sentinel-lab' }, delivery: 'push'
    });
    const stream = subscription[Symbol.asyncIterator]();
    const first = await stream.next();
    assert.equal(first.done, false);
    assert.equal(check.parse(first.value.data).cluster, 'sentinel-lab');
    event = first.value;
    const extra = stream.next();
    const next = await Promise.race([extra, new Promise(resolve => setTimeout(() => resolve(null), 800))]);
    assert.equal(next, null, 'Expected the out-of-scope event and duplicate to be filtered');
    await subscription.cancel();
    console.log(JSON.stringify({
      proof: 'mcp-events-push', eventId: event.eventId, matches: 1,
      source: process.env.SENTINEL_FINDING_FILE ? 'detector-report' : 'fixture'
    }));
  } finally {
    clearTimeout(deadline);
    await client.close();
  }

  // For live delivery, pass a local executable. It reads the validated event from stdin.
  if (process.argv[2]) {
    const dispatch = spawn(process.argv[2], [], { stdio: ['pipe', 'inherit', 'inherit'] });
    const completion = once(dispatch, 'exit');
    dispatch.stdin.end(JSON.stringify(event));
    const [code] = await completion;
    assert.equal(code, 0, 'A2A dispatch failed');
  }
}
