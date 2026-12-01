// Darbas tam tikromis mėnesio dienomis (pvz. 1-ą pirmadienį 8 val.) - naujam darbuotojui, kortelei ir perėjimui.
// Saugoma ContractTerms.day_rules / PayrollMigrationEmployee.day_rules:
// { mode: "monthly", rules: [{ type: "weekday", nth: 1, weekday: 0, hours: 8, start: "08:00" } | { type: "monthday", day: 15 | "last", hours }],
//   on_conflict: "move" | "skip" | "work", weekends_off: true }
import { useEffect, useState } from "react";
import {
  Box, Button, Checkbox, Chip, Dialog, FormControlLabel, IconButton, MenuItem, Stack, TextField, ToggleButton, ToggleButtonGroup,
  Tooltip, Typography,
} from "@mui/material";
import AddIcon from "@mui/icons-material/Add";
import CloseIcon from "@mui/icons-material/Close";
import DeleteOutlineIcon from "@mui/icons-material/DeleteOutline";
import HelpOutlineIcon from "@mui/icons-material/HelpOutline";

import { MONTHS, payrollApi } from "../../api/payroll";

const MENU_PROPS = { disableScrollLock: true };
const WD = ["pirmadienis", "antradienis", "trečiadienis", "ketvirtadienis", "penktadienis", "šeštadienis", "sekmadienis"];
const WD_ACC = ["pirmadienį", "antradienį", "trečiadienį", "ketvirtadienį", "penktadienį", "šeštadienį", "sekmadienį"];
const NTH = [[1, "Pirmas"], [2, "Antras"], [3, "Trečias"], [4, "Ketvirtas"], [-1, "Paskutinis"]];
const NTH_ACC = { 1: "pirmą", 2: "antrą", 3: "trečią", 4: "ketvirtą", "-1": "paskutinį" };
const r2 = (x) => Math.round(x * 100) / 100;
const toNum = (v) => Number(String(v ?? "").replace(",", "."));
const fmt = (x) => String(r2(toNum(x) || 0)).replace(".", ",");

export const NEW_RULE = { type: "weekday", nth: 1, weekday: 0, hours: 8, start: "" };
export const EMPTY_RULES = { mode: "monthly", rules: [NEW_RULE], on_conflict: "move", weekends_off: true };

const TEMPLATES = [
  ["1-as pirmadienis", [NEW_RULE]],
  ["1-as ir 3-ias antradienis", [{ ...NEW_RULE, weekday: 1 }, { ...NEW_RULE, nth: 3, weekday: 1 }]],
  ["15 d.", [{ type: "monthday", day: 15, hours: 8, start: "" }]],
  ["Paskutinė diena", [{ type: "monthday", day: "last", hours: 8, start: "" }]],
];

const CONFLICT = [
  ["move", "Perkelti", "Į artimiausią darbo dieną (jei mėnuo baigiasi – į ankstesnę)"],
  ["skip", "Tą mėnesį nedirbti", "Norma tą mėnesį mažesnė"],
  ["work", "Dirbti", "Šventės dieną apmokama dvigubai (DK 144 str.)"],
];

const WEEKEND_TIP = "Jei pasirinkta mėnesio diena (data) pataikys į šeštadienį ar sekmadienį, ji bus laikoma ne darbo diena "
  + "ir pritaikyta taisyklė „Jei darbo diena sutampa su švente“ (perkelti / nedirbti / dirbti). Išjunkite, jei darbuotojas "
  + "savaitgaliais dirba įprastai – tada tokia diena bus įprasta darbo diena.";

const key = (r) => `${r.type}|${r.type === "weekday" ? `${r.nth}|${r.weekday}` : r.day}`;
export const isMonthly = (cfg) => !!cfg?.rules?.length;
export const rulesMonthHours = (cfg) => r2((cfg?.rules || []).reduce((a, r) => a + (toNum(r.hours) || 0), 0));
export const rulesWeekly = (cfg) => r2((rulesMonthHours(cfg) * 12) / 52);     // vidutinė savaitės norma

export function ruleLabel(r) {
  const what = r.type === "weekday" ? `${NTH_ACC[r.nth]} ${WD_ACC[r.weekday]}`
    : r.day === "last" ? "paskutinę mėnesio dieną" : `${r.day} d.`;
  return `${what} ${fmt(r.hours)} val.`;
}

export const rulesLabel = (cfg) => (isMonthly(cfg) ? `Kas mėnesį: ${cfg.rules.map(ruleLabel).join("; ")}` : "");

export function rulesError(cfg) {
  const rules = cfg?.rules || [];
  if (!rules.length) return "pridėkite bent vieną darbo dieną";
  const seen = new Set();
  for (let i = 0; i < rules.length; i += 1) {
    const r = rules[i];
    const h = toNum(r.hours);
    if (!(h >= 0.5 && h <= 12)) return `${i + 1}-os dienos valandos – nuo 0,5 iki 12`;
    if (r.start && !/^([01]\d|2[0-3]):[0-5]\d$/.test(r.start)) return `${i + 1}-os dienos pradžios laikas`;
    if (seen.has(key(r))) return `${i + 1}-a diena jau pridėta`;
    seen.add(key(r));
  }
  return "";
}

// siuntimui į backend: valandos - skaičiai
export const cleanRules = (cfg) => (isMonthly(cfg) ? {
  ...cfg, mode: "monthly", rules: cfg.rules.map((r) => ({ ...r, hours: toNum(r.hours), start: r.start || "" })),
} : null);

// ---------- LT darbo kalendorius (peržiūrai ir suminės normai) ----------
function easter(y) {
  const a = y % 19; const b = Math.floor(y / 100); const c = y % 100; const d = Math.floor(b / 4); const e = b % 4;
  const f = Math.floor((b + 8) / 25); const g = Math.floor((b - f + 1) / 3); const h = (19 * a + b - d - g + 15) % 30;
  const i = Math.floor(c / 4); const k = c % 4; const l = (32 + 2 * e + 2 * i - h - k) % 7; const m = Math.floor((a + 11 * h + 22 * l) / 451);
  const month = Math.floor((h + l - 7 * m + 114) / 31); const day = ((h + l - 7 * m + 114) % 31) + 1;
  return new Date(y, month - 1, day, 12);
}
const FIXED = ["01-01", "02-16", "03-11", "05-01", "06-24", "07-06", "08-15", "11-01", "11-02", "12-24", "12-25", "12-26"];
const mdKey = (d) => `${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const holidayCache = {};
export function isHoliday(d) {
  const y = d.getFullYear();
  if (!holidayCache[y]) {
    const e = easter(y);
    const em = new Date(e); em.setDate(e.getDate() + 1);
    holidayCache[y] = new Set([...FIXED, mdKey(e), mdKey(em)]);   // Motinos / Tėvo dienos - sekmadieniai
  }
  return holidayCache[y].has(mdKey(d));
}
const toDate = (x) => (x instanceof Date ? new Date(x.getFullYear(), x.getMonth(), x.getDate(), 12) : new Date(`${x}T12:00:00`));

// darbo laiko norma tarp datų (imtinai): Pr–Pn ne šventės x val./sav. / 5, prieššventinė - 1 val. trumpiau
export function periodNorm(start, end, weekly) {
  const d = toDate(start);
  const e = toDate(end);
  const per = Number(weekly) / 5;
  let total = 0;
  while (d <= e) {
    if (d.getDay() >= 1 && d.getDay() <= 5 && !isHoliday(d)) {
      const next = new Date(d); next.setDate(d.getDate() + 1);
      total += isHoliday(next) ? Math.max(per - 1, 0) : per;
    }
    d.setDate(d.getDate() + 1);
  }
  return r2(total);
}

// ---------- dalys ----------
function Tip({ title }) {
  return (
    <Tooltip arrow placement="top" enterTouchDelay={0}
      title={<Box sx={{ fontSize: 12.5, lineHeight: 1.5, p: .25, maxWidth: 320 }}>{title}</Box>}>
      <HelpOutlineIcon sx={{ fontSize: 16, color: "#98A2B3", ml: .5, verticalAlign: "-3px", cursor: "help", "&:hover": { color: "#475467" } }} />
    </Tooltip>
  );
}

// spalvotas blokas su numeriu: 1 - dienos (mėlynas), 2 - šventės (oranžinis), 3 - peržiūra (pilkas)
const TONES = {
  blue: { bg: "#F5F8FF", border: "#D1E0FF", dot: "#1570EF" },
  amber: { bg: "#FFFCF5", border: "#FEDF89", dot: "#F79009" },
  gray: { bg: "#F9FAFB", border: "#EAECF0", dot: "#667085" },
};
function Step({ n, tone, title, action, children }) {
  const t = TONES[tone];
  return (
    <Box sx={{ p: { xs: 1.5, sm: 2 }, borderRadius: 3, bgcolor: t.bg, border: `1px solid ${t.border}` }}>
      <Stack direction="row" alignItems="center" gap={1} flexWrap="wrap" mb={1.5}>
        <Box sx={{ width: 22, height: 22, borderRadius: "50%", bgcolor: t.dot, color: "#FFFFFF", fontSize: 12, fontWeight: 700,
          display: "grid", placeItems: "center", flexShrink: 0 }}>{n}</Box>
        <Typography component="div" sx={{ fontSize: 14, fontWeight: 600, color: "#101828" }}>{title}</Typography>
        {action && <Box sx={{ ml: "auto" }}>{action}</Box>}
      </Stack>
      {children}
    </Box>
  );
}

const Word = ({ children }) => <Typography sx={{ fontSize: 13.5, color: "#667085", flexShrink: 0 }}>{children}</Typography>;

function RuleRow({ r, i, disabled, onChange, onDelete, dup, canDelete }) {
  const set = (patch) => onChange(i, { ...r, ...patch });
  const sel = (w) => ({ select: true, size: "small", disabled, sx: { width: w, flexShrink: 0, bgcolor: "#FFFFFF" }, SelectProps: { MenuProps: MENU_PROPS } });
  return (
    <Stack direction="row" gap={1} alignItems="center" flexWrap="wrap"
      sx={{ p: 1.25, borderRadius: 2.5, border: "1px solid", borderColor: dup ? "#FDA29B" : "#D1E0FF", bgcolor: "#FFFFFF" }}>
      <Box sx={{ width: 22, height: 22, borderRadius: "50%", bgcolor: "#EFF8FF", color: "#1570EF", fontSize: 12, fontWeight: 600,
        display: "grid", placeItems: "center", flexShrink: 0 }}>{i + 1}</Box>
      <ToggleButtonGroup exclusive size="small" value={r.type} disabled={disabled}
        onChange={(_, v) => v && v !== r.type && set(v === "weekday" ? { type: "weekday", nth: 1, weekday: 0, day: undefined }
          : { type: "monthday", day: 1, nth: undefined, weekday: undefined })}
        sx={{ flexShrink: 0, "& .MuiToggleButton-root": { textTransform: "none", px: 1.25, py: .55, fontSize: 13 },
          "& .Mui-selected": { bgcolor: "#EFF8FF !important", color: "#1570EF !important", fontWeight: 600 } }}>
        <ToggleButton value="weekday">Savaitės diena</ToggleButton>
        <ToggleButton value="monthday">Data</ToggleButton>
      </ToggleButtonGroup>
      {r.type === "weekday" ? (
        <>
          <TextField {...sel(128)} value={r.nth} onChange={(e) => set({ nth: Number(e.target.value) })}>
            {NTH.map(([v, l]) => <MenuItem key={v} value={v}>{l}</MenuItem>)}
          </TextField>
          <TextField {...sel(150)} value={r.weekday} onChange={(e) => set({ weekday: Number(e.target.value) })}>
            {WD.map((l, v) => <MenuItem key={v} value={v}>{l}</MenuItem>)}
          </TextField>
        </>
      ) : (
        <TextField {...sel(286)} value={r.day}
          SelectProps={{ MenuProps: { ...MENU_PROPS, PaperProps: { sx: { maxHeight: 320 } } } }}
          onChange={(e) => set({ day: e.target.value === "last" ? "last" : Number(e.target.value) })}>
          {Array.from({ length: 31 }, (_, k) => k + 1).map((d) => <MenuItem key={d} value={d}>{d} d.</MenuItem>)}
          <MenuItem value="last">Paskutinė mėnesio diena</MenuItem>
        </TextField>
      )}
      <Word>po</Word>
      <TextField size="small" value={String(r.hours ?? "").replace(".", ",")} disabled={disabled} sx={{ width: 64, flexShrink: 0 }}
        inputProps={{ inputMode: "decimal", style: { textAlign: "center" } }} error={!(toNum(r.hours) >= 0.5 && toNum(r.hours) <= 12)}
        onChange={(e) => set({ hours: e.target.value.replace(/[^\d.,]/g, "") })} />
      <Word>val.</Word>
      {!disabled && canDelete && (
        <IconButton size="small" onClick={() => onDelete(i)} aria-label="Pašalinti" sx={{ ml: "auto", color: "#98A2B3" }}>
          <DeleteOutlineIcon fontSize="small" />
        </IconButton>
      )}
    </Stack>
  );
}

function ConflictCards({ value, disabled, onChange }) {
  return (
    <Box sx={{ display: "grid", gridTemplateColumns: { xs: "1fr", sm: "repeat(3, minmax(0,1fr))" }, gap: 1 }}>
      {CONFLICT.map(([v, t, d]) => {
        const on = value === v;
        return (
          <Box key={v} onClick={() => !disabled && onChange(v)} sx={{ p: 1.25, borderRadius: 2.5, cursor: disabled ? "default" : "pointer",
            border: "1.5px solid", borderColor: on ? "#F79009" : "#FEDF89", bgcolor: on ? "#FFFAEB" : "#FFFFFF", display: "flex", gap: 1 }}>
            <Box sx={{ width: 16, height: 16, mt: .2, flexShrink: 0, borderRadius: "50%", border: "2px solid",
              borderColor: on ? "#F79009" : "#D0D5DD", display: "grid", placeItems: "center" }}>
              {on && <Box sx={{ width: 8, height: 8, borderRadius: "50%", bgcolor: "#F79009" }} />}
            </Box>
            <Box>
              <Typography sx={{ fontSize: 13.5, fontWeight: 600, lineHeight: 1.3 }}>{t}</Typography>
              <Typography sx={{ fontSize: 12, color: "#667085", mt: .25 }}>{d}</Typography>
            </Box>
          </Box>
        );
      })}
    </Box>
  );
}

const CAL_WD = ["Pr", "An", "Tr", "Kt", "Pn", "Š", "S"];

function MiniMonth({ m }) {
  const work = Object.fromEntries(m.days.map((d) => [d.date, d]));
  const skipped = new Set(m.skipped.map((x) => x.date));
  const first = new Date(m.year, m.month - 1, 1, 12);
  const n = new Date(m.year, m.month, 0).getDate();
  const lead = (first.getDay() + 6) % 7;
  const cells = [...Array(lead).fill(null), ...Array.from({ length: n }, (_, k) => k + 1)];
  return (
    <Box sx={{ p: 1.25, borderRadius: 2.5, bgcolor: "#FFFFFF", border: "1px solid #EAECF0" }}>
      <Stack direction="row" justifyContent="space-between" mb={.75}>
        <Typography sx={{ fontSize: 13, fontWeight: 600 }}>{MONTHS[m.month - 1]} {m.year}</Typography>
        <Typography sx={{ fontSize: 12.5, color: "#475467" }}>{fmt(m.hours)} val.</Typography>
      </Stack>
      <Box sx={{ display: "grid", gridTemplateColumns: "repeat(7, 1fr)", gap: "2px", textAlign: "center" }}>
        {CAL_WD.map((w) => <Typography key={w} sx={{ fontSize: 10, color: "#98A2B3" }}>{w}</Typography>)}
        {cells.map((day, k) => {
          if (!day) return <span key={`e${k}`} />;
          const iso = `${m.year}-${String(m.month).padStart(2, "0")}-${String(day).padStart(2, "0")}`;
          const date = new Date(m.year, m.month - 1, day, 12);
          const w = work[iso];
          const moved = w && /perkelta|sutapo/.test(w.note || "");
          const hol = isHoliday(date);
          const weekend = date.getDay() === 0 || date.getDay() === 6;
          const title = w ? `${fmt(w.hours)} val.${w.note ? ` – ${w.note}` : ""}` : skipped.has(iso) ? "Tą mėnesį nedirbama" : hol ? "Šventė" : "";
          return (
            <Tooltip key={iso} title={title} arrow disableInteractive>
              <Box sx={{ fontSize: 11.5, py: "3px", borderRadius: 1.5, fontWeight: w ? 700 : 400,
                bgcolor: w ? (moved ? "#F79009" : "#1570EF") : "transparent",
                color: w ? "#FFFFFF" : hol ? "#D92D20" : skipped.has(iso) ? "#98A2B3" : weekend ? "#C0C5CF" : "#344054",
                textDecoration: !w && (hol || skipped.has(iso)) ? (skipped.has(iso) ? "line-through" : "underline") : "none" }}>
                {day}
              </Box>
            </Tooltip>
          );
        })}
      </Box>
    </Box>
  );
}

function Preview({ cfg, startDate, fullTimeHours }) {
  const [p, setP] = useState(null);
  const body = JSON.stringify(cleanRules(cfg));
  useEffect(() => {
    if (rulesError(cfg)) { setP(null); return undefined; }
    const t = setTimeout(() => {
      payrollApi.dayRulesPreview({ day_rules: JSON.parse(body), from: startDate, full_time_hours: fullTimeHours, months: 3 })
        .then(setP).catch(() => setP(null));
    }, 300);
    return () => clearTimeout(t);
  }, [body, startDate, fullTimeHours]); // eslint-disable-line react-hooks/exhaustive-deps
  if (rulesError(cfg)) return <Typography sx={{ fontSize: 12.5, color: "#B42318" }}>Patikrinkite: {rulesError(cfg)}</Typography>;
  if (!p) return <Typography sx={{ fontSize: 12.5, color: "#98A2B3" }}>Skaičiuojama…</Typography>;
  if (p.error) return <Typography sx={{ fontSize: 12.5, color: "#B42318" }}>{p.error}</Typography>;
  const notes = p.months.flatMap((m) => [
    ...m.days.filter((d) => d.note).map((d) => `${d.date.slice(5)}: ${d.note}`),
    ...m.skipped.map((s) => s.note),
  ]);
  return (
    <>
      <Box sx={{ display: "grid", gridTemplateColumns: { xs: "1fr", sm: "repeat(3, minmax(0,1fr))" }, gap: 1.25 }}>
        {p.months.map((m) => <MiniMonth key={`${m.year}-${m.month}`} m={m} />)}
      </Box>
      {notes.length > 0 && (
        <Box sx={{ mt: 1 }}>
          {notes.map((x) => <Typography key={x} sx={{ fontSize: 12, color: "#B54708", lineHeight: 1.5 }}>{x}</Typography>)}
        </Box>
      )}
      <Stack direction="row" gap={2} mt={1} flexWrap="wrap">
        {[["#1570EF", "darbo diena"], ["#F79009", "perkelta"]].map(([c, l]) => (
          <Stack key={l} direction="row" gap={.6} alignItems="center">
            <Box sx={{ width: 10, height: 10, borderRadius: .75, bgcolor: c }} />
            <Typography sx={{ fontSize: 11.5, color: "#475467" }}>{l}</Typography>
          </Stack>
        ))}
        <Typography sx={{ fontSize: 11.5, color: "#D92D20", textDecoration: "underline" }}>šventė</Typography>
      </Stack>
    </>
  );
}

export default function MonthDaysEditor({ value, onChange, startDate, fullTimeHours = 40, disabled = false, hideSummary = false }) {
  const cfg = isMonthly(value) ? value : EMPTY_RULES;
  const set = (patch) => onChange({ ...cfg, mode: "monthly", ...patch });
  const setRule = (i, r) => set({ rules: cfg.rules.map((x, j) => (j === i ? r : x)) });
  const keys = cfg.rules.map(key);
  const hasDate = cfg.rules.some((r) => r.type === "monthday");
  const weekendsOff = hasDate && cfg.weekends_off !== false;
  const err = rulesError(cfg);
  return (
    <Stack gap={1.5}>
      <Step n={1} tone="blue" title="Kuriomis dienomis dirba"
        action={!disabled && (
          <Stack direction="row" gap={.75} flexWrap="wrap">
            {TEMPLATES.map(([l, rules]) => (
              <Chip key={l} size="small" label={l} clickable variant="outlined" sx={{ bgcolor: "#FFFFFF" }} onClick={() => set({ rules })} />
            ))}
          </Stack>
        )}>
        <Stack gap={1}>
          {cfg.rules.map((r, i) => (
            <RuleRow key={i} r={r} i={i} disabled={disabled} dup={keys.indexOf(keys[i]) !== i} canDelete={cfg.rules.length > 1}
              onChange={setRule} onDelete={(k) => set({ rules: cfg.rules.filter((_, j) => j !== k) })} />
          ))}
        </Stack>
        {!disabled && cfg.rules.length < 20 && (
          <Button size="small" startIcon={<AddIcon />} onClick={() => set({ rules: [...cfg.rules, { ...NEW_RULE, nth: Math.min(cfg.rules.length + 1, 4) }] })}
            sx={{ mt: 1.25, textTransform: "none", fontWeight: 500, borderRadius: 2.5, border: "1.5px dashed #84ADFF", bgcolor: "#FFFFFF", px: 1.75 }}>
            Pridėti dar vieną dieną
          </Button>
        )}
        {cfg.rules.some((r) => r.type === "monthday" && Number(r.day) > 28) && (
          <Typography sx={{ fontSize: 12, color: "#667085", mt: 1 }}>
            Jei mėnesyje nurodytos datos nėra (pvz. 30 d. vasarį) – dirbama paskutinę mėnesio dieną.
          </Typography>
        )}
      </Step>

      <Step n={2} tone="amber" title={weekendsOff ? "Jei ta diena – šventė ar savaitgalis" : "Jei ta diena – šventė"}>
        <ConflictCards value={cfg.on_conflict || "move"} disabled={disabled} onChange={(v) => set({ on_conflict: v })} />
        {hasDate && (
          <FormControlLabel sx={{ mt: 1 }} disabled={disabled}
            control={<Checkbox size="small" checked={cfg.weekends_off !== false} onChange={(e) => set({ weekends_off: e.target.checked })}
              sx={{ "&.Mui-checked": { color: "#F79009" } }} />}
            label={<Typography component="span" sx={{ fontSize: 13.5 }}>Savaitgaliais nedirba<Tip title={WEEKEND_TIP} /></Typography>} />
        )}
        <Typography sx={{ fontSize: 12.5, color: "#667085", mt: hasDate ? 0 : 1 }}>
          Prieššventinę dieną darbo laikas 1 val. trumpesnis (DK 112 str.).
        </Typography>
      </Step>

      <Step n={3} tone="gray" title="Peržiūra – artimiausi mėnesiai">
        <Preview cfg={cfg} startDate={startDate} fullTimeHours={fullTimeHours} />
      </Step>

      {!hideSummary && !err && (
        <Typography sx={{ fontSize: 13, color: "#344054" }}>
          <b>{fmt(rulesMonthHours(cfg))} val. per mėnesį</b> ≈ {fmt(rulesWeekly(cfg))} val. per savaitę (ataskaitoms, DAS ir SDUP)
        </Typography>
      )}
    </Stack>
  );
}

// Kortelei ir perėjimui: tas pats redaktorius dialoge
export function MonthDaysDialog({ open, value, startDate, fullTimeHours, onClose, onSave }) {
  const [cfg, setCfg] = useState(value);
  useEffect(() => { if (open) setCfg(isMonthly(value) ? value : EMPTY_RULES); }, [open, value]);
  if (!open) return null;
  return (
    <Dialog open onClose={onClose} fullWidth maxWidth="md" disableScrollLock PaperProps={{ sx: { borderRadius: 3 } }}>
      <Stack direction="row" alignItems="center" sx={{ px: 3, py: 1.75, borderBottom: "1px solid #EAECF0" }}>
        <Box sx={{ flex: 1 }}>
          <Typography sx={{ fontSize: 17, fontWeight: 600 }}>Darbas tam tikromis mėnesio dienomis</Typography>
          <Typography sx={{ fontSize: 12.5, color: "#667085" }}>Pvz. kiekvieno mėnesio pirmą pirmadienį 8 val.</Typography>
        </Box>
        <IconButton onClick={onClose} aria-label="Uždaryti"><CloseIcon /></IconButton>
      </Stack>
      <Box sx={{ px: 3, py: 2.25, bgcolor: "#F8FAFC", maxHeight: "70vh", overflowY: "auto" }}>
        <MonthDaysEditor value={cfg} onChange={setCfg} startDate={startDate} fullTimeHours={fullTimeHours} />
      </Box>
      <Stack direction="row" justifyContent="flex-end" gap={1} sx={{ px: 3, py: 1.5, borderTop: "1px solid #EAECF0" }}>
        <Button onClick={onClose} sx={{ textTransform: "none" }}>Atšaukti</Button>
        <Button variant="contained" disableElevation disabled={!!rulesError(cfg)} onClick={() => onSave(cleanRules(cfg))}
          sx={{ textTransform: "none", fontWeight: 600 }}>Išsaugoti</Button>
      </Stack>
    </Dialog>
  );
}
