// Eighty people arrive at once: Cloud Run's default concurrency for one instance. The API protects
// itself with short 429s here; those are expected, and every client must still get its work done.
import {
  client,
  firstSample,
  follow,
  limits,
  pause,
  poll,
  protections,
  scenarioOptions,
  signInToDemo,
  submitBatch,
  summaryOf,
  touchCounters,
  upload,
} from './lib/client.js';

const phase = limits.phases.saturation;
const LEDGER = 'ledger_2mb.csv';
const BATCH = 'batch_1000.json';
const LARGE_BATCH = 'batch_large.json';
const POLLS = 20;
const ledger = open(`/data/${LEDGER}`, 'b');
const batches = Object.fromEntries(
  [BATCH, LARGE_BATCH].map((name) => [name, JSON.parse(open(`/data/${name}`))]),
);

export const options = scenarioOptions(phase.users);
export const handleSummary = summaryOf;

export function setup() {
  touchCounters();
}

async function uploadLargeLedger(token) {
  await follow(token, await upload(token, LEDGER, ledger, protections.upload), phase);
}

async function sendBatch(token, name) {
  await submitBatch(token, name, batches[name], { sync: true, protection: protections.batch });
}

async function pollSample(token) {
  const path = await firstSample(token);
  for (let i = 0; i < POLLS; i += 1) {
    await poll(token, path);
    await pause(phase.poll_seconds);
  }
}

export default async function () {
  await client(async () => {
    const token = await signInToDemo(protections.signIn);
    if (__VU <= phase.uploaders) {
      await uploadLargeLedger(token);
    } else if (__VU <= phase.uploaders + phase.batch_senders) {
      await sendBatch(token, __VU % 2 === 0 ? BATCH : LARGE_BATCH);
    } else {
      await pollSample(token);
    }
  });
}
