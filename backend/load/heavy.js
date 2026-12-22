// One standard user audits and exports a workbook of 100,000 rows while ten others keep polling.
// They share one VU, because k6 VUs cannot signal each other: the pollers must know when the audit
// ends (the limit on polling is about the audit; polls during the export are only shown) and when
// to stop, or requests to an idle API would dilute their percentile.
import {
  client,
  exportWorkbook,
  firstSample,
  follow,
  limits,
  pause,
  poll,
  scenarioOptions,
  signInAsStandardUser,
  signInToDemo,
  summaryOf,
  times,
  touchCounters,
  upload,
} from './lib/client.js';

const phase = limits.phases.heavy;
const LEDGER = 'ledger_100k.xlsx';
const SMALLEST_EXPORT_BYTES = 1000000;
const ledger = open(`/data/${LEDGER}`, 'b');

export const options = scenarioOptions(1);
export const handleSummary = summaryOf;

export async function setup() {
  touchCounters();
  const auditor = await signInAsStandardUser();
  const pollers = [];
  for (let i = 1; i < phase.users; i += 1) {
    const token = await signInToDemo();
    pollers.push({ token, path: await firstSample(token) });
  }
  return { auditor, pollers };
}

export default async function ({ auditor, pollers }) {
  let working = true;
  let pollTime = times.poll_ms;

  const audit = client(async () => {
    const job = await upload(auditor, LEDGER, ledger);
    const done = await follow(auditor, job, phase);
    times.audit_ms.add(Date.parse(done.completed_at) - Date.parse(done.created_at));
    pollTime = times.poll_export_ms;
    await exportWorkbook(auditor, job, SMALLEST_EXPORT_BYTES);
  }).then(() => {
    working = false;
  });

  const others = pollers.map(({ token, path }) =>
    client(async () => {
      await pause(Math.random() * phase.poll_seconds);
      while (working) {
        await poll(token, path, pollTime);
        await pause(phase.poll_seconds);
      }
    }),
  );

  await Promise.all([audit, ...others]);
}
