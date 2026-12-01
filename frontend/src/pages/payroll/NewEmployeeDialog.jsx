import { useEffect, useState } from "react";
import {
  Alert, Autocomplete, Box, Button, Checkbox, Chip, Collapse, Dialog, Divider, FormControl, FormControlLabel, IconButton,
  InputAdornment, InputLabel, Link, MenuItem, Select, Stack, Switch, TextField, ToggleButton, ToggleButtonGroup, Typography,
} from "@mui/material";
import CloseIcon from "@mui/icons-material/Close";
import CheckIcon from "@mui/icons-material/Check";
import MarkEmailReadOutlinedIcon from "@mui/icons-material/MarkEmailReadOutlined";
import EditNoteOutlinedIcon from "@mui/icons-material/EditNoteOutlined";
import DescriptionOutlinedIcon from "@mui/icons-material/DescriptionOutlined";
import AccountBalanceOutlinedIcon from "@mui/icons-material/AccountBalanceOutlined";
import PersonAddAltOutlinedIcon from "@mui/icons-material/PersonAddAltOutlined";
import BeachAccessOutlinedIcon from "@mui/icons-material/BeachAccessOutlined";
import { MuiTelInput } from "mui-tel-input";

import LtDatePicker from "../../components/LtDatePicker"; // ⚠ pataisyk kelią, jei komponentas kitur
import { CONTRACT_TYPES, NPD_MODES, apiError, money, payrollApi } from "../../api/payroll";
import { estimateNet } from "./payrollEstimate";
import { parsePersonalCode } from "./personalCode";
import { anchorLabel, cap, iso, norm, periodsFrom } from "./SuminePeriodSection";
import { rulesLabel, rulesMonthHours } from "./MonthDaysEditor";
import WorkTimeBlock, { STD_DAYS, modeOf, periodNorm, toTerms, workTimeErrors } from "./WorkTimeBlock";

const MENU_PROPS = { disableScrollLock: true };
const today = () => new Date().toISOString().slice(0, 10);
const DAYS = ["Pr", "An", "Tr", "Kt", "Pn", "Š", "S"];
const fmtH = (x) => String(Math.round((Number(x) || 0) * 100) / 100).replace(".", ",");

// „Pr–Pn po 8 val.“, „An–Š po 8 val.“, „Pr, Tr, Pn · skirtingai“
function weekLabel(days, week) {
  const runs = [];
  days.forEach((on, i) => {
    if (!on) return;
    const last = runs[runs.length - 1];
    if (last && last[1] === i - 1) last[1] = i; else runs.push([i, i]);
  });
  if (!runs.length) return "–";
  const names = runs.map(([a, b]) => (a === b ? DAYS[a] : b - a === 1 ? `${DAYS[a]}, ${DAYS[b]}` : `${DAYS[a]}–${DAYS[b]}`)).join(", ");
  const hrs = week.filter((_, i) => days[i]).map(Number);
  return hrs.every((h) => Math.abs(h - hrs[0]) < 0.01) ? `${names} po ${fmtH(hrs[0])} val.` : `${names} · skirtingai`;
}

function SummedPeriodBox({ startDate, months, anchor, custom, weekly, onCustom, onReset, onMonths, onAnchor }) {
  const start = startDate ? new Date(`${startDate}T12:00:00`) : new Date();
  const [p1, p2] = periodsFrom(start, months, anchor, 1);
  const from = startDate && startDate > iso(p1.start) ? startDate : iso(p1.start);
  return (
    <Box sx={{ mt: 1.5, p: 1.5, borderRadius: 2, bgcolor: "#F8FAFC", border: "1px solid #EAECF0" }}>
      <Stack direction="row" alignItems="center" gap={1.5} flexWrap="wrap">
        <Typography sx={{ fontSize: 13.5, fontWeight: 500, color: "#101828" }}>Apskaitinis laikotarpis</Typography>
        {custom ? (
          <>
            <TextField select size="small" value={months} sx={{ width: 120, bgcolor: "#FFFFFF" }}
              onChange={(e) => onMonths(Number(e.target.value))} SelectProps={{ MenuProps: MENU_PROPS }}>
              {[1, 2, 3].map((m) => <MenuItem key={m} value={m}>{m} mėn.</MenuItem>)}
            </TextField>
            {months > 1 && (
              <TextField select size="small" value={anchor} sx={{ flex: 1, minWidth: 220, bgcolor: "#FFFFFF" }}
                onChange={(e) => onAnchor(Number(e.target.value))}
                SelectProps={{ MenuProps: MENU_PROPS, renderValue: (v) => cap(anchorLabel(months, v, true)) }}>
                {Array.from({ length: months }, (_, i) => i + 1).map((a) => (
                  <MenuItem key={a} value={a}>{cap(anchorLabel(months, a))}</MenuItem>
                ))}
              </TextField>
            )}
            <Link component="button" type="button" variant="body2" onClick={onReset} sx={{ ml: "auto" }}>Kaip įmonėje</Link>
          </>
        ) : (
          <>
            <Typography sx={{ fontSize: 13.5, color: "#475467" }}>
              <b style={{ fontWeight: 600, color: "#101828" }}>{months} mėn.</b> · pagal įmonės nustatymus
            </Typography>
            <Link component="button" type="button" variant="body2" onClick={onCustom} sx={{ ml: "auto" }}>Keisti</Link>
          </>
        )}
      </Stack>
      <Typography sx={{ fontSize: 12.5, color: "#667085", mt: .75 }}>
        Pirmasis: {from} – {iso(p1.end)}{weekly > 0 ? ` (norma ${fmtH(periodNorm(from, iso(p1.end), weekly))} val.)` : ""},
        {" "}kitas: {iso(p2.start)} – {iso(p2.end)}{weekly > 0 ? ` (norma ${fmtH(periodNorm(iso(p2.start), iso(p2.end), weekly))} val.)` : ""}
      </Typography>
    </Box>
  );
}

const LONG_PROBATION_FROM = "2026-11-01";   // DK 36 str. 2 d. (įst. XV-1058): iki 6 mėn., kai alga >= 2 VDU
const CARD_SX = { border: "1px solid #EAECF0", borderRadius: 2.5, p: 2.25, bgcolor: "#FFFFFF" };
const BTN_SX = { textTransform: "none", fontWeight: 600, borderRadius: 2, boxShadow: "none", "&:hover": { boxShadow: "none" } };

const EMPTY = {
  first_name: "", last_name: "", personal_code: "", is_foreigner: false, birth_date: "", gender: "",
  email: "", phone: "+370",
  position_id: null, position_name: "", lpk_code: "", lpk_title: "", custom_title: "",
  start_date: today(), sodra_contract_type: "01", sodra_contract_subtype: "", end_date: "", probation_months: "0",
  work_regime: "standard", days: STD_DAYS, week: [8, 8, 8, 8, 8, 0, 0], day_mode: "week", day_rules: null,
  period_custom: false, period_months: 3, period_anchor: 1,
  pay_form: "monthly", base_amount: "", weekly_hours: 40, full_time_hours: 40, shortened: false,
  extended_leave_days: "", extra_leave_days: "", ext_on: false, extra_on: false,
  fill_mode: "invite",
  iban: "", address: "", npd_mode: "standard", pension_accumulation: false, single_parent: false,
  grindys_exempt_reason: "",
};

// 1-SD - ne vėliau kaip prieš 1 darbo dieną iki darbo pradžios (savaitgaliai praleidžiami; šventes tikrina Sodros forma)
// numatyta darbo pradžia - artimiausia data, kai 1-SD dar spėjama pateikti laiku:
// 1-SD pateikiama artimiausią darbo dieną (šiandien arba, jei savaitgalis, pirmadienį), darbas - nuo kitos darbo dienos
function nextWorkday() {
  const d = new Date();
  d.setHours(12);
  while (d.getDay() === 0 || d.getDay() === 6) d.setDate(d.getDate() + 1);      // 1-SD pateikimo diena
  do { d.setDate(d.getDate() + 1); } while (d.getDay() === 0 || d.getDay() === 6);
  return d.toISOString().slice(0, 10);
}

function prevWorkday(iso) {
  if (!iso) return "";
  const d = new Date(`${iso}T12:00:00`);
  do { d.setDate(d.getDate() - 1); } while (d.getDay() === 0 || d.getDay() === 6);
  return d.toISOString().slice(0, 10);
}

function Section({ title, desc, children, sx }) {
  return (
    <Box sx={{ ...CARD_SX, ...sx }}>
      <Typography sx={{ fontSize: 14.5, fontWeight: 600, color: "#101828" }}>{title}</Typography>
      {desc && <Typography sx={{ fontSize: 12.5, color: "#667085", mt: .2 }}>{desc}</Typography>}
      <Stack gap={2} mt={1.75}>{children}</Stack>
    </Box>
  );
}

// ---------- Pareigos: įmonės pareigos + LPK paieška ----------
export function PositionPicker({ c, set }) {
  const [input, setInput] = useState("");
  const [opts, setOpts] = useState({ positions: [], lpk: [] });
  const [custom, setCustom] = useState(false);

  useEffect(() => {
    const t = setTimeout(() => payrollApi.searchPositions(input).then(setOpts).catch(() => {}), 200);
    return () => clearTimeout(t);
  }, [input]);

  const options = [
    ...opts.positions.map((p) => ({ kind: "pos", key: `p${p.id}`, label: p.name, sub: p.lpk_code ? `LPK ${p.lpk_code}` : "", p })),
    ...opts.lpk.map((l) => ({ kind: "lpk", key: `l${l.code}`, label: l.title, sub: `${l.name} · ${l.code}`, l })),
  ];
  const value = c.position_id
    ? { kind: "pos", key: `p${c.position_id}`, label: c.position_name, sub: "" }
    : c.lpk_code ? { kind: "lpk", key: `l${c.lpk_code}`, label: c.lpk_title, sub: "" } : null;
  const sameCode = c.lpk_code && !c.position_id ? opts.positions.filter((p) => p.lpk_code === c.lpk_code) : [];

  const pick = (o) => {
    if (!o) return set({ position_id: null, position_name: "", lpk_code: "", lpk_title: "", custom_title: "" });
    if (o.kind === "pos") return set({ position_id: o.p.id, position_name: o.p.name, lpk_code: o.p.lpk_code, lpk_title: "", custom_title: "" });
    set({ position_id: null, position_name: "", lpk_code: o.l.code, lpk_title: o.l.title, custom_title: "" });
  };

  return (
    <Box>
      <Autocomplete
        fullWidth options={options} value={value} filterOptions={(x) => x}
        groupBy={(o) => (o.kind === "pos" ? "Jūsų įmonės pareigos" : "Profesijų klasifikatorius")}
        getOptionLabel={(o) => o.label || ""} isOptionEqualToValue={(a, b) => a.key === b.key}
        onInputChange={(_, v, reason) => reason === "input" && setInput(v)}
        onChange={(_, o) => { pick(o); setCustom(false); }}
        noOptionsText={input.length < 2 ? "Įveskite bent 2 raides" : "Nerasta"}
        renderOption={(props, o) => (
          <li {...props} key={o.key}>
            <Box>
              <Typography fontSize={14}>{o.label}</Typography>
              {o.sub && <Typography variant="caption" color="text.secondary">{o.sub}</Typography>}
            </Box>
          </li>
        )}
        renderInput={(params) => <TextField {...params} label="Pareigos" required placeholder="Pradėkite rašyti, pvz. buhalt" />}
      />
      {sameCode.length > 0 && (
        <Alert severity="info" sx={{ mt: 1 }}
          action={<Button color="inherit" size="small" onClick={() => pick({ kind: "pos", p: sameCode[0] })}>Naudoti</Button>}>
          Įmonėje jau yra „{sameCode[0].name}“ su šiuo kodu. Ar tai ta pati pareigybė?
        </Alert>
      )}
      {c.lpk_code && !c.position_id && (
        custom ? (
          <TextField size="small" fullWidth sx={{ mt: 1 }} label="Pavadinimas sutartyje" value={c.custom_title}
            onChange={(e) => set({ custom_title: e.target.value })}
            helperText={`Profesija pagal klasifikatorių: ${c.lpk_title} (${c.lpk_code})`} autoFocus />
        ) : (
          <Button size="small" sx={{ mt: 0.5, px: 0, textTransform: "none" }} onClick={() => setCustom(true)}>+ Kitas pavadinimas sutartyje</Button>
        )
      )}
    </Box>
  );
}

// ---------- Kasmetinės atostogos: formulė + automatiškai pagal įstatymą + „jei taikoma“ ----------
function LeaveTile({ days, label, total }) {
  return (
    <Box sx={{ flex: 1, minWidth: 120, px: 1.75, py: 1.25, bgcolor: total ? "#1570EF" : "#F5F8FF" }}>
      <Typography sx={{ fontSize: 20, fontWeight: 700, color: total ? "#FFFFFF" : "#101828", lineHeight: 1.2 }}>{days}</Typography>
      <Typography sx={{ fontSize: 12, color: total ? "#DCEBFF" : "#475467", mt: .25 }}>{label}</Typography>
    </Box>
  );
}

function LeaveOption({ on, onToggle, title, desc, children }) {
  return (
    <Stack direction="row" gap={1.5} sx={{ py: 1.5, "& + &": { borderTop: "1px solid #F2F4F7" } }}>
      <Switch size="small" checked={on} onChange={(e) => onToggle(e.target.checked)} sx={{ mt: -.25 }} />
      <Box sx={{ flex: 1 }}>
        <Typography sx={{ fontSize: 13.5, fontWeight: 600 }}>{title}</Typography>
        <Typography sx={{ fontSize: 12.5, color: "#667085", mt: .25 }}>{desc}</Typography>
        {on && <Stack direction="row" gap={1} alignItems="center" flexWrap="wrap" mt={1.25}>{children}</Stack>}
      </Box>
    </Stack>
  );
}

function LeaveSection({ leave, f, set, baseDays }) {
  const parts = leave?.parts || [];
  const has25 = parts.some((p) => String(p.reason).startsWith("pailgintos:"));
  const ext = Number(f.extended_leave_days) || 0;
  const extra = Number(f.extra_leave_days) || 0;
  const autoRows = [
    [true, `${baseDays} d. d. – dirba ${baseDays === 24 ? 6 : 5} d. per savaitę`, ""],
    [has25, "25 d. d. – iki 18 m., vienas augina vaiką iki 14 m., nustatytas dalyvumo lygis", has25 ? "" : "netaikoma"],
    [false, "Ilgas stažas įmonėje: nuo 10 m. – 3 d. d., +1 d. d. už kiekvienus kitus 5 m.", "pridės automatiškai"],
  ];
  const chip = (v, cur, onClick, label) => (
    <Chip key={v} size="small" label={label} clickable onClick={onClick}
      color={cur === v ? "primary" : "default"} variant={cur === v ? "filled" : "outlined"} />
  );
  return (
    <Section title="Kasmetinės atostogos" desc="Kiek darbo dienų atostogų per metus">
      <Box sx={{ display: "flex", flexWrap: "wrap", border: "1px solid #D1E0FF", borderRadius: 2.5, overflow: "hidden" }}>
        {parts.length ? parts.map((p, i) => (
          <Box key={i} sx={{ display: "contents" }}>
            {i > 0 && <Box sx={{ width: 28, display: "grid", placeItems: "center", bgcolor: "#F5F8FF", color: "#667085", fontWeight: 700 }}>+</Box>}
            <LeaveTile days={p.days} label={p.reason} />
          </Box>
        )) : <LeaveTile days="…" label="Skaičiuojama" />}
        <LeaveTile total days={leave ? `${leave.total} d. d.` : "–"} label="iš viso per metus" />
      </Box>

      <Box>
        <Typography sx={{ fontSize: 12, fontWeight: 700, color: "#667085", letterSpacing: .4, mb: .5 }}>AUTOMATIŠKAI PAGAL ĮSTATYMĄ</Typography>
        {autoRows.map(([ok, text, tag]) => (
          <Stack key={text} direction="row" gap={1} alignItems="center" sx={{ py: .4 }}>
            <Typography sx={{ fontSize: 13, fontWeight: 700, color: ok ? "#12B76A" : "#98A2B3", width: 14 }}>{ok ? "✓" : "–"}</Typography>
            <Typography sx={{ fontSize: 13, color: ok ? "#344054" : "#98A2B3" }}>{text}</Typography>
            {tag && <Chip size="small" label={tag} sx={{ height: 20, fontSize: 11, bgcolor: "#F2F4F7", color: "#667085" }} />}
          </Stack>
        ))}
      </Box>

      <Box>
        <Typography sx={{ fontSize: 12, fontWeight: 700, color: "#667085", letterSpacing: .4, mb: .5 }}>JEI TAIKOMA</Typography>
        <Box sx={{ px: 1.75, borderRadius: 2.5, border: "1px solid #EAECF0", bgcolor: "#FCFCFD" }}>
          <LeaveOption on={f.ext_on} onToggle={(v) => set({ ext_on: v, ...(v && !f.extended_leave_days ? { extended_leave_days: "40" } : {}) })}
            title="Pailgintos atostogos pagal profesiją"
            desc={<>Vyriausybės nustatytoms pareigybėms (pedagogai, medikai ir kt.). Įrašykite <b>visą</b> trukmę – ji pakeičia {baseDays} bazinių dienų.</>}>
            <Typography sx={{ fontSize: 13, color: "#475467" }}>Iš viso</Typography>
            <TextField size="small" value={f.extended_leave_days} sx={{ width: 76, bgcolor: "#FFFFFF" }}
              inputProps={{ inputMode: "numeric", style: { textAlign: "center" } }} error={!(ext > baseDays)}
              onChange={(e) => set({ extended_leave_days: e.target.value.replace(/[^\d]/g, "").slice(0, 2) })} />
            <Typography sx={{ fontSize: 13, color: "#475467" }}>d. d. per metus</Typography>
            {[25, 30, 35, 40, 41].map((v) => chip(v, ext, () => set({ extended_leave_days: String(v) }), v))}
            {!(ext > baseDays) && <Typography sx={{ fontSize: 12, color: "#B42318", width: "100%" }}>Turi būti daugiau nei {baseDays} d. d.</Typography>}
          </LeaveOption>
          <LeaveOption on={f.extra_on} onToggle={(v) => set({ extra_on: v, ...(v && !f.extra_leave_days ? { extra_leave_days: "1" } : {}) })}
            title="Papildomos dienos pagal darbo sutartį"
            desc={<>Jei įmonė savo noru suteikia daugiau. Įrašykite, <b>kiek pridedama</b> prie bendros trukmės.</>}>
            <Typography sx={{ fontSize: 13, color: "#475467" }}>Pridėti +</Typography>
            <TextField size="small" value={f.extra_leave_days} sx={{ width: 76, bgcolor: "#FFFFFF" }}
              inputProps={{ inputMode: "numeric", style: { textAlign: "center" } }} error={!(extra > 0)}
              onChange={(e) => set({ extra_leave_days: e.target.value.replace(/[^\d]/g, "").slice(0, 2) })} />
            <Typography sx={{ fontSize: 13, color: "#475467" }}>d. d. per metus</Typography>
            {[1, 2, 3, 5].map((v) => chip(v, extra, () => set({ extra_leave_days: String(v) }), `+${v}`))}
          </LeaveOption>
        </Box>
      </Box>
    </Section>
  );
}

const STEPS = ["Asmuo", "Darbas", "Kiti duomenys"];

// minimalių Sodros įmokų (nuo MMA) išimtys - kaip darbuotojo kortelėje
const GRINDYS_REASONS = [
  ["other_employer", "Dirba pas kitą darbdavį"],
  ["pension", "Gauna senatvės / netekto darbingumo pensiją"],
  ["under_24", "Jaunesnis nei 24 m."],
  ["participation", "0–55 % dalyvumo lygis"],
  ["childcare", "Gauna motinystės / tėvystės / vaiko priežiūros išmoką"],
];
const OTHER_EMPLOYER_2027 = "Nuo 2027-01-01: jei bendros pajamos visose darbovietėse mažesnės už MMA, trūkstamas įmokas "
  + "apskaičiuos Sodra ir atsiųs sąskaitą įmonei.";

function ageAt(birth, onDate) {
  if (!birth || !onDate) return null;
  const b = new Date(`${birth}T12:00:00`);
  const d = new Date(`${onDate}T12:00:00`);
  let a = d.getFullYear() - b.getFullYear();
  if (d.getMonth() < b.getMonth() || (d.getMonth() === b.getMonth() && d.getDate() < b.getDate())) a -= 1;
  return a;
}

// ---------- Dialogas ----------
export default function NewEmployeeDialog({ open, onClose, onCreated }) {
  const [f, setF] = useState(EMPTY);
  const [step, setStepRaw] = useState(0);
  const [reached, setReached] = useState(0);        // toliausiai pasiektas žingsnis - santrauka rodo tik įvestus duomenis
  const setStep = (i) => { setStepRaw(i); setReached((r) => Math.max(r, i)); };
  const [positions, setPositions] = useState([]);
  const [leave, setLeave] = useState(null);
  const [leaveEdit, setLeaveEdit] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [co, setCo] = useState({ m: 3, a: 1 });   // įmonės apskaitinis laikotarpis (DU nustatymai)
  const set = (v) => setF((s) => ({ ...s, ...v }));
  const fullH = Number(f.full_time_hours) || 40;

  useEffect(() => {
    if (!open) return;
    setF({ ...EMPTY, start_date: nextWorkday() }); setError(""); setLeaveEdit(false); setStepRaw(0); setReached(0);
    payrollApi.positions().then(setPositions).catch(() => {});
    payrollApi.settings().then((st) => setCo({ m: st.summed_period_months || 3, a: st.summed_period_anchor || 1 })).catch(() => {});
  }, [open]);

  const pc = f.is_foreigner ? null : f.personal_code ? parsePersonalCode(f.personal_code) : null;
  const type = CONTRACT_TYPES.find((t) => t.value === f.sodra_contract_type);
  const fixedTerm = ["02", "04", "05"].includes(f.sodra_contract_type) || f.sodra_contract_subtype?.endsWith("1");
  const needsEnd = f.sodra_contract_type === "02" || f.sodra_contract_subtype?.endsWith("1");
  const workload = Number(f.weekly_hours || 0) / Number(f.full_time_hours || 40);
  const monthDays = modeOf(f) === "monthly";
  const workDays = monthDays ? 5 : f.days.filter(Boolean).length;     // mėnesio dienos: atostogos - pagal 5 d. savaitę
  const weekDaysForLeave = f.work_regime === "standard" && workDays >= 6 ? 6 : 5;
  const baseDays = weekDaysForLeave === 6 ? 24 : 20;
  // iki 6 mėn. išbandymas - nuo 2026-11-01 ir tik mėnesinei algai (≥ 2 VDU - tikrina vartotojas, žr. paaiškinimą)
  const longProbation = f.start_date >= LONG_PROBATION_FROM && f.pay_form === "monthly";
  const pm = f.period_custom ? Number(f.period_months) : co.m;
  const pa = f.period_custom ? norm(pm, f.period_anchor) : norm(co.m, co.a);
  const monthlyGross = f.pay_form === "monthly" ? Number(f.base_amount) : Number(f.base_amount) * Number(f.weekly_hours || 0) * 52 / 12;

  // atostogų trukmė iš backend (viena taisyklių vieta)
  useEffect(() => {
    if (!open) return undefined;
    const t = setTimeout(() => {
      payrollApi.leavePreview({
        personal_code: f.is_foreigner ? "" : f.personal_code, birth_date: f.is_foreigner ? f.birth_date : "",
        start_date: f.start_date, weekly_days: f.work_regime === "standard" && workDays >= 6 ? 6 : 5,
        has_disability: ["d30_55", "d0_25"].includes(f.npd_mode), single_parent: f.single_parent,
        extended_leave_days: f.ext_on ? f.extended_leave_days : "", extra_leave_days: f.extra_on ? f.extra_leave_days : "",
      }).then(setLeave).catch(() => setLeave(null));
    }, 250);
    return () => clearTimeout(t);
  }, [open, f.personal_code, f.is_foreigner, f.birth_date, f.start_date, f.npd_mode, f.single_parent, f.extended_leave_days, f.extra_leave_days, f.ext_on, f.extra_on, f.work_regime, workDays]);

  // trūkstami laukai pagal žingsnį
  const missing = [[], [], []];
  if (!f.first_name || !f.last_name) missing[0].push("vardas ir pavardė");
  if (!f.is_foreigner && !pc?.valid) missing[0].push("teisingas asmens kodas");
  if (f.is_foreigner && (!f.birth_date || !f.gender)) missing[0].push("gimimo data ir lytis");
  if (!f.position_id && !f.lpk_code) missing[1].push("pareigos");
  if (!f.start_date) missing[1].push("darbo pradžia");
  if (!(Number(f.base_amount) > 0)) missing[1].push("atlyginimas");
  missing[1].push(...workTimeErrors(f));
  if (f.ext_on && !(Number(f.extended_leave_days) > baseDays)) missing[1].push(`pailgintos atostogos – daugiau nei ${baseDays} d. d.`);
  if (f.extra_on && !(Number(f.extra_leave_days) > 0)) missing[1].push("papildomos atostogų dienos");
  if (type?.subtypes && !f.sodra_contract_subtype) missing[1].push("ar sutartis terminuota");
  if (needsEnd && !f.end_date) missing[1].push("darbo pabaiga");
  if (Number(f.probation_months) > 3 && !longProbation) missing[1].push("išbandymas – daugiausia 3 mėn.");
  if (f.fill_mode === "invite" && !f.email) missing[2].push("el. paštas kvietimui");
  const allMissing = missing.flat();

  const save = async () => {
    setSaving(true); setError("");
    try {
      const manual = f.fill_mode === "manual";
      const emp = await payrollApi.createEmployee({
        first_name: f.first_name.trim(), last_name: f.last_name.trim(),
        personal_code: f.is_foreigner ? "" : f.personal_code, is_foreigner: f.is_foreigner,
        ...(f.is_foreigner ? { birth_date: f.birth_date, gender: f.gender } : {}),
        email: f.email, phone: f.phone.replace(/\D/g, "").length > 6 ? f.phone.replace(/\s/g, "") : "",
        data_status: manual ? "complete" : "awaiting_employee",
        grindys_exempt_reason: f.grindys_exempt_reason || null,
        ...(manual ? {
          iban: f.iban, address: f.address, npd_mode: f.npd_mode, pension_accumulation: f.pension_accumulation,
          single_parent: f.single_parent, has_disability: ["d30_55", "d0_25"].includes(f.npd_mode),
        } : {}),
      });
      let pos = f.position_id ? { id: f.position_id } : null;
      if (!pos) {
        const name = (f.custom_title || f.lpk_title).trim();
        pos = positions.find((p) => p.lpk_code === f.lpk_code && p.name.toLowerCase() === name.toLowerCase())
          || await payrollApi.createPosition({ name, lpk_code: f.lpk_code });
      }
      const c = await payrollApi.createContract({
        employee: emp.id, start_date: f.start_date, end_date: f.end_date || null,
        sodra_contract_type: f.sodra_contract_type, sodra_contract_subtype: f.sodra_contract_subtype, status: "active",
        probation_months: Number(f.probation_months) || 0, work_time_mode: f.work_regime === "summed" ? "02" : "01",
        extra_leave_days: f.extra_on ? Number(f.extra_leave_days) || 0 : 0,
        extended_leave_days: f.ext_on && f.extended_leave_days ? Number(f.extended_leave_days) : null,
        ...(f.work_regime === "summed" && f.period_custom
          ? { summed_period_months: Number(f.period_months), summed_period_anchor: norm(Number(f.period_months), f.period_anchor) } : {}),
      });
      await payrollApi.createTerms({
        contract: c.id, valid_from: f.start_date, position: pos.id, pay_form: f.pay_form, base_amount: f.base_amount,
        ...toTerms(f),
      });
      onCreated(emp.id);
    } catch (e) { setError(apiError(e)); } finally { setSaving(false); }
  };

  const est = f.fill_mode === "manual" ? estimateNet({
    gross: monthlyGross, npdMode: f.npd_mode, pension: f.pension_accumulation, fixedTerm, date: f.start_date,
  }) : estimateNet({ gross: monthlyGross, fixedTerm, date: f.start_date });
  const minWage = f.pay_form === "monthly" && Number(f.base_amount) > 0 && Number(f.base_amount) < (est?.mma || 1153) * workload;
  const positionLabel = f.position_name || f.custom_title || f.lpk_title;
  const sd1 = prevWorkday(f.start_date);
  const sd1Late = !!sd1 && sd1 < today();              // 1-SD - ne vėliau kaip prieš 1 darbo dieną
  // alga < MMA: Sodros įmokos ne mažiau kaip nuo MMA, skirtumą moka įmonė (nebent taikoma išimtis)
  const mma = est?.mma || 1153;
  const belowMma = monthlyGross > 0 && monthlyGross < mma;
  const sodraRate = 0.195 + (fixedTerm ? 0.0249 : 0.0177);                  // darbuotojo VSD+PSD + darbdavio
  const grindys = belowMma && !f.grindys_exempt_reason ? Math.round((mma - monthlyGross) * sodraRate * 100) / 100 : 0;
  const costShown = est ? Math.max(est.cost, monthlyGross * (1 + sodraRate - 0.195) + grindys) : 0;
  const age = ageAt(f.is_foreigner ? f.birth_date : pc?.birth_date, f.start_date);

  return (
    <Dialog open={open} onClose={onClose} fullWidth maxWidth="lg" disableScrollLock
      PaperProps={{ sx: { borderRadius: 3, overflow: "hidden", bgcolor: "#F8FAFC", height: { md: "88vh" } } }}>
      {/* antraštė su žingsniais */}
      <Stack direction="row" alignItems="center" gap={2} sx={{ px: 3, py: 1.75, bgcolor: "#FFFFFF", borderBottom: "1px solid #EAECF0" }}>
        <Box sx={{ width: 38, height: 38, borderRadius: 2, bgcolor: "#EFF8FF", display: "grid", placeItems: "center" }}>
          <PersonAddAltOutlinedIcon sx={{ color: "#1570EF" }} />
        </Box>
        <Typography sx={{ fontSize: 17, fontWeight: 600, mr: 2 }}>Naujas darbuotojas</Typography>
        <Stack direction="row" alignItems="center" gap={1} sx={{ flex: 1, display: { xs: "none", md: "flex" } }}>
          {STEPS.map((s, i) => {
            const done = i < step && !missing[i].length;
            const cur = i === step;
            return (
              <Stack key={s} direction="row" alignItems="center" gap={1}>
                {i > 0 && <Box sx={{ width: 28, height: 2, bgcolor: i <= step ? "#1570EF" : "#EAECF0", borderRadius: 1 }} />}
                <Stack direction="row" alignItems="center" gap={.8} onClick={() => setStep(i)} sx={{ cursor: "pointer" }}>
                  <Box sx={{ width: 24, height: 24, borderRadius: "50%", display: "grid", placeItems: "center", fontSize: 12.5, fontWeight: 600,
                    bgcolor: done ? "#1570EF" : cur ? "#EFF8FF" : "#F2F4F7", color: done ? "#FFFFFF" : cur ? "#1570EF" : "#667085",
                    border: cur ? "1.5px solid #1570EF" : "none" }}>
                    {done ? <CheckIcon sx={{ fontSize: 15 }} /> : i + 1}
                  </Box>
                  <Typography sx={{ fontSize: 13.5, fontWeight: cur ? 600 : 500, color: cur ? "#101828" : "#667085" }}>{s}</Typography>
                </Stack>
              </Stack>
            );
          })}
        </Stack>
        <IconButton onClick={onClose} aria-label="Uždaryti"><CloseIcon /></IconButton>
      </Stack>

      <Box sx={{ display: "grid", gridTemplateColumns: { xs: "1fr", md: "minmax(0,1fr) 300px" }, flex: 1, minHeight: 0 }}>
        <Box sx={{ overflowY: "auto", p: 2.5 }}>
          <Stack gap={2}>
            {/* ---------- 1. Asmuo ---------- */}
            {step === 0 && (
              <>
                <Section title="Asmuo" desc="Kaip nurodyta asmens dokumente">
                  <Stack direction={{ xs: "column", sm: "row" }} gap={2}>
                    <TextField label="Vardas" value={f.first_name} onChange={(e) => set({ first_name: e.target.value })} fullWidth required autoFocus />
                    <TextField label="Pavardė" value={f.last_name} onChange={(e) => set({ last_name: e.target.value })} fullWidth required />
                  </Stack>
                  <Stack direction={{ xs: "column", sm: "row" }} gap={2} alignItems={{ sm: "flex-start" }}>
                    {!f.is_foreigner ? (
                      <TextField label="Asmens kodas" value={f.personal_code} required sx={{ width: { sm: 420 } }}
                        inputProps={{ inputMode: "numeric", maxLength: 11 }}
                        onChange={(e) => set({ personal_code: e.target.value.replace(/\D/g, "") })}
                        error={!!f.personal_code && f.personal_code.length === 11 && !pc?.valid}
                        FormHelperTextProps={{ sx: { color: pc?.valid && pc.warning ? "#B54708" : undefined } }}
                        helperText={!f.personal_code ? "11 skaitmenų" : pc?.valid
                          ? `${pc.birth_date ? `Gimė ${pc.birth_date} · ` : ""}${pc.gender === "M" ? "vyras" : "moteris"}${pc.warning ? `. ⚠ ${pc.warning}` : ""}`
                          : f.personal_code.length === 11 ? pc?.error : `Įvesta ${f.personal_code.length} iš 11 skaitmenų`} />
                    ) : (
                      <>
                        <Box sx={{ width: { sm: 200 } }}>
                          <LtDatePicker label="Gimimo data *" value={f.birth_date} onChange={(v) => set({ birth_date: v })} size="medium" />
                        </Box>
                        <FormControl sx={{ minWidth: 160 }}>
                          <InputLabel>Lytis *</InputLabel>
                          <Select label="Lytis *" value={f.gender} MenuProps={MENU_PROPS} onChange={(e) => set({ gender: e.target.value })}>
                            <MenuItem value="M">Vyras</MenuItem><MenuItem value="F">Moteris</MenuItem>
                          </Select>
                        </FormControl>
                      </>
                    )}
                    <FormControlLabel sx={{ mt: 1 }} control={<Checkbox checked={f.is_foreigner} onChange={(e) => set({ is_foreigner: e.target.checked })} />}
                      label={<Typography sx={{ fontSize: 14 }}>Užsienietis (neturi LT asmens kodo)</Typography>} />
                  </Stack>
                </Section>
                <Section title="Kontaktai" desc="El. paštu siunčiamas kvietimas į eSavitarną ir algalapiai">
                  <Stack direction={{ xs: "column", sm: "row" }} gap={2}>
                    <TextField label="El. paštas" type="email" value={f.email} onChange={(e) => set({ email: e.target.value.trim() })} fullWidth />
                    <MuiTelInput label="Telefonas" value={f.phone} onChange={(v) => set({ phone: v })} defaultCountry="LT"
                      preferredCountries={["LT", "LV", "PL", "UA"]} fullWidth MenuProps={MENU_PROPS} />
                  </Stack>
                </Section>
              </>
            )}

            {/* ---------- 2. Darbas ---------- */}
            {step === 1 && (
              <>
                <Section title="Pareigos ir sutartis">
                  <PositionPicker c={f} set={set} />
                  <Stack direction={{ xs: "column", sm: "row" }} gap={2}>
                    <Box sx={{ width: { sm: 200 }, flexShrink: 0 }}>
                      <LtDatePicker label="Darbo pradžia *" value={f.start_date} onChange={(v) => set({ start_date: v })} size="medium" />
                    </Box>
                    <FormControl fullWidth>
                      <InputLabel>Sutarties rūšis</InputLabel>
                      <Select label="Sutarties rūšis" value={f.sodra_contract_type} MenuProps={MENU_PROPS}
                        onChange={(e) => set({ sodra_contract_type: e.target.value, sodra_contract_subtype: "" })}>
                        {CONTRACT_TYPES.map((t) => <MenuItem key={t.value} value={t.value}>{t.label}</MenuItem>)}
                      </Select>
                    </FormControl>
                    <FormControl sx={{ minWidth: 200 }}>
                      <InputLabel>Išbandymas</InputLabel>
                      <Select label="Išbandymas" value={f.probation_months} MenuProps={MENU_PROPS} onChange={(e) => set({ probation_months: e.target.value })}>
                        {["0", "1", "2", "3", ...(longProbation ? ["4", "5", "6"] : [])].map((m) => (
                          <MenuItem key={m} value={m}>
                            {m === "0" ? "Netaikomas" : `${m} mėn.`}
                            {Number(m) > 3 && <Typography component="span" sx={{ fontSize: 12, color: "#667085", ml: 1 }}>alga ≥ 2 VDU</Typography>}
                          </MenuItem>
                        ))}
                      </Select>
                    </FormControl>
                  </Stack>
                  {Number(f.probation_months) > 3 && (
                    <Alert severity="info" sx={{ py: 0 }}>
                      Išbandymas ilgesnis nei 3 mėn. leidžiamas tik kai mėnesinė alga ne mažesnė kaip 2 šalies vidutiniai darbo užmokesčiai (DK 36 str.).
                    </Alert>
                  )}
                  {fixedTerm && Number(f.probation_months) > 0 && (
                    <Typography sx={{ fontSize: 12.5, color: "#667085" }}>
                      Terminuotoje sutartyje išbandymas turi būti proporcingas sutarties trukmei.
                    </Typography>
                  )}
                  {(type?.subtypes || needsEnd) && (
                    <Stack direction={{ xs: "column", sm: "row" }} gap={2}>
                      {type?.subtypes && (
                        <FormControl fullWidth>
                          <InputLabel>Ar terminuota?</InputLabel>
                          <Select label="Ar terminuota?" value={f.sodra_contract_subtype} MenuProps={MENU_PROPS}
                            onChange={(e) => set({ sodra_contract_subtype: e.target.value })}>
                            <MenuItem value={`${f.sodra_contract_type}1`}>Terminuota</MenuItem>
                            <MenuItem value={`${f.sodra_contract_type}2`}>Neterminuota</MenuItem>
                          </Select>
                        </FormControl>
                      )}
                      {needsEnd && (
                        <Box sx={{ width: { sm: 200 }, flexShrink: 0 }}>
                          <LtDatePicker label="Darbo pabaiga *" value={f.end_date} onChange={(v) => set({ end_date: v })} size="medium" />
                        </Box>
                      )}
                    </Stack>
                  )}
                </Section>

                <Section title="Atlyginimas" desc="Kiek mokama „ant popieriaus“">
                  <Stack direction={{ xs: "column", sm: "row" }} gap={2} alignItems={{ sm: "center" }}>
                    <ToggleButtonGroup exclusive size="small" value={f.pay_form} onChange={(_, v) => v && set({ pay_form: v })}
                      sx={{ "& .MuiToggleButton-root": { textTransform: "none", px: 1.75 } }}>
                      <ToggleButton value="monthly">Mėnesinė alga</ToggleButton>
                      <ToggleButton value="hourly">Valandinis</ToggleButton>
                    </ToggleButtonGroup>
                    <TextField label={f.pay_form === "monthly" ? "Alga „ant popieriaus“" : "Už valandą „ant popieriaus“"} required
                      type="number" value={f.base_amount} onChange={(e) => set({ base_amount: e.target.value })} sx={{ flex: 1 }}
                      InputProps={{ endAdornment: <InputAdornment position="end">{f.pay_form === "monthly" ? "€ / mėn." : "€ / val."}</InputAdornment> }} />
                  </Stack>
                  {minWage && <Alert severity="warning">Alga mažesnė už minimalią (MMA) šiam darbo laikui.</Alert>}
                  {belowMma && (
                    <Box sx={{ p: 1.5, borderRadius: 2, border: "1px solid", bgcolor: f.grindys_exempt_reason ? "#F8FAFC" : "#FFFAEB",
                      borderColor: f.grindys_exempt_reason ? "#EAECF0" : "#FEDF89" }}>
                      <Typography sx={{ fontSize: 13.5, fontWeight: 600, color: "#101828" }}>
                        Alga per mėnesį ({money(monthlyGross)}) mažesnė už MMA ({money(mma)})
                      </Typography>
                      <Typography sx={{ fontSize: 12.5, color: "#475467", mt: .4 }}>
                        {f.grindys_exempt_reason
                          ? "Taikoma išimtis – Sodros įmokos skaičiuojamos nuo faktinės algos."
                          : `Sodros įmokos bus skaičiuojamos nuo MMA: įmonė papildomai mokės ≈ ${money(grindys)} per mėnesį. `
                            + "Darbuotojo atlyginimas dėl to nemažėja."}
                      </Typography>
                      <TextField select size="small" fullWidth label="Minimalių įmokų išimtis" value={f.grindys_exempt_reason}
                        sx={{ mt: 1.25, bgcolor: "#FFFFFF" }} SelectProps={{ MenuProps: MENU_PROPS }}
                        onChange={(e) => set({ grindys_exempt_reason: e.target.value })}>
                        <MenuItem value="">Netaikoma – įmokos ne mažiau kaip nuo MMA</MenuItem>
                        {GRINDYS_REASONS.map(([v, l]) => <MenuItem key={v} value={v}>{l}</MenuItem>)}
                      </TextField>
                      {age !== null && age < 24 && !f.grindys_exempt_reason && (
                        <Link component="button" type="button" variant="body2" sx={{ mt: .75 }}
                          onClick={() => set({ grindys_exempt_reason: "under_24" })}>
                          Darbuotojui {age} m. – taikyti išimtį „Jaunesnis nei 24 m.“
                        </Link>
                      )}
                      {f.grindys_exempt_reason === "other_employer" && (
                        <Typography sx={{ fontSize: 12, color: "#B54708", mt: .75 }}>{OTHER_EMPLOYER_2027}</Typography>
                      )}
                    </Box>
                  )}
                </Section>

                <Section title="Darbo laikas" desc="Kaip ir kiek dirba">
                  <WorkTimeBlock v={f} set={set} startDate={f.start_date}
                    periodBox={(
                      <SummedPeriodBox startDate={f.start_date} months={pm} anchor={pa} custom={f.period_custom} weekly={Number(f.weekly_hours) || 0}
                        onCustom={() => set({ period_custom: true, period_months: co.m, period_anchor: norm(co.m, co.a) })}
                        onReset={() => set({ period_custom: false })}
                        onMonths={(m) => set({ period_months: m, period_anchor: 1 })}
                        onAnchor={(a) => set({ period_anchor: a })} />
                    )} />
                </Section>

                <LeaveSection leave={leave} f={f} set={set} baseDays={baseDays} />
              </>
            )}

            {/* ---------- 3. Kiti duomenys ---------- */}
            {step === 2 && (
              <>
                <Section title="Kas suves adresą, banko sąskaitą, NPD ir vaikus?">
                  <Box sx={{ display: "grid", gridTemplateColumns: { xs: "1fr", sm: "1fr 1fr" }, gap: 1.5 }}>
                    {[["invite", MarkEmailReadOutlinedIcon, "Darbuotojas pats", "Gaus kvietimą į eSavitarną el. paštu ir užpildys duomenis", "Rekomenduojama"],
                      ["manual", EditNoteOutlinedIcon, "Suvesiu pats", "Jei darbuotojas neturi el. pašto ar duomenis jau turite"]].map(([v, I, t, d, tag]) => {
                      const on = f.fill_mode === v;
                      return (
                        <Box key={v} onClick={() => set({ fill_mode: v })}
                          sx={{ p: 1.75, borderRadius: 2, cursor: "pointer", border: "1.5px solid", borderColor: on ? "#1570EF" : "#EAECF0", bgcolor: on ? "#F5F8FF" : "#FFFFFF" }}>
                          <Stack direction="row" gap={1.25} alignItems="flex-start">
                            <Box sx={{ width: 34, height: 34, borderRadius: 2, bgcolor: on ? "#1570EF" : "#F2F4F7", display: "grid", placeItems: "center", flexShrink: 0 }}>
                              <I sx={{ fontSize: 19, color: on ? "#FFFFFF" : "#475467" }} />
                            </Box>
                            <Box>
                              <Stack direction="row" gap={1} alignItems="center">
                                <Typography sx={{ fontSize: 14, fontWeight: 600 }}>{t}</Typography>
                                {tag && <Chip size="small" label={tag} sx={{ height: 20, fontSize: 11, bgcolor: "#ECFDF3", color: "#027A48" }} />}
                              </Stack>
                              <Typography sx={{ fontSize: 12.5, color: "#667085", mt: .3 }}>{d}</Typography>
                            </Box>
                          </Stack>
                        </Box>
                      );
                    })}
                  </Box>
                  {f.fill_mode === "invite" && !f.email && (
                    <Alert severity="warning" action={<Button color="inherit" size="small" onClick={() => setStep(0)}>Įvesti</Button>}>
                      Kvietimui išsiųsti reikia darbuotojo el. pašto.
                    </Alert>
                  )}
                </Section>
                <Collapse in={f.fill_mode === "manual"}>
                  <Section title="Duomenys">
                    <TextField label="Banko sąskaita (IBAN)" value={f.iban} onChange={(e) => set({ iban: e.target.value.toUpperCase().replace(/\s/g, "") })} />
                    <TextField label="Gyvenamoji vieta" value={f.address} onChange={(e) => set({ address: e.target.value })} />
                    <FormControl fullWidth>
                      <InputLabel>Neapmokestinamasis pajamų dydis (NPD)</InputLabel>
                      <Select label="Neapmokestinamasis pajamų dydis (NPD)" value={f.npd_mode} MenuProps={MENU_PROPS} onChange={(e) => set({ npd_mode: e.target.value })}>
                        {NPD_MODES.map((m) => <MenuItem key={m.value} value={m.value}>{m.label}</MenuItem>)}
                      </Select>
                    </FormControl>
                    <Divider />
                    <FormControlLabel control={<Switch checked={f.pension_accumulation} onChange={(e) => set({ pension_accumulation: e.target.checked })} />}
                      label={<Typography sx={{ fontSize: 14 }}>Kaupia pensiją II pakopoje (+3 %)</Typography>} />
                    <FormControlLabel control={<Switch checked={f.single_parent} onChange={(e) => set({ single_parent: e.target.checked })} />}
                      label={<Typography sx={{ fontSize: 14 }}>Vienas (-a) augina vaiką iki 14 m. arba vaiką su negalia iki 18 m.</Typography>} />
                    <Typography sx={{ fontSize: 12.5, color: "#667085" }}>Vaikus pridėsite darbuotojo kortelėje („Šeima“).</Typography>
                  </Section>
                </Collapse>
              </>
            )}
            {error && <Alert severity="error">{error}</Alert>}
          </Stack>
        </Box>

        {/* ---------- santrauka ---------- */}
        <Box sx={{ bgcolor: "#FFFFFF", borderLeft: { md: "1px solid #EAECF0" }, p: 2.5, overflowY: "auto" }}>
          <Typography sx={{ fontSize: 12, fontWeight: 600, color: "#667085", letterSpacing: .4 }}>SANTRAUKA</Typography>
          <Typography sx={{ fontSize: 16, fontWeight: 600, mt: 1, color: f.first_name ? "#101828" : "#98A2B3" }}>
            {`${f.first_name} ${f.last_name}`.trim() || "Vardas Pavardė"}
          </Typography>
          <Typography sx={{ fontSize: 13, color: "#667085" }}>{positionLabel || "Pareigos"}</Typography>
          {reached < 1 && (
            <Typography sx={{ fontSize: 12.5, color: "#98A2B3", mt: 2 }}>Darbo sąlygos atsiras čia, kai jas įvesite.</Typography>
          )}
          <Stack gap={1} mt={2} sx={{ display: reached < 1 ? "none" : "flex" }}>
            {[["Darbo pradžia", f.start_date || "–"],
              ["Sutartis", `${type?.label || ""}${needsEnd && f.end_date ? ` iki ${f.end_date}` : ""}`],
              ["Darbo laikas", monthDays ? `${fmtH(rulesMonthHours(f.day_rules))} val./mėn. · ${String(Math.round(workload * 1000) / 1000).replace(".", ",")} etato` : `${fmtH(f.weekly_hours)} val./sav. · ${workload === 1 ? "visas etatas" : `${String(Math.round(workload * 1000) / 1000).replace(".", ",")} etato`}`],
              ["Apskaita", f.work_regime === "summed" ? `Suminė · ${pm} mėn.` : "Standartinė"],
              ...(f.work_regime === "standard" ? [["Darbo dienos", monthDays ? rulesLabel(f.day_rules) : weekLabel(f.days, f.week)]] : []),
              ...(Number(f.probation_months) ? [["Išbandymas", `${f.probation_months} mėn.`]] : []),
              ["Atlyginimas", Number(f.base_amount) > 0 ? `${money(f.base_amount)} ${f.pay_form === "monthly" ? "/ mėn." : "/ val."}` : "–"],
              ["Atostogos", leave ? `${leave.total} d. d. per metus` : "–"],
            ].map(([l, v]) => (
              <Stack key={l} direction="row" justifyContent="space-between" gap={1}>
                <Typography sx={{ fontSize: 13, color: "#667085" }}>{l}</Typography>
                <Typography sx={{ fontSize: 13, fontWeight: 500, textAlign: "right" }}>{v}</Typography>
              </Stack>
            ))}
          </Stack>
          {reached >= 1 && est && Number(f.base_amount) > 0 && (
            <Box sx={{ mt: 2, p: 1.5, borderRadius: 2, bgcolor: "#F5F8FF" }}>
              <Typography sx={{ fontSize: 12, color: "#475467" }}>Į rankas apytiksliai</Typography>
              <Typography sx={{ fontSize: 22, fontWeight: 600, color: "#1D4ED8" }}>{money(est.net)}</Typography>
              <Typography sx={{ fontSize: 12, color: "#475467" }}>Įmonei kainuos {money(costShown)} per mėnesį{grindys > 0 ? ` (su įmokomis iki MMA)` : ""}</Typography>
            </Box>
          )}
          {reached >= 1 && (<>
          <Divider sx={{ my: 2 }} />
          <Typography sx={{ fontSize: 12, fontWeight: 600, color: "#667085", letterSpacing: .4, mb: 1 }}>KAS BUS PADARYTA</Typography>
          <Stack gap={1.25}>
            <Stack direction="row" gap={1}><DescriptionOutlinedIcon sx={{ fontSize: 18, color: "#475467" }} />
              <Typography sx={{ fontSize: 12.5, color: "#344054" }}>Sukurta darbo sutartis – dokumentą paruošite kortelėje</Typography></Stack>
            <Stack direction="row" gap={1}><AccountBalanceOutlinedIcon sx={{ fontSize: 18, color: "#475467" }} />
              <Typography sx={{ fontSize: 12.5, color: sd1Late ? "#B42318" : "#344054" }}>
                Paruoštas <b style={{ fontWeight: 500 }}>1-SD</b> – pateikti Sodrai iki <b style={{ fontWeight: 500 }}>{sd1 || "–"}</b>
                {sd1Late && " – terminas jau praėjo. Pateikite kuo skubiau arba patikslinkite darbo pradžią."}
              </Typography></Stack>
            {reached >= 2 && f.fill_mode === "invite" && (
              <Stack direction="row" gap={1}><MarkEmailReadOutlinedIcon sx={{ fontSize: 18, color: "#475467" }} />
                <Typography sx={{ fontSize: 12.5, color: "#344054" }}>Kvietimas į eSavitarną – {f.email || "nurodykite el. paštą"}</Typography></Stack>
            )}
          </Stack>
          </>)}
        </Box>
      </Box>

      {/* apačia */}
      <Stack direction="row" alignItems="center" gap={1} sx={{ px: 3, py: 1.75, bgcolor: "#FFFFFF", borderTop: "1px solid #EAECF0" }}>
        <Typography sx={{ fontSize: 12.5, color: "#667085", mr: "auto" }}>
          {missing[step].length ? `Šiame žingsnyje trūksta: ${missing[step].join(", ")}` : allMissing.length ? `Dar trūksta: ${allMissing.join(", ")}` : "Viskas užpildyta"}
        </Typography>
        {step > 0 && <Button onClick={() => setStep(step - 1)} sx={{ ...BTN_SX, fontWeight: 500, color: "#344054" }}>Atgal</Button>}
        {step < STEPS.length - 1 ? (
          <Button variant="contained" disabled={missing[step].length > 0} onClick={() => setStep(step + 1)} sx={BTN_SX}>Toliau</Button>
        ) : (
          <Button variant="contained" disabled={saving || allMissing.length > 0} onClick={save} sx={BTN_SX}>Sukurti darbuotoją</Button>
        )}
      </Stack>
    </Dialog>
  );
}
