// The intent is untrusted model output. Check each value before using it in the trace.

type Json = Record<string, unknown>;

function isObject(value: unknown): value is Json {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function text(value: unknown): string | null {
  return typeof value === "string" && value ? value : null;
}

function objects(value: unknown): Json[] {
  return Array.isArray(value) ? value.filter(isObject) : [];
}

function fieldName(value: unknown): string | null {
  if (!isObject(value)) return text(value);
  // One side may itself be computed from two fields.
  const side = (part: unknown): string | null => {
    if (!isObject(part)) return text(part);
    const inner = fieldName(part);
    return inner ? `(${inner})` : null;
  };
  const left = side(value.left);
  const right = side(value.right);
  const op = value.op;
  if (left && right && (op === "add" || op === "subtract" || op === "multiply")) {
    const sign = { add: "+", subtract: "−", multiply: "×" }[op];
    return `${left} ${sign} ${right}`;
  }
  if (Array.isArray(value.days_between)) {
    const [start, end] = value.days_between.map(text);
    if (start && end) return `days from ${start} to ${end}`;
  }
  return null;
}

function ratioLine(metric: Json): string | null {
  const numerator = text(metric.numerator);
  const denominator = text(metric.denominator);
  if (!numerator || !denominator) return null;
  const name = text(metric.alias) ?? "ratio";
  const scale = metric.as_percent === true ? " × 100" : "";
  return `${name} = ${numerator} ÷ ${denominator}${scale} (empty when ${denominator} is 0)`;
}

function calcLine(metric: Json): string | null {
  const left = text(metric.left);
  const right = text(metric.right);
  const sign = new Map([["add", "+"], ["subtract", "−"], ["multiply", "×"], ["divide", "÷"]]).get(text(metric.op) ?? "");
  if (!left || !right || !sign) return null;
  const name = text(metric.alias) ?? "calc";
  const empty = metric.op === "divide" ? ` (empty when ${right} is 0)` : "";
  return `${name} = ${left} ${sign} ${right}${empty}`;
}

function strings(value: unknown): string[] | null {
  if (!Array.isArray(value)) return null;
  const out = value.map(text);
  return out.every((item): item is string => item !== null) ? out : null;
}

function shareLine(metric: Json): string | null {
  const of = text(metric.of);
  const within = strings(metric.within);
  if (!of || !within) return null;
  const name = text(metric.alias) ?? "share";
  const scale = metric.as_percent === true ? " × 100" : "";
  const over = within.length ? `the rows with the same ${within.join(" and ")}` : "all rows";
  return `${name} = ${of} ÷ the total of ${of} over ${over}${scale} (empty when that total is 0)`;
}

function rankLine(rank: Json): string | null {
  const within = strings(rank.within);
  const limit = rank.limit;
  const order = objects(rank.order_by).flatMap((item) => {
    const target = text(item.target);
    return target ? [`${target} ${item.direction === "desc" ? "high to low" : "low to high"}`] : [];
  });
  if (!within?.length || typeof limit !== "number" || !order.length) return null;
  const rows = limit === 1 ? "the first row" : `the first ${limit} rows`;
  return `Kept: ${rows} for each ${within.join(" and ")}, by ${order.join(", then ")}; rows tied at the cut are cut in a fixed order, and the answer says so.`;
}

/** The notes under an answer whose cut fell inside a tie: the list's own limit, a
 * group's cut in a ranking within groups, or both. */
export function tieNotes(answer: { tied_at_cutoff?: boolean; tied_within_group?: boolean }): string[] {
  const notes: string[] = [];
  if (answer.tied_within_group) notes.push("In at least one group, more rows tie with the last one kept.");
  if (answer.tied_at_cutoff) notes.push("More rows tie with the last one shown.");
  return notes;
}

function relatedLine(metric: Json): string | null {
  const related = text(metric.related);
  const agg = text(metric.agg);
  if (!related || !agg) return null;
  const name = text(metric.alias) ?? agg;
  const field = fieldName(metric.field);
  const what = field ? `${agg} of ${field} over its ${related}` : `${agg} of its ${related}`;
  const own = objects(metric.where).length ? " that match the metric's conditions" : "";
  return `${name} = for each row, the ${what}${own}, 0 when it has none`;
}

function aggregateName(metric: Json): string | null {
  if (metric.agg === "percentile" && typeof metric.percentile === "number") {
    return `percentile ${metric.percentile}`;
  }
  return text(metric.agg);
}

function aggregateLine(metric: Json, source: string): string | null {
  if (metric.agg === "ratio") return ratioLine(metric);
  if (metric.agg === "calc") return calcLine(metric);
  if (metric.agg === "share") return shareLine(metric);
  const agg = aggregateName(metric);
  if (!agg) return null;
  const field = fieldName(metric.field);
  const alias = text(metric.alias);
  const distinct = metric.agg === "count_distinct" || metric.distinct === true;
  const what = agg === "count_distinct" ? "count" : agg;
  const own = objects(metric.where).length ? " that match the metric's conditions" : "";
  return `${alias ? `${alias} = ` : ""}${what} of ${distinct ? "distinct " : ""}${field ?? source}${own}`;
}

function havingLine(rule: Json): string | null {
  const metric = text(rule.metric);
  if (!metric) return null;
  if (rule.op === "between" && Array.isArray(rule.values) && rule.values.length === 2) {
    const [low, high] = rule.values;
    if (typeof low === "number" && typeof high === "number") {
      return `${metric} is between ${low} and ${high}`;
    }
  }
  const signs = new Map([["eq", "="], ["neq", "≠"], ["gt", ">"], ["gte", "≥"], ["lt", "<"], ["lte", "≤"]]);
  const sign = signs.get(text(rule.op) ?? "");
  return sign && typeof rule.value === "number" ? `${metric} ${sign} ${rule.value}` : null;
}

function stepOne(per: Json): string | null {
  const groups = objects(per.group_by).flatMap((group) => {
    const field = text(group.field);
    const grain = text(group.grain);
    return field ? [grain ? `${field} (${grain})` : field] : [];
  });
  const metrics = objects(per.metrics).map((metric) => aggregateLine(metric, "rows")).filter(Boolean);
  if (!groups.length || !metrics.length) return null;
  const having = objects(per.having).map(havingLine).filter(Boolean);
  const keep = having.length ? `, keeping groups where ${having.join(" and ")}` : "";
  return `Step 1: for each ${groups.join(" and ")}, ${metrics.join(", ")}${keep}. Rows with blank group keys are excluded.`;
}

function blankExclusions(filters: unknown): string | null {
  const conditions = objects(filters).flatMap((item) => [item, ...objects(item.all_of), ...objects(item.any_of)]);
  const fields = new Set(conditions.flatMap((item) => {
    const field = item.op === "neq" ? fieldName(item.field) : null;
    return field ? [field] : [];
  }));
  return fields.size ? `Blank values in ${[...fields].join(", ")} do not match the “is not” filter.` : null;
}

export function formulaLines(intent: unknown): string[] {
  if (!isObject(intent)) return [];
  const lines: string[] = [];
  const metrics = objects(intent.metrics);
  const per = isObject(intent.per) ? stepOne(intent.per) : null;
  if (per) lines.push(per);
  const outerGroups = objects(intent.group_by).flatMap((group) => {
    const field = fieldName(group.field);
    const grain = text(group.grain);
    return field ? [grain ? `${field} (${grain})` : field] : [];
  });
  const groupScope = outerGroups.length ? ` for each ${outerGroups.join(" and ")}` : "";
  if (per || metrics.some((metric) => metric.agg === "median" || metric.agg === "percentile")) {
    const exclusions = blankExclusions(intent.filters);
    if (exclusions) lines.push(exclusions);
  }
  for (const metric of metrics) {
    if (metric.agg === "median") {
      const field = fieldName(metric.field);
      const scope = per ? " across those groups" : "";
      if (field) lines.push(`Step 2: median of ${field}${scope}${groupScope} (the average of the two middle values when the count is even)`);
    } else if (metric.agg === "percentile") {
      const formula = aggregateLine(metric, "rows");
      if (formula) lines.push(`${per ? "Step 2: " : ""}${formula}${per ? " across those groups" : ""}${groupScope} (interpolated between adjacent sorted values)`);
    } else if (per) {
      const formula = aggregateLine(metric, "those groups");
      const scope = metric.field ? " across those groups" : "";
      if (formula) lines.push(`Step 2: ${formula}${scope}${groupScope}`);
    } else if (metric.agg === "ratio") {
      const formula = ratioLine(metric);
      if (formula) lines.push(formula);
    } else if (metric.agg === "calc") {
      const formula = calcLine(metric);
      if (formula) lines.push(formula);
    } else if (metric.agg === "share") {
      const formula = shareLine(metric);
      if (formula) lines.push(formula);
    } else if (typeof metric.related === "string") {
      const formula = relatedLine(metric);
      if (formula) lines.push(formula);
    }
  }
  const rank = isObject(intent.rank_within) ? rankLine(intent.rank_within) : null;
  if (rank) lines.push(rank);
  const series = Array.isArray(intent.series) ? intent.series : [];
  for (const item of series) {
    if (!isObject(item)) continue;
    const dateField = text(item.date_field);
    const metric = isObject(item.metric) ? item.metric : {};
    const agg = aggregateName(metric);
    if (!dateField || !agg) continue;
    const name = text(item.alias) ?? "series";
    const field = metric.agg === "median" || metric.agg === "percentile"
      ? fieldName(metric.field)
      : text(metric.field);
    const what = field ? `${agg} of ${field}` : `${agg} of rows`;
    const own = Array.isArray(item.where) && item.where.length ? ", with its own conditions" : "";
    lines.push(`${name}: ${what}, by ${dateField}${own}`);
  }
  return lines;
}
