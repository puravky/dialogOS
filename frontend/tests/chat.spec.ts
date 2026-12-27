import { createServer } from "node:http";
import { expect, test } from "@playwright/test";

const user = { id: "test-user", email: "reader@example.org" };
const encode = (value: object) => Buffer.from(JSON.stringify(value)).toString("base64url");
const token = [encode({ alg: "HS256" }), encode({ sub: user.id, exp: 2000000000 }), "dGVzdA"].join(".");
const requests: string[] = [];
const sessionResponses: (number | "stall")[] = [];
let brief: { id: string; status: string; text: string; citations: object[] } | null = null;
let disconnected = false;
const comparison = [
  "**Reducing hallucinations**",
  "",
  "| Approach | How it works | Best for | Strengths | Limitations |",
  "| --- | --- | --- | --- | --- |",
  "| **RAG** | Retrieve documents | Research | Grounding<br>Freshness | Retrieval quality |",
  "",
  "Literal `<br>` and <img src=x>.",
].join("\n");
const server = createServer(async (req, res) => {
  res.setHeader("Access-Control-Allow-Origin", "http://127.0.0.1:3861");
  res.setHeader("Access-Control-Allow-Methods", "GET, POST, PATCH, DELETE");
  res.setHeader("Access-Control-Allow-Headers", "authorization, content-type, x-filename");
  res.setHeader("Content-Type", "application/json");
  if (req.method === "OPTIONS") return res.end();
  if (req.url?.startsWith("/auth/v1/token")) {
    return res.end(JSON.stringify({ user, access_token: token, refresh_token: "mock", expires_in: 3600, token_type: "bearer" }));
  }
  if (req.url === "/auth/v1/user") return res.end(JSON.stringify(user));
  if (req.url?.startsWith("/auth/v1/logout")) return res.writeHead(204).end();
  if (req.headers.authorization !== "Bearer " + token) {
    res.writeHead(401).end();
    return;
  }
  if (req.url === "/api/threads" && sessionResponses.length) {
    const status = sessionResponses.shift()!;
    if (status === "stall") return;
    if (status === 200) return res.writeHead(200, { "Content-Type": "text/html" }).end("Starting");
    return res.writeHead(status).end();
  }
  if (req.url?.endsWith("/brief")) {
    if (req.method === "POST") brief = { id: "brief", status: "pending", text: "Finding [1]",
      citations: [{ number: 1, title: "Research update", url: "https://example.org/report", excerpt: "Study" }] };
    return res.end(JSON.stringify(brief));
  }
  if (req.url?.endsWith("/brief/decision") && brief) {
    let raw = "";
    for await (const chunk of req) raw += chunk;
    const body = JSON.parse(raw);
    brief.status = body.action === "approve" ? "approved" : "rejected";
    brief.text = body.text;
    return res.end(JSON.stringify(brief));
  }
  if (req.url?.endsWith("/brief/export")) return res.end(brief?.text);
  if (req.method === "DELETE") return res.end(JSON.stringify({ files_removed: true }));
  if (req.method === "PATCH") {
    let raw = "";
    for await (const chunk of req) raw += chunk;
    return res.end(JSON.stringify({ thread_id: req.url!.split("/").pop(), title: JSON.parse(raw).title }));
  }
  if (req.method === "GET") return res.end("[]");
  if (req.url?.startsWith("/api/documents/") && req.headers["x-filename"]) {
    return res.end(JSON.stringify({
      id: "doc", filename: req.headers["x-filename"], chunk_count: 2,
      object_path: "user/thread/doc.pdf",
    }));
  }
  const thread_id = req.url!.split("/")[3];
  requests.push(thread_id);
  let body = "";
  for await (const chunk of req) body += chunk;
  const { content, web_search, allow_openrouter } = JSON.parse(body);
  res.setHeader("Content-Type", "text/event-stream");
  function send(event: string, fields: object) {
    res.write("event: " + event + "\r\ndata: " + JSON.stringify({ version: "1", ...fields }) + "\r\n\r\n");
  }
  if (content === "Limited" && allow_openrouter === undefined) {
    send("status", { phase: "generating" });
    send("error", { code: "model_rate_limited", retry_after: 864, message: "private details" });
    return res.end();
  }
  if (content === "Burst") {
    const text = "First words " + "streaming ".repeat(75) + "finished";
    send("token", { content: text });
    send("done", { thread: { thread_id, title: "Burst" }, message: { role: "assistant", content: text } });
    return res.end();
  }
  if (web_search) {
    send("status", { phase: "searching" });
    send("done", { thread: { thread_id, title: "Web research" }, message: {
      role: "assistant", content: "Online evidence [1].", citations: [{
        number: 1, title: "Research update", url: "https://example.org/report",
        excerpt: "A new study.",
      }],
    } });
    return res.end();
  }
  send("status", { phase: "generating" });
  if (content === "Evidence") {
    send("done", { thread: { thread_id, title: "My study" }, message: {
      role: "assistant", content: "Study result [1].", citations: [{
        number: 1, document_id: "doc", filename: "study.pdf", page_number: 2,
        chunk_index: 1, excerpt: "Second page evidence",
      }],
    } });
    return res.end();
  }
  if (content === "Invalid link") {
    send("done", { thread: { thread_id, title: "My study" }, message: {
      role: "assistant", content: "Result [1].", citations: [{
        number: 1, title: "Broken reference", url: "invalid", excerpt: "Saved text",
      }],
    } });
    return res.end();
  }
  if (content === "Compare") {
    send("token", { content: comparison });
    return;
  }
  send("token", { content: "Partial" });
  if (content === "Disconnect") return res.end();
  if (content === "Stop me") {
    res.on("close", () => { disconnected = true; });
    return;
  }
  if (content === "Fail") {
    send("error", { message: "private details" });
  } else {
    send("done", { thread: { thread_id, title: "My study" }, message: { role: "assistant", content: "Final result" } });
  }
  res.end();
});

test.beforeAll(async () => {
  await new Promise<void>(resolve => server.listen(3862, "127.0.0.1", resolve));
});
test.afterAll(() => { server.closeAllConnections(); server.close(); });

async function signIn(page: import("@playwright/test").Page) {
  await page.goto("/");
  await page.getByLabel("Email address").fill(user.email);
  await page.getByLabel("Password", { exact: true }).fill("test-password");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByLabel("Research question")).toBeVisible();
}

test("session loading recovers from a sleeping server", async ({ page }) => {
  await signIn(page);
  sessionResponses.push(503, 200);
  await page.reload({ waitUntil: "commit" });
  await expect(page.getByText("Opening your workspace…")).toBeVisible();
  await expect(page.getByLabel("Research question")).toBeVisible({ timeout: 15_000 });
  expect(sessionResponses).toHaveLength(0);
});

test("a stalled session read times out and retries", async ({ page }) => {
  await signIn(page);
  sessionResponses.push("stall");
  await page.reload({ waitUntil: "commit" });
  await expect(page.getByLabel("Research question")).toBeVisible({ timeout: 25_000 });
  expect(sessionResponses).toHaveLength(0);
});

test("session loading surfaces authentication errors without retrying", async ({ page }) => {
  await signIn(page);
  sessionResponses.push(401);
  await page.reload();
  await expect(page.getByText("Reload sessions")).toBeVisible();
});

test("signing out protects the workspace until the next login", async ({ page }) => {
  await signIn(page);
  await page.getByRole("button", { name: "Settings" }).click();
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page.getByLabel("Email address")).toBeVisible();
  await page.goto("/workspace");
  await expect(page).toHaveURL("/");
  await signIn(page);
});

test("a PDF is attached automatically before the first question", async ({ page }) => {
  await signIn(page);
  const upload = page.waitForRequest(req => req.method() === "POST" && req.url().includes("/api/documents/"));
  await page.getByLabel("Choose PDF").setInputFiles({
    name: "study.pdf", mimeType: "application/pdf", buffer: Buffer.from("%PDF-test"),
  });
  const id = (await upload).url().split("/").pop();
  expect(id).not.toBe("extract");
  await expect(page.locator(".files").getByText("study.pdf")).toBeVisible();
  await expect(page.getByText("First page")).toHaveCount(0);
  await expect(page.getByText("Save privately")).toHaveCount(0);
  await page.getByLabel("Research question").fill("Evidence");
  await page.getByLabel("Send question").click();
  await page.getByRole("button", { name: "study.pdf · p. 2" }).click();
  expect(requests.at(-1)).toBe(id);
  await expect(page.getByText("Second page evidence")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.locator(".excerpt")).toBeHidden();
  await page.getByRole("button", { name: "New session" }).click();
  await expect(page.locator(".files").getByText("study.pdf")).toHaveCount(0);
  await expect(page.getByText("Second page")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Attach PDF" })).toBeVisible();
});

test("web search stays on for follow-ups and sources appear only inline", async ({ page }) => {
  await signIn(page);
  const web = page.getByRole("button", { name: "Web search" });
  await web.click();
  await expect(web).toHaveAttribute("aria-pressed", "true");
  await page.getByLabel("Research question").fill("Latest research?");
  await page.getByLabel("Send question").click();
  await expect(page.locator(".answer .source-chip")).toHaveAttribute("href", "https://example.org/report");
  await expect(web).toHaveAttribute("aria-pressed", "true");
  await page.getByLabel("Research question").fill("Follow-up research");
  await page.getByLabel("Send question").click();
  await expect(page.locator(".answer .source-chip")).toHaveCount(2);
  await expect(page.getByText("Sources", { exact: true })).toHaveCount(0);
  await page.getByText("Draft brief from latest cited answer").click();
  await expect(page.getByText("Download Markdown")).toHaveCount(0);
  await expect(page.locator(".brief details")).toHaveCount(0);
  await page.getByText("Reject draft").click();
  await page.getByText("Draft brief from latest cited answer").click();
  await page.getByLabel("Brief draft").fill("Reviewed finding [1]");
  await expect(page.getByText(/Unsaved edits/)).toBeVisible();
  await page.getByText("Approve brief").click();
  await expect(page.getByText("Reviewed finding [1]")).toBeVisible();
  const download = page.waitForEvent("download");
  await page.getByText("Download Markdown").click();
  expect((await download).suggestedFilename()).toBe("research-brief.md");
  await page.getByRole("button", { name: "New session" }).click();
  await expect(web).toHaveAttribute("aria-pressed", "false");
  brief = null;
});

test("stream, stop, continue and start a separate session", async ({ page }) => {
  requests.length = 0;
  await signIn(page);
  const input = page.getByLabel("Research question");
  await input.fill("Stop me");
  await input.press("Enter");
  await expect(page.getByText("Partial", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Stop", exact: true }).click();
  await expect.poll(() => disconnected).toBe(true);
  await expect(page.getByText("Partial", { exact: true })).toBeVisible();
  await input.fill("Continue");
  await input.press("Enter");
  await expect(page.getByText("Final result")).toBeVisible();
  await expect(page.getByRole("link", { name: "My study" })).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole("button", { name: "New session" }).click();
  await expect(page.getByText("Final result")).toHaveCount(0);
  await input.fill("Fail");
  await page.getByLabel("Send question").click();
  await expect(page.getByText(/Generation failed/)).toBeVisible();
  await expect(page.getByText("private details")).toHaveCount(0);
  expect(requests).toHaveLength(3);
  expect(requests[0]).toBe(requests[1]);
  expect(requests[2]).not.toBe(requests[1]);
  await input.fill("Compare");
  await input.press("Enter");
  const table = page.getByRole("table");
  await expect(table.getByRole("columnheader")).toHaveCount(5);
  await expect(table.locator("strong")).toHaveText("RAG");
  await expect(table.locator("br")).toHaveCount(1);
  await expect(page.locator(".answer code")).toHaveText("<br>");
  await expect(page.locator(".answer img")).toHaveCount(0);
  await expect(page.locator(".comparison")).toBeVisible();
  expect(await page.locator(".comparison").evaluate(el => el.scrollWidth > el.clientWidth)).toBe(true);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.getByRole("button", { name: "Stop", exact: true }).click();
  await expect(table).toBeVisible();
  expect(await page.locator(".transcript").evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true);
});

test("fallback is server controlled and errors stay private", async ({ page }) => {
  await signIn(page);
  await expect(page.getByRole("button", { name: "Answer settings" })).toHaveCount(0);
  await page.getByLabel("Research question").fill("Limited");
  await page.getByLabel("Send question").click();
  await expect(page.getByText(/shared AI service.*15 min/)).toBeVisible();
  await expect(page.getByText("private details")).toHaveCount(0);
});

test("workspace shortcuts, search and mobile navigation", async ({ page }) => {
  await signIn(page);
  await page.getByRole("button", { name: "Compare approaches" }).click();
  const question = page.getByLabel("Research question");
  await expect(question).toBeFocused();
  await expect(question).toHaveValue(/Compare retrieval/);
  await expect(page.getByRole("button", { name: "Explore a topic" })).toBeDisabled();
  await page.getByLabel("Send question").click();
  await expect(page.getByText("Final result")).toBeVisible();
  const filter = page.getByRole("searchbox", { name: "Search sessions" });
  await filter.fill("unknown");
  await expect(page.getByText("No matching sessions.")).toBeVisible();
  await filter.fill("study");
  await expect(page.getByRole("link", { name: "My study" })).toBeVisible();
  await page.getByLabel("Collapse sidebar").click();
  await expect(filter).toBeHidden();
  await page.getByLabel("Expand sidebar").click();
  await expect(filter).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByLabel("Open sidebar").click();
  await expect(page.getByLabel("Close sidebar")).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(page.getByLabel("Open sidebar")).toBeFocused();
});

test("account form keeps email and clears the password when switching modes", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 });
  await page.goto("/");
  const email = page.getByLabel("Email address");
  const password = page.getByLabel("Password", { exact: true });
  await email.fill(user.email);
  await password.fill("test-password");
  await page.getByLabel("Show password").click();
  await expect(password).toHaveAttribute("type", "text");
  await page.getByRole("button", { name: "Create an account" }).click();
  await expect(email).toHaveValue(user.email);
  await expect(password).toHaveValue("");
  await expect(password).toHaveAttribute("type", "password");
  await expect(page.getByRole("button", { name: "Create account" })).toBeVisible();
});

test("a malformed citation keeps the excerpt readable without a link", async ({ page }) => {
  await signIn(page);
  await page.getByLabel("Research question").fill("Invalid link");
  await page.getByLabel("Send question").click();
  await page.getByRole("button", { name: "Broken reference" }).click();
  await expect(page.getByText("Saved text")).toBeVisible();
  await expect(page.getByRole("link", { name: "Open source" })).toHaveCount(0);
});

test("a truncated stream releases the composer and reports the interruption", async ({ page }) => {
  await signIn(page);
  const question = page.getByLabel("Research question");
  await question.fill("Disconnect");
  await page.getByLabel("Send question").click();
  await expect(page.getByText("The stream ended before completion.")).toBeVisible();
  await expect(question).toBeEditable();
  await question.fill("Continue");
  await page.getByLabel("Send question").click();
  await expect(page.getByText("Final result")).toBeVisible();
});

test("theme persists, then a session can be renamed and deleted", async ({ page }) => {
  await signIn(page);
  await expect(page.locator(".chat")).toHaveAttribute("data-theme", "light");
  await page.getByRole("button", { name: "Settings" }).click();
  await expect(page.getByText(user.email)).toBeVisible();
  await page.getByRole("switch").click();
  await page.reload();
  await expect(page.locator(".chat")).toHaveAttribute("data-theme", "dark");
  await page.getByLabel("Research question").fill("Hello");
  await page.getByLabel("Send question").click();
  await page.getByLabel("Rename My study").click();
  await page.getByLabel("Session title").fill("Audit");
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page.locator(".bar strong")).toHaveText("Audit");
  await page.getByLabel("Delete Audit").click();
  await page.getByText("Cancel").click();
  await page.getByLabel("Delete Audit").click();
  await page.getByRole("button", { name: "Delete", exact: true }).click();
  await expect(page.locator("nav a")).toHaveCount(0);
  await expect(page.locator(".answer")).toHaveCount(0);
  await expect(page).toHaveURL("/workspace");
});

test("a burst drains progressively even when done arrives immediately", async ({ page }) => {
  await signIn(page);
  const input = page.getByLabel("Research question");
  await input.fill("Burst");
  await input.press("Enter");
  const answer = page.locator(".answer");
  await expect(answer).toContainText("First words");
  expect(await answer.innerText()).not.toContain("finished");
  await expect(answer).toContainText("finished");
  await expect(input).toBeEditable();
  await input.fill("Burst");
  await input.press("Enter");
  await expect(answer.nth(1)).toContainText("First words");
  await page.getByRole("button", { name: "Stop", exact: true }).click();
  const partial = await answer.nth(1).innerText();
  await expect(page.getByText(/Stopped/)).toBeVisible();
  expect(partial).not.toContain("finished");
  await expect(answer.nth(1)).toHaveText(partial);
});
