import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./tests",
  use: { baseURL: "http://127.0.0.1:3861", channel: process.env.CI ? undefined : "chrome" },
  webServer: {
    command: "npx next build --webpack && npx next start -H 127.0.0.1 -p 3861",
    env: {
      NEXT_PUBLIC_OPENROUTER_FALLBACK: "true",
      NEXT_PUBLIC_SUPABASE_URL: "http://127.0.0.1:3862",
      NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY: "sb_publishable_mock",
      NEXT_PUBLIC_API_URL: "http://127.0.0.1:3862",
    },
    url: "http://127.0.0.1:3861",
    timeout: 180_000,
  },
});
