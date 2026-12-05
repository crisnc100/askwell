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
  const left = text(value.left);
  const right = text(value.right);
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

function aggregateLine(metric: Json, source: string): string | null {
  if (metric.agg === "ratio") return ratioLine(metric);
  const agg = text(metric.agg);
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
  if (per || metrics.some((metric) => metric.agg === "median")) {
    const exclusions = blankExclusions(intent.filters);
    if (exclusions) lines.push(exclusions);
  }
  for (const metric of metrics) {
    if (metric.agg === "median") {
      const field = fieldName(metric.field);
      const scope = per ? " across those groups" : "";
      if (field) lines.push(`Step 2: median of ${field}${scope} (the average of the two middle values when the count is even)`);
    } else if (per) {
      const formula = aggregateLine(metric, "those groups");
      const scope = metric.field ? " across those groups" : "";
      if (formula) lines.push(`Step 2: ${formula}${scope}`);
    } else if (metric.agg === "ratio") {
      const formula = ratioLine(metric);
      if (formula) lines.push(formula);
    }
  }
  const series = Array.isArray(intent.series) ? intent.series : [];
  for (const item of series) {
    if (!isObject(item)) continue;
    const dateField = text(item.date_field);
    const metric = isObject(item.metric) ? item.metric : {};
    const agg = text(metric.agg);
    if (!dateField || !agg) continue;
    const name = text(item.alias) ?? "series";
    const field = text(metric.field);
    const what = field ? `${agg} of ${field}` : `${agg} of rows`;
    const own = Array.isArray(item.where) && item.where.length ? ", with its own conditions" : "";
    lines.push(`${name}: ${what}, by ${dateField}${own}`);
  }
  return lines;
}
