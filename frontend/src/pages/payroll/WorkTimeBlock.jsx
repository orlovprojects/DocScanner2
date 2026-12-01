// „Kaip dirba?“ – darbo laiko blokas: naujas darbuotojas ir „Keisti sąlygas“ kortelėje.
// Būsena (v): { work_regime, day_mode, days, week, weekly_hours, day_rules, full_time_hours, shortened }
//   Kas savaitę           -> work_regime "standard", day_mode "week"     (norma = dienų valandų suma)
//   Mėnesio dienomis      -> work_regime "standard", day_mode "monthly"  (norma = mėn. val. x 12 / 52)
//   Pamainomis (suminė)   -> work_regime "summed"                        (norma įvedama val./sav.)
import { Box, Button, Chip, Link, Stack, TextField, Typography } from "@mui/material";

import MonthDaysEditor, {
  EMPTY_RULES, cleanRules, isMonthly, periodNorm, rulesError, rulesLabel, rulesMonthHours, rulesWeekly,
} from "./MonthDaysEditor";

export { periodNorm };

export const DAYS = ["Pr", "An", "Tr", "Kt", "Pn", "Š", "S"];
export const STD_DAYS = [true, true, true, true, true, false, false];
const r2 = (x) => Math.round(x * 100) / 100;
export const fmtH = (x) => String(r2(Number(String(x ?? "").replace(",", ".")) || 0)).replace(".", ",");
export const etatas = (w) => (Math.abs(w - 1) < 0.0005 ? "visas etatas" : `${String(Math.round(w * 1000) / 1000).replace(".", ",")} etato`);

// savaitės valandos tolygiai pasirinktoms dienoms (likutis - paskutinei)
export function spread(total, days) {
  const idx = days.map((on, i) => (on ? i : -1)).filter((i) => i >= 0);
  const out = days.map(() => 0);
  if (!idx.length) return out;
  const each = r2(total / idx.length);
  idx.forEach((i) => { out[i] = each; });
  out[idx[idx.length - 1]] = r2(total - each * (idx.length - 1));
  return out;
}

export const sumWeek = (days, week) => r2(week.reduce((a, h, i) => a + (days[i] ? Number(h) || 0 : 0), 0));
export const isStdWeek = (days, week) => days.every((on, i) => on === STD_DAYS[i])
  && week.slice(0, 5).every((h) => Math.abs(Number(h) - Number(week[0])) < 0.01);
export const modeOf = (v) => (v.work_regime === "summed" ? "summed" : v.day_mode === "monthly" ? "monthly" : "week");
export const fullOf = (v) => Number(v.full_time_hours) || 40;

export function weeklyOf(v) {
  const m = modeOf(v);
  if (m === "week") return sumWeek(v.days, v.week);
  if (m === "monthly") return rulesWeekly(v.day_rules);
  return Number(String(v.weekly_hours ?? "").replace(",", ".")) || 0;
}

// trūkstami / klaidingi laukai (tekstai „Šiame žingsnyje trūksta: …“)
export function workTimeErrors(v) {
  const m = modeOf(v);
  const full = fullOf(v);
  const weekly = weeklyOf(v);
  const out = [];
  if (v.shortened && !(full >= 20 && full < 40)) out.push("sutrumpinta norma – nuo 20 iki 39 val.");
  if (m === "week") {
    const n = v.days.filter(Boolean).length;
    if (!n || weekly <= 0) out.push("darbo dienos ir valandos");
    if (n > 6) out.push("ne daugiau kaip 6 darbo dienos per savaitę");
    if (v.week.some((h, i) => v.days[i] && Number(h) > 12)) out.push("ne daugiau 12 val. per dieną");
  } else if (m === "monthly") {
    const e = rulesError(v.day_rules);
    if (e) out.push(`mėnesio darbo dienos (${e})`);
  } else if (!(weekly > 0)) out.push("valandos per savaitę");
  if (weekly > full) out.push(`daugiausia ${full} val./sav. vienoje sutartyje`);
  return out;
}

// -> ContractTerms laukai
export function toTerms(v) {
  const m = modeOf(v);
  const full = fullOf(v);
  const weekly = weeklyOf(v);
  return {
    work_regime: m === "summed" ? "summed" : "standard",
    workload: (weekly / full).toFixed(3),
    full_time_hours: full,
    week_hours: m === "week" && !isStdWeek(v.days, v.week) ? v.week.map((h, i) => (v.days[i] ? Number(h) || 0 : 0)) : null,
    day_rules: m === "monthly" ? cleanRules(v.day_rules) : null,
  };
}

// ContractTerms -> būsena (kortelės „Keisti sąlygas“)
export function fromTerms(t) {
  const full = Number(t?.full_time_hours) || 40;
  const weekly = r2(Number(t?.workload || 1) * full);
  const wh = t?.week_hours?.length === 7 ? t.week_hours.map(Number) : null;
  const days = wh ? wh.map((h) => h > 0) : STD_DAYS;
  return {
    work_regime: t?.work_regime === "summed" ? "summed" : "standard",
    day_mode: isMonthly(t?.day_rules) ? "monthly" : "week",
    days, week: wh || spread(weekly, STD_DAYS), weekly_hours: weekly,
    day_rules: t?.day_rules || null, full_time_hours: full, shortened: full !== 40,
  };
}

// ---------- dalys ----------
const MODES = [
  ["week", "Kas savaitę", "Tomis pačiomis dienomis, pvz. Pr–Pn po 8 val."],
  ["monthly", "Tam tikromis mėnesio dienomis", "Pvz. kiekvieno mėn. 1-ą pirmadienį"],
  ["summed", "Pamainomis pagal grafiką", "Suminė apskaita – grafikas kas mėnesį"],
];

function ModeCards({ mode, onMode }) {
  return (
    <Box sx={{ display: "grid", gridTemplateColumns: { xs: "1fr", sm: "repeat(3, minmax(0,1fr))" }, gap: 1 }}>
      {MODES.map(([v, t, d]) => {
        const on = mode === v;
        return (
          <Box key={v} onClick={() => onMode(v)} sx={{ p: 1.25, borderRadius: 2, cursor: "pointer", border: "1.5px solid",
            borderColor: on ? "#1570EF" : "#EAECF0", bgcolor: on ? "#F5F8FF" : "#FFFFFF", display: "flex", gap: 1 }}>
            <Box sx={{ width: 16, height: 16, mt: .2, flexShrink: 0, borderRadius: "50%", border: "2px solid",
              borderColor: on ? "#1570EF" : "#D0D5DD", display: "grid", placeItems: "center" }}>
              {on && <Box sx={{ width: 8, height: 8, borderRadius: "50%", bgcolor: "#1570EF" }} />}
            </Box>
            <Box>
              <Typography sx={{ fontSize: 13.5, fontWeight: 600, lineHeight: 1.3 }}>{t}</Typography>
              <Typography sx={{ fontSize: 12, color: "#667085", mt: .3 }}>{d}</Typography>
            </Box>
          </Box>
        );
      })}
    </Box>
  );
}

function WeekEditor({ v, set, full }) {
  const per = r2(full / 5);
  const templates = [
    [`Pr–Pn po ${fmtH(per)}`, STD_DAYS, per],
    [`Pr–Pn po ${fmtH(per / 2)}`, STD_DAYS, r2(per / 2)],
    ["Pr, Tr, Pn po 8", [true, false, true, false, true, false, false], 8],
    ["An–Š po 8", [false, true, true, true, true, true, false], 8],
  ].filter(([, d, h]) => d.filter(Boolean).length * h <= full);
  const apply = (days, week) => set({ days, week, weekly_hours: sumWeek(days, week) });
  const toggle = (i) => {
    const days = v.days.map((x, j) => (j === i ? !x : x));
    const used = v.week.filter((h, j) => v.days[j] && Number(h) > 0).map(Number);
    const def = used.length ? used[used.length - 1] : Math.min(8, per);
    apply(days, v.week.map((h, j) => (j === i ? (days[i] ? (Number(h) || def) : 0) : h)));
  };
  const hour = (i, val) => apply(v.days, v.week.map((h, j) => (j === i ? val : h)));
  const isTpl = (d, h) => d.every((x, i) => x === v.days[i]) && v.week.every((x, i) => !d[i] || Math.abs(Number(x) - h) < 0.01);
  return (
    <Box>
      <Stack direction="row" alignItems="center" justifyContent="space-between" gap={1} flexWrap="wrap" mb={1}>
        <Typography sx={{ fontSize: 13.5, fontWeight: 500 }}>Dienos ir valandos</Typography>
        <Stack direction="row" gap={.75} flexWrap="wrap">
          {templates.map(([l, d, h]) => (
            <Chip key={l} size="small" label={l} clickable onClick={() => apply(d, d.map((x) => (x ? h : 0)))}
              color={isTpl(d, h) ? "primary" : "default"} variant={isTpl(d, h) ? "filled" : "outlined"} />
          ))}
        </Stack>
      </Stack>
      <Box sx={{ display: "grid", gridTemplateColumns: "repeat(7, minmax(0, 1fr))", gap: 1, maxWidth: 520 }}>
        {DAYS.map((d, i) => (
          <Box key={d}>
            <Box onClick={() => toggle(i)} sx={{
              height: 34, borderRadius: 2, display: "grid", placeItems: "center", cursor: "pointer", userSelect: "none",
              fontSize: 13.5, fontWeight: 600, border: "1.5px solid", borderColor: v.days[i] ? "#1570EF" : "#EAECF0",
              bgcolor: v.days[i] ? "#1570EF" : "#FFFFFF", color: v.days[i] ? "#FFFFFF" : i > 4 ? "#98A2B3" : "#475467",
            }}>{d}</Box>
            <TextField size="small" fullWidth disabled={!v.days[i]} placeholder="–"
              value={v.days[i] ? String(v.week[i]).replace(".", ",") : ""} error={v.days[i] && Number(v.week[i]) > 12}
              onChange={(e) => hour(i, e.target.value.replace(",", ".").replace(/[^\d.]/g, ""))}
              inputProps={{ inputMode: "decimal", style: { textAlign: "center", padding: "6px 2px", fontSize: 13 } }}
              sx={{ mt: .75, bgcolor: "#FFFFFF" }} />
          </Box>
        ))}
      </Box>
      <Typography sx={{ fontSize: 12, color: "#667085", mt: .75 }}>
        Spauskite dieną – įjungti / išjungti, valandas per dieną keiskite langelyje. Savaitės norma – dienų suma.
      </Typography>
    </Box>
  );
}

function SummedEditor({ v, set, full, periodBox }) {
  const weekly = weeklyOf(v);
  const quick = [full, ...[30, 20, 10].filter((h) => h < full)];
  return (
    <Box>
      <Stack direction="row" gap={1.5} alignItems="center" flexWrap="wrap">
        <TextField size="small" label="Valandų per savaitę" value={String(v.weekly_hours ?? "").replace(".", ",")} sx={{ width: 170, bgcolor: "#FFFFFF" }}
          inputProps={{ inputMode: "decimal" }} error={weekly > full}
          onChange={(e) => set({ weekly_hours: e.target.value.replace(",", ".").replace(/[^\d.]/g, "") })} />
        <Stack direction="row" gap={.75}>
          {quick.map((h) => (
            <Chip key={h} label={h} clickable size="small" color={weekly === h ? "primary" : "default"}
              variant={weekly === h ? "filled" : "outlined"} onClick={() => set({ weekly_hours: h })} />
          ))}
        </Stack>
        {weekly > 0 && <Typography sx={{ fontSize: 13, color: "#667085" }}>= {etatas(weekly / full)}</Typography>}
      </Stack>
      {periodBox}
    </Box>
  );
}

function Plate({ v, onShort }) {
  const m = modeOf(v);
  const full = fullOf(v);
  const weekly = weeklyOf(v);
  const over = weekly > full;
  let big;
  let sub;
  if (m === "monthly") {
    big = isMonthly(v.day_rules) && !rulesError(v.day_rules) ? `${fmtH(rulesMonthHours(v.day_rules))} val. per mėnesį` : "Pasirinkite darbo dienas";
    sub = isMonthly(v.day_rules) && !rulesError(v.day_rules)
      ? `Sutartyje: ${rulesLabel(v.day_rules).replace("Kas mėnesį: ", "kas mėnesį ")} · ataskaitoms ≈ ${fmtH(weekly)} val./sav. · ${etatas(weekly / full)}`
      : "";
  } else if (m === "week") {
    big = weekly > 0 ? `${fmtH(weekly)} val./sav. · ${etatas(weekly / full)}` : "Pasirinkite darbo dienas";
    sub = weekly > 0 ? `≈ ${fmtH(weekly * 52 / 12)} val. per mėn. · tiek bus nurodyta sutartyje, DAS ir SDUP` : "";
  } else {
    big = weekly > 0 ? `${fmtH(weekly)} val./sav. · ${etatas(weekly / full)}` : "Įveskite valandas per savaitę";
    sub = "Norma per apskaitinį laikotarpį – pagal kalendorių (prieššventinės dienos 1 val. trumpesnės)";
  }
  return (
    <Box sx={{ px: 2, py: 1.5, borderRadius: 2.5, bgcolor: over ? "#FEF3F2" : "#1570EF", border: over ? "1px solid #FDA29B" : "none",
      display: "flex", alignItems: "center", gap: 2 }}>
      <Box sx={{ flex: 1, minWidth: 0 }}>
        <Typography sx={{ fontSize: 16, fontWeight: 600, color: over ? "#B42318" : "#FFFFFF" }}>{big}</Typography>
        {over ? (
          <Typography sx={{ fontSize: 12.5, color: "#B42318", mt: .25 }}>
            Vienoje sutartyje – daugiausia 1 etatas ({fmtH(full)} val./sav.). Papildomas darbas toje pačioje įmonėje įforminamas atskiru susitarimu.
          </Typography>
        ) : sub && <Typography sx={{ fontSize: 12.5, color: "rgba(255,255,255,.85)", mt: .25 }}>{sub}</Typography>}
      </Box>
      {!v.shortened && (
        <Link component="button" type="button" variant="caption" onClick={onShort}
          sx={{ flexShrink: 0, color: over ? undefined : "#FFFFFF", textDecorationColor: "rgba(255,255,255,.7)" }}>Sutrumpinta norma</Link>
      )}
    </Box>
  );
}

function ShortenedBox({ v, setFull }) {
  const full = fullOf(v);
  return (
    <Box sx={{ p: 1.5, borderRadius: 2, bgcolor: "#F8FAFC", border: "1px solid #EAECF0" }}>
      <Stack direction="row" gap={1.5} alignItems="center" flexWrap="wrap">
        <TextField size="small" label="Visas etatas, val./sav." value={v.full_time_hours} sx={{ width: 170, bgcolor: "#FFFFFF" }}
          inputProps={{ inputMode: "numeric" }} error={!(full >= 20 && full < 40)}
          onChange={(e) => setFull(e.target.value.replace(/[^\d]/g, ""))} />
        {[38, 36, 30, 24].map((h) => (
          <Chip key={h} size="small" label={h} clickable onClick={() => setFull(h)}
            color={full === h ? "primary" : "default"} variant={full === h ? "filled" : "outlined"} />
        ))}
        <Button size="small" onClick={() => setFull(40, false)} sx={{ textTransform: "none", ml: "auto" }}>Atšaukti</Button>
      </Stack>
      <Typography sx={{ fontSize: 12, color: "#667085", mt: 1 }}>
        Tik jei teisės aktai šiai pareigybei nustato trumpesnį visą darbo laiką (pvz. pedagogams – 36 val.).
        Tai ne nepilnas etatas – nepilnam etatui tiesiog sumažinkite valandas.
      </Typography>
    </Box>
  );
}

export default function WorkTimeBlock({ v, set, startDate, periodBox }) {
  const mode = modeOf(v);
  const full = fullOf(v);

  const setMode = (m) => {
    if (m === mode) return;
    const weekly = weeklyOf(v);
    if (m === "week") {
      const ok = sumWeek(v.days, v.week) > 0;
      const days = ok ? v.days : STD_DAYS;
      const week = ok ? v.week : spread(Math.min(weekly || full, full), STD_DAYS);
      set({ work_regime: "standard", day_mode: "week", days, week, weekly_hours: sumWeek(days, week) });
    } else if (m === "monthly") {
      const cfg = isMonthly(v.day_rules) ? v.day_rules : EMPTY_RULES;
      set({ work_regime: "standard", day_mode: "monthly", day_rules: cfg, weekly_hours: rulesWeekly(cfg) });
    } else {
      set({ work_regime: "summed", weekly_hours: r2(Math.min(weekly || full, full)) });
    }
  };

  // sutrumpinta norma: jei dirbo visu etatu - lieka visu etatu pagal naują normą
  const setFull = (h, shortened = true) => {
    const old = full;
    const nf = Number(h) || 0;
    const weekly = weeklyOf(v);
    const patch = { full_time_hours: h, shortened };
    if (nf > 0 && Math.abs(weekly - old) < 0.01) {
      if (mode === "week") {
        patch.week = spread(nf, v.days);
        patch.weekly_hours = nf;
      } else if (mode === "summed") patch.weekly_hours = nf;
    }
    set(patch);
  };

  return (
    <Stack gap={1.5}>
      <ModeCards mode={mode} onMode={setMode} />
      {mode === "monthly" ? (
        <MonthDaysEditor value={v.day_rules} onChange={(cfg) => set({ day_rules: cfg, weekly_hours: rulesWeekly(cfg) })}
          startDate={startDate} fullTimeHours={full} hideSummary />
      ) : (
        <Box sx={{ p: { xs: 1.5, sm: 2 }, borderRadius: 3, border: "1px solid #D1E0FF", bgcolor: "#F5F8FF" }}>
          {mode === "week" && <WeekEditor v={v} set={set} full={full} />}
          {mode === "summed" && <SummedEditor v={v} set={set} full={full} periodBox={periodBox} />}
        </Box>
      )}
      <Plate v={v} onShort={() => setFull(36)} />
      {v.shortened && <ShortenedBox v={v} setFull={setFull} />}
    </Stack>
  );
}
