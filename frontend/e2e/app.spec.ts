import { randomUUID } from "node:crypto";
import { writeFile } from "node:fs/promises";
import { expect, test, type Browser, type Page } from "@playwright/test";

const EMAIL = "dev@docgauge.local";
const PASSWORD = "docgauge-development";

async function signIn(page: Page, password = PASSWORD) {
  await page.goto("/login");
  await page.getByLabel("Email").fill(EMAIL);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
}

/** Prints HTML to PDF in a separate page. With "scan", every page becomes a picture first. */
async function makePdf(browser: Browser, pages: string[], { scan = false } = {}) {
  const page = await browser.newPage({ viewport: { width: 1240, height: 700 } });
  let html = "";
  for (const text of pages) {
    const body = `<p style="font: 28px Arial, sans-serif; margin: 60px">${text}</p>`;
    if (scan) {
      await page.setContent(body);
      const image = (await page.screenshot()).toString("base64");
      html += `<img style="width: 100%" src="data:image/png;base64,${image}">`;
    } else {
      html += `<div style="break-after: page">${body}</div>`;
    }
  }
  await page.setContent(html);
  const pdf = await page.pdf({ format: "A4" });
  await page.close();
  return pdf;
}

async function upload(page: Page, name: string, buffer: Buffer) {
  await page
    .getByLabel(/Drop PDF files here/)
    .setInputFiles({ name, mimeType: "application/pdf", buffer });
}

const row = (page: Page, name: string) => page.getByRole("listitem").filter({ hasText: name });
const name = () => `${randomUUID()}.pdf`;

test("signing in and out", async ({ page, context }) => {
  await page.goto("/documents");
  await expect(page).toHaveURL(/\/login$/);

  await signIn(page, "wrong password");
  await expect(page.getByText("Email or password is wrong.")).toBeVisible();

  await signIn(page);
  await expect(page.getByRole("heading", { name: "Documents" })).toBeVisible();
  const [cookie] = await context.cookies();
  expect(cookie).toMatchObject({ httpOnly: true, sameSite: "Lax" });

  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page).toHaveURL(/\/login$/);
  expect(await context.cookies()).toEqual([]);
});

test("a scanned Turkish document can be uploaded and read", async ({ page, browser }) => {
  const file = name();
  const text = `Şirketin yıllık geliri İstanbul şubesinde büyüdü. ${randomUUID().slice(0, 8)}`;
  const pdf = await makePdf(browser, [text], { scan: true });

  await signIn(page);
  await upload(page, file, pdf);
  await expect(row(page, file).getByText("Ready")).toBeVisible({ timeout: 60_000 });
  await page.getByRole("link", { name: file }).click();

  const extracted = page.getByRole("region", { name: "Extracted text" });
  await expect(extracted).toContainText("yıllık geliri İstanbul şubesinde");
  await expect(extracted).toContainText("Read with OCR");
  await expect(page.getByRole("region", { name: "Original page" }).locator("canvas")).toBeVisible();
});

test("pages can be browsed and linked to, and the document deleted", async ({ page, browser }) => {
  const file = name();
  const run = randomUUID();
  const pdf = await makePdf(
    browser,
    [1, 2, 3].map((n) => `This is page number ${n} of ${run}`),
  );

  await signIn(page);
  await upload(page, file, pdf);
  await page.getByRole("link", { name: file }).click();
  const extracted = page.getByRole("region", { name: "Extracted text" });
  const original = page.getByRole("region", { name: "Original page" });
  await expect(extracted).toContainText("page number 1", { timeout: 60_000 });

  await page.getByRole("button", { name: "Next" }).click();
  await expect(extracted).toContainText("page number 2");
  await expect(original).toContainText("page number 2"); // the text layer of the PDF itself
  await expect(page).toHaveURL(/\?page=2$/);
  await page.reload();
  await expect(extracted).toContainText("page number 2");
  await page.getByRole("spinbutton").fill("3");
  await page.keyboard.press("Enter");
  await expect(extracted).toContainText("page number 3");
  await expect(page.getByRole("button", { name: "Next" })).toBeDisabled();

  await page.getByRole("link", { name: "← Documents" }).click();
  page.once("dialog", (dialog) => dialog.accept());
  await page.getByRole("button", { name: `Delete ${file}` }).click();
  await expect(row(page, file)).toHaveCount(0);
});

test("problems with a file are explained", async ({ page }, testInfo) => {
  await signIn(page);
  await upload(page, "notes.txt", Buffer.from("just text"));
  await expect(row(page, "notes.txt")).toContainText("The file is not a PDF.");

  const large = testInfo.outputPath("too-large.pdf");
  await writeFile(large, Buffer.alloc(51 * 1024 * 1024, "%PDF-"));
  await page.getByLabel(/Drop PDF files here/).setInputFiles(large);
  await expect(row(page, "too-large.pdf")).toContainText("Larger than 50 MB");

  const broken = name();
  await upload(page, broken, Buffer.from(`%PDF-1.7 ${broken}`));
  await expect(row(page, broken).getByText("Failed")).toBeVisible({ timeout: 60_000 });
  await page.getByRole("link", { name: broken }).click();
  await expect(page.getByText("The PDF is damaged and cannot be read.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Process again" })).toBeVisible();
});

test("a question finds its page, and each result shows how it was found", async ({
  page,
  browser,
}) => {
  const file = name();
  const run = randomUUID().slice(0, 8);
  await signIn(page);
  await upload(page, file, await makePdf(browser, [`Sözleşmenin fesih süresi ${run} gündür.`]));
  await expect(row(page, file).getByText("Ready")).toBeVisible({ timeout: 60_000 });

  await page
    .getByRole("navigation", { name: "Main" })
    .getByRole("link", { name: "Search" })
    .click();
  const question = page.getByRole("searchbox", { name: "Question" });
  // On by default where a reranker is set up, as in the e2e stack.
  const rerank = page.getByLabel("Rerank the best results");
  await expect(rerank).toBeChecked();
  await rerank.uncheck();
  await question.fill(`fesih süresi ${run}`);
  await page.getByRole("button", { name: "Search" }).click();
  const first = page.getByRole("region", { name: "Results" }).getByRole("listitem").first();
  await expect(first.getByRole("link")).toHaveText(`${file}, page 1`);
  await expect(first).toContainText(`fesih süresi ${run} gündür`);
  const origin = first.getByLabel("How it was found");
  await expect(origin).toContainText("By meaning: #1");
  await expect(origin).toContainText("By words: #1");
  await expect(origin).toContainText("Combined:");
  await expect(origin).not.toContainText("Reranker");

  // The e2e stack has a fake reranker: the share of the words of the question in the text.
  await rerank.check();
  await page.getByRole("button", { name: "Search" }).click();
  await expect(origin).toContainText("Reranker: #1 (1.00)");

  await first.getByRole("link").click();
  await expect(page).toHaveURL(/\/documents\/[^/]+\?page=1$/);
  await expect(page.getByRole("region", { name: "Extracted text" })).toContainText(run);
  await page.goBack();
  await expect(question).toHaveValue(`fesih süresi ${run}`);
  await expect(origin).toContainText("Reranker: #1");

  await page.route(/\/search$/, async (route) => {
    const response = await route.fetch();
    await route.fulfill({
      response,
      json: { ...(await response.json()), documents_not_searched: 2 },
    });
  });
  await page.getByLabel("Find by").selectOption("Words only");
  await question.fill(`nothing${run}here`);
  await page.getByRole("button", { name: "Search" }).click();
  await expect(page.getByText("Nothing found.")).toBeVisible();
  await expect(page.getByText("2 documents were not searched")).toBeVisible();
});

test("the API is only reachable with a session and from our own pages", async ({ page }) => {
  expect((await page.request.get("/api/v1/me")).status()).toBe(401);

  await signIn(page);
  await expect(page.getByRole("heading", { name: "Documents" })).toBeVisible();
  expect((await page.request.get("/api/v1/me")).status()).toBe(200);
  expect((await page.request.get("/api/v1/%2e%2e/%2e%2e/docs")).status()).toBe(404);
  const foreign = await page.request.delete(`/api/v1/documents/${randomUUID()}`, {
    headers: { "Sec-Fetch-Site": "cross-site" },
  });
  expect(foreign.status()).toBe(403);
});

test("progress is shown, and Markdown is displayed but never acted on", async ({
  page,
  browser,
}) => {
  const file = name();
  await signIn(page);
  await upload(page, file, await makePdf(browser, [randomUUID()]));
  await expect(row(page, file).getByText("Ready")).toBeVisible({ timeout: 60_000 });

  // The answers of the API are replaced, because Docling is not part of this stack.
  let progress: object | null = { stage: "extracting", pages_done: 12, pages_total: 28 };
  await page.route(/\/api\/v1\/documents\/[^/]+$/, async (route) => {
    const response = await route.fetch();
    const status = progress ? "processing" : "ready";
    await route.fulfill({ response, json: { ...(await response.json()), status, progress } });
  });
  const source = [
    "## Income",
    "| Branch | 2026 |\n|---|---|\n| İstanbul | 1.344 |",
    "<script>document.title = 'attacked'</script>",
    "![picture](https://attacker.example/a.png) [click here](https://attacker.example/)",
  ].join("\n\n");
  await page.route(/\/pages\?/, async (route) => {
    const response = await route.fetch();
    const body = await response.json();
    Object.assign(body.items[0], { format: "markdown", extracted_text: source });
    await route.fulfill({ response, json: body });
  });
  const foreign: string[] = [];
  page.on("request", (request) => {
    if (request.url().includes("attacker.example")) foreign.push(request.url());
  });

  await page.getByRole("link", { name: file }).click();
  await expect(page.getByText("12 of 28 pages")).toBeVisible();
  progress = { stage: "embedding", pages_done: 28, pages_total: 28 };
  await expect(page.getByText("Preparing for search…")).toBeVisible();
  progress = null;
  await expect(page.getByText("Ready")).toBeVisible();

  const extracted = page.getByRole("region", { name: "Extracted text" });
  await expect(extracted.getByRole("heading", { name: "Income" })).toBeVisible();
  await expect(extracted.getByRole("columnheader")).toHaveText(["Branch", "2026"]);
  await expect(extracted.getByRole("cell")).toHaveText(["İstanbul", "1.344"]);
  await expect(extracted).toContainText("click here");
  await expect(extracted.locator("a, img, script")).toHaveCount(0);
  await expect(page).not.toHaveTitle("attacked");
  expect(foreign).toEqual([]);

  await extracted.getByRole("button", { name: "Show source" }).click();
  await expect(extracted).toContainText("| İstanbul | 1.344 |");
});

test("an answer comes with its sources, and a source opens its page with the quote", async ({
  page,
  browser,
}) => {
  const file = name();
  const run = randomUUID().slice(0, 8);
  const sentence = `Kira sözleşmesinin fesih bildirimi ${run} gün önceden yazılı yapılır.`;
  await signIn(page);
  await upload(page, file, await makePdf(browser, [sentence]));
  await expect(row(page, file).getByText("Ready")).toBeVisible({ timeout: 60_000 });

  await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Chat" }).click();
  await expect(page.getByRole("heading", { name: "Ask your documents" })).toBeVisible();
  const question = page.getByRole("textbox", { name: "Question" });
  await question.fill(`fesih bildirimi ${run}`);
  await question.press("Enter");

  // The answer appears whole, with its sources; the steps are shown until then.
  const answer = page.getByRole("article", { name: "Answer" });
  await expect(answer).toContainText(sentence);
  const card = answer.getByRole("region", { name: "Sources of the answer" }).getByRole("button");
  await expect(card).toContainText(file);
  await expect(card).toContainText("Quote found in the document");
  await expect(answer).toContainText("Fake model");
  await expect(page).toHaveURL(/\/chat\?c=[0-9a-f-]+$/);

  await answer.getByRole("button", { name: "S1", exact: true }).click();
  const source = page.getByRole("region", { name: "Source", exact: true });
  await expect(source).toContainText("Found on this page, marked in yellow");
  await expect(source.locator("mark").first()).toBeVisible();
  await source.getByRole("button", { name: "Close" }).click();

  // The same conversation after a reload; this time the model also gets the page as an image.
  await page.reload();
  await expect(answer).toContainText(sentence);
  await page.getByLabel("Show the pages").check();
  await question.fill(`fesih bildirimi ${run} yazılı mı?`);
  await page.getByRole("button", { name: "Ask" }).click();
  await expect(page.getByRole("article", { name: "Answer" }).nth(1)).toContainText(
    /\d+ pages? as images?/,
  );

  page.once("dialog", (dialog) => dialog.accept());
  await page.getByRole("button", { name: "Delete conversation" }).click();
  await expect(page.getByRole("heading", { name: "Ask your documents" })).toBeVisible();
  await expect(page).toHaveURL(/\/chat$/);
});

test("the experiments page lists the experiments of a workspace", async ({ page }) => {
  await signIn(page);
  await page.getByRole("link", { name: "Experiments" }).click();
  await expect(page.getByRole("heading", { name: "Experiments" })).toBeVisible();
  // Either a list or the empty note: both mean the request for the workspace worked.
  await expect(
    page.getByRole("list").or(page.getByText("No experiments in this workspace yet.")),
  ).toBeVisible();
});
