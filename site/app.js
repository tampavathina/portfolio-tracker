"use strict";

/*
  Portfolio Tracker. Reads data.json (described in DATA_FORMAT.md) and draws three screens:
    #/                    portfolio
    #/position/<ticker>   one stock, or one position id such as ABC-2
    #/journal?ticker=ABC  every decision and thesis, with filters

  Contents: 1 helpers, 2 lookups, 3 shared pieces, 4 charts,
            5 portfolio, 6 position, 7 journal, 8 routing and start-up
*/

const main = document.getElementById("main");
const SITE_NAME = "Tarun’s Portfolio Tracker";
const MISSING = "rationale missing";
let data = null;
let lookup = null;
let introShown = false;


/* ---------- 1. Helpers ---------- */

/** Make an element. Strings become text nodes, so journal text is never read as HTML. */
function h(tag, attributes = {}, ...children) {
  return fill(document.createElement(tag), attributes, children);
}

function svg(tag, attributes = {}, ...children) {
  return fill(document.createElementNS("http://www.w3.org/2000/svg", tag), attributes, children);
}

function fill(element, attributes, children) {
  for (const [name, value] of Object.entries(attributes)) {
    if (value === null || value === undefined || value === false) continue;
    if (name.startsWith("on")) element.addEventListener(name.slice(2), value);
    else element.setAttribute(name, value === true ? "" : value);
  }
  element.append(...children.flat(Infinity).filter((child) => child !== null && child !== undefined));
  return element;
}

const round1 = (value) => Math.round(value * 10) / 10;

/** 12.34 -> "+12.3%", -5 -> "−5.0%" (a real minus sign, not a hyphen). */
function signed(value, unit = "%") {
  const rounded = round1(value);
  const sign = rounded > 0 ? "+" : rounded < 0 ? "\u2212" : "";
  return sign + Math.abs(rounded).toFixed(1) + unit;
}

/** The daily series is in whole percents, so no decimals. */
const percent = (value) => `${value.toFixed(1)}%`;
const signedWhole = (value) => signed(value).replace(".0%", "%");

function price(value) {
  return value.toLocaleString("en-CA", { minimumFractionDigits: 2, maximumFractionDigits: value < 1 ? 4 : 2 });
}

function plural(count, word) {
  return `${count} ${word}${count === 1 ? "" : "s"}`;
}

/** Gap to the benchmark. Uses the rounded figures so it matches the two numbers on screen. */
function versusBenchmark(item) {
  return round1(item.return_pct) - round1(item.benchmark_return_pct);
}

function groupBy(items, keyOf) {
  const groups = new Map();
  for (const item of items) {
    const key = keyOf(item);
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(item);
  }
  return groups;
}

const DAY_MS = 86400000;
const dayNumber = (date) => Date.parse(date) / DAY_MS;
const dateFromDay = (day) => new Date(day * DAY_MS).toISOString().slice(0, 10);

/** The Monday of the week a date falls in. Day 0 (1970-01-01) was a Thursday. */
function weekStart(date) {
  const day = dayNumber(date);
  return dateFromDay(day - ((day + 3) % 7));
}

const MONTHS = ["January", "February", "March", "April", "May", "June", "July",
  "August", "September", "October", "November", "December"];
const monthName = (date) => MONTHS[Number(date.slice(5, 7)) - 1];


/* ---------- 2. Lookups built once from data.json ---------- */

const isOption = (position) => position.kind === "option";
const stockTicker = (position) => position.underlying || position.ticker;

function buildLookup() {
  const decisions = new Map(data.decisions.map((decision) => [decision.id, decision]));
  const allTrades = data.positions.flatMap((position) => groupTrades(position, decisions));
  // An expiry just happens, so it is not a decision and needs no reason.
  const decidedTrades = mergeByKey(allTrades.filter((trade) => trade.side !== "EXPIRED"));
  const tickers = [...new Set([...data.positions.map(stockTicker), ...Object.keys(data.theses)])].sort();
  return { decisions, decidedTrades, tickers };
}

/** Several fills of one ticker, on one side, on one day share a key and count as one trade. */
function groupTrades(position, decisions) {
  return [...groupBy(position.trades, (fillRow) => fillRow.key).values()].map((fills) => ({
    key: fills[0].key,
    date: fills[0].date,
    side: fills[0].side,
    fills,
    position,
    decision: decisions.get(fills[0].decision_id) || null,
  }));
}

/** A key can touch two positions (sold out and bought back the same day). Count it once. */
function mergeByKey(trades) {
  return [...groupBy(trades, (trade) => trade.key).values()]
    .map((same) => ({ ...same[0], fills: same.flatMap((trade) => trade.fills) }));
}

const hasReason = (trade) => Boolean(trade.decision && trade.decision.reason);
const thesesFor = (ticker) => data.theses[ticker] || [];
const stockPositions = (ticker) => data.positions.filter((p) => !isOption(p) && p.ticker === ticker);
const optionPositions = (ticker) => data.positions.filter((p) => isOption(p) && stockTicker(p) === ticker);

const positionLink = (name) => `#/position/${encodeURIComponent(name)}`;

function optionLabel(position) {
  const { type, strike, expiry } = position.option;
  return `${type} ${strike}, expires ${expiry}`;
}

function tradeName(position) {
  return isOption(position) ? `${stockTicker(position)} ${optionLabel(position)}` : position.ticker;
}


/* ---------- 3. Shared pieces ---------- */

function change(value, unit = "%") {
  const rounded = round1(value);
  return h("span", { class: rounded > 0 ? "gain" : rounded < 0 ? "loss" : "flat" }, signed(value, unit));
}

const tag = (text, style = "") => h("span", { class: `tag ${style}` }, text);
const missingNote = (text = MISSING) => h("span", { class: "missing" }, text);

/** Heading above, content at full width. For charts and tables. */
function section(title, ...content) {
  return h("section", { class: "section" },
    h("h2", { class: "section-title" }, title),
    h("div", { class: "section-body" }, ...content));
}

/** Heading in the left column, content on the right. For anything that is read. */
function readingSection(title, ...content) {
  const node = section(title, ...content);
  node.classList.add("beside");
  return node;
}

/** Turn journal text into paragraphs, and runs of "- " lines into lists. */
function paragraphs(text) {
  const blocks = [];
  let list = null;
  for (const line of text.split("\n")) {
    const bullet = line.match(/^\s*[-•–]\s+(.*)/);
    if (bullet) {
      if (!list) blocks.push(list = h("ul"));
      list.append(h("li", {}, bullet[1]));
    } else if (line.trim()) {
      list = null;
      blocks.push(h("p", {}, line));
    }
  }
  return blocks;
}

const LONG_TEXT = 750;

/** Words from the journal. Long ones start folded, with a button to open them. */
function journalText(text) {
  const words = h("div", { class: "words" }, paragraphs(text));
  if (text.length <= LONG_TEXT) return words;
  words.classList.add("folded");
  const button = h("button", { type: "button", class: "text-button", "aria-expanded": "false" }, "Read all");
  button.addEventListener("click", () => {
    const folded = words.classList.toggle("folded");
    button.textContent = folded ? "Read all" : "Show less";
    button.setAttribute("aria-expanded", String(!folded));
  });
  return h("div", {}, words, button);
}

/** When the reason was written down. The journal may leave either part empty. */
function recordedLine({ recorded, recorded_on: day }) {
  const when = { looking_back: "looking back", at_the_time: "at the time" }[recorded];
  const parts = [day, when].filter(Boolean);
  return parts.length ? h("p", { class: "recorded" }, `recorded ${parts.join(", ")}`) : null;
}

/** Says so when a thesis is dated after the last share was sold. */
function writtenAfterExit(ticker, thesis) {
  const trips = stockPositions(ticker);
  const soldOut = trips.length > 0 && trips.every((trip) => trip.closed && trip.closed < thesis.date);
  return soldOut ? h("p", { class: "recorded" }, `Dated after the last sale on ${trips.at(-1).closed}.`) : null;
}

function reasonBlock(decision) {
  const lookingBack = decision.recorded === "looking_back";
  return h("div", { class: `reason ${lookingBack ? "looking-back" : ""}` },
    journalText(decision.reason),
    recordedLine(decision));
}

function conditionList(title, conditions) {
  if (!conditions || !conditions.length) return null;
  return h("div", { class: "conditions" },
    h("h4", {}, title),
    h("ul", {}, conditions.map((condition) => h("li", {}, condition))));
}

function thesisBlock(thesis, { showExits = true } = {}) {
  return h("div", { class: "reason" },
    journalText(thesis.text),
    thesis.catalysts ? h("div", { class: "conditions" }, h("h4", {}, "Catalysts"), paragraphs(thesis.catalysts)) : null,
    conditionList("Entry conditions", thesis.entry_conditions),
    showExits ? conditionList("Exit conditions", thesis.exit_conditions) : null);
}

const DECISION_MEANING = "Was it sound, given what I knew then?";
const RESULT_MEANING = "How did it turn out?";

const VERDICT_MARKS = { good: "✓", mixed: "≈", bad: "✕" };

function verdict(word) {
  if (!word) return missingNote();
  return h("span", { class: `verdict ${word}` },
    h("span", { "aria-hidden": "true" }, VERDICT_MARKS[word] || ""), ` ${word}`);
}

const CHECK_MARKS = { intact: "✓", weakened: "↓", broken: "✕" };
const CHECK_COLOURS = { intact: "good", weakened: "mixed", broken: "bad" };

function checkStatus(status) {
  return h("span", { class: `verdict ${CHECK_COLOURS[status]}` },
    h("span", { "aria-hidden": "true" }, CHECK_MARKS[status]), ` ${status}`);
}

/** "Bought at 20.36 USD, 8.1% of the portfolio, in 2 fills" */
function tradeSummary(trade) {
  if (trade.side === "EXPIRED") return "Expired at zero";
  const prices = trade.fills.map((fillRow) => fillRow.price);
  const [low, high] = [price(Math.min(...prices)), price(Math.max(...prices))];
  const weight = tradeWeight(trade);
  return [
    `${trade.side === "BUY" ? "Bought" : "Sold"} at ${low === high ? low : `${low} to ${high}`} ${trade.position.currency}`,
    weight === null ? "" : `, ${percent(weight)} of the portfolio`,
    trade.fills.length > 1 ? `, in ${trade.fills.length} fills` : "",
  ].join("");
}

function tradeWeight(trade) {
  const weights = trade.fills.map((fillRow) => fillRow.portfolio_weight_pct).filter((weight) => weight !== null);
  return weights.length ? weights.reduce((sum, weight) => sum + weight, 0) : null;
}

/**
 * columns: [{ title, className, cell(row), span(row) }]. The first column is the row heading.
 * A cell with a span covers the columns after it, whose own cells must return null.
 * Roles are written out because the phone layout uses CSS grid, which makes some browsers
 * forget that the element is a table.
 */
function table(caption, columns, rows, className = "") {
  const heading = columns.map((column) =>
    h("th", { scope: "col", role: "columnheader", class: column.className }, column.title));
  const body = rows.map((row) => h("tr", { role: "row", class: row.className }, columns.map((column, i) => {
    const content = column.cell(row);
    if (content === null) return null;
    const span = column.span?.(row);
    const label = span ? columns.slice(i, i + span).map((each) => each.title).join(" and ") : column.title;
    const attributes = { class: column.className, "data-label": label, colspan: span };
    return i === 0
      ? h("th", { ...attributes, scope: "row", role: "rowheader" }, content)
      : h("td", { ...attributes, role: "cell" }, content);
  })));
  return h("table", { class: className, role: "table" },
    h("caption", { class: "visually-hidden" }, caption),
    h("thead", { role: "rowgroup" }, h("tr", { role: "row" }, heading)),
    h("tbody", { role: "rowgroup" }, body));
}

function dataTable(summary, caption, columns, rows) {
  return h("details", { class: "data-table" },
    h("summary", {}, summary),
    h("div", { class: "table-scroll", tabindex: "0", role: "region", "aria-label": caption },
      table(caption, columns, rows, "plain")));
}

function figure(label, value, note) {
  return h("div", { class: "figure" }, h("dt", {}, label), h("dd", {}, value), note ? h("dd", { class: "note" }, note) : null);
}

/** Scroll to an item on the page, move keyboard focus there and mark it briefly. */
function jumpTo(element) {
  if (!element) return;
  const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
  element.focus({ preventScroll: true });
  element.scrollIntoView({ behavior: calm ? "auto" : "smooth", block: "center" });
  element.classList.add("arrived");
  setTimeout(() => element.classList.remove("arrived"), 2000);
}


/* ---------- 4. Charts (plain SVG) ---------- */

const PLOT_LEFT = 52;
const MARKER_GAP = 18;

/** Round tick values that cover low..high, e.g. -5, 0, 5, 10. */
function niceTicks(low, high, count = 4) {
  const roughStep = (high - low || Math.abs(high) || 1) / count;
  const power = 10 ** Math.floor(Math.log10(roughStep));
  const step = [1, 2, 2.5, 5, 10].find((multiple) => multiple * power >= roughStep) * power;
  const ticks = [];
  for (let i = Math.floor(low / step); i <= Math.ceil(high / step); i++) ticks.push(i * step);
  return ticks;
}

/** Month starts, or just the first and last day when the chart is too short for months. */
function dateTicks(first, last, xOf) {
  const ticks = [];
  for (let day = first; day <= last; day++) {
    const date = dateFromDay(day);
    if (!date.endsWith("-01")) continue;
    const label = monthName(date).slice(0, 3) + (ticks.length === 0 || date.slice(5, 7) === "01" ? ` ${date.slice(0, 4)}` : "");
    if (!ticks.length || xOf(day) - ticks.at(-1).x > 62) ticks.push({ x: xOf(day), label });
  }
  if (ticks.length >= 2) return ticks;
  return [
    { x: xOf(first), label: dateFromDay(first), anchor: "start" },
    { x: xOf(last), label: dateFromDay(last), anchor: "end" },
  ];
}

function linePath(points) {
  return points.map(([x, y], i) => `${i ? "L" : "M"}${x.toFixed(1)} ${y.toFixed(1)}`).join("");
}

/**
 * A line chart that redraws when its width changes.
 * spec: {
 *   label, dates, series: [{ name, style, values, endLabel }], format(value), height (wide screens),
 *   intro                                    draw the chart in, once
 *   ribbon                                   fill the gap between the first two series with fine lines
 *   details(i) -> [{ value, name, style }]   rows for the tooltip
 *   dots: [{ date, value, style }]           trades at their price
 *   lanes: [{ name, markers }]               buttons under the chart, see drawLanes
 *   below(xOf, width) -> { node, height }    extra drawing on the same time axis
 * }
 */
function chart(spec) {
  const host = h("div", { class: `chart ${spec.intro ? "intro" : ""}` });
  if (spec.intro) setTimeout(() => host.classList.remove("intro"), 2000);
  let drawnWidth = 0;
  host.draw = () => {
    const width = host.clientWidth;
    if (width && width !== drawnWidth) {
      drawnWidth = width;
      drawChart(host, spec, width);
    }
  };
  new ResizeObserver(host.draw).observe(host);
  return host;
}

function drawChart(host, spec, width) {
  const dots = spec.dots || [];
  const showEndLabels = width > 620 && spec.series.some((series) => series.endLabel);
  const plotWidth = width - PLOT_LEFT - (showEndLabels ? 124 : 14);
  const plotHeight = (width > 620 && spec.height) || 260;
  const top = 10;

  const days = [...spec.dates, ...dots.map((dot) => dot.date)].map(dayNumber);
  const [firstDay, lastDay] = [Math.min(...days), Math.max(...days)];
  const xOf = (day) => PLOT_LEFT + ((day - firstDay) / (lastDay - firstDay || 1)) * plotWidth;

  const values = [...spec.series.flatMap((series) => series.values), ...dots.map((dot) => dot.value)];
  const ticks = niceTicks(Math.min(...values), Math.max(...values));
  const [low, high] = [ticks[0], ticks.at(-1)];
  const yOf = (value) => top + (1 - (value - low) / (high - low)) * plotHeight;

  const plotBottom = top + plotHeight;
  const lanes = layOutLanes(spec.lanes || [], xOf, plotBottom + 34);
  const below = spec.below ? spec.below(xOf, plotBottom + 34) : { node: null, height: 0 };
  const height = Math.max(plotBottom + 28, lanes.bottom, plotBottom + 34 + below.height);

  const drawing = svg("svg", { width, height, viewBox: `0 0 ${width} ${height}`, "aria-hidden": "true" },
    ticks.map((tick) => svg("line", {
      class: tick === 0 ? "axis" : "grid", x1: PLOT_LEFT, x2: PLOT_LEFT + plotWidth, y1: yOf(tick), y2: yOf(tick),
    })),
    ticks.map((tick) => svg("text", { class: "tick", x: PLOT_LEFT - 8, y: yOf(tick) + 4, "text-anchor": "end" }, spec.format(tick))),
    dateTicks(firstDay, lastDay, xOf).map((tick) =>
      svg("text", { class: "tick", x: tick.x, y: plotBottom + 20, "text-anchor": tick.anchor || "middle" }, tick.label)),
    spec.ribbon ? ribbon(spec.series[0].values, spec.series[1].values, spec.dates.map((date) => xOf(dayNumber(date))), yOf) : [],
    // Drawn last to first, so the first series sits on top.
    spec.series.map((series) => svg("path", {
      class: `line ${series.style}`, d: linePath(series.values.map((value, i) => [xOf(dayNumber(spec.dates[i])), yOf(value)])),
    })).reverse(),
    showEndLabels ? endLabels(spec, xOf(lastDay) + 10, yOf) : [],
    dots.map((dot) => svg("circle", { class: `dot ${dot.style}`, r: 4.5, cx: xOf(dayNumber(dot.date)), cy: yOf(dot.value) })),
    below.node);

  const pointer = crosshair(drawing, host, { top, bottom: plotBottom, width });
  host.replaceChildren(drawing, pointer.tooltip,
    readout(spec, pointer, { xOf, yOf, top, plotWidth, plotHeight }),
    ...drawLanes(lanes, pointer));
}

/** Name each line at its end, unless the ends are too close to label cleanly (the legend covers that). */
function endLabels(spec, x, yOf) {
  const labels = spec.series.map((series) => ({ text: series.endLabel, y: yOf(series.values.at(-1)) }));
  const tooClose = labels.some((a, i) => labels.some((b, j) => i < j && Math.abs(a.y - b.y) < 18));
  return tooClose ? [] : labels.map((label) => svg("text", { class: "end-label", x, y: label.y + 4 }, label.text));
}

/** The vertical hairline and tooltip shared by the chart area and the trade markers. */
function crosshair(drawing, host, { top, bottom, width }) {
  const line = svg("line", { class: "crosshair", y1: top, y2: bottom, visibility: "hidden" });
  const tooltip = h("div", { class: "tooltip", hidden: true, "aria-hidden": "true" });
  drawing.append(line);
  return {
    tooltip,
    show(x, title, rows) {
      line.setAttribute("x1", x);
      line.setAttribute("x2", x);
      line.setAttribute("visibility", "visible");
      tooltip.replaceChildren(h("div", { class: "tooltip-title" }, title), ...rows.map((row) =>
        h("div", { class: "tooltip-row" },
          h("span", { class: `key ${row.style || ""}` }),
          row.value ? h("strong", {}, row.value) : null,
          h("span", {}, row.name))));
      tooltip.hidden = false;
      const room = width - tooltip.offsetWidth;
      const side = x > width / 2 ? x - tooltip.offsetWidth - 12 : x + 12;
      tooltip.style.left = `${Math.max(0, Math.min(room, side))}px`;
    },
    hide() {
      line.setAttribute("visibility", "hidden");
      tooltip.hidden = true;
    },
  };
}

/**
 * An invisible layer over the plot that reads out the nearest date. It is a slider to
 * assistive technology: arrow keys move along the dates and the values are announced.
 */
function readout(spec, pointer, { xOf, top, plotWidth, plotHeight }) {
  const last = spec.dates.length - 1;
  let current = last;
  const positions = spec.dates.map((date) => xOf(dayNumber(date)));
  const layer = h("div", {
    class: "readout", tabindex: "0", role: "slider", "aria-label": spec.label,
    "aria-valuemin": 0, "aria-valuemax": last,
  });
  Object.assign(layer.style, {
    left: `${PLOT_LEFT}px`, top: `${top}px`, width: `${plotWidth}px`, height: `${plotHeight}px`,
  });

  function describe(i) {
    current = Math.max(0, Math.min(last, i));
    const rows = spec.details(current);
    layer.setAttribute("aria-valuenow", current);
    layer.setAttribute("aria-valuetext",
      `${spec.dates[current]}: ${rows.map((row) => `${row.name} ${row.value || ""}`.trim()).join(", ")}`);
    return rows;
  }
  function show(i) {
    const rows = describe(i);
    pointer.show(positions[current], spec.dates[current], rows);
  }
  function showNearest(event) {
    const x = event.clientX - layer.getBoundingClientRect().left + PLOT_LEFT;
    let nearest = 0;
    positions.forEach((position, i) => {
      if (Math.abs(position - x) < Math.abs(positions[nearest] - x)) nearest = i;
    });
    show(nearest);
  }

  const moves = { ArrowLeft: -1, ArrowDown: -1, ArrowRight: 1, ArrowUp: 1, PageDown: -10, PageUp: 10, Home: -Infinity, End: Infinity };
  layer.addEventListener("keydown", (event) => {
    if (!(event.key in moves)) return;
    event.preventDefault();
    show(current + moves[event.key]);
  });
  layer.addEventListener("pointermove", showNearest);
  layer.addEventListener("pointerdown", showNearest);
  layer.addEventListener("pointerleave", (event) => { if (event.pointerType === "mouse") pointer.hide(); });
  layer.addEventListener("focus", () => { if (layer.matches(":focus-visible")) show(current); });
  layer.addEventListener("blur", pointer.hide);
  describe(current);
  return layer;
}

/**
 * Trade markers sit in a "Buys" and a "Sells" lane under the price line. When two trades are
 * too close together to tell apart, the later one drops to the next free row of its lane.
 */
function layOutLanes(lanes, xOf, top) {
  const placed = [];
  let y = top;
  for (const lane of lanes.filter((candidate) => candidate.markers.length)) {
    const lastXInRow = [];
    const markers = lane.markers.map((marker) => {
      const x = xOf(dayNumber(marker.date));
      let row = lastXInRow.findIndex((lastX) => x - lastX >= MARKER_GAP);
      if (row === -1) row = lastXInRow.length;
      lastXInRow[row] = x;
      return { ...marker, x, y: y + row * MARKER_GAP };
    });
    placed.push({ name: lane.name, y, markers });
    y += lastXInRow.length * MARKER_GAP + 8;
  }
  return { placed, bottom: placed.length ? y : 0 };
}

function drawLanes(lanes, pointer) {
  return lanes.placed.flatMap((lane) => {
    const name = h("span", { class: "lane-name", "aria-hidden": "true" }, lane.name);
    name.style.top = `${lane.y}px`;
    const buttons = lane.markers.map((marker) => {
      const show = () => pointer.show(marker.x, marker.date, marker.rows);
      const button = h("button", {
        type: "button", class: "marker", "aria-label": marker.label, onclick: marker.onClick,
        onpointerenter: show, onpointerleave: pointer.hide, onfocus: show, onblur: pointer.hide,
      }, sideMark(marker.side));
      button.style.left = `${marker.x - MARKER_GAP / 2}px`;
      button.style.top = `${marker.y}px`;
      return button;
    });
    return [name, ...buttons];
  });
}

/** Solid triangle up for a buy, hollow triangle down for a sale, a cross for an expiry. */
function sideMark(side) {
  const shapes = { BUY: "M6 1L11.5 11H.5Z", SELL: "M1 1.5H11L6 10.5Z", EXPIRED: "M2 2L10 10M10 2L2 10" };
  return svg("svg", { class: `side-mark ${side.toLowerCase()}`, viewBox: "0 0 12 12", width: 12, height: 12, "aria-hidden": "true" },
    svg("path", { d: shapes[side] }));
}

function legend(items) {
  return h("ul", { class: "legend" }, items.map((item) =>
    h("li", {}, item.mark || h("span", { class: `key ${item.style}` }), item.text)));
}


/* ---------- 5. Portfolio screen ---------- */

function portfolioScreen() {
  const open = data.positions.filter((position) => position.status === "open");
  const closed = data.positions.filter((position) => position.status === "closed");
  return {
    title: "Portfolio",
    content: [
      banner(data.portfolio),
      commentary(data.portfolio),
      section("Holdings", open.length ? [allocationStrip(open), holdingsTable(open)] : h("p", {}, "Nothing is held right now.")),
      section("Closed trades", closed.length
        ? [h("p", { class: "explain" }, h("strong", {}, "Decision: "), DECISION_MEANING, " ", h("strong", {}, "Result: "), RESULT_MEANING),
          closedTable(closed)]
        : h("p", {}, "No trades have been closed yet.")),
      h("section", { class: "notes" }, h("h2", {}, "Notes"), notes(data.portfolio)),
    ],
  };
}

/** The headline, the return and the full chart, all on the first screen. */
function banner(portfolio) {
  return h("div", { class: "banner" },
    h("div", { class: "opening" },
      h("h1", { tabindex: "-1" }, "My trades and why I made them"),
      headline(portfolio)),
    performanceSection(portfolio));
}

/** The best trades stay in place while the commentary scrolls past them. */
function commentary(portfolio) {
  return h("section", { class: "commentary" },
    h("div", { class: "pinned" },
      h("h2", {}, "Commentary"),
      bestTrades()),
    portfolio.commentary
      ? h("div", { class: "words" }, paragraphs(portfolio.commentary))
      : h("p", { class: "quiet" }, "No overall commentary has been written yet."));
}

/** The three highest returns among stocks and ETFs, whether sold or still held. */
function bestTrades() {
  const best = data.positions
    .filter((position) => !isOption(position) && position.return_pct > 0)
    .sort((a, b) => b.return_pct - a.return_pct)
    .slice(0, 3);
  if (!best.length) return null;
  return h("div", { class: "best" },
    h("h3", {}, "Best trades"),
    h("ol", {}, best.map((position) => h("li", {},
      h("p", { class: "result" },
        h("a", { class: "ticker", href: positionLink(position.id) }, position.ticker), change(position.return_pct)),
      h("p", { class: "note" }, position.status === "open" ? "Still own it" : `Sold ${position.closed}`,
        ", ", signed(versusBenchmark(position), " pts"), " versus ZSP")))),
    h("p", { class: "explain" }, "By return, not counting options."));
}

const RIBBON_LINES = 13;

/** Fine lines filling the gap between two series, so the distance between them can be seen at a glance. */
function ribbon(upper, lower, xs, yOf) {
  return svg("g", { class: "ribbon" }, Array.from({ length: RIBBON_LINES }, (_, n) => {
    const share = (n + 1) / (RIBBON_LINES + 1);
    return svg("path", { d: linePath(upper.map((value, i) => [xs[i], yOf(value + (lower[i] - value) * share)])) });
  }));
}

/** All the holdings side by side, each as wide as its weight. The table below has the same figures. */
function allocationStrip(open) {
  const rows = [...open].sort((a, b) => b.weight_pct - a.weight_pct);
  return h("div", { class: "allocation", "aria-hidden": "true" }, rows.map((position) => {
    const name = isOption(position) ? `${stockTicker(position)} ${position.option.type}` : position.ticker;
    const block = h("a", { href: positionLink(position.id), tabindex: "-1", title: `${name}, ${percent(position.weight_pct)}` },
      h("span", { class: "block-label" }, h("strong", {}, name), h("span", {}, percent(position.weight_pct))));
    block.style.flexGrow = position.weight_pct;
    return block;
  }));
}

function headline(portfolio) {
  const missing = portfolio.missing_rationale_count;
  return h("div", { class: "headline" },
    h("dl", { class: "headline-figures" },
      h("div", { class: "hero" },
        h("dt", {}, "Profit over the starting deposit"),
        h("dd", {}, signed(portfolio.return_pct))),
      figure("ZSP, same dates", signed(portfolio.benchmark_return_pct), "S&P 500 index fund, dividends reinvested"),
      figure("Versus ZSP", change(versusBenchmark(portfolio), " pts"), "Percentage points")),
    h("p", { class: "missing-count" }, missing
      ? h("a", { href: "#/journal?missing=1" }, `${plural(missing, "trade")} with ${MISSING}`)
      : "All my trades have a written reason."));
}

function performanceSection(portfolio) {
  const { series } = portfolio;
  if (series.length < 2) return section("Over time", h("p", { class: "quiet" }, "Not enough days to draw a chart yet."));
  const last = series.at(-1);
  const lines = [
    { name: "Portfolio", style: "portfolio", field: "portfolio_pct" },
    { name: "ZSP", style: "benchmark", field: "benchmark_pct" },
  ].map((line) => ({
    ...line,
    values: series.map((point) => point[line.field]),
    endLabel: `${line.name} ${signedWhole(last[line.field])}`,
  }));
  const weeks = tradesByWeek();

  const node = section("Over time",
    h("div", { class: "chart-heading" },
      h("h3", {}, "Time-weighted return, day by day"),
      legend(lines.map((line) => ({ style: line.style, text: line.endLabel })))),
    chart({
      height: 320,
      intro: !introShown,
      ribbon: true,
      label: "Time-weighted return by date. Use the arrow keys to read values.",
      dates: series.map((point) => point.date),
      series: lines,
      format: signedWhole,
      details: (i) => lines.map((line) => ({ value: signedWhole(line.values[i]), name: line.name, style: line.style })),
      below: (xOf, top) => weekStrip(weeks, xOf, top),
    }),
    weeks.length ? legend([
      { mark: h("span", { class: "square explained" }), text: "Trade with a written reason" },
      { mark: h("span", { class: "square unexplained" }), text: `Trade with ${MISSING}` },
    ]) : null,
    weeks.length ? h("p", { class: "explain" }, "One mark per trade, stacked by week. Select a week to read it in the journal.") : null,
    h("p", { class: "explain" },
      "The return line ignores when money was added, so it can end slightly away from the headline figure, which is profit divided by the starting deposit."),
    dataTable("Daily returns as a table", "Time-weighted return by date", [
      { title: "Date", cell: (point) => point.date },
      { title: "Portfolio", className: "number", cell: (point) => signedWhole(point.portfolio_pct) },
      { title: "ZSP", className: "number", cell: (point) => signedWhole(point.benchmark_pct) },
    ], [...series].reverse()),
    weeks.length ? dataTable("Trades by week as a table", "Trades by week", [
      { title: "Week of", cell: (week) => h("a", { href: weekLink(week) }, week.start) },
      { title: "Trades", className: "number", cell: (week) => String(week.trades.length) },
      { title: "With a reason", className: "number", cell: (week) => String(week.trades.filter(hasReason).length) },
    ], [...weeks].reverse()) : null);
  node.id = "over-time";
  node.tabIndex = -1;
  return node;
}

function tradesByWeek() {
  const groups = groupBy(lookup.decidedTrades, (trade) => weekStart(trade.date));
  return [...groups].map(([start, trades]) => ({ start, trades })).sort((a, b) => a.start.localeCompare(b.start));
}

const weekLink = (week) => `#/journal?week=${week.start}`;

/** A pile of highlighter strokes per week under the chart: filled when the trade has a reason, hollow when it doesn't. */
function weekStrip(weeks, xOf, top) {
  if (!weeks.length) return { node: null, height: 0 };
  const tallest = Math.max(...weeks.map((week) => week.trades.length));
  const pitch = Math.max(6, Math.min(12, 165 / tallest));
  const size = pitch - 3;
  const strokeWidth = Math.max(5, Math.min(30, (xOf(7) - xOf(0)) * 0.78));
  const height = tallest * pitch + 6;
  const node = svg("g", { class: "week-strip" }, weeks.map((week) => {
    const middle = Math.max(strokeWidth / 2, xOf(dayNumber(week.start) + 2));
    const explainedFirst = [...week.trades].sort((a, b) => hasReason(b) - hasReason(a));
    // Not in the tab order: the table below the chart has the same links for keyboard users.
    return svg("a", { href: weekLink(week), tabindex: "-1" },
      svg("title", {}, `Week of ${week.start}: ${plural(week.trades.length, "trade")}, ${week.trades.filter(hasReason).length} with a reason`),
      svg("rect", { class: "hit", x: middle - strokeWidth / 2 - 2, y: top - 2, width: strokeWidth + 4, height: week.trades.length * pitch + 5 }),
      explainedFirst.map((trade, i) => svg("rect", {
        class: hasReason(trade) ? "explained" : "unexplained",
        x: middle - strokeWidth / 2, y: top + 2 + i * pitch, width: strokeWidth, height: size,
      })));
  }));
  return { node, height };
}

function holdingName(position) {
  if (!isOption(position)) {
    const trips = stockPositions(position.ticker);
    const which = trips.length > 1 ? `, round trip ${trips.indexOf(position) + 1}` : "";
    return [
      h("a", { class: "ticker", href: positionLink(position.id) }, position.ticker),
      h("span", { class: "name" }, position.name + which),
    ];
  }
  return [
    h("a", { class: "ticker", href: positionLink(position.id) }, `${stockTicker(position)} ${position.option.type}`),
    h("span", { class: "name" }, `Strike ${position.option.strike}, expires ${position.option.expiry} `, tag("option")),
  ];
}

function thesisLine(position) {
  if (isOption(position)) return h("span", { class: "quiet" }, "Option. Theses are written for the stock.");
  // A holding with no thesis of its own shows what its latest thesis check says.
  const latest = thesesFor(position.ticker).at(-1) || position.thesis_checks.find((check) => check.text);
  if (!latest) return missingNote();
  return h("span", { class: "clip" }, latest.text);
}

/** The newest answer to "is the reason I own this still true?" */
function latestCheck(position) {
  const [latest] = position.thesis_checks;
  return latest ? checkStatus(latest.status) : h("span", { class: "quiet" }, isOption(position) ? "n/a" : "not checked yet");
}

function holdingsTable(open) {
  const rows = [...open].sort((a, b) => b.weight_pct - a.weight_pct);
  const invested = open.reduce((sum, position) => sum + position.weight_pct, 0);
  rows.push({ uninvested: true, className: "uninvested", weight_pct: Math.max(0, 100 - invested) });
  const unlessUninvested = (cell) => (row) => (row.uninvested ? "" : cell(row));
  return table("Open holdings, largest first", [
    { title: "Holding", className: "col-name", cell: (row) => (row.uninvested ? h("span", { class: "ticker" }, "Uninvested") : holdingName(row)) },
    { title: "Weight", className: "number col-weight", cell: (row) => percent(row.weight_pct) },
    { title: "Return", className: "number col-return", cell: unlessUninvested((row) => change(row.return_pct)) },
    { title: "vs ZSP", className: "number col-versus", cell: unlessUninvested((row) => change(versusBenchmark(row), " pts")) },
    { title: "Thesis check", className: "col-check", cell: unlessUninvested(latestCheck) },
    { title: "Latest thesis", className: "col-wide", cell: unlessUninvested(thesisLine) },
  ], rows, "holdings");
}

function closedTable(closed) {
  const rows = [...closed].sort((a, b) => b.closed.localeCompare(a.closed));
  return table("Closed trades, latest first", [
    { title: "Trade", className: "col-name", cell: holdingName },
    { title: "Closed", className: "col-date", cell: (row) => row.closed },
    { title: "Days held", className: "number col-days", cell: (row) => String(row.days_held) },
    { title: "Decision", className: "col-decision", span: (row) => (row.evaluation ? null : 2),
      cell: (row) => (row.evaluation ? verdict(row.evaluation.decision) : missingNote()) },
    { title: "Result", className: "col-result", cell: (row) => (row.evaluation ? verdict(row.evaluation.result) : null) },
    // Plain, not green or red: making money doesn't make it a good decision.
    { title: "Return", className: "number col-return", cell: (row) => signed(row.return_pct) },
    { title: "vs ZSP", className: "number col-versus", cell: (row) => signed(versusBenchmark(row), " pts") },
  ], rows, "closed");
}

const SMALL_NUMBERS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"];

function notes(portfolio) {
  const hidden = portfolio.hidden_trade_count;
  const count = SMALL_NUMBERS[hidden] || String(hidden);
  return h("ul", {},
    h("li", {}, "I only show percentages, not dollar amounts or how many shares I own."),
    h("li", {}, "“vs ZSP” is the return minus ZSP’s return over the same dates, in percentage points."),
    h("li", {}, "Returns are worked out in Canadian dollars and include dividends."),
    h("li", {}, "The daily chart is rounded to whole percents."),
    h("li", {}, "The USD account subscription fee is excluded."),
    hidden > 0 ? h("li", {}, hidden === 1
      ? "I left out one minor trade, but it still counts in the totals."
      : `I left out ${count} minor trades, but they still count in the totals.`) : null);
}


/* ---------- 6. Position screen ---------- */

function positionScreen(name) {
  const match = data.positions.find((position) => position.id === name);
  const ticker = match ? stockTicker(match) : name;
  if (!lookup.tickers.includes(ticker)) return notFoundScreen(name);

  const trips = stockPositions(ticker);
  const options = optionPositions(ticker);
  const trip = match && !isOption(match) ? match : trips.at(-1);
  const company = (trips[0] || options[0])?.name;
  return {
    title: trips.length > 1 && trip ? `${ticker}, round trip ${trips.indexOf(trip) + 1}` : ticker,
    focus: match && isOption(match) ? `option-${match.id}` : null,
    content: [
      h("p", { class: "back" }, h("a", { href: "#/" }, "Portfolio"), " / ", ticker),
      h("h1", { tabindex: "-1" }, ticker, company ? h("span", { class: "company" }, company) : null),
      ...(trip ? sharesPart(ticker, trips, trip) : noSharesPart(ticker)),
      options.length ? optionsPart(options, trips.length > 0) : null,
    ],
  };
}

function sharesPart(ticker, trips, trip) {
  const thesisInfo = thesesDuring(ticker, trips, trip);
  const trades = groupTrades(trip, lookup.decisions);
  const timeline = tradeTimeline(ticker, trades, thesisInfo);
  return [
    trips.length > 1 ? tripPicker(trips, trip) : null,
    tripFigures(trip),
    section("Price", priceChart(trip, trades, timeline)),
    readingSection("Timeline", thesisInfo.note, timeline.node),
    readingSection("Exit conditions", exitConditions(thesisInfo.current, trip.evaluation)),
    trip.status === "closed" ? readingSection("Evaluation", evaluation(trip, thesisInfo.current)) : null,
    trip.status === "open" || trip.thesis_checks.length ? readingSection("Thesis check", thesisChecks(trip.thesis_checks)) : null,
  ];
}

function noSharesPart(ticker) {
  const theses = thesesFor(ticker);
  return [
    h("p", { class: "quiet" }, "No shares of this stock have been held."),
    theses.length ? readingSection("Theses", tradeTimeline(ticker, [], { shown: theses }).node) : null,
  ];
}

/** Links between separate holdings of the same stock (bought, fully sold, bought again). */
function tripPicker(trips, current) {
  return h("nav", { class: "trips", "aria-label": "Round trips" },
    h("p", {}, `Held ${trips.length} separate times. Each is scored on its own.`),
    h("ol", {}, trips.map((trip, i) => h("li", {},
      h("a", { href: positionLink(trip.id), "aria-current": trip === current ? "page" : null },
        h("strong", {}, `Round trip ${i + 1}`),
        h("span", {}, datesHeld(trip)),
        change(trip.return_pct))))));
}

function datesHeld({ opened, closed }) {
  if (!closed) return `since ${opened}`;
  return opened === closed ? `on ${opened}` : `${opened} to ${closed}`;
}

function tripFigures(position) {
  const isOpen = position.status === "open";
  return h("dl", { class: "figures" },
    isOpen ? null : figure("Decision", verdict(position.evaluation?.decision)),
    figure(isOpen ? "Return so far" : "Return", change(position.return_pct)),
    figure("ZSP, same dates", signed(position.benchmark_return_pct)),
    figure("Versus ZSP", change(versusBenchmark(position), " pts")),
    figure(isOpen ? "Held so far" : "Held", plural(position.days_held, "day"), datesHeld(position)),
    isOpen ? figure("Weight", percent(position.weight_pct), "of the portfolio") : null);
}

/**
 * Which thesis versions belong to this round trip: those dated after the previous one closed
 * and up to this one's close. The last round trip also takes anything written later.
 */
function thesesDuring(ticker, trips, trip) {
  const all = thesesFor(ticker);
  const index = trips.indexOf(trip);
  const from = index > 0 ? trips[index - 1].closed : "";
  const to = index < trips.length - 1 ? trip.closed : "9999";
  const shown = all.filter((thesis) => thesis.date > from && thesis.date <= to);
  if (shown.length) return { shown, current: shown.at(-1), note: null };

  const earlier = all.filter((thesis) => thesis.date <= from).at(-1);
  if (earlier) {
    return { shown: [], current: earlier, note: h("p", { class: "quiet" },
      `No new thesis for this round trip. The latest before it is dated ${earlier.date}, under `,
      h("a", { href: positionLink(trips[index - 1].id) }, `round trip ${index}`), ".") };
  }
  const later = all[0];
  return { shown: [], current: null, note: h("p", {}, "Thesis: ", missingNote(),
    later ? `. The first one on record is dated ${later.date}, after this round trip closed.` : "") };
}

/** Trades and thesis versions in date order. Also returns the list item for each trade key. */
function tradeTimeline(ticker, trades, thesisInfo) {
  const itemByKey = new Map();
  const firstItemByDecision = new Map();
  const versions = thesisInfo.shown || [];
  const entries = [
    ...versions.map((thesis, i) => ({ date: thesis.date, order: 0, build: () => thesisItem(ticker, thesis, i, versions, thesisInfo) })),
    ...trades.map((trade) => ({ date: trade.date, order: 1, build: () => {
      const item = tradeItem(trade, firstItemByDecision);
      itemByKey.set(trade.key, item);
      return item;
    } })),
  ].sort((a, b) => a.date.localeCompare(b.date) || a.order - b.order);
  return { node: h("ol", { class: "timeline" }, entries.map((entry) => entry.build())), itemByKey };
}

function thesisItem(ticker, thesis, index, versions, thesisInfo) {
  const showsExitsBelow = thesis === thesisInfo.current && thesis.exit_conditions.length > 0;
  return h("li", { class: "entry thesis" },
    h("time", { datetime: thesis.date }, thesis.date),
    h("div", {},
      h("h3", {}, versions.length > 1 ? `Thesis, version ${index + 1} of ${versions.length}` : "Thesis"),
      writtenAfterExit(ticker, thesis),
      thesisBlock(thesis, { showExits: !showsExitsBelow }),
      showsExitsBelow ? h("p", { class: "recorded" }, "Exit conditions are listed below the timeline.") : null));
}

function tradeItem(trade, firstItemByDecision) {
  const item = h("li", { class: `entry trade ${hasReason(trade) ? "" : "compact"}`, tabindex: "-1" },
    h("time", { datetime: trade.date }, trade.date),
    h("div", {}, h("h3", { class: "trade-line" }, sideMark(trade.side), tradeSummary(trade))));
  if (trade.side === "EXPIRED") return item;
  item.lastChild.append(tradeReason(trade, item, firstItemByDecision));
  return item;
}

/** The reason, or a pointer to it when an earlier trade on this page already shows it. */
function tradeReason(trade, item, firstItemByDecision) {
  if (!hasReason(trade)) return h("p", {}, missingNote());
  const { decision } = trade;
  const first = firstItemByDecision.get(decision.id);
  if (first) {
    return h("p", {}, h("button", { type: "button", class: "text-button", onclick: () => jumpTo(first.item) },
      `Same decision as ${first.date}`));
  }
  firstItemByDecision.set(decision.id, { item, date: trade.date });
  const others = decision.tickers.filter((ticker) => ticker !== stockTicker(trade.position));
  return h("div", {}, reasonBlock(decision),
    others.length ? h("p", { class: "recorded" }, "One decision, also covering ", tickerLinks(others)) : null);
}

function tickerLinks(tickers) {
  return tickers.flatMap((ticker, i) => [i ? ", " : "", h("a", { href: positionLink(ticker) }, ticker)]);
}

function priceChart(position, trades, timeline) {
  const usesTradePrices = position.price_source === "trades" || !position.prices.length;
  const fills = position.trades.filter((fillRow) => fillRow.side !== "EXPIRED");
  const points = usesTradePrices
    ? fills.map((fillRow) => ({ date: fillRow.date, close: fillRow.price }))
    : position.prices;
  const unit = `Price per share, in ${position.currency}.`;
  if (new Set(points.map((point) => point.date)).size < 2) {
    return h("p", { class: "quiet" }, "No market prices are available, and every trade was on one day, so there is no chart. The prices are in the timeline.");
  }
  const tradesByDate = groupBy(trades, (trade) => trade.date);
  return h("div", {},
    h("p", { class: "explain" }, unit,
      usesTradePrices ? " No market prices are available, so this shows only the prices of the trades themselves." : "",
      position.price_source === "last_trade" ? " The latest value is the last trade price." : "",
      " The return above is worked out in Canadian dollars, so it can differ from the price move.",
      position.currency === "USD" ? " Trades settled in Canadian dollars include the broker’s currency fee, so they can sit slightly off the line." : ""),
    legend([
      { mark: sideMark("BUY"), text: "Buy" },
      { mark: sideMark("SELL"), text: "Sell" },
    ]),
    chart({
      label: `${position.ticker} price by date, in ${position.currency}. Use the arrow keys to read values.`,
      dates: points.map((point) => point.date),
      series: usesTradePrices ? [] : [{ name: "Price", style: "portfolio", values: points.map((point) => point.close) }],
      format: (value) => value.toLocaleString("en-CA", { maximumFractionDigits: 2 }),
      details: (i) => [
        { value: price(points[i].close), name: usesTradePrices ? "Trade price" : "Close", style: "portfolio" },
        ...(tradesByDate.get(points[i].date) || []).map(tradeRow),
      ],
      dots: fills.map((fillRow) => ({ date: fillRow.date, value: fillRow.price, style: fillRow.side.toLowerCase() })),
      lanes: ["BUY", "SELL"].map((side) => ({
        name: side === "BUY" ? "Buys" : "Sells",
        markers: trades.filter((trade) => trade.side === side).map((trade) => ({
          date: trade.date, side, rows: [tradeRow(trade)],
          label: `${trade.date}: ${tradeSummary(trade)}. Go to the reason.`,
          onClick: () => jumpTo(timeline.itemByKey.get(trade.key)),
        })),
      })),
    }),
    h("p", { class: "explain" }, "Select a marker to jump to the reason for that trade."),
    dataTable("Prices as a table", `${position.ticker} price by date`, [
      { title: "Date", cell: (point) => point.date },
      { title: `Price, ${position.currency}`, className: "number", cell: (point) => price(point.close) },
      { title: "Trades", cell: (point) => (tradesByDate.get(point.date) || []).map((trade) => (trade.side === "BUY" ? "Buy" : "Sell")).join(", ") },
    ], [...points].reverse()));
}

function tradeRow(trade) {
  return { name: tradeSummary(trade), style: "none" };
}

function exitConditions(thesis, evaluated) {
  const triggered = evaluated?.exit_condition_triggered || null;
  const conditions = thesis?.exit_conditions || [];
  const listed = conditions.includes(triggered);
  return h("div", {},
    conditions.length
      ? h("ul", { class: "exits" }, conditions.map((condition) => h("li", { class: condition === triggered ? "triggered" : "" },
          condition, condition === triggered ? [" ", tag("triggered", "strong")] : null)))
      : h("p", {}, missingNote()),
    triggered && !listed ? h("p", {}, "Triggered: ", triggered) : null,
    evaluated && !triggered ? h("p", { class: "quiet" }, "None recorded as triggered.") : null);
}

/** Every check, newest first. A result is only scored once the position is sold. */
function thesisChecks(checks) {
  return h("div", {},
    h("p", { class: "explain" }, "Is the reason I own this still true?"),
    checks.length
      ? h("ol", { class: "timeline checks" }, checks.map((check) => h("li", { class: "entry" },
          h("time", { datetime: check.date }, check.date),
          h("div", {}, h("p", { class: "score" }, checkStatus(check.status)), check.text ? journalText(check.text) : null))))
      : h("p", { class: "quiet" }, "Not checked yet."));
}

function evaluation(position, thesis) {
  const scored = position.evaluation;
  return h("div", {},
    h("p", { class: "explain" }, "I score these separately, because a bad decision can still make money and a good one can lose it."),
    h("div", { class: "scores" },
      h("div", { class: "decision" },
        h("h3", {}, "Decision"),
        h("p", { class: "explain" }, DECISION_MEANING),
        h("p", { class: "score" }, verdict(scored?.decision)),
        h("p", {}, "Thesis: ", thesis ? `dated ${thesis.date}` : missingNote()),
        h("p", {}, "Exit rule: ", scored?.exit_condition_triggered || "none recorded as triggered")),
      h("div", {},
        h("h3", {}, "Result"),
        h("p", { class: "explain" }, RESULT_MEANING),
        h("p", { class: "score" }, verdict(scored?.result)),
        h("p", {}, change(position.return_pct), " return, ", change(versusBenchmark(position), " pts"), " versus ZSP"))),
    scored?.text ? h("div", { class: "reason" }, journalText(scored.text)) : null);
}

function optionsPart(options, hasShares) {
  return h("div", { class: "options-part" },
    h("h2", {}, "Options"),
    h("p", { class: "explain" }, hasShares
      ? "Each contract is scored on its own. Option results are never mixed into the share return above."
      : "Each contract is scored on its own."),
    options.map(optionContract));
}

function optionContract(position) {
  const { type, strike, expiry } = position.option;
  const trades = groupTrades(position, lookup.decisions);
  const kind = type === "call" ? "Call" : "Put";
  return h("section", { class: "contract", id: `option-${position.id}`, tabindex: "-1" },
    h("h3", {}, `${kind}, strike ${strike} ${position.currency}, expires ${expiry} `,
      tag("speculative", "strong"), " ", tag(position.status)),
    tripFigures(position),
    h("p", { class: "explain" }, `Prices are the premium per share, in ${position.currency}.`,
      position.price_source === "last_trade" ? " This open contract is valued at its last trade price, not a market price." : ""),
    tradeTimeline(stockTicker(position), trades, {}).node,
    position.evaluation ? h("div", { class: "contract-evaluation" },
      evaluation(position, thesesFor(stockTicker(position)).at(-1))) : null);
}


/* ---------- 7. Journal screen ---------- */

const TYPE_NAMES = { buy: "Buy", sell: "Sell", mixed: "Buy and sell", thesis: "Thesis", check: "Thesis check" };

/** One list of everything worth reading: decisions, theses, thesis checks, unexplained trades. */
function journalEntries() {
  const tradesByDecision = groupBy(lookup.decidedTrades.filter(hasReason), (trade) => trade.decision.id);
  const decisions = data.decisions.filter((decision) => decision.reason).map((decision) => ({
    date: decision.date, type: decision.type, tickers: decision.tickers, missing: false,
    build: () => decisionEntry(decision, tradesByDecision.get(decision.id) || []),
  }));
  const theses = Object.entries(data.theses).flatMap(([ticker, versions]) => versions.map((thesis, i) => ({
    date: thesis.date, type: "thesis", tickers: [ticker], missing: false,
    build: () => thesisEntry(ticker, thesis, i, versions.length),
  })));
  const checks = data.positions.flatMap((position) => position.thesis_checks.map((check) => ({
    date: check.date, type: "check", tickers: [stockTicker(position)], missing: false,
    build: () => journalEntry(check, ["Thesis check ", h("a", { href: positionLink(position.id) }, tradeName(position)), " ",
      checkStatus(check.status)], "thesis", check.text ? journalText(check.text) : null),
  })));
  const unexplained = lookup.decidedTrades.filter((trade) => !hasReason(trade)).map((trade) => ({
    date: trade.date, type: trade.side.toLowerCase(), tickers: [stockTicker(trade.position)], missing: true,
    build: () => unexplainedEntry(trade),
  }));
  return [...decisions, ...theses, ...checks, ...unexplained].sort((a, b) => b.date.localeCompare(a.date) || a.missing - b.missing);
}

function matchesFilters(entry, filters) {
  const typeMatches = !filters.type || entry.type === filters.type
    || (entry.type === "mixed" && ["buy", "sell"].includes(filters.type));
  const weekMatches = !filters.week || weekStart(entry.date) === filters.week;
  return typeMatches && weekMatches
    && (!filters.ticker || entry.tickers.includes(filters.ticker))
    && (!filters.missing || entry.missing);
}

function journalEntry(entry, title, extra, ...body) {
  return h("li", { class: `entry ${extra}` }, h("time", { datetime: entry.date }, entry.date),
    h("div", {}, h("h3", {}, title), ...body));
}

function decisionEntry(decision, trades) {
  return journalEntry(decision, [`${TYPE_NAMES[decision.type]} `, tickerLinks(decision.tickers)], "",
    reasonBlock(decision),
    trades.length ? h("ul", { class: "covers" }, trades.map((trade) =>
      h("li", {}, sideMark(trade.side), h("span", {}, h("a", { href: positionLink(trade.position.id) }, tradeName(trade.position)),
        ` ${trade.date === decision.date ? "" : `${trade.date} `}`, tradeSummary(trade))))) : null);
}

function thesisEntry(ticker, thesis, index, count) {
  return journalEntry(thesis, ["Thesis ", tickerLinks([ticker]), count > 1 ? `, version ${index + 1} of ${count}` : ""],
    "thesis", writtenAfterExit(ticker, thesis), thesisBlock(thesis));
}

function unexplainedEntry(trade) {
  return h("li", { class: "entry compact" }, h("time", { datetime: trade.date }, trade.date),
    h("div", {},
      h("h3", { class: "trade-line" }, sideMark(trade.side),
        h("span", {}, h("a", { href: positionLink(trade.position.id) }, tradeName(trade.position)), ` ${tradeSummary(trade)}`)),
      h("p", {}, missingNote())));
}

function readFilters(query) {
  return {
    ticker: query.get("ticker") || "",
    type: query.get("type") || "",
    missing: query.get("missing") === "1",
    week: query.get("week") || "",
  };
}

function journalHash(filters) {
  const query = new URLSearchParams();
  if (filters.ticker) query.set("ticker", filters.ticker);
  if (filters.type) query.set("type", filters.type);
  if (filters.missing) query.set("missing", "1");
  if (filters.week) query.set("week", filters.week);
  const text = query.toString();
  return `#/journal${text ? `?${text}` : ""}`;
}

/** The same marks as under the portfolio chart. Selecting a week filters the journal to it. */
function weekPicker(onPick) {
  const weeks = tradesByWeek();
  const host = h("div", { class: "week-picker" });
  let [drawnWidth, picked] = [0, ""];
  host.select = (week) => {
    picked = week;
    for (const link of host.querySelectorAll("a")) link.classList.toggle("unpicked", Boolean(week) && link.getAttribute("href") !== weekLink({ start: week }));
  };
  host.draw = () => {
    const width = host.clientWidth;
    if (!width || width === drawnWidth || !weeks.length) return;
    drawnWidth = width;
    const first = dayNumber(weeks[0].start);
    const last = dayNumber(weeks.at(-1).start) + 6;
    const xOf = (day) => ((day - first) / (last - first)) * width;
    const strip = weekStrip(weeks, xOf, 26);
    host.replaceChildren(svg("svg", { width, height: 26 + strip.height, viewBox: `0 0 ${width} ${26 + strip.height}`, "aria-hidden": "true" },
      dateTicks(first, last, xOf).map((tick) => svg("text", { class: "tick", x: tick.x, y: 12, "text-anchor": tick.anchor || "middle" }, tick.label)),
      strip.node));
    host.select(picked);
  };
  host.addEventListener("click", (event) => {
    const link = event.target.closest("a");
    if (!link || event.ctrlKey || event.metaKey || event.shiftKey) return;
    event.preventDefault();
    const week = new URLSearchParams(link.getAttribute("href").split("?")[1]).get("week");
    onPick(week === picked ? "" : week);
  });
  new ResizeObserver(host.draw).observe(host);
  return host;
}

function journalScreen(query) {
  const filters = readFilters(query);
  const entries = journalEntries();
  const count = h("p", { class: "result-count", role: "status" });
  const results = h("div", { class: "journal" });
  const picker = weekPicker((week) => update({ week }));
  const weekButton = h("button", { type: "button", class: "week-filter", onclick: () => update({ week: "" }) });

  // Filters rewrite the address without leaving the page, so keyboard focus stays on the control.
  function update(changed) {
    Object.assign(filters, changed);
    history.replaceState(null, "", journalHash(filters));
    shownHash = location.hash;
    showResults();
  }
  function showResults() {
    const found = entries.filter((entry) => matchesFilters(entry, filters));
    count.textContent = `Showing ${found.length} of ${plural(entries.length, "entry").replace("entrys", "entries")}`;
    picker.select(filters.week);
    weekButton.hidden = !filters.week;
    weekButton.textContent = `Week of ${filters.week} ✕`;
    weekButton.setAttribute("aria-label", `Remove the week of ${filters.week} filter`);
    results.replaceChildren(...(found.length ? monthSections(found) : [noResults(entries.length)]));
  }
  function noResults(total) {
    if (!total) return h("p", { class: "quiet" }, "Nothing has been recorded yet.");
    return h("p", { class: "quiet" }, "No entries match these filters. ",
      h("button", { type: "button", class: "text-button", onclick: () => {
        update({ ticker: "", type: "", missing: false, week: "" });
        controls.reset();
      } }, "Clear filters"));
  }

  const controls = filterControls(filters, update, weekButton);
  showResults();
  const explained = lookup.decidedTrades.filter(hasReason).length;
  return {
    title: "Journal",
    content: [
      h("h1", { tabindex: "-1" }, "Journal"),
      h("p", { class: "lede" }, `Everything I decided and why, newest first. ${explained} of ${plural(lookup.decidedTrades.length, "trade")} ${explained === 1 ? "has" : "have"} a written reason.`),
      picker, controls.node, count, results,
    ],
  };
}

function filterControls(filters, update, weekButton) {
  const option = (value, text) => h("option", { value }, text);
  const ticker = h("select", { onchange: () => update({ ticker: ticker.value }) },
    option("", "All"), lookup.tickers.map((name) => option(name, name)));
  const type = h("select", { onchange: () => update({ type: type.value }) },
    option("", "All"), ["buy", "sell", "thesis", "check"].map((name) => option(name, TYPE_NAMES[name])));
  const missing = h("input", { type: "checkbox", onchange: () => update({ missing: missing.checked }) });
  ticker.value = filters.ticker;
  type.value = filters.type;
  missing.checked = filters.missing;
  return {
    node: h("div", { class: "filters", role: "group", "aria-label": "Filter the journal" },
      h("label", {}, "Ticker", ticker),
      h("label", {}, "Type", type),
      h("label", { class: "check" }, missing, "Rationale missing"),
      weekButton),
    reset() {
      ticker.value = "";
      type.value = "";
      missing.checked = false;
      ticker.focus();
    },
  };
}

function monthSections(entries) {
  return [...groupBy(entries, (entry) => entry.date.slice(0, 7)).values()].map((month) =>
    h("section", { class: "month" },
      h("h2", {}, `${monthName(month[0].date)} ${month[0].date.slice(0, 4)}`),
      h("ol", { class: "timeline" }, month.map((entry) => entry.build()))));
}


/* ---------- 8. Routing and start-up ---------- */

function notFoundScreen(name) {
  return {
    title: "Not found",
    content: [
      h("h1", { tabindex: "-1" }, "Nothing here by that name"),
      h("p", {}, `There is no position or page called “${name}”. `, h("a", { href: "#/" }, "Go to the portfolio"), " or ",
        h("a", { href: "#/journal" }, "read the journal"), "."),
    ],
  };
}

function screenFor(hash) {
  const [path, query = ""] = hash.replace(/^#\/?/, "").split("?");
  const slash = path.indexOf("/");
  const [page, rest] = slash === -1 ? [path, ""] : [path.slice(0, slash), path.slice(slash + 1)];
  if (page === "") return portfolioScreen();
  if (page === "journal") return journalScreen(new URLSearchParams(query));
  if (page === "position" && rest) return positionScreen(decode(rest));
  return notFoundScreen(decode(path));
}

/** A hand-typed address can hold a stray "%", which decodeURIComponent refuses. */
function decode(text) {
  try {
    return decodeURIComponent(text);
  } catch {
    return text;
  }
}

function markCurrentPage(hash) {
  const current = hash.startsWith("#/journal") ? "journal" : /^(#\/?)?$/.test(hash) ? "portfolio" : null;
  for (const link of document.querySelectorAll("[data-nav]")) {
    if (link.dataset.nav === current) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
}

// A followed link starts at the top of the new screen; back and forward return to where the reader was.
const scrollPositions = new Map();
let shownHash = null;
let followedLink = false;

function showScreen() {
  if (shownHash !== null) scrollPositions.set(shownHash, window.scrollY);
  const firstLoad = shownHash === null;
  shownHash = location.hash;
  const screen = screenFor(location.hash);
  document.title = screen.title === "Portfolio" ? SITE_NAME : `${screen.title} · ${SITE_NAME}`;
  main.replaceChildren(...screen.content.filter(Boolean));
  introShown = true;
  // A chart needs its width, so it can only be drawn once it is on the page.
  for (const host of main.querySelectorAll(".chart, .week-picker")) host.draw();
  markCurrentPage(location.hash);

  const savedScroll = followedLink ? 0 : scrollPositions.get(location.hash) || 0;
  followedLink = false;
  const target = screen.focus && document.getElementById(screen.focus);
  if (target && !savedScroll) {
    target.focus({ preventScroll: true });
    target.scrollIntoView();
    return;
  }
  if (!firstLoad) main.querySelector("h1").focus({ preventScroll: true });
  window.scrollTo(0, savedScroll);
}

function start() {
  history.scrollRestoration = "manual";
  lookup = buildLookup();
  document.getElementById("as-of").textContent = `Prices and returns as of ${data.as_of}. Percentages only.`;
  addEventListener("hashchange", showScreen);
  document.addEventListener("click", (event) => {
    const link = event.target.closest('a[href^="#/"]');
    const opensNewTab = event.ctrlKey || event.metaKey || event.shiftKey;
    if (link && !opensNewTab && link.getAttribute("href") !== location.hash) followedLink = true;
  });
  showScreen();
}

document.getElementById("skip-link").addEventListener("click", (event) => {
  event.preventDefault(); // "#main" would be read as a route
  main.focus();
  main.scrollIntoView();
});

async function load() {
  try {
    const response = await fetch("data.json", { cache: "no-cache" });
    if (!response.ok) throw new Error(`data.json answered ${response.status}`);
    data = await response.json();
    start();
  } catch (error) {
    console.error(error);
    main.replaceChildren(
      h("h1", {}, "The trade record didn’t load"),
      h("p", {}, "The data file is missing or unreadable. Reloading the page may help."),
      h("button", { type: "button", class: "button", onclick: () => location.reload() }, "Reload"));
  }
}

load();
