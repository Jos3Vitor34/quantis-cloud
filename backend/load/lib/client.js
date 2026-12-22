// What every scenario shares: one HTTP client that accounts for each response, and the steps of a
// user of the web app. Nothing is judged here; `scripts/load_report.py` reads the counters below.
import http from 'k6/http';
import { Counter, Trend } from 'k6/metrics';

const BASE_URL = __ENV.BASE_URL;
const RETRY_AFTER_SECONDS = 5;

export const limits = JSON.parse(open('/load/limits.json'));
const expected = JSON.parse(open('/data/expected.json'));

// The names `load_report.py` requires. k6 leaves an untouched metric out of its summary, so
// `touchCounters` adds zero to each: a counter that is missing there means a broken scenario.
const counters = Object.fromEntries(
  [
    'server_errors',
    'dropped_connections',
    'unexpected_responses',
    'jobs_lost',
    'jobs_failed',
    'wrong_findings',
    'starved_clients',
    'script_errors',
    'limited_argon2',
    'limited_uploads',
    'limited_batches',
    'clients_finished',
    'jobs_accepted',
    'jobs_finished',
  ].map((name) => [name, new Counter(name)]),
);

export const times = Object.fromEntries(
  [
    'poll_ms',
    'poll_export_ms',
    'accept_ms',
    'report_first_ms',
    'report_cached_ms',
    'audit_ms',
    'export_ms',
  ].map((name) => [name, new Trend(name)]),
);

// The 429s the saturation phase may meet: the code of one protection, with its short wait. A spent
// budget per address shares two of these codes, but asks for the rest of its window.
export const protections = {
  signIn: { counter: 'limited_argon2', code: 'AUTH_RATE_LIMITED' },
  upload: { counter: 'limited_uploads', code: 'AUDIT_RATE_LIMITED' },
  batch: { counter: 'limited_batches', code: 'BATCH_EVALUATION_RATE_LIMITED' },
};

export function scenarioOptions(users) {
  return {
    scenarios: {
      // Each client runs its whole visit once and ends by itself, so no job is left unwatched.
      clients: { executor: 'per-vu-iterations', vus: users, iterations: 1, maxDuration: '6m' },
    },
    summaryTrendStats: ['med', 'p(95)', 'p(99)', 'max', 'count'],
    // Uvicorn closes an idle connection after 5 s, just when a refused client tries again; a
    // reused one could then break for reasons that say nothing about the API.
    noConnectionReuse: true,
  };
}

export function summaryOf(data) {
  return { stdout: JSON.stringify(data.metrics) };
}

export function touchCounters() {
  Object.values(counters).forEach((counter) => counter.add(0));
}

export const pause = (seconds) =>
  new Promise((resolve) => setTimeout(resolve, seconds * 1000));

// Already counted and logged; it only ends the client's visit.
class Counted extends Error {}

function problem(counter, message) {
  counters[counter].add(1);
  console.error(`${counter}: ${message}`);
  return new Counted(message);
}

// Runs one client. k6 does not fail a run whose script throws, so that is counted here.
export async function client(visit) {
  try {
    await visit();
  } catch (error) {
    if (!(error instanceof Counted)) {
      problem('script_errors', error.stack || String(error));
    }
  }
  counters.clients_finished.add(1);
}

function errorCode(response) {
  try {
    return response.json('error_code');
  } catch (_) {
    return null;
  }
}

// One request. Any status but the `accepted` ones is counted as a problem and ends the visit,
// except the 429 of `protection`, after which the client waits as asked and tries again.
async function send(method, path, { token, body = null, accepted, protection = null, params = {} }) {
  const headers = { ...(params.headers || {}) };
  if (token) headers.Authorization = `Bearer ${token}`;
  const retries = protection ? limits.phases.saturation.attempts : 0;
  for (let attempt = 0; ; attempt += 1) {
    const response = await http.asyncRequest(method, `${BASE_URL}${path}`, body, {
      ...params,
      headers,
    });
    if (accepted.includes(response.status)) return response;
    const what = `${method} ${path} -> ${response.status}`;
    if (response.status === 0) {
      throw problem('dropped_connections', `${what} (${response.error})`);
    }
    if (response.status >= 500) throw problem('server_errors', `${what} ${response.body}`);
    const intended =
      protection !== null &&
      response.status === 429 &&
      errorCode(response) === protection.code &&
      response.headers['Retry-After'] === String(RETRY_AFTER_SECONDS);
    if (!intended) {
      const wait = response.headers['Retry-After'];
      throw problem('unexpected_responses', `${what} ${response.body} Retry-After: ${wait}`);
    }
    counters[protection.counter].add(1);
    if (attempt === retries) {
      throw problem('starved_clients', `${what} after ${retries} retries`);
    }
    await pause(RETRY_AFTER_SECONDS + Math.random());
  }
}

export async function signInToDemo(protection = null) {
  const response = await send('POST', '/auth/demo', { accepted: [200], protection });
  return response.json('access_token');
}

export async function signInAsStandardUser() {
  const body = JSON.stringify({ email: `load-${Date.now()}@quantis.io`, password: 'Audit2026!' });
  const params = { headers: { 'Content-Type': 'application/json' } };
  await send('POST', '/auth/register', { body, params, accepted: [201] });
  const response = await send('POST', '/auth/login', { body, params, accepted: [200] });
  return response.json('access_token');
}

// The file is opened by the scenario: k6 only allows that while it starts.
export async function upload(token, name, content, protection = null) {
  const response = await send('POST', '/audits', {
    token,
    body: { file: http.file(content, name) },
    accepted: [202],
    protection,
  });
  counters.jobs_accepted.add(1);
  times.accept_ms.add(response.timings.duration);
  return { path: `/audits/${response.json('id')}`, findings: expected[name] };
}

export async function submitBatch(token, name, content, { sync, protection = null }) {
  const response = await send('POST', '/batches', {
    token,
    body: JSON.stringify({ ...content, sync }),
    params: { headers: { 'Content-Type': 'application/json' } },
    accepted: [sync ? 201 : 202],
    protection,
  });
  counters.jobs_accepted.add(1);
  const job = { path: `/batches/${response.json('id')}`, findings: expected[name] };
  if (sync) {
    finish(job, response.json());
  } else {
    times.accept_ms.add(response.timings.duration);
  }
  return job;
}

export async function poll(token, path, time = times.poll_ms) {
  const response = await send('GET', path, { token, accepted: [200, 404] });
  time.add(response.timings.duration);
  return response;
}

// Polls like the web app until the job ends, and returns it as the API last showed it.
export async function follow(token, job, { poll_seconds, job_deadline_seconds }) {
  const deadline = Date.now() + job_deadline_seconds * 1000;
  for (;;) {
    await pause(poll_seconds);
    const response = await poll(token, job.path);
    if (response.status === 404) throw problem('jobs_lost', `${job.path} is gone`);
    const current = response.json();
    if (current.status === 'COMPLETED' || current.status === 'FAILED') {
      return finish(job, current);
    }
    if (Date.now() > deadline) {
      throw problem(
        'jobs_lost',
        `${job.path} is still ${current.status} after ${job_deadline_seconds} s`,
      );
    }
  }
}

function finish(job, current) {
  if (current.status !== 'COMPLETED') {
    throw problem('jobs_failed', `${job.path}: ${current.status} ${current.error_message}`);
  }
  counters.jobs_finished.add(1);
  checkFindings(job, current.anomaly_count);
  return current;
}

function checkFindings(job, found) {
  if (found !== job.findings) {
    throw problem('wrong_findings', `${job.path}: ${found} instead of ${job.findings}`);
  }
}

export async function readFindings(token, job) {
  const response = await send('GET', `${job.path}/report`, { token, accepted: [200] });
  checkFindings(job, response.json('total_anomalies'));
}

// The first read writes the report, the second finds it stored; only the second is "cached".
export async function readReportTwice(token, job) {
  for (const time of [times.report_first_ms, times.report_cached_ms]) {
    const response = await send('GET', `${job.path}/executive-report`, { token, accepted: [200] });
    time.add(response.timings.duration);
  }
}

// `smallest`: an export without the dataset's rows is a few kilobytes and must not pass.
export async function exportWorkbook(token, job, smallest) {
  const response = await send('GET', `${job.path}/export`, {
    token,
    accepted: [200],
    // k6 gives up after 60 s by default, before the ceiling of 90 s.
    params: { timeout: '120s', responseType: 'none' },
  });
  const size = Number(response.headers['Content-Length']);
  if (!(size >= smallest)) {
    throw problem('unexpected_responses', `${job.path}/export has ${size} bytes`);
  }
  times.export_ms.add(response.timings.duration);
}

export async function firstSample(token) {
  const response = await send('GET', '/audits', { token, accepted: [200] });
  return `/audits/${response.json('items').find((job) => job.is_sample).id}`;
}
