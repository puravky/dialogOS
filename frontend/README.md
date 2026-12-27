# dialogOS web app

The Next.js workspace loads saved sessions on the server. After sign-in, the
browser sends questions and PDF uploads directly to FastAPI.

Follow the [setup guide](../docs/SETUP.md) for Node, Supabase and the API.
From this directory, run `npm ci` and `npm run dev`.

## Checks

Run `npm run lint`, then `npx next typegen && npx tsc --noEmit`.
Run `npx playwright test` to build and exercise the workspace with mock
services. The test build uses local mock URLs. Rebuild with the intended
public environment variables before running a real production server.
