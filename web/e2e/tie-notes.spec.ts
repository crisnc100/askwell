import { expect, test } from "@playwright/test";
import { tieNotes } from "../src/trace";

const GROUP = "In at least one group, more rows tie with the last one kept.";
const LIST = "More rows tie with the last one shown.";

test("each cut that fell inside a tie gets its own note", () => {
  expect(tieNotes({})).toEqual([]);
  expect(tieNotes({ tied_at_cutoff: true })).toEqual([LIST]);
  expect(tieNotes({ tied_within_group: true })).toEqual([GROUP]);
  expect(tieNotes({ tied_at_cutoff: true, tied_within_group: true })).toEqual([GROUP, LIST]);
});
