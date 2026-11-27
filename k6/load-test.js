import http from 'k6/http';
import { check } from 'k6';

const BASE_URL = __ENV.BASE_URL || 'http://localhost:8000';

export const options = {
  scenarios: {
    guestbook_load: {
      executor: 'constant-arrival-rate',
      rate: 10,
      timeUnit: '1s',
      duration: '45s',
      preAllocatedVUs: 5,
      maxVUs: 25,
    },
  },
  thresholds: {
    http_req_failed: ['rate<0.05'],
  },
};

export default function () {
  const home = http.get(`${BASE_URL}/`);
  check(home, { 'home returns 200': (response) => response.status === 200 });

  const messages = http.get(`${BASE_URL}/messages`);
  check(messages, { 'messages returns 200': (response) => response.status === 200 });

  if (__ITER % 3 === 0) {
    const created = http.post(
      `${BASE_URL}/messages`,
      JSON.stringify({ author: 'k6', text: `Load test iteration ${__ITER}` }),
      { headers: { 'Content-Type': 'application/json' } },
    );
    check(created, { 'message is accepted': (response) => response.status === 200 });
  }
}
