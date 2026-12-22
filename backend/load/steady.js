// Twenty demo users working for a minute: upload, wait, read, queue a batch, again. No limit of the
// API should be in their way, so any 429 is a problem.
import {
  client,
  follow,
  limits,
  pause,
  readFindings,
  readReportTwice,
  scenarioOptions,
  signInToDemo,
  submitBatch,
  summaryOf,
  touchCounters,
  upload,
} from './lib/client.js';

const phase = limits.phases.steady;
const LEDGER = 'demo_ledger_anomalies.csv';
const BATCH = 'batch_1000.json';
const ledger = open(`/samples/${LEDGER}`, 'b');
const batch = JSON.parse(open(`/data/${BATCH}`));

export const options = scenarioOptions(phase.users);
export const handleSummary = summaryOf;

// One at a time, before the clock starts, so nobody waits for an Argon2id slot.
export async function setup() {
  touchCounters();
  const tokens = [];
  for (let i = 0; i < phase.users; i += 1) tokens.push(await signInToDemo());
  return tokens;
}

export default async function (tokens) {
  const token = tokens[__VU - 1];
  await client(async () => {
    await pause(Math.random() * phase.poll_seconds); // people do not click at the same instant
    const end = Date.now() + phase.seconds * 1000;
    while (Date.now() < end) {
      const job = await upload(token, LEDGER, ledger);
      await follow(token, job, phase);
      await readFindings(token, job);
      await readReportTwice(token, job);
      await follow(token, await submitBatch(token, BATCH, batch, { sync: false }), phase);
    }
  });
}
