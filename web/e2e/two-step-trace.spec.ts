import { expect, test } from "@playwright/test";
import { formulaLines } from "../src/trace";

const statusFilter = { field: "order_status", op: "neq", value: "Cancelled" };

test("a median of order totals explains both steps and blank rows", () => {
  expect(formulaLines({
    filters: [statusFilter],
    per: {
      group_by: [{ field: "order_id" }],
      metrics: [{ agg: "sum", field: "line_total_usd", alias: "order_value" }],
    },
    metrics: [{ agg: "median", field: "order_value" }],
  })).toEqual([
    "Step 1: for each order_id, order_value = sum of line_total_usd. Rows with blank group keys are excluded.",
    "Blank values in order_status do not match the “is not” filter.",
    "Step 2: median of order_value across those groups (the average of the two middle values when the count is even)",
  ]);
});

test("a count of groups explains the threshold and what is counted", () => {
  expect(formulaLines({
    per: {
      group_by: [{ field: "order_id" }],
      metrics: [{ agg: "count_distinct", field: "product_family", alias: "families" }],
      having: [{ metric: "families", op: "gt", value: 1 }],
    },
    metrics: [{ agg: "count", alias: "orders" }],
  })).toEqual([
    "Step 1: for each order_id, families = count of distinct product_family, keeping groups where families > 1. Rows with blank group keys are excluded.",
    "Step 2: orders = count of those groups",
  ]);
});

test("a plain median explains the middle values without a grouping step", () => {
  expect(formulaLines({ metrics: [{ agg: "median", field: "line_total_usd" }] })).toEqual([
    "Step 2: median of line_total_usd (the average of the two middle values when the count is even)",
  ]);
  expect(formulaLines({ metrics: [null, { agg: "median", field: {} }], per: { group_by: null } })).toEqual([]);
});
