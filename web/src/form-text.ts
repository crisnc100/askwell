// The answer as a reader sees it: the form the AI filled, in words, and the SQL with its
// values written in. Shared by the slip and the flow replay.

type Json = Record<string, unknown>;
export type Line = [label: string, value: string];

const AGG: Record<string, string> = {
  count: "Count",
  count_distinct: "Count distinct",
  sum: "Sum",
  avg: "Average",
  min: "Lowest",
  max: "Highest",
  ratio: "Share",
  calc: "Calculate",
  share: "Share of group total",
};

const ANSWER_AS: Record<string, string> = {
  summary: "One line of totals",
  grouped_summary: "Totals per group",
  row_list: "A list of rows",
  date_series: "Counts per period",
  unanswerable: "Can't answer safely",
};

const OPS: Record<string, string> = { eq: "=", neq: "≠", gt: ">", gte: "≥", lt: "<", lte: "≤" };

export function isObject(value: unknown): value is Json {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

export function list(value: unknown): unknown[] {
  return Array.isArray(value) ? value : [];
}

function words(token: string): string {
  return token.replace(/_/g, " ");
}

// The intent is model output: every reader below expects the worst and falls back to
// showing the raw value as text.
function fieldText(value: unknown): string {
  if (typeof value === "string") return value;
  if (isObject(value)) {
    const between = list(value.days_between);
    if (between.length === 2) return `days from ${fieldText(between[0])} to ${fieldText(between[1])}`;
    const op = { multiply: "×", subtract: "−", add: "+" }[String(value.op)];
    const side = (part: unknown) => (isObject(part) ? `(${fieldText(part)})` : fieldText(part));
    if (op) return `${side(value.left)} ${op} ${side(value.right)}`;
  }
  return JSON.stringify(value);
}

function valueText(value: unknown): string {
  if (isObject(value) && typeof value.of === "string") return `the ${words(value.of)}`;
  if (typeof value === "string") return value;
  return JSON.stringify(value);
}

function condition(item: unknown): string {
  if (!isObject(item)) return JSON.stringify(item);
  if (Array.isArray(item.any_of)) return `either ${item.any_of.map(condition).join(" or ")}`;
  if (Array.isArray(item.all_of)) return item.all_of.map(condition).join(" and ");
  if (typeof item.has === "string") {
    const where = list(item.where).map(condition).join(" and ");
    return `${item.none ? "has no" : "has"} ${item.has}${where ? ` where ${where}` : ""}`;
  }
  const field = fieldText(item.field);
  const op = String(item.op);
  const against = item.other_field !== undefined ? fieldText(item.other_field) : valueText(item.value);
  if (OPS[op]) return `${field} ${OPS[op]} ${against}`;
  const values = list(item.values).map(valueText);
  if (op === "between") return `${field} between ${values[0]} and ${values[1]}`;
  if (op === "in") return `${field} is one of ${values.join(", ")}`;
  if (op === "is_null") return `${field} ${item.value === false ? "is not empty" : "is empty"}`;
  if (op === "ilike_contains") return `${field} contains “${valueText(item.value)}”`;
  return JSON.stringify(item);
}

function dateRange(range: Json): string {
  const field = typeof range.field === "string" ? `${range.field}: ` : "";
  if (typeof range.relative === "string") {
    const span = words(range.relative).replace(/\bn\b/, String(range.n ?? "n"));
    return field + span;
  }
  return `${field}from ${valueText(range.start)} to before ${valueText(range.end)}`;
}

function metricLine(metric: unknown, source = "rows"): Line {
  if (!isObject(metric)) return ["Metric", JSON.stringify(metric)];
  const agg = String(metric.agg);
  if (agg === "ratio") {
    const percent = metric.as_percent === true ? ", as a percent" : "";
    return ["Share", `${String(metric.numerator)} ÷ ${String(metric.denominator)}${percent}`];
  }
  if (agg === "calc") {
    const op = { add: "+", subtract: "−", multiply: "×", divide: "÷" }[String(metric.op)] ?? String(metric.op);
    return ["Calculate", `${String(metric.left)} ${op} ${String(metric.right)}`];
  }
  if (agg === "share") {
    const within = list(metric.within).map(fieldText);
    const total = within.length ? `its total within the same ${within.join(" and ")}` : "the total of all rows";
    const percent = metric.as_percent === true ? ", as a percent" : "";
    return ["Share of group total", `${String(metric.of)} ÷ ${total}${percent}`];
  }
  const where = list(metric.where).map(condition).join(" and ");
  if (typeof metric.related === "string") {
    const what = metric.field === undefined ? metric.related : `${fieldText(metric.field)} of ${metric.related}`;
    const total = `${what} per row, 0 when none`;
    return [AGG[agg] ?? agg, where ? `${total}, where ${where}` : total];
  }
  const what = metric.field === undefined ? source : fieldText(metric.field);
  const name = agg === "percentile" && typeof metric.percentile === "number"
    ? `Percentile ${metric.percentile}`
    : AGG[agg] ?? agg;
  return [name, where ? `${what}, where ${where}` : what];
}

export function intentLines(intent: unknown): Line[] {
  if (!isObject(intent)) return [];
  const lines: Line[] = [];
  const kind = String(intent.intent_type);
  lines.push(["Answer as", ANSWER_AS[kind] ?? kind]);
  if (typeof intent.unanswerable_reason === "string") lines.push(["Reason", intent.unanswerable_reason]);
  if (typeof intent.entity === "string") lines.push(["Table", intent.entity]);
  const per = isObject(intent.per) && list(intent.group_by).length ? intent.per : null;
  if (per) {
    const groups = list(per.group_by).filter(isObject)
      .map((group) => fieldText(group.field) + (typeof group.grain === "string" ? ` by ${words(group.grain)}` : ""));
    for (const metric of list(per.metrics)) {
      const [name, what] = metricLine(metric);
      const alias = isObject(metric) && typeof metric.alias === "string" ? ` as ${metric.alias}` : "";
      lines.push(["First, for each " + groups.join(" and "), `${name} of ${what}${alias}`]);
    }
    for (const item of list(per.having)) {
      if (isObject(item)) lines.push(["Keep these groups where", condition({ ...item, field: item.metric })]);
    }
  }
  for (const metric of list(intent.metrics)) {
    const [name, what] = metricLine(metric, per ? "those groups" : "rows");
    lines.push([per ? `Then ${name.toLowerCase()}` : name, what]);
  }
  if (typeof intent.grain === "string") lines.push(["Per", words(intent.grain)]);
  for (const item of list(intent.series)) {
    if (!isObject(item)) continue;
    const [agg, what] = metricLine(item.metric);
    lines.push(["Series", `${String(item.alias ?? "")}: ${agg.toLowerCase()} of ${what}, by ${fieldText(item.date_field)}`]);
  }
  const select = list(intent.select).map(fieldText);
  if (select.length) lines.push(["Show", select.join(", ")]);
  for (const item of list(intent.filters)) lines.push(["Filter", condition(item)]);
  if (isObject(intent.date_range)) lines.push(["Dates", dateRange(intent.date_range)]);
  for (const item of list(intent.group_by)) {
    if (!isObject(item)) continue;
    const grain = typeof item.grain === "string" ? `, by ${words(item.grain)}` : "";
    lines.push(["Group by", `${fieldText(item.field)}${grain}`]);
  }
  for (const item of list(intent.having)) {
    if (isObject(item)) lines.push(["Keep groups where", condition({ ...item, field: item.metric })]);
  }
  for (const item of list(intent.order_by)) {
    if (!isObject(item)) continue;
    const order = item.direction === "desc" ? "high to low" : "low to high";
    lines.push(["Sort", `${String(item.target)}, ${order}`]);
  }
  if (isObject(intent.rank_within)) {
    const rank = intent.rank_within;
    const within = list(rank.within).map(fieldText).join(" and ");
    const order = list(rank.order_by)
      .filter(isObject)
      .map((item) => `${String(item.target)}, ${item.direction === "desc" ? "high to low" : "low to high"}`)
      .join("; ");
    lines.push(["Top in each group", `first ${String(rank.limit)} per ${within}, by ${order}`]);
  }
  if (intent.limit !== undefined) lines.push(["Limit", String(intent.limit)]);
  return lines;
}

export function cellText(value: unknown): string {
  if (value === null) return "";
  if (typeof value === "number" && !Number.isInteger(value)) {
    return value.toLocaleString("en-US", { maximumFractionDigits: 2 });
  }
  return String(value);
}

function literal(value: unknown): string {
  if (value === null || value === undefined) return "NULL";
  if (typeof value === "number" || typeof value === "boolean") return String(value).toUpperCase();
  if (typeof value === "string") {
    const shown = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}$/.test(value) ? value.replace("T", " ") : value;
    return `'${shown.replace(/'/g, "''")}'`;
  }
  return JSON.stringify(value);
}

const CAST = /::(?:TIMESTAMP WITHOUT TIME ZONE|TIMESTAMP WITH TIME ZONE|[A-Z]+)/;
const PARAM = new RegExp(`%\\((\\w+)\\)s(?:${CAST.source})?`, "g");
const CLAUSE = /\s+(FROM|WHERE|GROUP BY|HAVING|ORDER BY|LIMIT|UNION|(?:LEFT OUTER |LEFT |INNER )?JOIN)\b/g;

// For reading only: the query runs with its values passed as parameters and its short
// table aliases. Here each alias is swapped for its table's name, wherever one alias
// always means one table, and the values are written in. The values go in last, after
// every rewrite, so a value that looks like an alias or holds extra spaces stays as is.
export function readableSql(text: string, params: Record<string, unknown> | null): string {
  let out = text;
  const tablesOf = new Map<string, Set<string>>();
  const aliasesOf = new Map<string, Set<string>>();
  for (const [, table, alias] of out.matchAll(/\b([a-z_][a-z0-9_]*) AS (t\d+)\b/g)) {
    tablesOf.set(alias, (tablesOf.get(alias) ?? new Set()).add(table));
    aliasesOf.set(table, (aliasesOf.get(table) ?? new Set()).add(alias));
  }
  for (const [alias, tables] of tablesOf) {
    const [table] = tables;
    if (tables.size !== 1 || aliasesOf.get(table)?.size !== 1) continue;
    out = out.replace(new RegExp(`\\b${table} AS ${alias}\\b`, "g"), table).replace(new RegExp(`\\b${alias}\\.`, "g"), `${table}.`);
  }
  out = out.replace(/\s+/g, " ").replace(CLAUSE, "\n$1").trim();
  return out.replace(PARAM, (match, name: string) => (params && name in params ? literal(params[name]) : match));
}
