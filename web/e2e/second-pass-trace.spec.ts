import { expect, test } from "@playwright/test";
import { formulaLines } from "../src/trace";

test("a keep-zero total says each row counts 0 when it has none", () => {
  expect(formulaLines({
    metrics: [
      { agg: "count", related: "work_orders", alias: "jobs", where: [{ field: "status", op: "eq", value: "open" }] },
      { agg: "sum", related: "work_order_parts", field: "quantity" },
    ],
  })).toEqual([
    "jobs = for each row, the count of its work_orders that match the metric's conditions, 0 when it has none",
    "sum = for each row, the sum of quantity over its work_order_parts, 0 when it has none",
  ]);
});

test("a calc names its two metrics, and division says when it is empty", () => {
  expect(formulaLines({
    metrics: [
      { agg: "count", alias: "q1" },
      { agg: "count", alias: "q4" },
      { agg: "calc", op: "subtract", left: "q1", right: "q4", alias: "change" },
      { agg: "calc", op: "divide", left: "change", right: "q4" },
      { agg: "calc", op: "power", left: "q1", right: "q4" },
    ],
  })).toEqual([
    "change = q1 − q4",
    "calc = change ÷ q4 (empty when q4 is 0)",
  ]);
});

test("a three-field value brackets its computed side", () => {
  expect(formulaLines({
    per: {
      group_by: [{ field: "site_id" }],
      metrics: [{
        agg: "sum",
        alias: "margin",
        field: { op: "multiply", left: "quantity", right: { op: "subtract", left: "unit_price", right: "unit_cost" } },
      }],
    },
    metrics: [{ agg: "avg", field: "margin" }],
  })).toEqual([
    "Step 1: for each site_id, margin = sum of quantity × (unit_price − unit_cost). Rows with blank group keys are excluded.",
    "Step 2: avg of margin across those groups",
  ]);
});
