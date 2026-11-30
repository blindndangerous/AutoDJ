// History dates are headings; each play shows only its time.

import { clockText } from "./time-format.js";
import { placeRows } from "./dom-helpers.js";

function localDay(date) {
  return `${date.getFullYear()}-${date.getMonth()}-${date.getDate()}`;
}

export function updateHistoryDateHeadings(tbody, locale, rows = tbody.querySelectorAll("tr[data-played-at]")) {
  const headings = [...tbody.querySelectorAll(".history-date")];
  // A heading spans every column, Type included when liners are shown.
  const columns = tbody.closest("table")?.querySelectorAll("thead th").length || 5;
  const used = new Set();
  const ordered = [];
  let previousDay = null;
  for (const row of rows) {
    const played = new Date(row.dataset.playedAt);
    const valid = !Number.isNaN(played.getTime());
    const day = valid ? localDay(played) : "unknown";
    if (day === previousDay) {
      ordered.push(row);
      continue;
    }
    previousDay = day;
    let heading = headings.find((item) => item.dataset.day === day && !used.has(item));
    if (!heading) {
      heading = tbody.ownerDocument.createElement("tr");
      heading.className = "history-date";
      heading.dataset.day = day;
      const cell = tbody.ownerDocument.createElement("td");
      cell.colSpan = columns;
      const title = tbody.ownerDocument.createElement("h3");
      title.textContent = valid
        ? played.toLocaleDateString(locale, { day: "numeric", month: "short", year: "numeric" })
        : "Unknown date";
      cell.append(title);
      heading.append(cell);
    }
    heading.firstElementChild.colSpan = columns;
    used.add(heading);
    ordered.push(heading);
    ordered.push(row);
  }
  placeRows(tbody, ordered);
}

export function formatPlayedAt(iso, withDate, locale = undefined) {
  const played = new Date(iso);
  if (Number.isNaN(played.getTime())) return String(iso);
  const date = withDate ? { day: "numeric", month: "short", year: "numeric" } : {};
  return clockText(played, { seconds: true, locale, ...date });
}
