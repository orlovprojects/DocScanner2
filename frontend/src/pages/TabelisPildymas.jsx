// Nemokamas tabelio (darbo laiko apskaitos žiniaraščio) pildymas - be prisijungimo, duomenys tik naršyklėje.
import { useEffect, useMemo, useRef, useState } from "react";
import { Helmet } from "react-helmet";
import {
  Alert, Box, Button, Chip, Dialog, DialogActions, DialogContent, DialogTitle, IconButton, InputAdornment, Menu, MenuItem,
  Snackbar, Stack, TextField, Tooltip, Typography, useMediaQuery,
} from "@mui/material";
import AddIcon from "@mui/icons-material/Add";
import ChevronLeftIcon from "@mui/icons-material/ChevronLeft";
import ChevronRightIcon from "@mui/icons-material/ChevronRight";
import DeleteOutlineIcon from "@mui/icons-material/DeleteOutline";
import EditOutlinedIcon from "@mui/icons-material/EditOutlined";
import FileDownloadOutlinedIcon from "@mui/icons-material/FileDownloadOutlined";
import PictureAsPdfOutlinedIcon from "@mui/icons-material/PictureAsPdfOutlined";
import UploadFileOutlinedIcon from "@mui/icons-material/UploadFileOutlined";
import LockOutlinedIcon from "@mui/icons-material/LockOutlined";
import MoreVertIcon from "@mui/icons-material/MoreVert";
import RestartAltIcon from "@mui/icons-material/RestartAlt";
import CloseIcon from "@mui/icons-material/Close";
import ExpandMoreIcon from "@mui/icons-material/ExpandMore";
import FlightTakeoffIcon from "@mui/icons-material/FlightTakeoff";
import BeachAccessOutlinedIcon from "@mui/icons-material/BeachAccessOutlined";
import SickOutlinedIcon from "@mui/icons-material/SickOutlined";
import MoneyOffOutlinedIcon from "@mui/icons-material/MoneyOffOutlined";
import ChildCareOutlinedIcon from "@mui/icons-material/ChildCareOutlined";
import FamilyRestroomOutlinedIcon from "@mui/icons-material/FamilyRestroomOutlined";
import PregnantWomanOutlinedIcon from "@mui/icons-material/PregnantWomanOutlined";
import PersonOffOutlinedIcon from "@mui/icons-material/PersonOffOutlined";
import PauseCircleOutlineIcon from "@mui/icons-material/PauseCircleOutline";
import SchoolOutlinedIcon from "@mui/icons-material/SchoolOutlined";
import BloodtypeOutlinedIcon from "@mui/icons-material/BloodtypeOutlined";
import HowToVoteOutlinedIcon from "@mui/icons-material/HowToVoteOutlined";
import DoNotDisturbOnOutlinedIcon from "@mui/icons-material/DoNotDisturbOnOutlined";
import { DatePicker, LocalizationProvider } from "@mui/x-date-pickers";
import { AdapterDayjs } from "@mui/x-date-pickers/AdapterDayjs";
import dayjs from "dayjs";
import "dayjs/locale/lt";
import { Link as RouterLink } from "react-router-dom";

import {
  CODES, EMPTY_EMP, MONTHS_GEN, MONTHS_NOM, RANGE_CODES, WD, absText, cellOf, datesBetween, defaultDay, downloadTemplate, exportExcel,
  exportPdf, fmtH, monthDays, newId, num, r2, readExcel, totals,
} from "./tabelis/tabelisCore";

const STORE = "dokskenas.tabelis.v1";
const pad = (n) => String(n).padStart(2, "0");
const cap = (s) => s.charAt(0).toUpperCase() + s.slice(1);
const WD_FULL = ["pirmadienis", "antradienis", "trečiadienis", "ketvirtadienis", "penktadienis", "šeštadienis", "sekmadienis"];
const MARK_COL = { N: "#6941C6", V: "#C4320A" };
const loadState = () => {
  try {
    const s = JSON.parse(localStorage.getItem(STORE) || "null");
    if (s && Array.isArray(s.employees)) return { company: s.company || "", employees: s.employees, months: s.months || {} };
  } catch { /* tuščia */ }
  return { company: "", employees: [], months: {} };
};
const initialMonth = () => {
  const d = new Date();
  return { y: d.getFullYear(), m: d.getMonth() + 1 };
};

const C = { text: "#101828", sub: "#475467", mute: "#667085", line: "#E4E7EC", head: "#F2F4F7", blue: "#2E6BE6" };
const DAY_W = 40;
const TOT = [["abs", "Nebuvimai", 120], ["wd", "Dirbta d.", 62], ["night", "Naktinės val.", 70], ["ot", "Virš&shy;valandžiai", 84],
  ["rest", "Poilsio / šv. d. val.", 80]];

// ---------- Darbuotojo dialogas ----------
function EmployeeDialog({ open, emp, onClose, onSave }) {
  const [f, setF] = useState(EMPTY_EMP);
  const [touchedHours, setTouchedHours] = useState(false);
  useEffect(() => { if (open) { setF(emp ? { ...EMPTY_EMP, ...emp } : { ...EMPTY_EMP }); setTouchedHours(!!emp); } }, [open, emp]);
  const set = (k, v) => setF((o) => ({ ...o, [k]: v }));
  const setWorkload = (v) => setF((o) => ({ ...o, workload: v, hours: touchedHours ? o.hours : r2(8 * (num(v) || 0)) || o.hours }));
  const toggleDay = (i) => set("days", f.days.includes(i) ? f.days.filter((x) => x !== i) : [...f.days, i].sort());
  const ok = f.name.trim() && num(f.hours) > 0 && num(f.hours) <= 24 && f.days.length > 0 && !(f.from && f.to && f.to < f.from);
  return (
    <Dialog open={open} onClose={onClose} fullWidth maxWidth="sm" disableScrollLock PaperProps={{ sx: { borderRadius: 3 } }}>
      <DialogTitle sx={{ fontWeight: 700 }}>{emp ? "Redaguoti darbuotoją" : "Naujas darbuotojas"}</DialogTitle>
      <DialogContent>
        <Stack gap={2} sx={{ pt: 1 }}>
          <Stack direction={{ xs: "column", sm: "row" }} gap={1.5}>
            <TextField autoFocus label="Vardas, pavardė" value={f.name} onChange={(e) => set("name", e.target.value)} fullWidth size="small" />
            <TextField label="Pareigos" value={f.position} onChange={(e) => set("position", e.target.value)} fullWidth size="small" />
          </Stack>
          <Stack direction="row" gap={1.5}>
            <TextField label="Etatas" value={f.workload} onChange={(e) => setWorkload(e.target.value)} size="small" sx={{ width: 110 }}
              helperText="1 – visas, 0,5 – pusė" />
            <TextField label="Val. per dieną" value={f.hours} onChange={(e) => { setTouchedHours(true); set("hours", e.target.value); }} size="small"
              sx={{ width: 140 }} InputProps={{ endAdornment: <InputAdornment position="end">val.</InputAdornment> }} />
          </Stack>
          <Box>
            <Typography sx={{ fontSize: 13, color: C.sub, mb: 0.75 }}>Darbo dienos</Typography>
            <Stack direction="row" gap={0.75} flexWrap="wrap">
              {WD.map((w, i) => (
                <Chip key={w} label={w} onClick={() => toggleDay(i)} color={f.days.includes(i) ? "primary" : "default"}
                  variant={f.days.includes(i) ? "filled" : "outlined"} sx={{ fontWeight: 500, minWidth: 48 }} />
              ))}
            </Stack>
          </Box>
          <Stack direction="row" gap={1.5}>
            <TextField type="date" label="Dirba nuo" value={f.from} onChange={(e) => set("from", e.target.value)} size="small"
              InputLabelProps={{ shrink: true }} sx={{ flex: 1 }} helperText="Jei priimtas šį mėnesį" />
            <TextField type="date" label="Dirba iki" value={f.to} onChange={(e) => set("to", e.target.value)} size="small"
              InputLabelProps={{ shrink: true }} sx={{ flex: 1 }} helperText="Jei atleistas šį mėnesį" error={!!(f.from && f.to && f.to < f.from)} />
          </Stack>
        </Stack>
      </DialogContent>
      <DialogActions sx={{ px: 3, pb: 2 }}>
        <Button onClick={onClose} sx={{ textTransform: "none" }}>Atšaukti</Button>
        <Button variant="contained" disableElevation disabled={!ok} sx={{ textTransform: "none", fontWeight: 500 }}
          onClick={() => onSave({ ...f, name: f.name.trim(), position: f.position.trim(), workload: num(f.workload) || 1, hours: num(f.hours) })}>
          Išsaugoti</Button>
      </DialogActions>
    </Dialog>
  );
}

// ---------- Žymėjimų piktogramos (kaip DokSkeno DU tabelyje ir grafike) ----------
const ICONS = {
  A: BeachAccessOutlinedIcon, L: SickOutlinedIcon, MD: ChildCareOutlinedIcon, NA: MoneyOffOutlinedIcon, VP: FamilyRestroomOutlinedIcon,
  G: PregnantWomanOutlinedIcon, TA: FamilyRestroomOutlinedIcon, PB: PersonOffOutlinedIcon, PR: PauseCircleOutlineIcon, MA: SchoolOutlinedIcon,
  D: BloodtypeOutlinedIcon, VV: HowToVoteOutlinedIcon, NS: DoNotDisturbOnOutlinedIcon, K: FlightTakeoffIcon,
};
const QUICK = ["A", "L", "MD", "NA", "VP", "G", "PB", "PR", "K"];
const OTHER = ["TA", "MA", "D", "VV", "NS"];

function AbsBadge({ code, size = 22 }) {
  const I = ICONS[code];
  const info = CODES[code];
  if (!I || !info) return null;
  return (
    <Box component="span" sx={{ width: size, height: size, borderRadius: 0.9, bgcolor: info.col, display: "inline-grid", placeItems: "center", flexShrink: 0 }}>
      <I sx={{ fontSize: size * 0.66, color: "#FFFFFF" }} />
    </Box>
  );
}

function DayTile({ day }) {
  const c = day.holiday ? { bg: "#F1EBFF", fg: "#5B21B6", w: "#7C3AED" } : day.wd >= 5 ? { bg: "#FEEFEE", fg: "#B42318", w: "#D92D20" }
    : { bg: "#EEF2F6", fg: C.text, w: C.mute };
  return (
    <Box sx={{ width: 48, height: 52, borderRadius: 2, bgcolor: c.bg, display: "flex", flexDirection: "column", alignItems: "center",
      justifyContent: "center", flexShrink: 0, lineHeight: 1.1 }}>
      <Box sx={{ fontSize: 10, fontWeight: 700, color: c.w }}>{WD[day.wd].toUpperCase()}</Box>
      <Box sx={{ fontSize: 20, fontWeight: 800, color: c.fg }}>{day.d}</Box>
    </Box>
  );
}

const ymd = (v) => (v && v.isValid() ? v.format("YYYY-MM-DD") : "");

// ---------- Dienos (ar kelių dienų) langas: „Darbo laikas“ arba „Nebuvimas“ - kaip DokSkeno DU ----------
function DayDialog({ sel, emp, days, over, onApply, onReset, onClose }) {
  const range = sel ? days.slice(Math.min(sel.a, sel.b) - 1, Math.max(sel.a, sel.b)) : [];
  const first = range[0];
  const cur = first && emp ? cellOf(emp, first, over) : null;
  const curAbs = cur && !CODES[cur.code]?.worked && ICONS[cur.code] ? cur.code : "";
  const [tab, setTab] = useState("work");
  const [h, setH] = useState("");
  const [n, setN] = useState("");
  const [o, setO] = useState("");
  const [kind, setKind] = useState("");
  const [more, setMore] = useState(false);
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  useEffect(() => {
    if (!cur) return;
    setTab(curAbs || cur.code === "K" ? "absence" : "work");
    setH(CODES[cur.code]?.worked ? fmtH(cur.h) || "0" : fmtH(num(emp.hours)));
    setN(fmtH(cur.n)); setO(fmtH(cur.o));
    setKind(curAbs || (cur.code === "K" ? "K" : ""));
    setMore(OTHER.includes(curAbs));
    setFrom(range[0].date); setTo(range[range.length - 1].date);
  }, [sel]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!sel || !emp || !first) return null;
  const last = range[range.length - 1];
  const mg = cap(MONTHS_GEN[Number(first.date.slice(5, 7)) - 1]);
  const title = range.length > 1 ? `${mg} ${first.d}–${last.d} d.` : `${mg} ${first.d} d., ${WD_FULL[first.wd]}`;
  const isRange = RANGE_CODES.has(kind);
  const absDates = isRange ? (from && to && to >= from ? datesBetween(from, to) : []) : range.map((d) => d.date);
  const okWork = num(h) >= 0 && num(h) <= 24 && num(n) <= num(h) && num(o) <= num(h);
  const saveWork = () => onApply(range.map((d) => d.date), { code: "FD", h: num(h), n: num(n), o: num(o) });
  const saveAbs = () => onApply(absDates, { code: kind, h: kind === "K" ? num(emp.hours) : 0, n: 0, o: 0 });
  const tabBtn = (k, l) => (
    <Box component="button" type="button" onClick={() => setTab(k)}
      sx={{ all: "unset", fontFamily: "inherit", cursor: "pointer", flex: 1, textAlign: "center", py: 0.9, borderRadius: 1.5, fontSize: 13.5,
        fontWeight: 500, color: tab === k ? C.text : C.mute, bgcolor: tab === k ? "#FFFFFF" : "transparent",
        boxShadow: tab === k ? "0 1px 3px rgba(16,24,40,.12)" : "none" }}>{l}</Box>
  );
  const tile = (k) => {
    const info = CODES[k];
    const I = ICONS[k];
    const on = kind === k;
    return (
      <Box key={k} role="radio" aria-checked={on} tabIndex={0} onClick={() => setKind(k)}
        onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); setKind(k); } }}
        sx={{ display: "flex", alignItems: "center", gap: 1, p: 1, borderRadius: 1.75, cursor: "pointer", minWidth: 0, outline: "none",
          border: `1.5px solid ${on ? info.col : "#E4E7EC"}`, bgcolor: on ? info.bg : "#FFFFFF",
          "&:hover": { borderColor: info.col }, "&:focus-visible": { boxShadow: `0 0 0 3px ${info.col}33` } }}>
        <Box sx={{ width: 30, height: 30, borderRadius: 1.25, bgcolor: on ? info.col : info.bg, display: "grid", placeItems: "center", flexShrink: 0 }}>
          <I sx={{ fontSize: 18, color: on ? "#FFFFFF" : info.col }} />
        </Box>
        <Typography sx={{ fontSize: 12, fontWeight: 500, color: "#344054", lineHeight: 1.25 }}>{info.l}</Typography>
      </Box>
    );
  };
  const hField = (label, v, set, extra = {}) => (
    <TextField size="small" label={label} value={v} onChange={(e) => set(e.target.value)} {...extra}
      InputProps={{ endAdornment: <InputAdornment position="end">val.</InputAdornment> }}
      inputProps={{ inputMode: "decimal", style: { fontWeight: 700 } }} InputLabelProps={{ shrink: true }} />
  );
  return (
    <Dialog open onClose={onClose} fullWidth maxWidth="sm" disableScrollLock PaperProps={{ sx: { borderRadius: 3, overflow: "hidden" } }}>
      <LocalizationProvider dateAdapter={AdapterDayjs} adapterLocale="lt">
        <Box sx={{ px: 2.5, pt: 2.25, pb: 1.75, bgcolor: "#F8FAFC", borderBottom: "1px solid #EAECF0" }}>
          <Stack direction="row" alignItems="center" gap={1.5}>
            <DayTile day={first} />
            <Box sx={{ flex: 1, minWidth: 0 }}>
              <Typography noWrap sx={{ fontSize: 17, fontWeight: 750, color: C.text }}>{emp.name}</Typography>
              <Typography sx={{ fontSize: 13, color: C.sub }}>{title}{range.length > 1 ? ` · ${range.length} d.` : ""}
                {range.length === 1 && first.holiday ? <Box component="span" sx={{ color: "#7C3AED" }}> · {first.holiday}</Box> : null}</Typography>
            </Box>
            <IconButton size="small" onClick={onClose} aria-label="Uždaryti"><CloseIcon /></IconButton>
          </Stack>
          <Stack direction="row" sx={{ mt: 1.75, p: 0.4, bgcolor: "#EEF1F5", borderRadius: 2 }}>
            {tabBtn("work", "Darbo laikas")}{tabBtn("absence", "Nebuvimas")}
          </Stack>
        </Box>

        <DialogContent sx={{ px: 2.5, py: 2.25 }}>
          {tab === "work" ? (
            <Stack gap={1.75}>
              <Stack direction="row" gap={1.25}>
                {hField(range.length > 1 ? "Dirbo kasdien" : "Dirbo", h, setH, { autoFocus: true, sx: { width: 150 },
                  onKeyDown: (e) => { if (e.key === "Enter" && okWork) saveWork(); } })}
                {hField("Iš jų naktį", n, setN, { sx: { width: 130 } })}
                {hField("Viršvalandžiai", o, setO, { sx: { width: 140 } })}
              </Stack>
              <Typography sx={{ fontSize: 12.5, color: C.mute }}>
                Pagal darbo grafiką: {num(emp.hours) ? `${fmtH(num(emp.hours))} val. darbo dienomis` : "–"}.
                {" "}Darbas poilsio ar švenčių dieną bus parodytas skiltyje „Poilsio / šv. d. val.“.</Typography>
            </Stack>
          ) : (
            <Stack gap={1.5}>
              <Box sx={{ display: "grid", gridTemplateColumns: { xs: "repeat(2, minmax(0, 1fr))", sm: "repeat(3, minmax(0, 1fr))" }, gap: 1 }}>
                {[...QUICK, ...(more ? OTHER : [])].map(tile)}
                {!more && (
                  <Box role="button" tabIndex={0} onClick={() => setMore(true)}
                    onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); setMore(true); } }}
                    sx={{ display: "flex", alignItems: "center", gap: 1, p: 1, borderRadius: 1.75, cursor: "pointer", border: "1.5px dashed #D0D5DD",
                      color: C.sub, outline: "none", "&:hover": { borderColor: "#98A2B3", bgcolor: "#F9FAFB" } }}>
                    <Box sx={{ width: 30, height: 30, borderRadius: 1.25, bgcolor: "#F2F4F7", display: "grid", placeItems: "center", flexShrink: 0 }}>
                      <ExpandMoreIcon sx={{ fontSize: 20 }} /></Box>
                    <Typography sx={{ fontSize: 12, fontWeight: 500, lineHeight: 1.25 }}>Kiti ({OTHER.length})</Typography>
                  </Box>
                )}
              </Box>
              {kind && (isRange ? (
                <Stack direction="row" gap={1}>
                  <DatePicker label="Nuo" value={dayjs(from)} format="YYYY-MM-DD"
                    onChange={(v) => { const x = ymd(v); if (x) { setFrom(x); if (to < x) setTo(x); } }}
                    slotProps={{ textField: { size: "small", fullWidth: true }, popper: { disablePortal: false } }} />
                  <DatePicker label="Iki" value={dayjs(to)} format="YYYY-MM-DD" minDate={dayjs(from)}
                    onChange={(v) => { const x = ymd(v); if (x) setTo(x); }}
                    slotProps={{ textField: { size: "small", fullWidth: true } }} />
                </Stack>
              ) : (
                <Typography sx={{ fontSize: 12.5, color: C.sub }}>
                  {range.length > 1 ? `Bus pažymėta pasirinktoms ${range.length} d.` : "Bus pažymėta tik šiai dienai."}</Typography>
              ))}
              {kind && (
                <Typography sx={{ fontSize: 12, color: C.mute }}>
                  {kind === "K" ? "Komandiruotės dienos laikomos dirbtomis – valandos pagal darbo grafiką."
                    : "Žymima tik darbo dienomis – poilsio ir švenčių dienos lieka P ir S."}
                  {isRange && to.slice(0, 7) !== from.slice(0, 7) ? " Laikotarpis tęsiasi kitame mėnesyje – bus pažymėtas ir ten." : ""}</Typography>
              )}
            </Stack>
          )}
        </DialogContent>
        <DialogActions sx={{ px: 2.5, pb: 2, pt: 0 }}>
          <Button startIcon={<RestartAltIcon />} onClick={onReset} sx={{ textTransform: "none", color: C.mute, mr: "auto" }}>
            Pagal grafiką</Button>
          <Button onClick={onClose} sx={{ textTransform: "none" }}>Atšaukti</Button>
          <Button variant="contained" disableElevation sx={{ textTransform: "none", fontWeight: 500, borderRadius: 1.5 }}
            disabled={tab === "work" ? !okWork : !kind || !absDates.length} onClick={tab === "work" ? saveWork : saveAbs}>Išsaugoti</Button>
        </DialogActions>
      </LocalizationProvider>
    </Dialog>
  );
}

function DayHead({ day }) {
  const c = day.holiday ? { bg: "#F1EBFF", fg: "#5B21B6", w: "#7C3AED" } : day.wd >= 5 ? { bg: "#FEEFEE", fg: "#B42318", w: "#D92D20" }
    : { bg: "#F2F4F7", fg: C.text, w: C.mute };
  const box = (
    <Box sx={{ width: 32, height: 38, mx: "auto", borderRadius: 1.25, bgcolor: c.bg, display: "flex", flexDirection: "column",
      alignItems: "center", justifyContent: "center", lineHeight: 1.05 }}>
      <Box sx={{ fontSize: 8.5, fontWeight: 650, color: c.w }}>{WD[day.wd].toUpperCase()}</Box>
      <Box sx={{ fontSize: 13.5, fontWeight: 700, color: c.fg }}>{day.d}</Box>
      {day.pre && !day.holiday && day.wd < 5 && <Box sx={{ fontSize: 7, color: c.w }}>−1 val.</Box>}
    </Box>
  );
  return day.holiday || day.pre ? <Tooltip arrow title={day.holiday || "Prieššventinė diena – 1 val. trumpesnė"}>{box}</Tooltip> : box;
}

// ---------- Puslapis ----------
export default function TabelisPildymas() {
  const [state, setState] = useState(loadState);
  const [{ y, m }, setYM] = useState(initialMonth);
  const [dlg, setDlg] = useState(null);                 // {emp|null}
  const [sel, setSel] = useState(null);                 // {emp, a, b}
  const [dayOpen, setDayOpen] = useState(false);
  const [rowMenu, setRowMenu] = useState(null);         // {el, emp}
  const [busy, setBusy] = useState("");
  const [msg, setMsg] = useState(null);                 // {sev, text}
  const [downloadEl, setDownloadEl] = useState(null);
  const dragging = useRef(false);
  const fileRef = useRef(null);
  const narrow = useMediaQuery("(max-width:600px)");
  const NAME_W = narrow ? 128 : 220;
  const SUM_W = narrow ? 74 : 96;                       // „Dirbta / norma“ - prisegtas šalia vardo

  useEffect(() => { try { localStorage.setItem(STORE, JSON.stringify(state)); } catch { /* pilna atmintis */ } }, [state]);

  const days = useMemo(() => monthDays(y, m), [y, m]);
  const key = `${y}-${pad(m)}`;
  const over = state.months[key] || {};
  const selEmp = sel && state.employees.find((e) => e.id === sel.emp);

  const move = (d) => setYM(({ y: yy, m: mm }) => {
    const t = mm + d;
    return t < 1 ? { y: yy - 1, m: 12 } : t > 12 ? { y: yy + 1, m: 1 } : { y: yy, m: t };
  });

  const saveEmp = (f) => {
    setState((s) => ({ ...s, employees: f.id ? s.employees.map((e) => (e.id === f.id ? f : e)) : [...s.employees, { ...f, id: newId() }] }));
    setDlg(null);
  };
  const removeEmp = (emp) => {
    if (!window.confirm(`Pašalinti ${emp.name}? Bus ištrinti ir visų mėnesių šio darbuotojo pakeitimai.`)) return;
    setState((s) => ({
      ...s, employees: s.employees.filter((e) => e.id !== emp.id),
      months: Object.fromEntries(Object.entries(s.months).map(([k, v]) => [k, Object.fromEntries(Object.entries(v).filter(([id]) => id !== emp.id))])),
    }));
  };
  const resetEmpMonth = (emp) => setState((s) => {
    const mo = { ...(s.months[key] || {}) };
    delete mo[emp.id];
    return { ...s, months: { ...s.months, [key]: mo } };
  });

  // pažymėjimas pele: paspausti ir tempti per kelias dienas
  const down = (emp, d) => (e) => {
    if (e.button !== 0) return;
    dragging.current = true;
    setSel({ emp: emp.id, a: d, b: d });
    setDayOpen(false);
  };
  const enter = (emp, d) => () => {
    if (dragging.current) setSel((s) => (s && s.emp === emp.id ? { ...s, b: d } : s));
  };
  useEffect(() => {
    const up = () => {
      if (!dragging.current) return;
      dragging.current = false;
      setDayOpen(true);
    };
    window.addEventListener("mouseup", up);
    return () => window.removeEventListener("mouseup", up);
  }, []);
  const inSel = (emp, d) => sel && sel.emp === emp.id && d >= Math.min(sel.a, sel.b) && d <= Math.max(sel.a, sel.b);
  const closePop = () => { setDayOpen(false); setSel(null); };

  // pakeitimai pagal datas (laikotarpis gali tęstis kitame mėnesyje)
  const writeDates = (empId, dates, fn) => setState((s) => {
    const emp = s.employees.find((e) => e.id === empId);
    if (!emp) return s;
    const months = { ...s.months };
    const cache = {};
    dates.forEach((dt) => {
      const mk = dt.slice(0, 7);
      if (!cache[mk]) cache[mk] = monthDays(Number(mk.slice(0, 4)), Number(mk.slice(5, 7)));
      const day = cache[mk][Number(dt.slice(8)) - 1];
      const mo = { ...(months[mk] || {}) };
      const e = { ...(mo[empId] || {}) };
      const v = fn(emp, day);
      if (v) e[day.d] = v; else delete e[day.d];
      mo[empId] = e;
      months[mk] = mo;
    });
    return { ...s, months };
  });
  const apply = (dates, val) => {
    if (!sel) return;
    const absence = !CODES[val.code]?.worked || val.code === "K";
    writeDates(sel.emp, dates, (emp, day) => {
      const def = defaultDay(emp, day);
      // nebuvimai ir komandiruotės - tik darbo dienomis (kaip DokSkeno DU): poilsio ir švenčių dienos lieka P / S
      if (absence && def.code !== "FD") return null;
      if (val.code === "K") return { code: "K", h: def.h, n: 0, o: 0 };
      return { code: val.code, h: r2(val.h || 0), n: r2(val.n || 0), o: r2(val.o || 0) };
    });
    closePop();
  };
  const resetSel = () => {
    if (!sel) return;
    const lo = Math.min(sel.a, sel.b), hi = Math.max(sel.a, sel.b);
    writeDates(sel.emp, days.slice(lo - 1, hi).map((d) => d.date), () => null);
    closePop();
  };

  const run = async (what, fn) => {
    setBusy(what);
    try { await fn(); } catch (e) { setMsg({ sev: "error", text: e?.message || "Nepavyko" }); } finally { setBusy(""); }
  };
  const doExport = (kind) => run(kind, async () => {
    if (!state.employees.length) throw new Error("Pirmiausia pridėkite darbuotojų");
    await (kind === "xlsx" ? exportExcel(state, y, m) : exportPdf(state, y, m));
    setMsg({ sev: "success", text: kind === "xlsx" ? "Excel failas paruoštas." : "PDF failas paruoštas." });
  });
  const onFile = (e) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    run("import", async () => {
      const res = await readExcel(file);
      if (res.kind === "state") {
        if (state.employees.length && !window.confirm("Atidaryti išsaugotą tabelį? Dabartiniai duomenys bus pakeisti failo duomenimis.")) return;
        setState(res.state);
        setMsg({ sev: "success", text: `Atidaryta: ${res.state.employees.length} darb.` });
      } else {
        const names = new Set(state.employees.map((x) => x.name.toLowerCase()));
        const add = res.employees.filter((x) => !names.has(x.name.toLowerCase()));
        setState((s) => ({ ...s, employees: [...s.employees, ...add] }));
        setMsg({ sev: "success", text: `Pridėta ${add.length} darb.${res.employees.length > add.length ? ` (${res.employees.length - add.length} jau buvo sąraše)` : ""}` });
      }
    });
  };

  const hasRows = state.employees.length > 0;
  const [confirmClear, setConfirmClear] = useState(false);
  const canClear = hasRows || !!state.company || Object.keys(state.months).length > 0;
  const clearAll = () => {
    try { localStorage.removeItem(STORE); }
    catch {
      setConfirmClear(false);
      setMsg({sev:"error",text:"Nepavyko išvalyti naršyklėje saugomų duomenų."});
      return;
    }
    dragging.current = false;
    setSel(null);
    setDayOpen(false);
    setRowMenu(null);
    setState({ company: "", employees: [], months: {} });
    setConfirmClear(false);
    setMsg({sev:"success",text:"Visi tabelio duomenys išvalyti."});
  };
  const btn = { textTransform: "none", fontSize: 14, fontWeight: 500, lineHeight: 1.3, minHeight: 42, borderRadius: "9px", px: 2, whiteSpace: "nowrap" };
  const mainBtn = { ...btn, bgcolor: "#23272B", color: "white", "&:hover": { bgcolor: "#393F44" } };
  const actions = (
    <Stack direction={{ xs: "column", sm: "row" }} gap={1} alignItems="stretch" sx={{ display:"contents",width:{xs:"100%",sm:"auto"} }}>
      <Button variant="contained" disableElevation startIcon={<AddIcon />} sx={mainBtn} disabled={!!busy}
        onClick={() => setDlg({ emp: null })}>Pridėti darbuotoją</Button>
      <Button startIcon={<UploadFileOutlinedIcon />} sx={{ ...btn, color: "#42494E" }} disabled={!!busy}
        onClick={() => fileRef.current?.click()}>Importuoti iš Excel</Button>
    </Stack>
  );
  const template = <Button disabled={!!busy} onClick={() => run("tpl", downloadTemplate)}
    sx={{ textTransform: "none", color: "#45545C", fontSize: 13, textDecoration: "underline", textUnderlineOffset: "3px" }}>
    Atsisiųsti darbuotojų sąrašo šabloną (.xlsx)</Button>;
  const stickyName = { position: "sticky", left: 0, zIndex: 2, bgcolor: "#fff", borderRight: `1px solid ${C.line}` };
  const gridCols = `${NAME_W}px ${SUM_W}px repeat(${days.length}, ${DAY_W}px) ${TOT.map((t) => `${t[2]}px`).join(" ")}`;
  const stickySum = { position: "sticky", left: NAME_W, zIndex: 2, borderRight: "1px solid #D5DCE8", boxShadow: "4px 0 8px -6px rgba(16,24,40,.25)" };

  return (
    <Box sx={{ bgcolor: "#F7F8FA", minHeight: "100vh", pb: 8 }}>
      <Helmet>
        <title>Darbo laiko apskaitos žiniaraštis (tabelis) | DokSkenas</title>
        <meta name="description" content="Pildykite tabelį internetu nemokamai, be registracijos. Įkelkite darbuotojų sąrašą, pažymėkite atostogas ar ligą ir atsisiųskite žiniaraštį „Excel“ arba PDF formatu." />
      </Helmet>

      <Box sx={{ maxWidth: 1440, mx: "auto", px: { xs: 1.5, md: 3 }, pt: { xs: 3, md: 5 } }}>
        <Typography component="h1" sx={{ fontSize: { xs: 26, md: 34 }, fontWeight: 800, color: C.text, letterSpacing: "-.02em" }}>
          Darbo laiko apskaitos žiniaraštis (tabelis)</Typography>
        <Typography sx={{ color: C.sub, mt: 1, fontSize: {xs:15,md:16} }}>
          Pildykite tabelį internetu nemokamai, be registracijos. Užpildytą žiniaraštį atsisiųskite „Excel“ arba PDF formatu.</Typography>
        <Box sx={{ display:"flex", gap:2, alignItems:"center", flexWrap:"wrap", mt:1.5, mb:3.5,
          "& a":{fontSize:14,color:"#344A50",textUnderlineOffset:"4px"} }}>
          <a href="#pildymas">Kaip pildyti?</a><a href="#zymejimai">Sutartiniai žymėjimai</a>
          <Stack direction="row" alignItems="center" gap={0.6} sx={{ color:"#535C64",fontSize:13 }}>
            <LockOutlinedIcon sx={{fontSize:15}}/>Duomenys lieka šioje naršyklėje</Stack>
        </Box>
        <input ref={fileRef} type="file" accept=".xlsx" hidden onChange={onFile} />
        <Box sx={{ display:"flex", alignItems:"center", gap:1.5, flexWrap:"wrap",
          "& > .period":{ bgcolor:"white", justifyContent:"space-between", width:{xs:"100%",sm:"auto"} } }}>
          <Stack className="period" direction="row" alignItems="center" sx={{ border: `1px solid ${C.line}`, borderRadius: 2, height: 38 }}>
            <IconButton size="small" onClick={() => move(-1)} aria-label="Ankstesnis mėnuo"><ChevronLeftIcon /></IconButton>
            <Typography sx={{ minWidth: 150, textAlign: "center", fontWeight: 500, fontSize: 15, color: C.text }}>
              {y} m. {MONTHS_NOM[m - 1]}</Typography>
            <IconButton size="small" onClick={() => move(1)} aria-label="Kitas mėnuo"><ChevronRightIcon /></IconButton>
          </Stack>
          <TextField size="small" label="Įmonės pavadinimas" value={state.company}
            onChange={(e) => setState((s) => ({ ...s, company: e.target.value }))}
            sx={{ width:{xs:"100%",sm:280}, "& .MuiInputBase-root":{ bgcolor:"white",borderRadius:"8px" } }} />
          <Box sx={{ ml:{sm:"auto"}, width:{xs:"100%",sm:"auto"}, display:{xs:"grid",sm:"flex"},gridTemplateColumns:"1fr 1fr",flexWrap:"wrap",gap:1, "& > button":{gridColumn:"1 / -1"}, "@media(max-width:379px)":{gridTemplateColumns:"1fr"}, "& button":{px:{xs:0.5,sm:2},fontSize:{xs:13,sm:14}} }}>
            {actions}
            <Button variant="outlined" disabled={!hasRows || !!busy} startIcon={<FileDownloadOutlinedIcon />} endIcon={<ExpandMoreIcon />}
              aria-haspopup="menu" aria-expanded={!!downloadEl} onClick={e=>setDownloadEl(e.currentTarget)}
              sx={{ ...btn, color:C.text, borderColor:"#CCD1D5", bgcolor:"white",width:{xs:"100%",sm:"auto"} }}>
              {busy==="xlsx" || busy==="pdf" ? "Ruošiama…" : "Atsisiųsti"}</Button>
          </Box>
        </Box>
        <Menu anchorEl={downloadEl} open={!!downloadEl} onClose={()=>setDownloadEl(null)} disableScrollLock
          anchorOrigin={{ vertical:"bottom",horizontal:"right" }} transformOrigin={{vertical:"top",horizontal:"right"}}
          PaperProps={{sx:{mt:1,borderRadius:"12px",width:310,maxWidth:"calc(100vw - 32px)"}}}>
          <MenuItem onClick={()=>{setDownloadEl(null);doExport("xlsx")}} sx={{gap:1.5,whiteSpace:"normal",alignItems:"flex-start"}}>
            <FileDownloadOutlinedIcon sx={{color:"#237456"}}/><Box>Excel (.xlsx)
              <Typography sx={{fontSize:13,color:C.sub}}>Paslėptame lape saugomi ir kitų mėnesių duomenys.</Typography></Box></MenuItem>
          <MenuItem onClick={()=>{setDownloadEl(null);doExport("pdf")}} sx={{gap:1.5,alignItems:"flex-start"}}>
            <PictureAsPdfOutlinedIcon sx={{color:"#BA4141"}}/><Box>PDF
              <Typography sx={{fontSize:13,color:C.sub}}>Tik pasirinktas mėnuo</Typography></Box></MenuItem>
        </Menu>
          <Box sx={{ mt: 2, bgcolor: "#fff", border: `1px solid ${C.line}`, borderRadius: 3, overflow: "hidden" }}>
            <Box sx={{ overflowX: "auto", userSelect: "none" }}>
              <Box sx={{ display: "grid", gridTemplateColumns: gridCols, minWidth: "max-content" }}>
                {/* antraštė */}
                <Box sx={{ ...stickyName, zIndex: 3, px: 2, display: "flex", alignItems: "center", bgcolor: C.head, borderBottom: `1px solid ${C.line}` }}>
                  <Typography sx={{ fontSize: 12, fontWeight: 700, color: C.sub }}>Darbuotojas</Typography>
                </Box>
                <Box sx={{ ...stickySum, zIndex: 3, px: 1, display: "flex", alignItems: "center", justifyContent: "flex-end", bgcolor: "#E9EEF7", borderBottom: `1px solid ${C.line}` }}>
                  <Tooltip arrow title="Dirbtos valandos / mėnesio norma pagal darbuotojo darbo dienas (be švenčių, prieššventinė diena – 1 val. trumpesnė). Žemiau – kiek dirbta daugiau ar mažiau, atostogų, ligos ir kitų nebuvimų dienas atėmus iš normos.">
                    <Typography sx={{ fontSize: 11, fontWeight: 700, color: C.sub, lineHeight: 1.15, textAlign: "right", cursor: "help" }}>{narrow ? "Val. / norma" : "Dirbta / norma, val."}</Typography>
                  </Tooltip>
                </Box>
                {days.map((day) => (
                  <Box key={day.d} sx={{ py: 0.75, bgcolor: C.head, borderBottom: `1px solid ${C.line}` }}><DayHead day={day} /></Box>
                ))}
                {TOT.map(([k, l], i) => (
                  <Box key={k} sx={{ px: 0.75, display: "flex", alignItems: "center", justifyContent: k === "abs" ? "flex-start" : "flex-end",
                    bgcolor: "#E9EEF7", borderBottom: `1px solid ${C.line}`, borderLeft: i === 0 ? "1px solid #D5DCE8" : 0 }}>
                    <Typography sx={{ fontSize: 11, fontWeight: 700, color: C.sub, lineHeight: 1.15, textAlign: k === "abs" ? "left" : "right" }}
                      dangerouslySetInnerHTML={{ __html: l }} />
                  </Box>
                ))}

                {!hasRows && <>
                  <Box aria-hidden sx={{...stickyName,minHeight:56}} />
                  <Box aria-hidden sx={{...stickySum,bgcolor:"#F5F7FB"}} />
                  {days.map(day=><Box aria-hidden key={day.date} sx={{borderRight:"1px solid #E4E7EC",
                    bgcolor:day.holiday?"#FAF7FF":day.wd>4?"#FFF9F9":"white"}}/>)}
                  {TOT.map(([k])=><Box aria-hidden key={k} sx={{bgcolor:"#F8FAFC",borderLeft:"1px solid #E4E7EC"}}/>)}
                </>}
                {/* eilutės */}
                {state.employees.map((emp) => {
                  const eo = over[emp.id];
                  const t = totals(emp, days, eo);
                  return [
                    <Box key={`${emp.id}-n`} sx={{ ...stickyName, px: 1.5, py: 0.75, display: "flex", alignItems: "center", gap: 0.5, borderBottom: `1px solid ${C.line}` }}>
                      <Box sx={{ minWidth: 0, flex: 1 }}>
                        <Typography noWrap sx={{ fontSize: 13.5, fontWeight: 700, color: C.text }}>{emp.name}</Typography>
                        <Typography noWrap sx={{ fontSize: 11.5, color: C.mute, display: { xs: "none", sm: "block" } }}>
                          {[emp.position, `${fmtH(num(emp.workload))} et.`, `${fmtH(num(emp.hours))} val./d.`].filter(Boolean).join(" · ")}</Typography>
                      </Box>
                      <IconButton size="small" onClick={(e) => setRowMenu({ el: e.currentTarget, emp })} aria-label="Veiksmai">
                        <MoreVertIcon sx={{ fontSize: 18 }} /></IconButton>
                    </Box>,
                    <Box key={`${emp.id}-s`} sx={{ ...stickySum, px: 1, bgcolor: "#F5F7FB", borderBottom: `1px solid ${C.line}`, display: "flex",
                      flexDirection: "column", alignItems: "flex-end", justifyContent: "center" }}>
                      <Typography sx={{ fontSize: 13.5, fontWeight: 750, color: C.text, whiteSpace: "nowrap" }}>
                        {fmtH(t.wh) || 0}<Box component="span" sx={{ color: C.mute, fontWeight: 500 }}> / {fmtH(t.norm) || 0}</Box></Typography>
                      <Typography sx={{ fontSize: 11, fontWeight: 650, color: t.diff > 0 ? "#B54708" : t.diff < 0 ? "#B42318" : "#067647" }}>
                        {t.diff > 0 ? `+${fmtH(t.diff)} val.` : t.diff < 0 ? `−${fmtH(-t.diff)} val.` : "atitinka"}</Typography>
                    </Box>,
                    ...days.map((day) => {
                      const c = cellOf(emp, day, eo);
                      const info = CODES[c.code] || {};
                      const I = ICONS[c.code];
                      const absent = !info.worked && I;
                      const trip = c.code === "K";
                      const def = defaultDay(emp, day);
                      const dev = info.worked && Math.abs(num(c.h) - (def.code === "FD" ? def.h : 0)) >= 0.01;
                      const mk = [num(c.n) > 0 && "N", num(c.o) > 0 && "V"].filter(Boolean);
                      const s = inSel(emp, day.d);
                      const tip = `${cap(MONTHS_GEN[m - 1])} ${day.d} d., ${WD_FULL[day.wd]}${day.holiday ? ` · ${day.holiday}` : ""} – ${
                        info.worked ? `${trip ? "komandiruotė, " : ""}${fmtH(c.h) || 0} val.${num(c.n) ? `, iš jų naktį ${fmtH(c.n)}` : ""}${num(c.o) ? `, viršvalandžiai ${fmtH(c.o)}` : ""}` : info.l}${c.edited ? " (pakeista)" : ""}`;
                      return (
                        <Tooltip key={`${emp.id}-${day.d}`} title={tip} disableInteractive arrow placement="top" enterDelay={400}>
                          <Box onMouseDown={down(emp, day.d)} onMouseEnter={enter(emp, day.d)}
                            sx={{ position: "relative", height: 52, borderBottom: "1px solid #EDF0F5", borderRight: "1px solid #F2F4F7",
                              borderLeft: day.wd === 0 ? "2px solid #D5DCE6" : 0, display: "grid", placeItems: "center", cursor: "pointer",
                              bgcolor: s ? "#D1E0FF" : c.code === "-" ? "#F9FAFB" : absent ? info.col : day.holiday ? "#FBF8FF" : day.wd >= 5 ? "#FFFBFB" : "#fff",
                              boxShadow: absent && !s ? "inset 0 0 0 1px rgba(255,255,255,.55)" : "none",
                              "&:hover": { outline: "2px solid #6484E6", outlineOffset: -2, zIndex: 1 } }}>
                            {c.code === "-" ? <Box sx={{ color: "#D0D5DD" }}>–</Box>
                              : absent ? (
                                <Stack alignItems="center" sx={{ color: s ? info.col : "#FFFFFF", lineHeight: 1 }}>
                                  <I sx={{ fontSize: 18 }} />
                                  <Box sx={{ fontSize: 9, fontWeight: 800, mt: 0.25 }}>{c.code}</Box>
                                </Stack>
                              ) : info.worked && num(c.h) > 0 ? (
                                <Stack alignItems="center" gap={0.2}>
                                  {trip && <FlightTakeoffIcon sx={{ fontSize: 12, color: "#1E3A6E", mb: -0.2 }} />}
                                  <Box sx={{ width: 30, height: 21, borderRadius: 1.1, display: "grid", placeItems: "center", fontSize: 11.5, fontWeight: 800,
                                    bgcolor: dev ? "#FEDF89" : "#C7D7FE", color: dev ? "#93370D" : "#1E3A8A", border: `1px solid ${dev ? "#FDB022" : "#98B4FA"}` }}>
                                    {fmtH(c.h)}</Box>
                                  {mk.length > 0 && (
                                    <Stack direction="row" gap={0.3} sx={{ lineHeight: 1 }}>
                                      {mk.map((t) => <Box key={t} sx={{ fontSize: 8.5, fontWeight: 800, color: MARK_COL[t] }}>{t}</Box>)}
                                    </Stack>
                                  )}
                                </Stack>
                              ) : null}
                            {c.edited && (
                              <Box sx={{ position: "absolute", top: 0, right: 0, width: 0, height: 0, borderTop: "9px solid #F79009", borderLeft: "9px solid transparent" }} />
                            )}
                          </Box>
                        </Tooltip>
                      );
                    }),
                    ...TOT.map(([k], i) => {
                      const v = k === "abs" ? absText(t.abs) : t[k];
                      const color = C.sub;
                      return (
                        <Box key={`${emp.id}-${k}`} sx={{ px: 0.75, display: "flex", alignItems: "center", justifyContent: k === "abs" ? "flex-start" : "flex-end",
                          bgcolor: "#F5F7FB", borderBottom: `1px solid ${C.line}`, borderLeft: i === 0 ? "1px solid #D5DCE8" : 0 }}>
                          <Typography sx={{ fontSize: k === "abs" ? 11.5 : 13, fontWeight: 600, color }}>
                            {k === "abs" ? v || "–" : fmtH(v) || (k === "wd" ? "0" : "")}
                          </Typography>
                        </Box>
                      );
                    }),
                  ];
                })}
              </Box>
            </Box>
            <Stack direction="row" justifyContent="space-between" alignItems="center" flexWrap="wrap" gap={1} sx={{ px: 2, py: 1.25, borderTop: `1px solid ${C.line}` }}>
              {hasRows ? <Typography sx={{fontSize:13,color:C.sub}}>
                Pasirinkite dieną arba pele pažymėkite kelias dienas iš eilės.{" "}
                <a href="#zymejimai" style={{color:"#344A50",textUnderlineOffset:3}}>Ką reiškia kodai?</a>
              </Typography> : <Box sx={{fontSize:13,color:C.sub}}>
                Pridėkite darbuotoją arba įkelkite sąrašą iš Excel.{" "}{template}
              </Box>}
              <Button variant="text" size="small" startIcon={<DeleteOutlineIcon/>}
                disabled={!canClear || !!busy} onClick={()=>setConfirmClear(true)}
                sx={{ml:"auto",textTransform:"none",color:"#6A4545","&:hover":{color:"#B42318",bgcolor:"#FFF2F1"}}}>
                Viską išvalyti
              </Button>
            </Stack>
          </Box>
        <Dialog open={confirmClear} onClose={()=>setConfirmClear(false)} aria-labelledby="clear-title" aria-describedby="clear-desc" maxWidth="xs" fullWidth>
          <DialogTitle id="clear-title">Išvalyti visų mėnesių duomenis?</DialogTitle>
          <DialogContent id="clear-desc">Iš šios naršyklės bus pašalintas įmonės pavadinimas, darbuotojų sąrašas ir visų mėnesių tabeliai. Šio veiksmo atšaukti negalėsite. Jei norite išsaugoti kopiją, pirmiausia atsisiųskite Excel failą.</DialogContent>
          <DialogActions sx={{px:2,pb:2}}>
            <Button autoFocus sx={{textTransform:"none",color:C.text}} onClick={()=>setConfirmClear(false)}>Atšaukti</Button>
            <Button variant="contained" color="error" disableElevation sx={{textTransform:"none"}} onClick={clearAll}>Taip, išvalyti</Button>
          </DialogActions>
        </Dialog>

        {/* CTA */}
        <Box sx={{ mt: 3, p: { xs: 2.5, md: 3.5 }, borderRadius: 3, color: "#fff", display: "flex", flexWrap: "wrap", alignItems: "center", gap: 2.5,
          background: "linear-gradient(120deg, #1D3D8F 0%, #2E6BE6 100%)" }}>
          <Box sx={{ flex: 1, minWidth: "min(260px,100%)" }}>
            <Typography sx={{ fontSize: { xs: 19, md: 22 }, fontWeight: 800 }}>Pildote tabelius kiekvieną mėnesį?</Typography>
            <Typography sx={{ fontSize: 14.5, opacity: 0.92, mt: 0.75, maxWidth: 760 }}>
              DokSkeno darbo užmokesčio (DU) modulis pagal darbo grafikus ir darbuotojų prašymus automatiškai užpildo tabelį,
              apskaičiuoja atlyginimus bei atostoginius ir parengia SAM, GPM313 ir SDUP formas.
              Užsisakę visą DU modulį, galėsite sudaryti pamainų grafikus ir taikyti suminę darbo laiko apskaitą.
              Pereidami iš kitos programos, duomenis galėsite perkelti iš „Sodros“ ir EDS ataskaitų.</Typography>
          </Box>
          <Button component={RouterLink} to="/darbo-uzmokescio-apskaita" variant="contained" disableElevation
            sx={{ textTransform: "none", fontWeight: 500, fontSize: 15, px: 3, py: 1.25, borderRadius: 2.5, bgcolor: "#fff", color: "#1D3D8F",
              "&:hover": { bgcolor: "#EFF4FF" } }}>Apie DU modulį <span aria-hidden="true">&nbsp;→</span></Button>
        </Box>

        <Box component="article" sx={{mt:{xs:5,md:7},display:"grid",gridTemplateColumns:{xs:"1fr",md:"1fr 1fr"},gap:{xs:4,md:7},
          color:C.text,"& h2":{m:0,mb:2,fontSize:{xs:22,md:25},lineHeight:1.25,letterSpacing:"-.025em",scrollMarginTop:100},
          "& h3":{fontSize:18,mt:3,mb:1},"& p, & li":{fontSize:15.5,color:C.sub,lineHeight:1.65,my:1},
          "& ol":{pl:2.5},"& summary":{cursor:"pointer",fontWeight:600,py:1.5},"& details":{borderBottom:"1px solid #DDE1E4"} }}>
          <Box>
            <Typography component="h2" id="zymejimai" sx={{ fontSize: 22, fontWeight: 800, color: C.text, mb: 1.5 }}>
              Darbo laiko apskaitos žiniaraščio sutartiniai žymėjimai</Typography>
            <Box sx={{ bgcolor: "#fff", border: `1px solid ${C.line}`, borderRadius: 3, overflow: "hidden" }}>
              {Object.entries(CODES).map(([c, info], i) => (
                <Stack key={c} direction="row" alignItems="center" gap={1.5} sx={{ px: 2, py: 0.9, borderTop: i ? `1px solid ${C.line}` : 0 }}>
                  <Box sx={{ minWidth: 38, height: 26, borderRadius: 1.25, display: "grid", placeItems: "center", fontSize: 12.5, fontWeight: 800,
                    color: info.col, bgcolor: info.bg, border: `1px solid ${info.col}22` }}>{c}</Box>
                  <Box sx={{ width: 24, display: "grid", placeItems: "center" }}><AbsBadge code={c} size={22} /></Box>
                  <Typography sx={{ fontSize: 14, color: C.text }}>{info.l}</Typography>
                </Stack>
              ))}
            </Box>
          </Box>
          <Box>
            <h2 id="pildymas">Kaip pildyti darbo laiko apskaitos žiniaraštį?</h2>
            <p>Darbo grafike nurodoma, kada darbuotojas turėtų dirbti. Darbo laiko apskaitos žiniaraštyje (tabelyje) žymite faktiškai dirbtas valandas ir neatvykimo į darbą priežastis.</p>
            <ol>
              <li>Pasirinkite mėnesį. Pridėkite darbuotoją ir nurodykite, kuriomis dienomis ir po kiek valandų jis dirba.</li>
              <li>Patikrinkite pagal grafiką užpildytas dienas. Pakoreguokite dirbtas valandas, pažymėkite atostogas, ligą ar komandiruotes.</li>
              <li>Palyginkite dirbtas valandas su norma. Mėnesio suvestinę rasite dešinėje lentelės pusėje.</li>
            </ol>
            <h3>Tabelio pildymo pavyzdys</h3>
            <p>Darbuotojas dirba po 8 valandas nuo pirmadienio iki penktadienio. Trečiadienį jis atostogavo. Jei tą savaitę nėra švenčių ar sutrumpintų dienų, tabelis atrodys taip.</p>
            <Box component="table" sx={{width:"100%",borderCollapse:"collapse",textAlign:"center",fontSize:14,
              "& th, & td":{p:1,borderBottom:"1px solid #DDE1E4"},"& th":{color:C.sub,fontWeight:500}}}>
              <thead><tr>{["Pr","An","Tr","Kt","Pn","Iš viso"].map(v=><th key={v} scope="col">{v}</th>)}</tr></thead>
              <tbody><tr><td>8</td><td>8</td><td style={{color:"#0876B9",background:"#E9F7FF"}}>A</td><td>8</td><td>8</td><td><b>32 val.</b></td></tr></tbody>
            </Box>
            <p>Darbuotojas dirbo 4 dienas po 8 valandas, iš viso 32 valandas. Trečiadienį pažymėjus atostogas (A), įrankis skaičiuodamas mėnesio skirtumą iš normos atima 8 valandas. Taigi 32 dirbtos valandos atitinka pakoreguotą normą.</p>
            <Box sx={{mt:4}}>
            <h2>Dažniausi klausimai apie tabelio pildymą</h2>
            <details><summary>Kaip įkelti darbuotojų sąrašą iš „Excel“ failo?</summary>
              <p>Atsisiųskite darbuotojų sąrašo šabloną. Vietoj pavyzdinių įrašų įrašykite savo darbuotojų duomenis ir išsaugokite failą (.xlsx). Virš lentelės pasirinkite „Importuoti iš Excel“ ir įkelkite failą.</p>
              {hasRows && template}</details>
            <details><summary>Kaip pažymėti kelių dienų atostogas?</summary>
              <p>Darbuotojo eilutėje pele pažymėkite laikotarpį ir pasirinkite „Kasmetinės atostogos“ (A). Pasirinktame laikotarpyje įrankis atostogas pažymi tik darbo dienomis. Poilsio ir švenčių dienų žymėjimai nesikeičia.</p></details>
            <details><summary>Kaip tęsti darbą kitą mėnesį?</summary>
              <p>Toje pačioje naršyklėje spustelėkite rodyklę šalia mėnesio pavadinimo. Jei duomenys išsaugoti naršyklėje, darbuotojų iš naujo įvesti nereikės. Atsarginei kopijai pasirinkite „Atsisiųsti“ ir „Excel (.xlsx)“.</p></details>
            <details><summary>Kuo skiriasi „Excel“ ir PDF failai?</summary>
              <p>Jei norite pasidalyti tik pasirinkto mėnesio tabeliu, rinkitės PDF. „Excel“ faile yra paslėptas lapas su visų išsaugotų mėnesių duomenimis. Įkėlus failą iš naujo, duomenys atkuriami iš šio lapo. Pakeitimai, atlikti tik matomame lape, neperkeliami.</p></details>
            <details><summary>Kaip pildyti tabelį darbuotojui, kuriam taikoma suminė darbo laiko apskaita?</summary>
              <p>Šis tabelio generatorius skirtas tik standartinei darbo laiko apskaitai. Suminė darbo laiko apskaita galima tik naudojantis mokamu <RouterLink to="/darbo-uzmokescio-apskaita">DokSkeno darbo užmokesčio moduliu</RouterLink>.</p></details>
            </Box>
          </Box>
        </Box>
      </Box>

      <EmployeeDialog open={!!dlg} emp={dlg?.emp} onClose={() => setDlg(null)} onSave={saveEmp} />
      {dayOpen && <DayDialog sel={sel} emp={selEmp} days={days} over={selEmp ? over[selEmp.id] : null}
        onApply={apply} onReset={resetSel} onClose={closePop} />}
      <Menu open={!!rowMenu} anchorEl={rowMenu?.el} onClose={() => setRowMenu(null)} disableScrollLock>
        <MenuItem onClick={() => { setDlg({ emp: rowMenu.emp }); setRowMenu(null); }} sx={{ fontSize: 14 }}>
          <EditOutlinedIcon sx={{ fontSize: 18, mr: 1, color: C.mute }} />Redaguoti</MenuItem>
        <MenuItem onClick={() => { resetEmpMonth(rowMenu.emp); setRowMenu(null); }} sx={{ fontSize: 14 }}>
          <RestartAltIcon sx={{ fontSize: 18, mr: 1, color: C.mute }} />Grąžinti mėnesį pagal grafiką</MenuItem>
        <MenuItem onClick={() => { removeEmp(rowMenu.emp); setRowMenu(null); }} sx={{ fontSize: 14, color: "#B42318" }}>
          <DeleteOutlineIcon sx={{ fontSize: 18, mr: 1 }} />Pašalinti</MenuItem>
      </Menu>
      <Snackbar open={!!msg} autoHideDuration={4500} onClose={() => setMsg(null)} anchorOrigin={{ vertical: "bottom", horizontal: "center" }}>
        {msg ? <Alert severity={msg.sev} onClose={() => setMsg(null)} variant="filled" sx={{ borderRadius: 2 }}>{msg.text}</Alert> : <span />}
      </Snackbar>
    </Box>
  );
}
