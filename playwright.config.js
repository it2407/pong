import { defineConfig } from '@playwright/test';

// Runs the FastAPI + Socket.IO server locally (same entrypoint as Docker).
// Set BASE_URL to run against a deployed instance instead, e.g.
//   BASE_URL=https://pong2.kube.sspu-opava.cz npx playwright test
const deployed = process.env.BASE_URL;

export default defineConfig({
  testDir: './tests',
  timeout: 30_000,
  use: {
    baseURL: deployed ?? 'http://127.0.0.1:3210',
  },
  webServer: deployed ? undefined : {
    command: 'python3 -m uvicorn server:app --host 127.0.0.1 --port 3210',
    reuseExistingServer: true,
    stdout: 'ignore',
  },
  projects: [
    { name: 'chromium', use: { browserName: 'chromium' } },
  ],
});
