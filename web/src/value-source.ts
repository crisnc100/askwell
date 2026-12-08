// The committed reports the value calculator reads. Its own file, not value.ts, so the
// unit test can import it without loading the page. web/e2e/value-formula.spec.ts checks
// both ids name complete live reports with an Askwell row for the default model.
// v04-pr6-seen-on is the seen questions on the code frozen for v0.4 (the second pass on);
// v04-final-on is the sealed v0.4 set on that code.
export const SOURCE = {
  seen: "v04-pr6-seen-on",
  holdout: "v04-final-on",
  model: "anthropic:claude-haiku-5-5",
  // The report files carry no date; this is the day the commit that added the later of
  // them landed on main (1e9d70e).
  date: "2026-12-07",
} as const;
