// Nemokamas tabelis (darbo laiko apskaitos žiniaraštis): kalendorius, žymėjimai, sumos, Excel / PDF.
// Viskas skaičiuojama naršyklėje - duomenys į serverį nesiunčiami.

// ---------- Lietuvos darbo kalendorius (tas pats kaip backend work_calendar.py) ----------
const FIXED_HOLIDAYS = {
  "01-01": "Naujieji metai",
  "02-16": "Lietuvos valstybės atkūrimo diena",
  "03-11": "Lietuvos nepriklausomybės atkūrimo diena",
  "05-01": "Tarptautinė darbo diena",
  "06-24": "Rasos ir Joninių diena",
  "07-06": "Valstybės (Karaliaus Mindaugo karūnavimo) diena",
  "08-15": "Žolinė",
  "11-01": "Visų šventųjų diena",
  "11-02": "Mirusiųjų atminimo (Vėlinių) diena",
  "12-24": "Kūčios",
  "12-25": "Kalėdos",
  "12-26": "Kalėdos (antroji diena)",
};

const pad = (n) => String(n).padStart(2, "0");
export const iso = (y, m, d) => `${y}-${pad(m)}-${pad(d)}`;

function easterSunday(year) {
  const a = year % 19, b = Math.floor(year / 100), c = year % 100;
  const d = Math.floor(b / 4), e = b % 4, f = Math.floor((b + 8) / 25), g = Math.floor((b - f + 1) / 3);
  const h = (19 * a + b - d - g + 15) % 30, i = Math.floor(c / 4), k = c % 4;
  const l = (32 + 2 * e + 2 * i - h - k) % 7, m = Math.floor((a + 11 * h + 22 * l) / 451);
  const month = Math.floor((h + l - 7 * m + 114) / 31), day = ((h + l - 7 * m + 114) % 31) + 1;
  return new Date(Date.UTC(year, month - 1, day));
}
const addDays = (dt, n) => new Date(dt.getTime() + n * 86400000);
const isoOf = (dt) => dt.toISOString().slice(0, 10);
const firstSunday = (y, m) => {
  const d = new Date(Date.UTC(y, m - 1, 1));
  return addDays(d, (7 - d.getUTCDay()) % 7);
};

const _hol = {};
export function holidays(year) {
  if (_hol[year]) return _hol[year];
  const r = {};
  Object.entries(FIXED_HOLIDAYS).forEach(([md, name]) => { r[`${year}-${md}`] = name; });
  const e = easterSunday(year);
  r[isoOf(e)] = "Velykos";
  r[isoOf(addDays(e, 1))] = "Velykų antroji diena";
  r[isoOf(firstSunday(year, 5))] = "Motinos diena";
  r[isoOf(firstSunday(year, 6))] = "Tėvo diena";
  _hol[year] = r;
  return r;
}
export const holidayName = (s) => holidays(Number(s.slice(0, 4)))[s] || "";
const nextIso = (s) => isoOf(addDays(new Date(`${s}T00:00:00Z`), 1));

export const WD = ["Pr", "An", "Tr", "Kt", "Pn", "Št", "Sk"];
export const MONTHS_NOM = ["sausis", "vasaris", "kovas", "balandis", "gegužė", "birželis", "liepa", "rugpjūtis", "rugsėjis", "spalis", "lapkritis", "gruodis"];
export const MONTHS_GEN = ["sausio", "vasario", "kovo", "balandžio", "gegužės", "birželio", "liepos", "rugpjūčio", "rugsėjo", "spalio", "lapkričio", "gruodžio"];

/** Mėnesio dienos: {d, date, wd (0 = pirmadienis), holiday, pre (prieššventinė)} */
export function monthDays(y, m) {
  const n = new Date(Date.UTC(y, m, 0)).getUTCDate();
  return Array.from({ length: n }, (_, i) => {
    const date = iso(y, m, i + 1);
    const wd = (new Date(`${date}T00:00:00Z`).getUTCDay() + 6) % 7;
    return { d: i + 1, date, wd, holiday: holidayName(date), pre: !!holidayName(nextIso(date)) };
  });
}

// ---------- Sutartiniai žymėjimai (tie patys kaip DokSkeno tabelyje) ----------
// worked - dirbtas laikas (skaičiuojamos valandos); color/bg - kaip DokSkeno grafike ir tabelyje
export const CODES = {
  FD: { l: "Faktiškai dirbtas laikas", worked: true, col: "#101828", bg: "#FFFFFF" },
  K: { l: "Komandiruotė", worked: true, col: "#1E3A6E", bg: "#EDF3FB" },
  P: { l: "Poilsio diena", col: "#B42318", bg: "#FEF3F2" },
  S: { l: "Švenčių diena", col: "#5B21B6", bg: "#F4EBFF" },
  A: { l: "Kasmetinės atostogos", col: "#0876B9", bg: "#E9F7FF", quick: true },
  L: { l: "Liga", col: "#C03664", bg: "#FFF0F5", quick: true },
  MD: { l: "Mamadienis / tėvadienis", col: "#087E80", bg: "#E4F8F6", quick: true },
  NA: { l: "Nemokamos atostogos", col: "#BA7013", bg: "#FFF2DD", quick: true },
  VP: { l: "Vaiko priežiūros atostogos", col: "#7350C7", bg: "#F2EDFF", quick: true },
  G: { l: "Nėštumo ir gimdymo atostogos", col: "#B2459D", bg: "#FCEFFC", quick: true },
  PB: { l: "Pravaikšta", col: "#BE3F35", bg: "#FFF0EE", quick: true },
  PR: { l: "Prastova", col: "#52647B", bg: "#EEF2F7", quick: true },
  TA: { l: "Tėvystės atostogos", col: "#7350C7", bg: "#F2EDFF" },
  MA: { l: "Mokymosi atostogos", col: "#3E5BA9", bg: "#EAF0FB" },
  D: { l: "Donorystė", col: "#B42318", bg: "#FEF0EF" },
  VV: { l: "Valstybinės pareigos", col: "#52647B", bg: "#EEF2F7" },
  NS: { l: "Nušalinimas", col: "#7A4B1F", bg: "#F8F0E6" },
  "-": { l: "Nedirbo (ne darbo santykių laikotarpis)", col: "#98A2B3", bg: "#F9FAFB" },
};
export const ABSENCE_ORDER = ["A", "L", "MD", "NA", "VP", "G", "PB", "PR", "TA", "MA", "D", "VV", "NS"];
// nebuvimai, žymimi laikotarpiu (nuo-iki), kaip DokSkeno DU modulyje
export const RANGE_CODES = new Set(["A", "L", "NA", "VP", "G", "TA", "MA", "VV", "NS", "K"]);

/** Datos nuo-iki imtinai (YYYY-MM-DD). */
export function datesBetween(a, b) {
  const out = [];
  for (let t = new Date(`${a}T00:00:00Z`); isoOf(t) <= b && out.length < 800; t = addDays(t, 1)) out.push(isoOf(t));
  return out;
}

// ---------- Darbuotojai ir dienos ----------
let _id = Date.now();
export const newId = () => `e${(_id++).toString(36)}`;
export const num = (v) => {
  const n = Number(String(v ?? "").replace(/\s/g, "").replace(",", "."));
  return Number.isFinite(n) ? n : 0;
};
export const r2 = (v) => Math.round(v * 100) / 100;
export const fmtH = (v) => (v ? r2(v).toLocaleString("lt-LT", { maximumFractionDigits: 2 }) : "");

export const EMPTY_EMP = { name: "", position: "", workload: 1, hours: 8, days: [0, 1, 2, 3, 4], from: "", to: "" };

/** Diena pagal darbuotojo darbo savaitę (be rankinių pakeitimų). */
export function defaultDay(emp, day) {
  if ((emp.from && day.date < emp.from) || (emp.to && day.date > emp.to)) return { code: "-", h: 0 };
  if (day.holiday) return { code: "S", h: 0 };
  if (!(emp.days || []).includes(day.wd)) return { code: "P", h: 0 };
  const h = Math.max(num(emp.hours) - (day.pre ? 1 : 0), 0);     // prieš šventę - 1 val. trumpiau
  return { code: "FD", h };
}

/** Diena su rankiniais pakeitimais: {code, h, n (naktinės), o (viršvalandžiai), edited} */
export function cellOf(emp, day, over) {
  const o = over && over[day.d];
  return o ? { ...defaultDay(emp, day), n: 0, o: 0, ...o, edited: true } : { ...defaultDay(emp, day), n: 0, o: 0 };
}

/** Mėnesio norma (val.) pagal darbuotojo savaitę: be švenčių, prieššventinė diena - 1 val. trumpesnė. */
export function normHours(emp, days) {
  return r2(days.reduce((a, day) => {
    const def = defaultDay({ ...emp, from: "", to: "" }, day);
    if ((emp.from && day.date < emp.from) || (emp.to && day.date > emp.to)) return a;
    return a + (def.code === "FD" ? def.h : 0);
  }, 0));
}

export function totals(emp, days, over) {
  const t = { wd: 0, wh: 0, night: 0, ot: 0, rest: 0, norm: normHours(emp, days), abs: {} };
  let absH = 0;
  days.forEach((day) => {
    const c = cellOf(emp, day, over);
    const worked = CODES[c.code]?.worked;
    if (worked && c.h > 0) {
      t.wd += 1;
      t.wh += c.h;
      if (day.holiday || !(emp.days || []).includes(day.wd)) t.rest += c.h;
    }
    t.night += num(c.n);
    t.ot += num(c.o);
    if (!worked && !["P", "S", "-"].includes(c.code)) {
      t.abs[c.code] = (t.abs[c.code] || 0) + 1;
      const def = defaultDay(emp, day);
      if (def.code === "FD") absH += def.h;              // nebuvimo dienos valandos normoje
    }
  });
  t.wh = r2(t.wh); t.night = r2(t.night); t.ot = r2(t.ot); t.rest = r2(t.rest);
  t.normAdj = r2(t.norm - absH);                         // norma be atostogų, ligos ir kt. nebuvimų
  t.diff = r2(t.wh - t.normAdj);
  return t;
}
export const absText = (abs) => ABSENCE_ORDER.filter((c) => abs[c]).map((c) => `${c} ${abs[c]}`).join(", ");

/** Kas rodoma langelyje: valandos dirbtomis dienomis, kitaip - žymėjimas. */
export const cellText = (c) => (CODES[c.code]?.worked ? (c.code === "K" ? "K" : fmtH(c.h) || "0") : c.code);

// ---------- Excel (exceljs) ----------
const DATA_SHEET = "_duomenys";
const thin = { style: "thin", color: { argb: "FFB0B7C3" } };
const BORDER = { top: thin, left: thin, bottom: thin, right: thin };
const argb = (hex) => `FF${hex.replace("#", "").toUpperCase()}`;

async function loadExcel() {
  const mod = await import("exceljs");
  return mod.default || mod;
}

function download(blob, name) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = name;
  document.body.appendChild(a);
  a.click();
  setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 500);
}

export const fileBase = (y, m) => `tabelis_${y}_${pad(m)}`;

/** Tabelis į Excel: 2 eilutės darbuotojui (žymėjimai / valandos), sumos, žymėjimų paaiškinimai, paslėptas lapas atkūrimui. */
export async function exportExcel(state, y, m) {
  const ExcelJS = await loadExcel();
  const wb = new ExcelJS.Workbook();
  wb.creator = "DokSkenas";
  const ws = wb.addWorksheet("Tabelis", {
    pageSetup: { paperSize: 9, orientation: "landscape", fitToPage: true, fitToWidth: 1, fitToHeight: 0,
      margins: { left: 0.3, right: 0.3, top: 0.4, bottom: 0.4, header: 0.2, footer: 0.2 } },
    views: [{ state: "frozen", xSplit: 3, ySplit: 6 }],
  });
  const days = monthDays(y, m);
  const over = state.months?.[`${y}-${pad(m)}`] || {};
  const D0 = 5;                                   // pirmos dienos stulpelis (A Nr, B vardas, C pareigos, D etatas)
  const TOTS = [["Dirbta d.", "wd"], ["Dirbta val.", "wh"], ["Naktinės val.", "night"], ["Viršvalan- džiai", "ot"],
    ["Poilsio / šv. d. val.", "rest"], ["Norma val.", "norm"], ["Nebuvimai", "abs"]];
  const lastCol = D0 + days.length + TOTS.length - 1;

  ws.columns = [{ width: 4 }, { width: 24 }, { width: 18 }, { width: 6 },
    ...days.map(() => ({ width: 4.2 })), ...TOTS.map(([, k]) => ({ width: k === "abs" ? 16 : 8 }))];
  ws.mergeCells(1, 1, 1, lastCol);
  ws.getCell(1, 1).value = state.company || "";
  ws.getCell(1, 1).font = { bold: true, size: 11 };
  ws.mergeCells(2, 1, 2, lastCol);
  ws.getCell(2, 1).value = "DARBO LAIKO APSKAITOS ŽINIARAŠTIS";
  ws.getCell(2, 1).font = { bold: true, size: 13 };
  ws.getCell(2, 1).alignment = { horizontal: "center" };
  ws.mergeCells(3, 1, 3, lastCol);
  ws.getCell(3, 1).value = `${y} m. ${MONTHS_GEN[m - 1]} mėn.`;
  ws.getCell(3, 1).alignment = { horizontal: "center" };

  // antraštė: 5 eilutė - dienos numeris, 6 - savaitės diena
  const H1 = 5, H2 = 6;
  [["Nr.", 1], ["Vardas, pavardė", 2], ["Pareigos", 3], ["Etatas", 4]].forEach(([t, c]) => {
    ws.mergeCells(H1, c, H2, c);
    ws.getCell(H1, c).value = t;
  });
  days.forEach((day, i) => {
    ws.getCell(H1, D0 + i).value = day.d;
    ws.getCell(H2, D0 + i).value = WD[day.wd];
  });
  TOTS.forEach(([t], i) => {
    const c = D0 + days.length + i;
    ws.mergeCells(H1, c, H2, c);
    ws.getCell(H1, c).value = t.replace("- ", "");
  });
  for (let r = H1; r <= H2; r += 1) {
    for (let c = 1; c <= lastCol; c += 1) {
      const cell = ws.getCell(r, c);
      cell.font = { bold: true, size: 8 };
      cell.alignment = { horizontal: "center", vertical: "middle", wrapText: true };
      cell.border = BORDER;
      const day = days[c - D0];
      cell.fill = { type: "pattern", pattern: "solid",
        fgColor: { argb: day && (day.holiday || day.wd >= 5) ? (day.holiday ? "FFEDE4FF" : "FFFDE7E7") : "FFEEF1F6" } };
    }
  }
  ws.getRow(H1).height = 26;

  const used = new Set();
  let r = H2 + 1;
  state.employees.forEach((emp, idx) => {
    const t = totals(emp, days, over[emp.id]);
    [[1, idx + 1], [2, emp.name], [3, emp.position || ""], [4, num(emp.workload) || ""]].forEach(([c, v]) => {
      ws.mergeCells(r, c, r + 1, c);
      ws.getCell(r, c).value = v;
    });
    days.forEach((day, i) => {
      const c = cellOf(emp, day, over[emp.id]);
      used.add(c.code);
      const top = ws.getCell(r, D0 + i), bottom = ws.getCell(r + 1, D0 + i);
      top.value = c.code === "FD" ? "FD" : c.code;
      bottom.value = CODES[c.code]?.worked ? (c.h ? r2(c.h) : 0) : null;
      const info = CODES[c.code] || {};
      if (c.code !== "FD") {
        [top, bottom].forEach((x) => {
          x.fill = { type: "pattern", pattern: "solid", fgColor: { argb: argb(info.bg || "#FFFFFF") } };
          x.font = { size: 8, color: { argb: argb(info.col || "#101828") }, bold: x === top };
        });
      }
    });
    TOTS.forEach(([, k], i) => {
      const c = D0 + days.length + i;
      ws.mergeCells(r, c, r + 1, c);
      ws.getCell(r, c).value = k === "abs" ? absText(t.abs) : (t[k] || 0);
    });
    for (let rr = r; rr <= r + 1; rr += 1) {
      for (let c = 1; c <= lastCol; c += 1) {
        const cell = ws.getCell(rr, c);
        cell.border = BORDER;
        cell.alignment = { horizontal: c === 2 || c === 3 ? "left" : "center", vertical: "middle", wrapText: c === 3 || c === lastCol };
        if (!cell.font || !cell.font.color) cell.font = { size: 8, bold: c === 2 };
      }
    }
    r += 2;
  });

  // žymėjimų paaiškinimai ir parašai
  r += 1;
  ws.getCell(r, 2).value = "Sutartiniai žymėjimai:";
  ws.getCell(r, 2).font = { bold: true, size: 9 };
  Object.keys(CODES).filter((c) => used.has(c) || c === "FD").forEach((c) => {
    r += 1;
    ws.getCell(r, 2).value = `${c} – ${CODES[c].l}`;
    ws.getCell(r, 2).font = { size: 9 };
  });
  r += 2;
  ws.getCell(r, 2).value = "Žiniaraštį sudarė: ______________________________";
  ws.getCell(r + 2, 2).value = "Patvirtino: ______________________________";

  // paslėptas lapas - failą galima vėl atidaryti šiame įrankyje
  const data = wb.addWorksheet(DATA_SHEET, { state: "veryHidden" });
  const json = JSON.stringify({ v: 1, ...state });
  for (let i = 0; i * 30000 < json.length; i += 1) data.getCell(i + 1, 1).value = json.slice(i * 30000, (i + 1) * 30000);

  const buf = await wb.xlsx.writeBuffer();
  download(new Blob([buf], { type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" }), `${fileBase(y, m)}.xlsx`);
}

/** Darbuotojų importo šablonas. */
export async function downloadTemplate() {
  const ExcelJS = await loadExcel();
  const wb = new ExcelJS.Workbook();
  const ws = wb.addWorksheet("Darbuotojai");
  ws.columns = [
    { header: "Vardas, pavardė", width: 26 }, { header: "Pareigos", width: 22 }, { header: "Etatas", width: 9 },
    { header: "Val. per dieną", width: 14 }, { header: "Dirba nuo (MMMM-MM-DD)", width: 22 }, { header: "Dirba iki (MMMM-MM-DD)", width: 22 },
  ];
  ws.getRow(1).font = { bold: true };
  ws.addRow(["Jonas Jonaitis", "Vadybininkas", 1, 8, "", ""]);
  ws.addRow(["Ona Onaitė", "Buhalterė", 0.5, 4, "", ""]);
  const buf = await wb.xlsx.writeBuffer();
  download(new Blob([buf], { type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" }), "tabelis_darbuotoju_sablonas.xlsx");
}

const cellStr = (v) => {
  if (v == null) return "";
  if (v instanceof Date) return v.toISOString().slice(0, 10);
  if (typeof v === "object") return String(v.text ?? v.result ?? (v.richText ? v.richText.map((x) => x.text).join("") : ""));
  return String(v).trim();
};
const dateStr = (v) => {
  const s = cellStr(v);
  const m = s.match(/^(\d{4})[-.](\d{1,2})[-.](\d{1,2})/);
  return m ? iso(m[1], Number(m[2]), Number(m[3])) : "";
};

/**
 * Failo skaitymas: mūsų eksportuotas tabelis (atkuriamas viskas) arba darbuotojų sąrašas.
 * -> {kind: "state", state} | {kind: "employees", employees}
 */
export async function readExcel(file) {
  const ExcelJS = await loadExcel();
  const wb = new ExcelJS.Workbook();
  await wb.xlsx.load(await file.arrayBuffer());
  const data = wb.getWorksheet(DATA_SHEET);
  if (data) {
    let json = "";
    for (let i = 1; data.getCell(i, 1).value; i += 1) json += cellStr(data.getCell(i, 1).value);
    const st = JSON.parse(json);
    if (Array.isArray(st.employees)) return { kind: "state", state: { company: st.company || "", employees: st.employees, months: st.months || {} } };
  }
  const ws = wb.worksheets.find((w) => w.state === "visible") || wb.worksheets[0];
  if (!ws) throw new Error("Faile nėra lapų");
  let head = 0, col = {};
  for (let r = 1; r <= Math.min(ws.rowCount, 15) && !head; r += 1) {
    const row = ws.getRow(r);
    row.eachCell((cell, c) => {
      const t = cellStr(cell.value).toLowerCase();
      if (/vard|darbuotoj/.test(t) && !col.name) col.name = c;
      else if (/pareig/.test(t)) col.position = c;
      else if (/etat/.test(t)) col.workload = c;
      else if (/val/.test(t)) col.hours = c;
      else if (/nuo/.test(t)) col.from = c;
      else if (/iki/.test(t)) col.to = c;
    });
    if (col.name) head = r; else col = {};
  }
  if (!head) throw new Error("Nerastas stulpelis „Vardas, pavardė“ – naudokite šabloną");
  const employees = [];
  for (let r = head + 1; r <= ws.rowCount; r += 1) {
    const row = ws.getRow(r);
    const name = cellStr(row.getCell(col.name).value);
    if (!name) continue;
    const workload = col.workload ? num(cellStr(row.getCell(col.workload).value)) || 1 : 1;
    const hours = col.hours ? num(cellStr(row.getCell(col.hours).value)) : 0;
    employees.push({ ...EMPTY_EMP, id: newId(), name, position: col.position ? cellStr(row.getCell(col.position).value) : "",
      workload, hours: hours || r2(8 * workload), from: col.from ? dateStr(row.getCell(col.from).value) : "",
      to: col.to ? dateStr(row.getCell(col.to).value) : "" });
  }
  if (!employees.length) throw new Error("Faile nerasta darbuotojų");
  return { kind: "employees", employees };
}

// ---------- PDF (html2pdf.js) ----------
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

export function tabelisHtml(state, y, m) {
  const days = monthDays(y, m);
  const over = state.months?.[`${y}-${pad(m)}`] || {};
  const used = new Set();
  const dayBg = (day) => (day.holiday ? "#EDE4FF" : day.wd >= 5 ? "#FDE7E7" : "#EEF1F6");
  const head = `<tr><th rowspan="2">Nr.</th><th rowspan="2" class="nm">Vardas, pavardė<br><span>Pareigos</span></th><th rowspan="2">Etat.</th>${
    days.map((d) => `<th style="background:${dayBg(d)}">${d.d}</th>`).join("")}<th rowspan="2">Dirbta d.</th><th rowspan="2">Dirbta val.</th><th rowspan="2">Nakt.</th><th rowspan="2">Virš&shy;val.</th><th rowspan="2">Poils./ šv. d.</th><th rowspan="2">Norma</th><th rowspan="2" class="ab">Nebuvimai</th></tr><tr>${
    days.map((d) => `<th style="background:${dayBg(d)}">${WD[d.wd]}</th>`).join("")}</tr>`;
  const rows = state.employees.map((emp, i) => {
    const t = totals(emp, days, over[emp.id]);
    const cells = days.map((day) => cellOf(emp, day, over[emp.id]));
    cells.forEach((c) => used.add(c.code));
    const td = (c, top) => {
      const info = CODES[c.code] || {};
      const st = c.code === "FD" ? "" : ` style="background:${info.bg};color:${info.col}"`;
      return `<td${st}>${top ? (c.code === "FD" ? "" : esc(c.code)) : (info.worked ? fmtH(c.h) || "0" : "")}</td>`;
    };
    return `<tr class="t"><td rowspan="2">${i + 1}</td><td rowspan="2" class="nm"><b>${esc(emp.name)}</b><br><span>${esc(emp.position)}</span></td><td rowspan="2">${num(emp.workload) || ""}</td>${
      cells.map((c) => td(c, true)).join("")}<td rowspan="2">${t.wd}</td><td rowspan="2"><b>${fmtH(t.wh) || 0}</b></td><td rowspan="2">${fmtH(t.night)}</td><td rowspan="2">${fmtH(t.ot)}</td><td rowspan="2">${fmtH(t.rest)}</td><td rowspan="2">${fmtH(t.norm)}</td><td rowspan="2" class="ab">${esc(absText(t.abs))}</td></tr><tr>${
      cells.map((c) => td(c, false)).join("")}</tr>`;
  }).join("");
  const legend = Object.keys(CODES).filter((c) => used.has(c) || c === "FD").map((c) => `<span><b>${esc(c)}</b> – ${esc(CODES[c].l)}</span>`).join("");
  return `<div class="tb">
<style>
.tb{font-family:Arial,Helvetica,sans-serif;color:#101828;font-size:7.5px;width:281mm}
.tb .co{font-size:10px;font-weight:700}.tb h1{font-size:13px;text-align:center;margin:2px 0 0}.tb .mo{text-align:center;font-size:10px;margin-bottom:6px}
.tb table{border-collapse:collapse;width:100%;table-layout:fixed}.tb th,.tb td{border:.6px solid #98A2B3;text-align:center;padding:1.5px 0;height:11px}
.tb th{background:#EEF1F6;font-size:7px}.tb .nm{width:34mm;text-align:left;padding-left:3px}.tb .nm span{color:#667085;font-weight:400}
.tb .ab{width:20mm;font-size:6.5px}.tb tr.t td{border-top:1px solid #667085}.tb tr{page-break-inside:avoid}
.tb .lg{margin-top:8px;display:flex;flex-wrap:wrap;gap:3px 14px;font-size:8px}.tb .sg{margin-top:16px;display:flex;gap:60px;font-size:9px}
</style>
<div class="co">${esc(state.company)}</div><h1>DARBO LAIKO APSKAITOS ŽINIARAŠTIS</h1><div class="mo">${y} m. ${MONTHS_GEN[m - 1]} mėn.</div>
<table><thead>${head}</thead><tbody>${rows}</tbody></table>
<div class="lg">${legend}</div>
<div class="sg"><span>Žiniaraštį sudarė: ______________________</span><span>Patvirtino: ______________________</span></div>
</div>`;
}

export async function exportPdf(state, y, m) {
  const { default: html2pdf } = await import("html2pdf.js");
  const box = document.createElement("div");
  box.style.cssText = "position:fixed;left:-10000px;top:0;background:#fff;padding:0";
  box.innerHTML = tabelisHtml(state, y, m);
  document.body.appendChild(box);
  try {
    await html2pdf().set({
      margin: [8, 8, 8, 8], filename: `${fileBase(y, m)}.pdf`, image: { type: "jpeg", quality: 0.96 },
      html2canvas: { scale: 2, backgroundColor: "#FFFFFF" }, jsPDF: { unit: "mm", format: "a4", orientation: "landscape" },
      pagebreak: { mode: ["css", "legacy"], avoid: "tr" },
    }).from(box.firstElementChild).save();
  } finally {
    box.remove();
  }
}
