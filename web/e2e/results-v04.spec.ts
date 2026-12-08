import { expect, test } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

// The v0.4 page is read from the committed reports, so every expected figure here is read
// from the same files rather than typed in.
const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "..");
const read = (id: string) => JSON.parse(fs.readFileSync(path.join(ROOT, "evals", "reports", `${id}.json`), "utf-8"));
const REPO = "https://github.com/crisnc100/askwell/blob/main/";

interface Rate {
  n: number;
  of: number;
  rate: number;
}
type Report = {
  trials: number;
  table: ({ system: string } & Record<string, Rate>)[];
  question_level?: { system: string; right: Rate }[];
  misses: { system?: string; item_id: string; outcome: string }[];
  ambiguous: { system: string; items: number; trials: number; answered_without_asking: Rate; wrong: Rate; refused: Rate }[];
};
const final: Report = read("v04-final-on");
const before: Report = read("v04-final-before");
const sonnet: Report = read("v04-final-sonnet");
const t = (r: Report, system: string) => r.table.find((x) => x.system === system)!;
const right = (r: Report, system: string) => r.question_level!.find((q) => q.system === system)!.right;
const oneIn = (r: Rate) => `1 in ${Math.round(r.of / r.n)}`;
const pct = (x: number) => `${(x * 100).toFixed(1)}%`;

test("the headline figures equal the report JSON", async ({ page }) => {
  await page.goto("/results/");
  const r = right(final, "ledgerline");
  const w = t(final, "ledgerline").wrong_answer_rate_given_answered;
  const refused = t(final, "ledgerline").refusal_recall;
  await expect(page.locator('.line[data-line="right"] .figure strong')).toHaveText(`${r.n} of ${r.of}`);
  await expect(page.locator('.line[data-line="right"]')).toContainText(`up from ${right(before, "ledgerline").n} before`);
  await expect(page.locator('.line[data-line="wrong"] .figure strong')).toHaveText(`About ${oneIn(w)}`);
  await expect(page.locator('.line[data-line="wrong"]')).toContainText(`(${pct(w.rate)})`);
  await expect(page.locator('.line[data-line="wrong"]')).toContainText(
    `down from ${oneIn(t(before, "ledgerline").wrong_answer_rate_given_answered)} before`,
  );
  expect(refused.n).toBe(refused.of);
  await expect(page.locator('.line[data-line="unsure"] .figure strong')).toHaveText(`All ${refused.of / final.trials}`);

  const bars = (chart: string, bar: string) => page.locator(`.chart[data-chart="${chart}"] [data-bar="${bar}"]`);
  await expect(bars("right", "final")).toHaveAttribute("data-value", String(r.n));
  await expect(bars("right", "direct")).toHaveAttribute("data-value", String(right(final, "oneshot").n));
  await expect(bars("right", "before")).toHaveAttribute("data-value", String(right(before, "ledgerline").n));
  for (const [bar, rep, sys] of [
    ["final", final, "ledgerline"],
    ["direct", final, "oneshot"],
    ["before", before, "ledgerline"],
  ] as const) {
    const rate = t(rep, sys).wrong_answer_rate_given_answered;
    await expect(bars("wrong", bar)).toHaveAttribute("data-value", String(rate.rate));
    await expect(bars("wrong", bar).locator(".bar-value")).toHaveText(pct(rate.rate));
  }
  const direct = t(final, "oneshot").refusal_recall;
  await expect(page.locator("[data-refusals]")).toContainText(`all ${refused.of} times`);
  await expect(page.locator("[data-refusals]")).toContainText(`${direct.n} of ${direct.of}`);
});

test("every answer is accounted for, and the wrong answers add up by kind", async ({ page }) => {
  await page.goto("/results/");
  const a = t(final, "ledgerline");
  await expect(page.locator('[data-stack="final"] .stack-said')).toHaveText(
    `right ${a.execution_accuracy.n}, said it couldn't answer ${a.false_refusal_rate.n}, wrong ${a.wrong_answer_rate_given_answered.n} (of ${a.execution_accuracy.of})`,
  );
  // Counted by question: the outcome a missed question had in most of its trials.
  const byItem = new Map<string, string[]>();
  for (const m of final.misses.filter((m) => (m.system ?? "ledgerline") === "ledgerline"))
    byItem.set(m.item_id, [...(byItem.get(m.item_id) ?? []), m.outcome]);
  const missed = [...byItem.values()].filter((o) => o.length >= 2);
  const count = (kind: string) => missed.filter((o) => o.filter((x) => x === kind).length * 2 > o.length).length;
  await expect(page.locator("#breakdown")).toContainText(
    `Askwell got ${right(final, "ledgerline").n} right, said it couldn't answer ${count("refused")}, and was wrong on ${count("wrong")} in most runs`,
  );

  const kinds = page.locator(".kind");
  const trials = (await kinds.evaluateAll((els) => els.map((e) => Number(e.getAttribute("data-trials"))))).reduce((s, n) => s + n, 0);
  expect(trials).toBe(a.wrong_answer_rate_given_answered.n);
  await expect(page.locator('.kind[data-kind="other"]')).toHaveCount(0);

  const amb = final.ambiguous.find((x) => x.system === "ledgerline")!;
  const aside = page.locator('[data-aside="ambiguous"]');
  await expect(aside).toContainText(`${amb.items / amb.trials} questions`);
  await expect(aside).toContainText(`${amb.answered_without_asking.n} of the ${amb.items} times`);
  await expect(aside).toContainText(`${amb.wrong.n} times with a reading outside`);
});

test("the 5% miss is stated in the statement", async ({ page }) => {
  await page.goto("/results/");
  const w = t(final, "ledgerline").wrong_answer_rate_given_answered;
  expect(w.rate).toBeGreaterThan(0.05);
  const limit = page.locator("#statement [data-limit]");
  await expect(limit).toHaveAttribute("data-limit", "missed");
  await expect(limit).toContainText("It missed its own limit.");
  await expect(limit).toContainText("a limit of 5% wrong answers");
  await expect(limit).toContainText(`It came in at ${pct(w.rate)}: ${w.n} wrong of ${w.of} answers.`);
  await expect(limit).toContainText("We publish it as measured");
  await expect(page.locator(".chart[data-chart=wrong] .limit-caption")).toHaveText("5% limit");
});

test("the larger model's row says it was one run", async ({ page }) => {
  await page.goto("/results/");
  expect(sonnet.trials).toBe(1);
  const aside = page.locator('[data-aside="sonnet"]');
  await expect(aside.locator(".one-run")).toHaveText("1 run only");
  const s = t(sonnet, "ledgerline");
  await expect(aside).toContainText(`${s.execution_accuracy.n} of ${s.execution_accuracy.of} right`);
  await expect(aside).toContainText(`${s.wrong_answer_rate_given_answered.n} wrong of ${s.wrong_answer_rate_given_answered.of} answers`);
  await expect(page.locator('[data-prediction="sonnet-gain"]')).toContainText("(1 run)");
});

test("the predictions match predictions.md and each verdict follows the measured value", async ({ page }) => {
  const md = fs.readFileSync(path.join(ROOT, "builds", "v04", "predictions.md"), "utf-8");
  const range = (rowName: string, column: number) => {
    const line = md.split("\n").find((l) => l.startsWith(`| ${rowName} |`))!;
    const cell = line.split("|")[column + 1];
    const m = /(\d+)–(\d+)/.exec(cell)!;
    return [Number(m[1]), Number(m[2])];
  };
  const expected: [string, number[], number][] = [
    ["final-right", range("Final (Haiku)", 1), right(final, "ledgerline").rate],
    ["final-wrong", range("Final (Haiku)", 2), t(final, "ledgerline").wrong_answer_rate_given_answered.rate],
    ["before-right", range("Before", 1), right(before, "ledgerline").rate],
    ["before-wrong", range("Before", 2), t(before, "ledgerline").wrong_answer_rate_given_answered.rate],
    ["direct-right", range("One-shot (Haiku)", 1), right(final, "oneshot").rate],
    ["direct-wrong", range("One-shot (Haiku)", 2), t(final, "oneshot").wrong_answer_rate_given_answered.rate],
    ["sonnet-gain", range("Final (Sonnet)", 1), t(sonnet, "ledgerline").execution_accuracy.rate - right(final, "ledgerline").rate],
  ];
  await page.goto("/results/");
  for (const [key, [lo, hi], rate] of expected) {
    const el = page.locator(`[data-prediction="${key}"]`);
    await expect(el).toContainText(`predicted ${lo}–${hi}`);
    const measured = rate * 100;
    await expect(el).toHaveAttribute("data-verdict", measured < lo ? "below" : measured > hi ? "above" : "inside");
  }
});

test("every link to the repository points to a committed file", async ({ page }) => {
  await page.goto("/results/");
  await expect(page.locator("#history")).toBeVisible();
  for (const fold of await page.locator("details.fold > summary").all()) await fold.click();
  const hrefs = await page.locator(`a[href^="${REPO}"]`).evaluateAll((els) => els.map((e) => e.getAttribute("href")!));
  for (const id of ["v04-final-on", "v04-final-before", "v04-final-sonnet", "v04-spider-new-on", "v04-spider-csv-on"])
    expect(hrefs).toContain(`${REPO}evals/reports/${id}.md`);
  expect(hrefs).toContain(`${REPO}docs/adr/ADR-010-accuracy-v04.md`);
  expect(hrefs).toContain(`${REPO}builds/v04/predictions.md`);
  for (const href of new Set(hrefs)) {
    const file = path.join(ROOT, href.slice(REPO.length));
    expect(fs.existsSync(file), file).toBe(true);
  }
});

test("the per-database checks are read against v0.3 and none rose more than 5 points", async ({ page }) => {
  const pairs = [
    ["v03-spider-new", "v04-spider-new-on", "ledgerline"],
    ["v03-csv-new", "v04-spider-csv-on", "askwell_csv"],
  ] as const;
  let biggest = -Infinity;
  let rows = 0;
  for (const [old, now, system] of pairs) {
    const a = read(old);
    for (const r of read(now).table.filter((x: { system: string }) => x.system === system)) {
      const b = a.table.find((x: { system: string; schema: string }) => x.system === system && x.schema === r.schema);
      biggest = Math.max(biggest, r.wrong_answer_rate_given_answered.rate - b.wrong_answer_rate_given_answered.rate);
      rows += 1;
    }
  }
  expect(biggest).toBeLessThanOrEqual(0.05);
  await page.goto("/results/");
  await expect(page.locator('[data-checks="passed"]')).toContainText(`the largest rise was +${(biggest * 100).toFixed(1)} points`);
  await page.locator("#database-checks > summary").click();
  await expect(page.locator("#database-checks tbody tr")).toHaveCount(rows);
  await expect(page.locator('#database-checks tr[data-failed="true"]')).toHaveCount(0);
});

for (const width of [375, 320]) {
  test(`at ${width}px the page never scrolls sideways, folds open or closed`, async ({ page }) => {
    await page.setViewportSize({ width, height: 800 });
    await page.goto("/results/");
    await expect(page.locator("#history")).toBeVisible();
    const wide = () => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    expect(await wide()).toBeLessThanOrEqual(0);
    for (const fold of await page.locator("details.fold > summary").all()) await fold.click();
    expect(await wide()).toBeLessThanOrEqual(0);
  });
}

test("with reduced motion nothing animates", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto("/results/");
  await expect(page.locator(".stamp.is-down")).toBeVisible();
  const animated = await page
    .locator(".track i, .stack .seg, .band-mark, .stamp")
    .evaluateAll((els) => els.filter((e) => getComputedStyle(e).animationName !== "none").length);
  expect(animated).toBe(0);
  // Without the growth, each bar is already drawn at its full share.
  const scale = await page.locator('.chart[data-chart="right"] [data-bar="final"] .track i').evaluate((e) => getComputedStyle(e).transform);
  expect(scale === "none" || scale === "matrix(1, 0, 0, 1, 0, 0)").toBe(true);
});
