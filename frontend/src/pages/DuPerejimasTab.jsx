import { Fragment, cloneElement, memo, useCallback, useEffect, useRef, useState } from "react";
import {
  Alert, Autocomplete, Box, Button, Checkbox, Chip, CircularProgress, Collapse, Dialog, DialogActions, DialogContent,
  DialogTitle, FormControlLabel, IconButton, LinearProgress, MenuItem, Paper, Radio, RadioGroup, Table, TableBody,
  Switch, TableCell, TableContainer, TableHead, TablePagination, TableRow, TextField, ToggleButton, ToggleButtonGroup, Tooltip,
  Typography,
} from "@mui/material";
import CloseIcon from "@mui/icons-material/Close";
import ArrowDropDownIcon from "@mui/icons-material/ArrowDropDown";
import AddIcon from "@mui/icons-material/Add";
import ArrowForwardIcon from "@mui/icons-material/ArrowForward";
import CheckCircleIcon from "@mui/icons-material/CheckCircle";
import CheckIcon from "@mui/icons-material/Check";
import CancelOutlinedIcon from "@mui/icons-material/CancelOutlined";
import DeleteOutlineIcon from "@mui/icons-material/DeleteOutline";
import DownloadIcon from "@mui/icons-material/Download";
import ExpandLessIcon from "@mui/icons-material/ExpandLess";
import ExpandMoreIcon from "@mui/icons-material/ExpandMore";
import HelpOutlineIcon from "@mui/icons-material/HelpOutline";
import RadioButtonUncheckedIcon from "@mui/icons-material/RadioButtonUnchecked";
import UploadFileIcon from "@mui/icons-material/UploadFile";
import WarningAmberOutlinedIcon from "@mui/icons-material/WarningAmberOutlined";
import { useNavigate } from "react-router-dom";
import { DatePicker, LocalizationProvider } from "@mui/x-date-pickers";
import { AdapterDayjs } from "@mui/x-date-pickers/AdapterDayjs";
import { CalendarIcon } from "@mui/x-date-pickers/icons";
import dayjs from "dayjs";
import "dayjs/locale/lt";

import { apiError, payrollApi } from "../api/payroll";
import { MonthDaysDialog, isMonthly, rulesLabel } from "./payroll/MonthDaysEditor"; // ⚠ pataisyk kelią, jei MonthDaysEditor kitur

const STEPS = ["Ataskaitos", "Darbuotojai", "Patvirtinimas"];
const SHOW_ACCOUNTING = false;                       // DK įrašai perėjimui - kai bus pilna apskaita
const surfaceSx = { borderRadius: 3, border: "1px solid", borderColor: "divider", boxShadow: "none" };
const ym = (d) => String(d || "").slice(0, 7);
const MONEY_FMT = new Intl.NumberFormat("lt-LT", { style: "currency", currency: "EUR" });    // vienas formatuotojas (greičiau)
const money = (v) => MONEY_FMT.format(Number(v || 0));
const menuProps = { MenuProps: { disableScrollLock: true } };

const WORK_MODES = [
  ["01", "Nekintanti darbo dienos (pamainos) trukmė"],
  ["02", "Suminė darbo laiko apskaita"],
  ["03", "Lankstus darbo grafikas"],
  ["04", "Suskaidytos darbo dienos laiko režimas"],
  ["05", "Individualus darbo laiko režimas"],
];
const NPD = [["standard", "Taikomas"], ["none", "Netaikomas"], ["d30_55", "30–55 % dalyvumo"], ["d0_25", "0–25 % dalyvumo"]];
const GRINDYS = [["applies", "Taikomos"], ["other_employer", "Netaikomos – dirba pas kitą darbdavį"], ["pension", "Netaikomos – gauna pensiją"],
  ["under_24", "Netaikomos – jaunesnis nei 24 m."], ["participation", "Netaikomos – 0–55 % dalyvumo"],
  ["childcare", "Netaikomos – gauna vaiko priežiūros išmoką"]];
// Alga mažesnė už minimalų valandinį atlygį (MVA) pagal nurodytą darbo laiką -> darbo laikas greičiausiai neteisingas
function lowPay(p, mva) {
  const base = Number(p.base_amount), m = Number(mva || 0);
  if (!(base > 0) || !m || !p.employed || !p.include) return null;
  if (p.pay_form === "hourly") return base < m ? { hourly: true } : null;
  const monthHours = Number(p.weekly_hours || 40) * 52 / 12;
  if (base / monthHours >= m) return null;
  const maxH = base / m;
  return { monthHours: Math.round(monthHours), maxHours: maxH.toFixed(1).replace(".", ","),
    text: `Alga ${String(base).replace(".", ",")} € – tai daugiausiai ${maxH.toFixed(1).replace(".", ",")} val. per mėnesį `
      + `(min. valandinis atlygis ${String(m).replace(".", ",")} €), o nurodyta ${String(p.weekly_hours || 40).replace(".", ",")} val./sav. `
      + `(≈ ${Math.round(monthHours)} val./mėn.). Nurodykite tikrą darbo laiką – mažai valandų dirbantiems patogiausia „Tam tikromis mėnesio dienomis“.` };
}

const HELP = {
  profession: "Profesija iš Lietuvos profesijų klasifikatoriaus (6 skaitmenys). Pagal ją sudaromos pareigybių grupės – SDUP ir darbo apmokėjimo sistemai.",
  salary: "Pareiginė alga pagal darbo sutartį už mėnesį (bruto, be premijų). Valandiniam apmokėjimui – įkainis už valandą. Pasiūlyta pagal Sodrą – patikrinkite.",
  sickFrom: "Kada prasidėjo nedarbingumas. Darbdavys moka už 2 pirmąsias ligos dienas, toliau – Sodra. Jei kuri iš jų patenka į DU pradžią, DokSkenas ją apmokės automatiškai.",
  sickPaid: "Ligos išmoka iš darbdavio lėšų už dienas iki DU pradžios, kurią išmokėjo sena programa. Reikalinga NP-SD2 pranešimui Sodrai (jei jo dar nepateikė sena programa).",
  week: "Kuriomis dienomis ir kiek valandų dirba. Numatytoji – Pr–Pn po lygiai pagal normą. Norma = dienų valandų suma. Jei dirba ne kas savaitę (pvz. 1-ą mėnesio pirmadienį) – pasirinkite „Tam tikromis mėnesio dienomis“.",
  regime: "Kas savaitę – tomis pačiomis savaitės dienomis (standartinė apskaita). Mėnesio dienomis – pvz. kiekvieno mėnesio 1-ą pirmadienį (standartinė). Pamainomis – pagal grafikus, valandos sumuojamos per apskaitinį laikotarpį (suminė).",
  leaveDays: "Įstatymo minimumas – 20 darbo dienų (6 d. savaitei – 24). Pakeiskite tik jei sutartyje daugiau. Papildomos dienos už vaikus, neįgalumą ar stažą pridedamos automatiškai.",
  gpmYtd: "Išskaičiuotas GPM už šių metų mėnesius iki perėjimo – iš senos programos. Reikia metinei GPM312: iš GPM313 matome tik visos įmonės sumą, o darbuotojams NPD taikomas skirtingai.",
  transition: "Kur darbuotojas yra pirmą DU dieną DokSkene. Jei atostogose ar serga – nurodykite iki kada, kad nebūtų apmokėta dar kartą.",
  prepaid: "Atostoginiai už DU mėnesio dienas, kuriuos jau išmokėjo sena programa – DokSkenas jų nemokės dar kartą.",
  pension: "Kaupia pensijai II pakopoje – nustatyta pagal Sodros įmokų tarifą.",
  singleParent: "Vienas augina vaiką iki 14 m. – teisė į ilgesnes atostogas ir papildomas poilsio dienas.",
  payOnce: "Darbuotojo prašymu DU mokamas vieną kartą per mėnesį (DK 139 str.) – avansas nemokamas.",
  advance: "Kiek avanso mokėsite kas mėnesį DokSkene. Tuščia – pagal įmonės nustatymus (avanso procentas). Jei įvesite – laikysime, kad toks avansas už paskutinį mėnesį jau išmokėtas.",
  email: "Reikalingas kvietimui į eSavitarną. Galite įvesti ir vėliau kortelėje.",
  norm: "Vidutinė savaitės norma iš darbo sutarties: visu etatu – 40, puse etato – 20. Jei sutartyje nurodyta per mėnesį ar apskaitinį laikotarpį – padalinkite valandas iš to laikotarpio savaičių skaičiaus (pvz. 488 val. per 3 mėn. ≈ 40 val.).",
  mode: "Darbo laiko režimas pagal darbo sutartį ar darbo tvarkos taisykles. Kodai – kaip Sodros SDUP.",
  vacation: "Kiek kasmetinių atostogų dienų liko dieną prieš perėjimą (iš senos programos), pvz. 12,5.",
  unpaid: "Kiek DU (į rankas) perėjimo dienai dar neišmokėta, pvz. praėjusio mėnesio atlyginimas. Pasiūlyta automatiškai, jei DU mokamas kitą mėnesį.",
  npd: "Nustatyta pagal GPM313: jei GPM lygus 20 % nuo išmokų – NPD netaikytas.",
  disability: "Ar darbuotojui nustatytas 0–55 % dalyvumo lygis (neįgalumas). Nuo jo priklauso atostogų trukmė (25 d.). Nepriklauso nuo NPD taikymo.",
  vdu: "Vidutinis darbo užmokestis iš senos programos – rasite atostoginių skaičiavime arba VDU pažymoje. Standartinei apskaitai – už dieną, suminei ar valandiniam – už valandą. Neįvedus skaičiuosime iš Sodros duomenų: į juos patenka atostoginiai ir premijos, todėl pirmų 3 mėn. atostoginiai ir ligos išmoka gali būti netikslūs.",
  children: "Vaikai reikalingi papildomoms poilsio dienoms (mamadieniams), papildomoms atostogoms ir vaiko priežiūros atostogoms.",
  summedWorked: "Visos faktiškai dirbtos valandos šio apskaitinio laikotarpio mėnesiais iki perėjimo (įskaitant viršvalandžius, naktinį darbą, darbą poilsio ir švenčių dienomis, komandiruotes).",
  summedAbsence: "Atostogos, liga, mamadieniai, nemokamos ir mokymosi atostogos ir pan. – pagal grafiko valandas (atostogos savaitėmis – po 40 val. per savaitę). Prastovos neįskaitykite. Šios valandos sumažina normą.",
  summedPaidOt: "Tik jei sena programa šiame laikotarpyje jau sumokėjo viršvalandžius (pvz. dirbta ilgiau nei pamaina). Kitaip – 0.",
};

// ----------------------------------------------------------------------------------------------------
// Ataskaitos
// ----------------------------------------------------------------------------------------------------

function reportRows(data) {
  const s = data.summary || {};
  const files = s.files || [];
  const forms = (...f) => files.filter((x) => f.includes(String(x.form || "").replace(/-/g, "")));
  const sd = s.sdup_check || {};
  // dar neanalizuota (nėra failų / po „Pradėti iš naujo“) - reikalingi mėnesiai pagal DU pradžią
  const du = dayjs(data.du_start).startOf("month");
  const defFrom = du.subtract(1, "year").month(9).startOf("month");      // nuo praeitų metų spalio
  const monthsBetween = (a, b) => {
    const out = [];
    for (let d = a; d.isBefore(b); d = d.add(1, "month")) out.push({ ym: d.format("YYYY-MM"), ok: false });
    return out;
  };
  const income = s.checklist?.income || monthsBetween(defFrom, du);
  const gpm = s.checklist?.gpm313 || monthsBetween(du.startOf("year"), du);
  const from = s.history_from || (income.length ? defFrom.format("YYYY-MM-DD") : null);
  const period = from ? `${from} – šiandien` : "Kol kas nereikia";
  const year = Number(String(data.du_start).slice(0, 4));
  const months = (items, codes, manualKind) => {
    if (!items.length) return { state: "notneeded", text: "Kol kas nereikia" };
    const missing = items.filter((x) => !x.ok && !x.pending).map((x) => x.ym);
    const pending = items.filter((x) => !x.ok && x.pending).map((x) => x.ym);
    const manual = items.filter((x) => x.manual).map((x) => x.ym);
    const notes = [manual.length && `Įvesta ranka: ${manual.join(", ")}.`,
      pending.length && `${pending.join(", ")} – dar nepateikta (teikiama iki kito mėn. 15 d.), įkelsite vėliau.`].filter(Boolean).join(" ");
    const extra = { manualKind, missingMonths: missing, manualMonths: manual };
    if (!missing.length) return { state: "ok", text: manual.length ? "Įkelta / įvesta" : "Įkelta", issue: notes || undefined, ...extra };
    if (!forms(...codes).length && !manual.length) return { state: "missing", text: "Neįkelta", block: true, ...extra };
    return { state: "partial", text: `${items.length - missing.length - pending.length} iš ${items.length} mėn.`,
      issue: `Trūksta: ${missing.join(", ")}. ${notes}`.trim(), block: true, ...extra };
  };
  const s29 = !forms("S29").length ? { state: "missing", text: "Neįkelta", block: true }
    : sd.s29_fresh ? { state: "ok", text: "Įkelta" }
      : { state: "partial", text: "Pasenusi", issue: `Įkelta ataskaita ${sd.s29_date || ""} datai. Atsisiųskite šiandienos datai – kitaip sąrašas gali būti netikslus.` };
  return [
    { code: "S29", name: "S29 – apdraustųjų sąrašas", src: "Sodra · XML", why: "Darbuotojai, darbo pradžia, profesijos",
      period: "Šiandienos datai", ...s29, files: forms("S29") },
    { code: "S50", name: "S50 – SD įmokos", src: "Sodra · XML", why: "Atlyginimai, VDU, metų sumos", period,
      ...months(income, ["S50", "SAM"], "income"), files: forms("S50", "SAM") },
    { code: "S31", name: "S31 – apdraustųjų laikotarpiai", src: "Sodra · XML", why: "Priėmimo ir atleidimo datos", period,
      ...(forms("S31", "1SD").length ? { state: "ok", text: "Įkelta" }
        : s.checklist?.s31_needed === false ? { state: "notneeded", text: "Nereikia – visi darbuotojai yra S29" }
          : { state: "missing", text: "Neįkelta" }), files: forms("S31", "1SD") },
    { code: "GPM313", name: "GPM313 – mėnesio deklaracijos", src: "VMI EDS · FFDATA", why: "Išmokėtos sumos ir GPM",
      period: `Kiekvienas ${year} m. mėnuo iki DU pradžios`, ...months(gpm, ["GPM313"], "gpm313"), files: forms("GPM313") },
    { code: "S4S5", name: "S4, S5 – vaiko priežiūra, nemokamos atostogos", src: "Sodra · XML", why: "Tik jei tokių laikotarpių buvo",
      period, optional: true, ...(forms("S4", "S5", "9SD", "12SD").length ? { state: "ok", text: "Įkelta" } : { state: "optional", text: "Neįkelta" }),
      files: forms("S4", "S5", "9SD", "12SD") },
    { code: "S15", name: "S15 – nedarbingumo pažymėjimai", src: "Sodra · XML", why: "Tikslesnis VDU, liga perėjimo dieną",
      period: `${du.subtract(3, "month").format("YYYY-MM-DD")} – šiandien`, optional: true, recommended: true,
      ...(forms("S15").length ? { state: "ok", text: "Įkelta" } : { state: "optional", text: "Neįkelta" }),
      issue: !forms("S15").length && s.sick_suspect?.length
        ? `GPM313 rodo darbdavio apmokėtas ligos dienas (${s.sick_suspect.join(", ")}) – įkelkite S15, kad ligos dienos nebūtų įskaičiuotos į VDU.`
        : undefined,
      files: forms("S15") },
    { code: "GPM312", name: "GPM312 – metinė deklaracija", src: "VMI EDS · FFDATA", why: "Kitos išmokos gyventojams (nuoma ir pan.)",
      period: `${year - 1} m.`, optional: true,
      ...(forms("GPM312").length ? { state: "ok", text: "Įkelta" } : { state: "optional", text: "Neįkelta" }), files: forms("GPM312") },
  ];
}

const STATE_ICON = {
  ok: <CheckCircleIcon sx={{ fontSize: 18, color: "success.main" }} />,
  notneeded: <CheckCircleIcon sx={{ fontSize: 18, color: "text.disabled" }} />,
  partial: <WarningAmberOutlinedIcon sx={{ fontSize: 18, color: "warning.main" }} />,
  missing: <CancelOutlinedIcon sx={{ fontSize: 18, color: "error.main" }} />,
  optional: <RadioButtonUncheckedIcon sx={{ fontSize: 18, color: "text.disabled" }} />,
};
const STATE_COLOR = { ok: "success.main", notneeded: "text.secondary", partial: "warning.dark", missing: "error.main", optional: "text.secondary" };

// Trūkstami mėnesiai, kai failo nėra: GPM313 - išmokėta ir GPM; S50 - darbuotojų Sodros pajamos
function ManualMonthsDialog({ row, data, busy, onAction, onClose }) {
  const kind = row.manualKind;
  const saved = data.summary?.choices?.manual?.[kind] || {};
  const months = [...new Set([...(row.missingMonths || []), ...(row.manualMonths || []), ...Object.keys(saved)])].sort();
  const [vals, setVals] = useState(() => JSON.parse(JSON.stringify(saved)));
  const [err, setErr] = useState("");
  const people = (data.people || []).filter((p) => p.include || p.employed);
  const activeIn = (p, mo) => {
    const a = dayjs(`${mo}-01`), b = a.endOf("month").format("YYYY-MM-DD");
    return (!p.start_date || p.start_date <= b) && (!p.end_date || p.end_date >= a.format("YYYY-MM-DD"));
  };
  const setV = (mo, key, v) => setVals((o) => ({ ...o, [mo]: { ...(o[mo] || {}), [key]: v } }));
  const save = async () => {
    setErr("");
    const items = {};
    months.forEach((mo) => { items[mo] = vals[mo] && Object.values(vals[mo]).some((x) => x !== "" && x != null) ? vals[mo] : null; });
    const d = await onAction({ action: "manual_set", kind, items });
    if (d) onClose();
    else setErr("Nepavyko išsaugoti – patikrinkite sumas (klaidos aprašymas – puslapio viršuje)");
  };
  const cell = (mo, key, w = 110) => (
    <TextField size="small" value={vals[mo]?.[key] ?? ""} onChange={(e) => setV(mo, key, e.target.value)} placeholder="0,00"
      inputProps={{ inputMode: "decimal", style: { textAlign: "right", fontSize: 13, padding: "6px 8px" } }} sx={{ width: w }} />
  );
  return (
    <Dialog open onClose={onClose} maxWidth={kind === "income" && months.length > 2 ? "lg" : "sm"} fullWidth disableScrollLock>
      <DialogContent sx={{ pt: 2.5 }}>
        <Typography sx={{ fontSize: 16, fontWeight: 800 }}>
          {kind === "gpm313" ? "GPM313 sumos ranka" : "Sodros pajamos ranka"}</Typography>
        <Typography sx={{ fontSize: 12.5, color: "text.secondary", mt: 0.5, mb: 1.5, lineHeight: 1.6 }}>
          {kind === "gpm313"
            ? <>Sumas rasite ankstesnėje programoje arba VMI EDS pateiktoje GPM313: <b>5 laukelis</b> – išmokėta,
              {" "}<b>6 + 7 laukeliai</b> – GPM. Jei tą mėnesį atlyginimų nemokėjote – įveskite 0.</>
            : <>Kiekvieno darbuotojo atlyginimas (bruto), nuo kurio skaičiuotos Sodros įmokos – rasite ankstesnėje programoje
              arba SAM deklaracijoje. Nedirbusiems tą mėnesį palikite tuščią.</>}
        </Typography>
        {kind === "gpm313" ? (
          <Table size="small" sx={{ "& td, & th": { fontSize: 12.5, py: 0.5 } }}>
            <TableHead><TableRow><TableCell>Mėnuo</TableCell><TableCell align="right">Išmokėta (bruto)</TableCell>
              <TableCell align="right">GPM</TableCell></TableRow></TableHead>
            <TableBody>
              {months.map((mo) => (
                <TableRow key={mo}><TableCell>{mo}</TableCell>
                  <TableCell align="right">{cell(mo, "g5", 130)}</TableCell>
                  <TableCell align="right">{cell(mo, "gpm")}</TableCell></TableRow>
              ))}
            </TableBody>
          </Table>
        ) : (
          <Box sx={{ maxHeight: 460, overflow: "auto" }}>
            <Table size="small" stickyHeader sx={{ "& td, & th": { fontSize: 12.5, py: 0.5 } }}>
              <TableHead><TableRow><TableCell>Darbuotojas</TableCell>
                {months.map((mo) => <TableCell key={mo} align="right">{mo}</TableCell>)}</TableRow></TableHead>
              <TableBody>
                {people.filter((p) => months.some((mo) => activeIn(p, mo))).map((p) => (
                  <TableRow key={p.id}>
                    <TableCell>{p.first_name} {p.last_name}</TableCell>
                    {months.map((mo) => <TableCell key={mo} align="right">{activeIn(p, mo) ? cell(mo, p.person_code, 100) : "–"}</TableCell>)}
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </Box>
        )}
        {err && <Alert severity="error" sx={{ mt: 1.5, fontSize: 13 }}>{err}</Alert>}
      </DialogContent>
      <Box sx={{ px: 3, pb: 2, display: "flex", gap: 1, justifyContent: "flex-end" }}>
        <Button color="inherit" onClick={onClose} sx={{ textTransform: "none" }}>Atšaukti</Button>
        <Button variant="contained" disableElevation disabled={busy} onClick={save} sx={{ textTransform: "none", fontWeight: 700 }}>Išsaugoti</Button>
      </Box>
    </Dialog>
  );
}

function ReportsStep({ data, busy, locked, onUpload, onAction, issues }) {
  const inputRef = useRef(null);
  const [drag, setDrag] = useState(false);
  const [howTo, setHowTo] = useState(false);
  const [showFiles, setShowFiles] = useState(false);
  const [manual, setManual] = useState(null);
  const [start, setStart] = useState(ym(data.du_start));
  useEffect(() => setStart(ym(data.du_start)), [data.du_start]);
  const rows = reportRows(data);
  const files = data.summary?.files || [];
  const grid = { display: "grid", gridTemplateColumns: { xs: "1fr", md: "minmax(0,1.4fr) minmax(0,1.3fr) minmax(0,1.1fr) 130px" }, columnGap: 2, rowGap: 0.5 };
  return (
    <Box>
      <Box sx={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 2, flexWrap: "wrap", mb: 1.5 }}>
        <Box>
          <Typography sx={{ fontSize: 17, fontWeight: 800 }}>Ataskaitos iš Sodros ir VMI</Typography>
          <Typography sx={{ fontSize: 13, color: "text.secondary", mt: 0.25 }}>Iš jų užpildysime darbuotojus, atlyginimus ir DU istoriją.</Typography>
        </Box>
        <Box sx={{ display: "flex", alignItems: "center", gap: 1 }}>
          <DateField month label="DU skaičiuosite nuo" value={start ? `${start}-01` : null} disabled={locked}
            onChange={(v) => setStart(ym(v))} width={190} />
          {!locked && start && start !== ym(data.du_start) && (
            <Button size="small" variant="contained" disableElevation disabled={busy}
              onClick={() => onAction({ action: "start", du_start: `${start}-01` })} sx={{ textTransform: "none" }}>Išsaugoti</Button>
          )}
        </Box>
      </Box>

      <Paper sx={{ ...surfaceSx, overflow: "hidden" }}>
        <Box sx={{ ...grid, px: 2, py: 1, bgcolor: "#F6F8FB", display: { xs: "none", md: "grid" } }}>
          {["Ataskaita", "Kam reikia", "Laikotarpis", "Būsena"].map((h) => (
            <Typography key={h} sx={{ fontSize: 12, color: "text.secondary", fontWeight: 600 }}>{h}</Typography>
          ))}
        </Box>
        {rows.map((r) => (
          <Box key={r.code} sx={{ px: 2, py: 1.25, borderTop: "1px solid", borderColor: "divider" }}>
            <Box sx={grid}>
              <Box>
                <Typography sx={{ fontSize: 13.5, fontWeight: 700 }}>
                  {r.name}{r.optional && <Chip size="small" label={r.recommended ? "rekomenduojama" : "nebūtina"} variant="outlined"
                    color={r.recommended ? "primary" : "default"} sx={{ ml: 0.75, height: 18, fontSize: 10.5 }} />}
                </Typography>
                <Typography sx={{ fontSize: 12, color: "text.secondary" }}>{r.src}</Typography>
              </Box>
              <Typography sx={{ fontSize: 13 }}>{r.why}</Typography>
              <Typography sx={{ fontSize: 13 }}>{r.period}</Typography>
              <Tooltip arrow title={r.files.length ? r.files.map((f) => f.name).join(", ") : ""}>
                <Box sx={{ display: "flex", alignItems: "center", gap: 0.75, color: STATE_COLOR[r.state] }}>
                  {STATE_ICON[r.state]}<Typography sx={{ fontSize: 13, color: "inherit" }}>{r.text}</Typography>
                </Box>
              </Tooltip>
            </Box>
            {(r.issue || (r.manualKind && r.missingMonths?.length > 0)) && (
              <Box sx={{ mt: 0.75, px: 1.25, py: 0.75, borderRadius: 1.5, bgcolor: r.block ? "#FFF4E5" : "#F6F8FB",
                color: r.block ? "#7A4A00" : "#475467", fontSize: 12.5, display: "flex", alignItems: "center", gap: 1, flexWrap: "wrap" }}>
                <Box sx={{ flex: 1, minWidth: 200 }}>{r.issue}</Box>
                {!locked && r.manualKind && (r.missingMonths?.length > 0 || r.manualMonths?.length > 0) && (
                  <Button size="small" variant={r.block ? "outlined" : "text"} onClick={() => setManual(r)}
                    sx={{ textTransform: "none", fontSize: 12.5, py: 0.25, bgcolor: "#fff" }}>
                    {r.missingMonths?.length ? "Neturite failo? Įveskite sumas ranka" : "Peržiūrėti įvestas sumas"}</Button>
                )}
              </Box>
            )}
          </Box>
        ))}
      </Paper>
      {files.length > 0 && (() => {                       // ar visko pakanka (po įkėlimo ar pakeitus DU pradžią)
        const need = rows.filter((r) => !r.optional && (r.state === "missing" || r.state === "partial"));
        const block = need.filter((r) => r.block);
        return need.length
          ? <Alert severity={block.length ? "error" : "warning"} sx={{ mt: 1.25, "& .MuiAlert-message": { fontSize: 13 } }}>
            <b>Dar trūksta:</b> {need.map((r) => `${r.code}${r.state === "partial" ? ` (${r.missingMonths?.length ? r.missingMonths.join(", ") : r.text})` : ""}`).join("; ")}.
            {" "}{block.length
              ? "Be šių duomenų negalėsime tiksliai apskaičiuoti neišmokėtos sumos ir metinės GPM312 – įkelkite ataskaitas arba įveskite sumas ranka (mygtukas prie ataskaitos)."
              : "Galite tęsti ir be jų, bet duomenys bus netikslūs."}</Alert>
          : <Alert severity="success" sx={{ mt: 1.25, "& .MuiAlert-message": { fontSize: 13 } }}>
            Visų reikalingų ataskaitų pakanka{ym(data.du_start) ? ` DU pradžiai ${ym(data.du_start)}` : ""} – spauskite „Toliau“.</Alert>;
      })()}

      <Box sx={{ display: "flex", justifyContent: "flex-end", mt: 0.75 }}>
        <Button size="small" onClick={() => setHowTo((v) => !v)} endIcon={howTo ? <ExpandLessIcon /> : <ExpandMoreIcon />}
          sx={{ textTransform: "none", fontSize: 12.5 }}>Kaip atsisiųsti?</Button>
      </Box>
      <Collapse in={howTo}>
        <Box sx={{ mb: 1, p: 1.5, borderRadius: 2, bgcolor: "#F6F8FB", fontSize: 12.5, lineHeight: 1.7 }}>
          <div><b>Sodra:</b> <a href="https://draudejai.sodra.lt/" target="_blank" rel="noopener noreferrer">draudejai.sodra.lt</a> → Ataskaitos → pasirinkite ataskaitą → formatas XML → laikotarpis kaip lentelėje.</div>
          <div><b>VMI:</b> <a href="https://deklaravimas.vmi.lt/" target="_blank" rel="noopener noreferrer">EDS</a> → Pateikti dokumentai ir formos → Pateiktos formos → GPM313 → Atsisiųsti.</div>
        </Box>
      </Collapse>

      {!locked && (
        <Box onDragEnter={(e) => { e.preventDefault(); setDrag(true); }} onDragOver={(e) => { e.preventDefault(); setDrag(true); }}
          onDragLeave={(e) => { e.preventDefault(); if (!e.currentTarget.contains(e.relatedTarget)) setDrag(false); }}
          onDrop={(e) => { e.preventDefault(); setDrag(false); if (!busy) onUpload(e.dataTransfer.files); }}
          sx={{ display: "flex", alignItems: "center", gap: 1.5, px: 1.75, py: 1.25, borderRadius: 2,
            border: "1.5px dashed", borderColor: drag ? "primary.main" : "#B8CDF4", bgcolor: drag ? "action.selected" : "transparent" }}>
          {busy ? <CircularProgress size={20} /> : <UploadFileIcon sx={{ color: "primary.main" }} />}
          <Typography sx={{ flex: 1, fontSize: 13 }}>Nutempkite visus failus čia – atpažinsime patys</Typography>
          <Button size="small" variant="outlined" disabled={busy} onClick={() => inputRef.current?.click()} sx={{ textTransform: "none" }}>Pasirinkti failus</Button>
          <input hidden ref={inputRef} multiple type="file" accept=".xml,.ffdata,.zip" onChange={(e) => { onUpload(e.target.files); e.target.value = ""; }} />
        </Box>
      )}

      {manual && <ManualMonthsDialog row={manual} data={data} busy={busy} onAction={onAction} onClose={() => setManual(null)} />}
      {(files.length > 0 || issues.length > 0) && (
        <Box sx={{ mt: 1 }}>
          <Box sx={{ display: "flex", alignItems: "center", gap: 1 }}>
            <Typography sx={{ fontSize: 12.5, color: issues.length ? "error.main" : "text.secondary" }}>
              Įkelta failų: {files.length}{issues.length ? ` · netiko: ${issues.length}` : ""}
            </Typography>
            <Button size="small" onClick={() => setShowFiles((v) => !v)} sx={{ textTransform: "none", fontSize: 12.5, minWidth: 0 }}>
              {showFiles || issues.length ? "slėpti" : "rodyti"}
            </Button>
          </Box>
          <Collapse in={showFiles || issues.length > 0}>
            <Box sx={{ mt: 0.5, display: "grid", gap: 0.25 }}>
              {issues.map((x, i) => (
                <Typography key={`i${i}`} sx={{ fontSize: 12.5, color: "error.main" }}>✕ {x.name} – {x.reason}</Typography>
              ))}
              {files.map((f) => (
                <Box key={f.id} sx={{ display: "flex", alignItems: "center", gap: 1 }}>
                  <Chip size="small" label={f.form} sx={{ height: 20, fontSize: 10.5, minWidth: 52 }} />
                  <Typography sx={{ fontSize: 12.5, flex: 1 }} noWrap>
                    {f.name}{f.period ? ` · ${f.period[0] ? `${f.period[0]} – ` : ""}${f.period[1]}` : f.year ? ` · ${f.year}-${String(f.month || "").padStart(2, "0")}` : ""}
                  </Typography>
                  {!locked && <IconButton size="small" onClick={() => onAction({ action: "remove_file", id: f.id })}><DeleteOutlineIcon sx={{ fontSize: 16 }} /></IconButton>}
                </Box>
              ))}
            </Box>
          </Collapse>
        </Box>
      )}
    </Box>
  );
}

// ----------------------------------------------------------------------------------------------------
// Darbuotojai
// ----------------------------------------------------------------------------------------------------

// Pagalbos „?“: Tooltip sukuriamas tik užvedus pelę
function Tip({ title, children }) {
  const [on, setOn] = useState(false);
  if (!on) return cloneElement(children, { onMouseEnter: () => setOn(true), onClick: () => setOn(true) });
  return <Tooltip arrow placement="top" open title={title} onClose={() => setOn(false)}>{children}</Tooltip>;
}

function HeadHelp({ label, help }) {
  return (
    <Box sx={{ display: "inline-flex", alignItems: "center", gap: 0.5, whiteSpace: "nowrap" }}>
      {label}
      {help && <Tip title={<Typography sx={{ fontSize: 12.5, lineHeight: 1.5 }}>{help}</Typography>}>
        <HelpOutlineIcon sx={{ fontSize: 15, color: "text.secondary", cursor: "help" }} />
      </Tip>}
    </Box>
  );
}

const toComma = (v) => (v === null || v === undefined || v === "" ? "" : String(v).replace(".", ","));
const toDot = (v) => String(v ?? "").replace(/\s/g, "").replace(",", ".");

// Skaičiai visada su kableliu: vartotojas gali įvesti ir taškelį – rodoma „1850,50“, į serverį siunčiama „1850.50“
// Lengvi laukai: atrodo kaip MUI „outlined small“, bet be TextField (dešimtis kartų greičiau dideliuose languose / lentelėse)
const liteBox = ({ width, error, disabled, height = 40, active }) => ({
  display: "inline-flex", alignItems: "center", gap: 0.5, width, height, px: 1.75, boxSizing: "border-box", position: "relative",
  border: "1px solid", borderRadius: 1, bgcolor: "transparent", fontFamily: (t) => t.typography.fontFamily, verticalAlign: "top",
  borderColor: error ? "error.main" : disabled ? "rgba(0, 0, 0, 0.26)" : "rgba(0, 0, 0, 0.23)",
  cursor: disabled ? "default" : active ? "pointer" : "text",
  "&:hover": disabled ? {} : { borderColor: error ? "error.main" : "text.primary" },
  "&:focus-within": disabled ? {} : { borderColor: error ? "error.main" : "primary.main",
    boxShadow: (t) => `inset 0 0 0 1px ${error ? t.palette.error.main : t.palette.primary.main}` },
});
const liteInput = (disabled, fontSize = 16, align = "left") => ({
  flex: 1, minWidth: 0, border: 0, outline: 0, p: 0, bgcolor: "transparent", font: "inherit", fontSize, textAlign: align,
  color: disabled ? "rgba(0, 0, 0, 0.38)" : "text.primary", "&::placeholder": { color: "rgba(0, 0, 0, 0.42)", opacity: 1 },
});

function Num({ value, onSave, disabled, width = 90, error, suffix, placeholder, size, align }) {
  const [v, setV] = useState(toComma(value));
  useEffect(() => setV(toComma(value)), [value]);
  const bad = v !== "" && Number.isNaN(Number(toDot(v)));
  const sm = size === "sm";
  return (
    <Box sx={liteBox({ width, error: error || bad, disabled, height: sm ? 34 : 40 })}>
      <Box component="input" value={v} disabled={disabled} placeholder={placeholder} inputMode="decimal"
        onChange={(e) => setV(e.target.value.replace(".", ",").replace(/[^\d,\s-]/g, ""))}
        onKeyDown={(e) => e.key === "Enter" && e.currentTarget.blur()}
        onBlur={() => { if (bad) return; const out = v === "" ? "" : toDot(v); if (out !== String(value ?? "")) onSave(out); }}
        sx={liteInput(disabled, sm ? 13 : 16, align)} />
      {suffix && <Typography component="span" sx={{ fontSize: 12, color: "text.secondary", whiteSpace: "nowrap" }}>{suffix}</Typography>}
    </Box>
  );
}

// Data: lengvas laukas, MUI DatePicker sukuriamas tik paspaudus (su label - visada DatePicker)
function DateField(props) {
  const { value, disabled, error, month = false, width = 160, label } = props;
  const [mode, setMode] = useState(null);              // null - lengvas laukas; "field" - įvedimas; "open" - kalendorius
  if (label || mode) return <DatePickerField {...props} autoOpen={mode === "open"} autoFocus={mode === "field"} />;
  const fmt = month ? "YYYY-MM" : "YYYY-MM-DD";
  return (
    <Box tabIndex={disabled ? -1 : 0} onFocus={() => !disabled && setMode("field")}
      sx={{ ...liteBox({ width, error, disabled }), pr: 1 }}>
      <Box component="span" sx={{ flex: 1, fontSize: 16, color: value ? (disabled ? "rgba(0, 0, 0, 0.38)" : "text.primary") : "rgba(0, 0, 0, 0.42)",
        overflow: "hidden", whiteSpace: "nowrap" }}>{value ? dayjs(value).format(fmt) : fmt}</Box>
      <IconButton size="small" disabled={disabled} tabIndex={-1} onMouseDown={(e) => e.preventDefault()}
        onClick={(e) => { e.stopPropagation(); setMode("open"); }} sx={{ color: "action.active" }}>
        <CalendarIcon /></IconButton>
    </Box>
  );
}

function TextOnBlur({ value, onSave, disabled, placeholder, transform = (x) => x, validate }) {
  const [v, setV] = useState(value || "");
  const [err, setErr] = useState("");
  useEffect(() => { setV(value || ""); setErr(""); }, [value]);
  return (
    <Box sx={{ width: "100%" }}>
      <Box sx={liteBox({ width: "100%", error: !!err, disabled })}>
        <Box component="input" value={v} disabled={disabled} placeholder={placeholder}
          onChange={(e) => { setV(e.target.value); if (err) setErr(validate ? validate(e.target.value.trim()) : ""); }}
          onKeyDown={(e) => e.key === "Enter" && e.currentTarget.blur()}
          onBlur={() => {
            const e = validate ? validate(v.trim()) : "";
            setErr(e);
            if (e) return;                              // neteisinga - neišsaugoma
            const out = transform(v.trim());
            if (out !== (value || "")) onSave(out);
          }} sx={liteInput(disabled)} />
      </Box>
      {err && <Typography sx={{ fontSize: 12, color: "error.main", mt: 0.4, mx: 1.75 }}>{err}</Typography>}
    </Box>
  );
}

function DatePickerField({ value, onChange, disabled, error, month = false, width = 160, label, minDate, autoOpen, autoFocus }) {
  const [open, setOpen] = useState(!!autoOpen);
  return (
    <DatePicker label={label} open={open} onOpen={() => setOpen(true)} onClose={() => setOpen(false)} value={value ? dayjs(value) : null} disabled={disabled} minDate={minDate ? dayjs(minDate) : undefined}
      views={month ? ["year", "month"] : ["year", "month", "day"]} format={month ? "YYYY-MM" : "YYYY-MM-DD"}
      onChange={(d) => d && d.isValid() && onChange(month ? d.startOf("month").format("YYYY-MM-DD") : d.format("YYYY-MM-DD"))}
      slotProps={{ textField: { size: "small", error, sx: { width }, autoFocus }, popper: { disablePortal: false } }} />
  );
}

function Sel({ value, options, onChange, disabled, width = 120, error }) {
  const [real, setReal] = useState(false);              // MUI Select sukuriamas tik paspaudus
  if (real) {
    return (
      <TextField select size="small" value={value ?? ""} disabled={disabled} error={error} sx={{ width }}
        onChange={(e) => onChange(e.target.value)} SelectProps={{ ...menuProps, defaultOpen: true, onClose: () => setReal(false) }}>
        {options.map(([v, l]) => <MenuItem key={v} value={v} sx={{ fontSize: 13 }}>{l}</MenuItem>)}
      </TextField>
    );
  }
  const label = (options.find(([v]) => String(v) === String(value ?? "")) || [])[1] || "";
  return (
    <Box tabIndex={disabled ? -1 : 0} onClick={() => !disabled && setReal(true)}
      onKeyDown={(e) => !disabled && (e.key === "Enter" || e.key === " " || e.key === "ArrowDown") && (e.preventDefault(), setReal(true))}
      sx={{ ...liteBox({ width, error, disabled, active: true }), pr: 0.75 }}>
      <Box component="span" sx={{ flex: 1, fontSize: 16, color: disabled ? "rgba(0, 0, 0, 0.38)" : "text.primary",
        overflow: "hidden", whiteSpace: "nowrap", textOverflow: "ellipsis" }}>{label}</Box>
      <ArrowDropDownIcon sx={{ color: disabled ? "action.disabled" : "action.active" }} />
    </Box>
  );
}

function ProfessionPicker({ p, locked, onPerson, width = 250 }) {
  const [active, setActive] = useState(false);
  const [q, setQ] = useState("");
  const [found, setFound] = useState([]);
  const inCategory = !!p.lpk4 && (p.lpk_options || []).length > 0;
  useEffect(() => {
    if (inCategory || q.trim().length < 2) { setFound([]); return undefined; }
    const t = setTimeout(() => {
      payrollApi.searchPositions(q).then((r) => setFound((r.lpk || []).map((x) => ({ code: x.code, name: x.name })))).catch(() => {});
    }, 250);
    return () => clearTimeout(t);
  }, [q, inCategory]);
  const value = p.lpk_code ? { code: p.lpk_code, name: p.lpk_name || p.lpk_code } : null;
  const caption = inCategory && <Typography sx={{ fontSize: 11, color: "text.secondary", mt: 0.25 }}>
    Sodroje: grupė {p.lpk4}{!locked && <> · <Box component="span" onClick={() => onPerson(p.id, { lpk4: "", lpk_code: "" })}
      sx={{ color: "primary.main", cursor: "pointer", "&:hover": { textDecoration: "underline" } }}>kita profesija</Box></>}
  </Typography>;
  if (!active) {                                       // lengvas laukas - Autocomplete sukuriamas tik paspaudus (greičiau)
    return (
      <Box sx={{ width }}>
        <Box tabIndex={locked ? -1 : 0} onClick={() => !locked && setActive(true)} onFocus={() => !locked && setActive(true)}
          sx={{ height: 40, lineHeight: "38px", px: 1.75, border: "1px solid", borderRadius: 1, fontSize: 14,
            fontFamily: (t) => t.typography.fontFamily, boxSizing: "border-box",
            borderColor: !p.lpk_code ? "error.main" : "rgba(0, 0, 0, 0.23)", color: value ? (locked ? "text.disabled" : "text.primary") : "#A2A2A2",
            cursor: locked ? "default" : "text", overflow: "hidden", whiteSpace: "nowrap", textOverflow: "ellipsis",
            "&:hover": locked ? {} : { borderColor: !p.lpk_code ? "error.main" : "text.primary" } }}>
          {value ? value.name : inCategory ? "Pasirinkite" : "Ieškoti: pavadinimas ar kodas"}
        </Box>
        {caption}
      </Box>
    );
  }
  return (
    <Box sx={{ width }}>
      <Autocomplete size="small" disabled={locked} value={value} options={inCategory ? p.lpk_options : found} openOnFocus
        isOptionEqualToValue={(a, b) => a.code === b.code} getOptionLabel={(o) => o?.name || ""}
        filterOptions={inCategory ? undefined : (x) => x}
        onInputChange={(_, v, reason) => reason === "input" && setQ(v)}
        onChange={(_, v) => v && onPerson(p.id, { lpk_code: v.code })}
        renderOption={(props, o) => (
          <li {...props} key={o.code}><Box>
            <Typography sx={{ fontSize: 13 }}>{o.name}</Typography>
            <Typography sx={{ fontSize: 11, color: "text.secondary" }}>{o.code}</Typography>
          </Box></li>
        )}
        noOptionsText={inCategory ? "Nėra" : "Įveskite pavadinimą arba kodą"}
        renderInput={(params) => <TextField {...params} autoFocus placeholder={inCategory ? "Pasirinkite" : "Ieškoti: pavadinimas ar kodas"} error={!p.lpk_code} />} />
      {caption}
    </Box>
  );
}

const isForeign = (p) => String(p?.person_code || "").startsWith("SD");
const codeLabel = (p) => (isForeign(p) ? `SD ${p.person_code.slice(2)} · užsienietis`
  : `${p.person_code.slice(0, 3)}••••${p.person_code.slice(-2)}`);
const SD_RE = /^[A-Z]{2}\d{7}$/;
const MONTHS_GEN = ["sausio", "vasario", "kovo", "balandžio", "gegužės", "birželio", "liepos", "rugpjūčio", "rugsėjo", "spalio",
  "lapkričio", "gruodžio"];
const WEEK_DAYS = ["Pr", "An", "Tr", "Kt", "Pn", "Š", "S"];
const num2 = (v) => Number(v || 0).toLocaleString("lt-LT", { maximumFractionDigits: 2 });

// Savaitės grafikas: įvestas Pr–S arba tolygiai Pr–Pn pagal normą
function weekOf(p) {
  if (Array.isArray(p.week_hours) && p.week_hours.length === 7) return p.week_hours.map(Number);
  const d = Number(p.weekly_hours || 40) / 5;
  return [d, d, d, d, d, 0, 0];
}

function weekLabel(w) {
  const on = w.map((h, i) => [i, h]).filter(([, h]) => h > 0);
  if (!on.length) return "";
  const same = on.every(([, h]) => h === on[0][1]);
  const consecutive = on.every(([i], k) => k === 0 || i === on[k - 1][0] + 1);
  if (same) return `${consecutive && on.length > 1 ? `${WEEK_DAYS[on[0][0]]}–${WEEK_DAYS[on[on.length - 1][0]]}` : on.map(([i]) => WEEK_DAYS[i]).join(", ")} po ${num2(on[0][1])} val.`;
  return on.map(([i, h]) => `${WEEK_DAYS[i]} ${num2(h)}`).join(", ");
}

function weekShort(w) {
  const on = w.filter((h) => h > 0);
  return on.every((h) => h === on[0]) ? weekLabel(w) : `${on.length} d. · skirtingai`;
}

function AddPersonDialog({ open, onClose, onAdd, busy }) {
  const empty = { first_name: "", last_name: "", person_code: "", weekly_hours: "40", work_time_mode: "01",
    is_foreigner: false, sd_number: "", birth_date: "", gender: "" };
  const [f, setF] = useState(empty);
  useEffect(() => { if (open) setF(empty); }, [open]); // eslint-disable-line react-hooks/exhaustive-deps
  const names = f.first_name.trim() && f.last_name.trim();
  const ok = names && (f.is_foreigner ? SD_RE.test(f.sd_number) && f.birth_date && f.gender : /^\d{11}$/.test(f.person_code.trim()));
  return (
    <Dialog open={open} onClose={onClose} fullWidth maxWidth="xs" disableScrollLock>
      <DialogTitle>Naujas darbuotojas</DialogTitle>
      <DialogContent sx={{ display: "grid", gap: 1.75, pt: "8px !important" }}>
        <TextField size="small" label="Vardas" value={f.first_name} onChange={(e) => setF({ ...f, first_name: e.target.value })} />
        <TextField size="small" label="Pavardė" value={f.last_name} onChange={(e) => setF({ ...f, last_name: e.target.value })} />
        <Sw label="Užsienietis – neturi Lietuvos asmens kodo" checked={f.is_foreigner}
          help="Užsieniečiui Sodra suteikia socialinio draudimo (SD) numerį, pvz. AB1234567 – jis naudojamas SAM, 1-SD ir kitose ataskaitose vietoj asmens kodo."
          onChange={(v) => setF({ ...f, is_foreigner: v })} />
        {f.is_foreigner ? (
          <>
            <TextField size="small" label="SD numeris" placeholder="AB1234567" value={f.sd_number} inputProps={{ maxLength: 9 }}
              error={!!f.sd_number && !SD_RE.test(f.sd_number)} helperText="2 raidės ir 7 skaitmenys – iš Sodros"
              onChange={(e) => setF({ ...f, sd_number: e.target.value.toUpperCase().replace(/[^A-Z0-9]/g, "") })} />
            <DateField label="Gimimo data" value={f.birth_date || null} width="100%" onChange={(v) => setF({ ...f, birth_date: v })} />
            <FL label="Lytis" help="Reikalinga SDUP ataskaitai (lietuviams nustatoma pagal asmens kodą).">
              <Seg value={f.gender} options={[["M", "Vyras"], ["F", "Moteris"]]} onChange={(v) => setF({ ...f, gender: v })} />
            </FL>
          </>
        ) : (
          <TextField size="small" label="Asmens kodas" value={f.person_code} inputProps={{ inputMode: "numeric", maxLength: 11 }}
            onChange={(e) => setF({ ...f, person_code: e.target.value.replace(/\D/g, "") })} />
        )}
        <Typography sx={{ fontSize: 12, color: "text.secondary" }}>Kitus duomenis užpildysite atidarę darbuotoją.</Typography>
      </DialogContent>
      <DialogActions sx={{ px: 3, pb: 2 }}>
        <Button onClick={onClose} sx={{ textTransform: "none" }}>Atšaukti</Button>
        <Button variant="contained" disableElevation disabled={!ok || busy} onClick={() => onAdd(f)} sx={{ textTransform: "none" }}>Pridėti</Button>
      </DialogActions>
    </Dialog>
  );
}

function ChildrenDialog({ person, onClose, onSave }) {
  const [rows, setRows] = useState([]);
  useEffect(() => { setRows(person ? (person.children || []).map((c) => ({ ...c })) : []); }, [person]);
  if (!person) return null;
  const upd = (i, patch) => setRows(rows.map((r, j) => (j === i ? { ...r, ...patch } : r)));
  return (
    <Dialog open onClose={onClose} fullWidth maxWidth="xs" disableScrollLock>
      <DialogTitle>Vaikai – {person.first_name} {person.last_name}</DialogTitle>
      <DialogContent sx={{ display: "grid", gap: 1.25, pt: "8px !important" }}>
        {rows.map((r, i) => (
          <Box key={i} sx={{ display: "flex", gap: 1, alignItems: "center" }}>
            <TextField size="small" label="Vardas" value={r.first_name || ""} onChange={(e) => upd(i, { first_name: e.target.value })} sx={{ flex: 1 }} />
            <DateField label="Gimimo data" value={r.birth_date} onChange={(v) => upd(i, { birth_date: v })} width={170} />
            <IconButton size="small" onClick={() => setRows(rows.filter((_, j) => j !== i))}><DeleteOutlineIcon sx={{ fontSize: 18 }} /></IconButton>
          </Box>
        ))}
        <Button size="small" startIcon={<AddIcon />} onClick={() => setRows([...rows, { first_name: "", birth_date: "" }])}
          sx={{ textTransform: "none", justifySelf: "start" }}>Pridėti vaiką</Button>
      </DialogContent>
      <DialogActions sx={{ px: 3, pb: 2 }}>
        <Button onClick={onClose}>Atšaukti</Button>
        <Button variant="contained" disableElevation onClick={() => onSave(rows.filter((r) => r.birth_date))}>Išsaugoti</Button>
      </DialogActions>
    </Dialog>
  );
}

const TRANSITION = [
  ["work", "Dirba"], ["vacation", "Kasmetinės atostogos"], ["sick", "Liga"], ["childcare", "Vaiko priežiūros atostogos"],
  ["maternity", "Nėštumo ir gimdymo atostogos"], ["paternity", "Tėvystės atostogos"], ["unpaid", "Nemokamos atostogos"],
];

export function peopleMissing(people) {
  const act = people.filter((p) => p.include && p.employed);
  const cnt = (fn) => act.filter(fn).length;
  const parts = [
    ["profesija", cnt((p) => !p.lpk_code)], ["darbo pradžia", cnt((p) => !p.start_date)],
    ["alga", cnt((p) => !(Number(p.base_amount) > 0))], ["norma", cnt((p) => !(Number(p.weekly_hours) > 0))],
    ["atostogų likutis", cnt((p) => p.vacation_balance === null || p.vacation_balance === "")],
    ["suminės apskaitos dirbtos val.", cnt((p) => p.summed_mid_period && (p.summed_worked_hours === null || p.summed_worked_hours === ""))],
    ["nebuvimo pabaiga", cnt((p) => (p.transition_state || "work") !== "work" && !p.transition_until)],
    ["ligos pradžia", cnt((p) => p.transition_state === "sick" && !p.transition_from)],
    ["gimimo data, lytis", cnt((p) => isForeign(p) && (!p.birth_date || !p.gender))],
  ].filter(([, n]) => n > 0);
  return { active: act.length, parts };
}

function rowMissing(p) {
  if (!p.employed) return 0;
  return [!p.lpk_code, !p.start_date, !(Number(p.base_amount) > 0), !(Number(p.weekly_hours) > 0),
    p.vacation_balance === null || p.vacation_balance === "",
    p.summed_mid_period && (p.summed_worked_hours === null || p.summed_worked_hours === ""),
    (p.transition_state || "work") !== "work" && !p.transition_until,
    p.transition_state === "sick" && !p.transition_from,
    isForeign(p) && !p.birth_date, isForeign(p) && !p.gender].filter(Boolean).length;
}

// Dialogo blokas ir laukas: * - būtina, ? - paaiškinimas
function Block({ title, chip, children, sx }) {
  return (
    <Box sx={{ bgcolor: "#FFFFFF", border: "1px solid #EAECF0", borderRadius: 2.5, overflow: "hidden", flexShrink: 0, ...sx }}>
      <Box sx={{ display: "flex", alignItems: "center", gap: 1, px: 2, py: 1.1, bgcolor: "#F5F6F8", borderBottom: "1px solid #EAECF0" }}>
        <Typography sx={{ fontSize: 14, fontWeight: 700, color: "#101828" }}>{title}</Typography>
        {chip}
      </Box>
      <Box sx={{ p: 2 }}>{children}</Box>
    </Box>
  );
}

function FL({ label, req, help, children, note, sx }) {
  return (
    <Box sx={{ minWidth: 0, ...sx }}>
      <Typography component="div" sx={{ fontSize: 12.5, fontWeight: 500, color: "#344054", mb: 0.6, display: "flex", alignItems: "center", gap: 0.5 }}>
        <span>{label}{req && <Box component="span" sx={{ color: "error.main", ml: 0.25 }}>*</Box>}</span>
        {help && <Tip title={<Typography sx={{ fontSize: 12.5, lineHeight: 1.5 }}>{help}</Typography>}>
          <HelpOutlineIcon sx={{ fontSize: 15, color: "text.disabled", cursor: "help" }} />
        </Tip>}
      </Typography>
      {children}
      {note && <Typography sx={{ fontSize: 11.5, color: "text.secondary", mt: 0.4 }}>{note}</Typography>}
    </Box>
  );
}

function Seg({ value, options, onChange, disabled, size = "small" }) {
  return (
    <ToggleButtonGroup exclusive size={size} value={value} disabled={disabled} onChange={(_, v) => v && v !== value && onChange(v)}
      sx={{ "& .MuiToggleButton-root": { textTransform: "none", px: 1.25, py: 0.5, fontSize: 13, lineHeight: 1.5 },
        "& .Mui-selected": { color: "primary.main", fontWeight: 700, bgcolor: "#EFF4FF !important" } }}>
      {options.map(([v, l]) => <ToggleButton key={v} value={v}>{l}</ToggleButton>)}
    </ToggleButtonGroup>
  );
}

function Sw({ label, help, checked, onChange, disabled, src }) {
  return (
    <Box sx={{ display: "flex", alignItems: "center", justifyContent: "space-between", py: 0.5 }}>
      <Typography component="div" onClick={() => !disabled && onChange(!checked)}
        sx={{ fontSize: 13.5, display: "flex", alignItems: "center", gap: 0.5, cursor: disabled ? "default" : "pointer" }}>
        {label}
        {src && <Chip size="small" label={src} sx={{ height: 18, fontSize: 10.5, bgcolor: "#F2F4F7" }} />}
        {help && <Tooltip arrow title={<Typography sx={{ fontSize: 12.5, lineHeight: 1.5 }}>{help}</Typography>}>
          <HelpOutlineIcon sx={{ fontSize: 15, color: "text.disabled", cursor: "help" }} />
        </Tooltip>}
      </Typography>
      <Switch size="small" checked={!!checked} disabled={disabled} onChange={(e) => onChange(e.target.checked)} />
    </Box>
  );
}

const grid2 = { display: "grid", gridTemplateColumns: { xs: "1fr", sm: "1fr 1fr" }, gap: 2 };
const grid3 = { display: "grid", gridTemplateColumns: { xs: "1fr", sm: "1fr 1fr 1fr" }, gap: 2 };
const DALYV = ["d30_55", "d0_25"];                 // NPD su dalyvumo lygiu -> dalyvumo lygis nustatytas
const SDUP_MODES = WORK_MODES.filter(([v]) => v !== "02").map(([v, l]) => [v, `${v} – ${l}`]);

function requiredOf(p) {
  return [
    !!p.lpk_code, !!p.start_date, Number(p.base_amount) > 0, Number(p.weekly_hours) > 0,
    !(p.vacation_balance === null || p.vacation_balance === ""),
    ...(p.summed_mid_period ? [!(p.summed_worked_hours === null || p.summed_worked_hours === "")] : []),
    ...((p.transition_state || "work") !== "work" ? [!!p.transition_until] : []),
    ...(p.transition_state === "sick" ? [!!p.transition_from] : []),
    ...(isForeign(p) ? [!!p.birth_date, !!p.gender] : []),
  ];
}

function salaryWarn(p, data) {
  const chk = data.summary?.salary_check?.[p.person_code];
  return chk && p.base_amount !== null && p.base_amount !== "" && Number(p.base_amount) === Number(chk.suggested) ? chk.reason : "";
}

// Paprastas patikrinimas: ar panašu į el. paštą / telefoną (tuščia - gerai)
const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/;
const checkEmail = (x) => (!x || EMAIL_RE.test(x) ? "" : "Neteisingas el. pašto adresas, pvz. vardas@imone.lt");
const cleanPhone = (x) => x.replace(/[\s\-()]/g, "");
const checkPhone = (x) => (!x || /^\+?\d{8,15}$/.test(cleanPhone(x)) ? "" : "Neteisingas telefono numeris, pvz. +37061234567");


// VDU laikotarpis: 3 mėnesiai iki DU pradžios (arba nuo darbo pradžios, jei dirba trumpiau); null - nereikia (pradeda DokSkene)
const MONTHS_NOM = ["sausis", "vasaris", "kovas", "balandis", "gegužė", "birželis", "liepa", "rugpjūtis", "rugsėjis", "spalis",
  "lapkritis", "gruodis"];
function vduPeriod(p, data) {
  const du = dayjs(data.du_start).startOf("month");
  const from = du.subtract(3, "month");
  const to = du.subtract(1, "day");
  const start = p.start_date ? dayjs(p.start_date) : null;
  if (start && !start.isBefore(du)) return null;
  const short = !!(start && start.isAfter(from));
  const a = short ? start : from;
  const label = a.month() === to.month() ? MONTHS_NOM[to.month()] : `${MONTHS_NOM[a.month()]}–${MONTHS_NOM[to.month()]}`;
  return { from: a.format("YYYY-MM-DD"), to: to.format("YYYY-MM-DD"), label, short };
}

function vduHelp(v, hourly) {
  return `Vidutinis darbo užmokestis už ${v.from} – ${v.to}${v.short ? " (dirba trumpiau nei 3 mėn. – už dirbtą laiką)" : " (3 paskutiniai mėnesiai iki DU pradžios DokSkene)"}, `
    + `${hourly ? "už valandą" : "už dieną"}. Pagal jį pirmus mėnesius DokSkene skaičiuosime atostogines, ligos išmoką už 2 dienas, mamadienius. `
    + "Apskaičiuojame patys iš Sodros duomenų: pajamos (S50) / darbo dienos pagal grafiką, neįskaitant ligos (S15) ir nebuvimų (S4). "
    + "Sodra nemato premijų, atostoginių, nemokamų atostogų ir faktiškai dirbtų valandų – jei mėnesių sumos svyruoja, "
    + "įveskite VDU iš senos programos arba kiekvieno mėnesio uždarbį ir dirbtą laiką.";
}

// VDU reikia patikrinti (neblokuoja): yra neaiškių mėnesių arba reikia faktiškai dirbtų valandų
const vduCheck = (p) => !!p.vdu_auto?.check;

// VDU pagal mėnesius: kiekvieno iš 3 mėn. VDU (€/d. arba €/val.) - iš Sodros arba įvestas iš senos programos.
// Neaiškūs mėnesiai pažymimi - patikrinti rekomenduojama, bet perėjimo neblokuoja.
function VduBlock({ p, locked, set }) {
  const a = p.vdu_auto;
  if (!a) {
    return (
      <Typography sx={{ fontSize: 12.5, color: "text.secondary", mt: 0.5 }}>
        {p.vdu_override ? `Įvesta: ${toComma(p.vdu_override)}` : "Sodros duomenų šiam laikotarpiui nėra – įkelkite S50 (arba SAM) už šiuos mėnesius."}
      </Typography>
    );
  }
  const empUnit = a.unit === "hour" ? "€/val." : "€/d.";
  const edits = p.vdu_months || {};
  const ymLabel = (ym) => `${ym.slice(0, 4)} ${MONTHS_NOM[Number(ym.slice(5, 7)) - 1]}`;
  const saveMonth = (ym, patch) => {
    const next = { ...edits };
    const row = { ...(next[ym] || {}), ...patch };
    Object.keys(row).forEach((k) => (row[k] === "" || row[k] === null || row[k] === false) && delete row[k]);
    if (Object.keys(row).length) next[ym] = row; else delete next[ym];
    set({ vdu_months: next });
  };
  const hl = { bgcolor: "#FFFAEB" };
  return (
    <Box sx={{ mt: 0.5 }}>
      {a.legacy && (
        <Alert severity="info" sx={{ mb: 1, py: 0, "& .MuiAlert-message": { fontSize: 12.5 } }}>
          Įvesta Excel šablone: {toComma(a.legacy)} {empUnit}.{" "}
          {!locked && <Box component="span" onClick={() => set({ vdu_override: "" })}
            sx={{ color: "primary.main", cursor: "pointer", textDecoration: "underline" }}>Naudoti VDU pagal mėnesius</Box>}
        </Alert>
      )}
      <Box sx={{ border: "1px solid #EAECF0", borderRadius: 2, overflow: "hidden" }}>
        {a.rows.map((x, i) => {
          const e = edits[x.ym] || {};
          return (
            <Box key={x.ym} sx={{ px: 1.5, py: 1, borderTop: i ? "1px solid #EAECF0" : 0, ...(x.flag ? hl : {}) }}>
              <Box sx={{ display: "flex", alignItems: "center", gap: 1.5, flexWrap: "wrap" }}>
                <Typography sx={{ fontSize: 13, fontWeight: 600, width: 120 }}>{ymLabel(x.ym)}</Typography>
                {locked ? <Typography sx={{ fontSize: 13 }}>{x.rate ? `${toComma(x.rate)} ${empUnit}` : "–"}</Typography>
                  : <Num value={e.rate ?? ""} width={140} suffix={empUnit} placeholder={x.sodra_rate ? toComma(x.sodra_rate) : "įveskite"}
                      onSave={(v) => saveMonth(x.ym, { rate: v })} />}
                <Typography sx={{ fontSize: 11.5, color: "text.secondary" }}>
                  {x.sodra_rate ? `Sodra: ${toComma(x.sodra_rate)} ${empUnit}` : "Sodroje nėra"}
                  {x.excluded > 0 && ` · be ${x.excluded} d. ligos / nebuvimo`}
                </Typography>
              </Box>
              {x.flag && <Typography sx={{ fontSize: 12, color: "#B54708", mt: 0.5 }}>⚠ {x.flag}</Typography>}
              {!locked && x.flag && (
                <Box component="span" onClick={() => saveMonth(x.ym, { ok: true })}
                  sx={{ fontSize: 12, color: "primary.main", cursor: "pointer", textDecoration: "underline" }}>Patikrinau, tinka</Box>
              )}
              {x.ok && !x.flag && !x.edited && <Typography sx={{ fontSize: 12, color: "#067647", mt: 0.25 }}>✓ Patikrinta
                {!locked && <Box component="span" onClick={() => saveMonth(x.ym, { ok: false })}
                  sx={{ color: "primary.main", cursor: "pointer", ml: 1 }}>atšaukti</Box>}</Typography>}
            </Box>
          );
        })}
      </Box>
      <Typography sx={{ fontSize: 13.5, mt: 1.25 }}>
        VDU 3 mėn.: <b>{a.effective ? `${toComma(a.effective)} ${empUnit}` : "–"}</b>
        {a.check
          ? <Box component="span" sx={{ color: "#B54708", ml: 1, fontSize: 12.5 }}>· patikrinkite pažymėtus mėnesius (neprivaloma)</Box>
          : <Box component="span" sx={{ color: "#067647", ml: 1, fontSize: 12.5 }}>· ✓ atrodo tikslu</Box>}
      </Typography>
      {a.reasons?.map((f) => <Typography key={f} sx={{ fontSize: 12, color: "#B54708", mt: 0.5 }}>• {f}</Typography>)}
      {a.notes?.map((f) => <Typography key={f} sx={{ fontSize: 12, color: "text.secondary", mt: 0.5 }}>• {f}</Typography>)}
    </Box>
  );
}

function WeekEditor({ p, locked, set, startDate }) {
  const [open, setOpen] = useState(false);
  const monthly = isMonthly(p.day_rules);
  const w = weekOf(p);
  const save = (i, v) => {
    const next = w.map((h, j) => (j === i ? Number(v || 0) : h));
    if (next.some((h, j) => h !== w[j])) set({ week_hours: next.map(String) });
  };
  return (
    <Box sx={{ mt: 2 }}>
      <FL label="Darbo dienos ir valandos" help={HELP.week}
        note={monthly ? `${num2(p.weekly_hours)} val. per savaitę (mėnesio valandos × 12 / 52)`
          : `${weekLabel(w)} · iš viso ${num2(w.reduce((a, b) => a + b, 0))} val. per savaitę`}>
        {monthly ? (
          <Box sx={{ display: "flex", alignItems: "center", gap: 1.5, flexWrap: "wrap" }}>
            <Typography sx={{ fontSize: 13.5 }}>{rulesLabel(p.day_rules)}</Typography>
            {!locked && <Button size="small" onClick={() => setOpen(true)} sx={{ textTransform: "none" }}>Keisti dienas</Button>}
          </Box>
        ) : (
          <Box sx={{ display: "grid", gridTemplateColumns: "repeat(7, minmax(0, 1fr))", gap: 1, maxWidth: 520 }}>
            {WEEK_DAYS.map((d, i) => (
              <Box key={d}>
                <Typography sx={{ fontSize: 11.5, color: i > 4 ? "error.main" : "text.secondary", textAlign: "center", mb: 0.25 }}>{d}</Typography>
                <Num value={w[i] ? String(w[i]) : ""} width="100%" disabled={locked} onSave={(v) => save(i, v)} />
              </Box>
            ))}
          </Box>
        )}
      </FL>
      <MonthDaysDialog open={open} value={p.day_rules} startDate={startDate} onClose={() => setOpen(false)}
        onSave={(cfg) => { setOpen(false); set({ day_rules: cfg }); }} />
    </Box>
  );
}

// „Kaip dirba?“: kas savaitę / tam tikromis mėnesio dienomis (standartinė) / pamainomis (suminė)
function WorkModeSeg({ p, locked, set, startDate }) {
  const [open, setOpen] = useState(false);
  const summed = p.work_time_mode === "02";
  const mode = summed ? "summed" : isMonthly(p.day_rules) ? "monthly" : "week";
  const pick = (v) => {
    if (v === mode) return;
    if (v === "monthly") return setOpen(true);
    if (v === "summed") return set({ work_time_mode: "02" });
    return set({ ...(summed ? { work_time_mode: "01" } : {}), ...(isMonthly(p.day_rules) ? { day_rules: null } : {}) });
  };
  return (
    <>
      <Seg value={mode} disabled={locked} onChange={pick}
        options={[["week", "Kas savaitę"], ["monthly", "Mėnesio dienomis"], ["summed", "Pamainomis (suminė)"]]} />
      <MonthDaysDialog open={open} value={p.day_rules} startDate={startDate} onClose={() => setOpen(false)}
        onSave={(cfg) => { setOpen(false); set({ day_rules: cfg, ...(summed ? { work_time_mode: "01" } : {}) }); }} />
    </>
  );
}

// ----------------------------------------------------------------------------------------------------
// Neišmokėta perėjimo dienai: paskutinio mėnesio DU - avansai (GPM313 ir Sodros skirtumas)
// ----------------------------------------------------------------------------------------------------

const unpaidCalc = (data) => data.summary?.unpaid_calc || {};
const unpaidMismatch = (data) => { const c = unpaidCalc(data); return !!c.guessed || !!c.paid_last || !!c.last_missing || c.short_small?.length > 0 || !!c.arrears_unassigned || Number(c.advance_unassigned) > 0 || Math.abs(Number(c.paid_ahead || 0)) > 0.02 || c.missing?.length > 0; };

// Sumos kas mėnesį vienodos - iš ataskaitų nematyti, ar paskutinio mėnesio DU jau išmokėtas: klausiame
// Patvirtintas perėjimas perskaičiuotas nauja versija: ką vartotojui reikia patikslinti
function RecomputedReview({ data, busy, onAction }) {
  const rc = data.summary?.recomputed;
  const items = rc?.review || [];
  if (!items.length) return null;
  const last = dayjs(data.du_start).subtract(1, "month").format("YYYY-MM");
  const start = dayjs(data.du_start).format("YYYY-MM");
  return (
    <Box sx={{ maxWidth: 720, mx: "auto", mb: 2.5, p: 1.75, textAlign: "left", borderRadius: 2.5, border: "1px solid #FEC84B", bgcolor: "#FFFAEB" }}>
      <Typography sx={{ fontSize: 14, fontWeight: 700, color: "#B54708" }}>Perėjime reikia patikslinti</Typography>
      <Typography sx={{ fontSize: 12.5, color: "#344054", mt: 0.25, mb: 1, lineHeight: 1.55 }}>
        Patobulinome perėjimo skaičiavimą ir jūsų duomenis perskaičiavome iš naujo
        {rc.unpaid_before !== rc.unpaid_after ? <> (neišmokėta perėjimo dieną: {money(rc.unpaid_before)} → <b>{money(rc.unpaid_after)}</b>)</> : null}.
        {" "}Jūsų pakeitimai išliko. Patikrinkite:</Typography>
      {items.map((x) => (
        <Box key={x.code} sx={{ py: 0.75, borderTop: "1px solid #FEDF89" }}>
          <Typography sx={{ fontSize: 13, color: "#344054" }}>{x.text}</Typography>
          <Box sx={{ display: "flex", gap: 1, mt: 0.75, flexWrap: "wrap" }}>
            {x.code === "advance" ? (
              <>
                <Button size="small" variant="outlined" disabled={busy} sx={{ textTransform: "none" }}
                  onClick={() => onAction({ action: "review_advance", ym: x.ym, answer: "yes" })}>Taip – mokėjome avansą</Button>
                <Button size="small" variant="outlined" disabled={busy} sx={{ textTransform: "none" }}
                  onClick={() => onAction({ action: "review_advance", ym: x.ym, answer: "no" })}>Ne – avanso nemokėjome</Button>
              </>
            ) : x.code === "lag" ? (
              <>
                <Button size="small" variant="outlined" disabled={busy} sx={{ textTransform: "none" }}
                  onClick={() => onAction({ action: "review_lag", lag: 0 })}>Tą patį mėnesį – {last} DU jau išmokėtas</Button>
                <Button size="small" variant="outlined" disabled={busy} sx={{ textTransform: "none" }}
                  onClick={() => onAction({ action: "review_lag", lag: 1 })}>Kitą mėnesį – {last} DU mokame {start}</Button>
              </>
            ) : (
              <Button size="small" disabled={busy} sx={{ textTransform: "none" }}
                onClick={() => onAction({ action: "review_dismiss", code: x.code })}>Peržiūrėjau</Button>
            )}
          </Box>
        </Box>
      ))}
    </Box>
  );
}

// Paskutinį mėnesį išmokėta daugiau nei pagal Sodrą: avansas ar ligos dienos / kitos išmokos?
function AdvanceChoice({ data, locked, onAction, confirmed }) {
  const q = unpaidCalc(data).advance_q;
  if (!q || (confirmed && q.answer)) return null;
  const opt = (v, title, tip) => {
    const on = q.answer === v;
    return (
      <Box onClick={() => !locked && !on && onAction(confirmed ? { action: "review_advance", ym: q.ym, answer: v } : { action: "set_advance", ym: q.ym, answer: v })}
        sx={{ flex: "1 1 240px", p: 1.25, borderRadius: 2, border: "1.5px solid", cursor: locked || on ? "default" : "pointer",
          borderColor: on ? "primary.main" : "#D0D5DD", bgcolor: on ? "#EFF4FF" : "#fff", "&:hover": locked || on ? {} : { borderColor: "primary.main" } }}>
        <Box sx={{ display: "flex", alignItems: "flex-start", gap: 0.5 }}>
          <Typography sx={{ fontSize: 13.5, fontWeight: 700, flex: 1 }}>{on ? "✓ " : ""}{title}</Typography>
          <Tooltip arrow placement="top" title={<Box sx={{ fontSize: 12.5, lineHeight: 1.55, p: 0.25 }}>{tip}</Box>}>
            <HelpOutlineIcon onClick={(e) => e.stopPropagation()} sx={{ fontSize: 17, color: "#98A2B3", mt: 0.15, cursor: "help" }} />
          </Tooltip>
        </Box>
      </Box>
    );
  };
  return (
    <Box sx={{ mb: 1.5, p: 1.75, borderRadius: 2.5, border: "1px solid", textAlign: "left",
      borderColor: q.answer == null ? "#FEC84B" : "#D1E0FF", bgcolor: q.answer == null ? "#FFFAEB" : "#F5F8FF" }}>
      <Typography sx={{ fontSize: 13.5, fontWeight: 700, color: q.answer == null ? "#B54708" : "#1849A9" }}>
        Ar {q.ym} mokėjote avansą?{q.answer == null ? " – pasirinkite" : ""}</Typography>
      <Typography sx={{ fontSize: 12.5, color: "#344054", mt: 0.5, mb: 1, lineHeight: 1.55 }}>
        Pagal GPM313 {q.ym} išmokėta <b>{money(q.amount)}</b> daugiau, nei priskaičiuota pagal Sodrą. Tai gali būti {q.ym} avansas
        arba darbdavio apmokėtos ligos dienos ir kitos išmokos.</Typography>
      <Box sx={{ display: "flex", gap: 1, flexWrap: "wrap" }}>
        {opt("yes", `Taip – ${q.ym} mokėjome avansą`,
          <>Ši suma jau išmokėta darbuotojams už {q.ym}, todėl perėjimo dieną neišmokėta bus mažesnė.<br /><br />
            Kitame lange (stulpelis „Jau išmokėta“) įrašysite, kam ir kiek – iš GPM313 to nustatyti negalime.</>)}
        {opt("no", "Ne – avanso nemokėjome",
          <>Skirtumas – darbdavio apmokėtos ligos dienos ar kitos išmokos, kurių nėra Sodros pajamose.<br /><br />
            Neišmokėta perėjimo dieną liks visas {q.ym} atlyginimas.</>)}
      </Box>
    </Box>
  );
}

// Pertrauka: DU DokSkene neskaičiuotas (tikėtina - skaičiuota kita programa) -> atnaujinti perėjimą
function GapBox({ gap, busy, onAction }) {
  if (!gap) return null;
  const start = String(gap.new_start).slice(0, 7);
  return (
    <Box sx={{ maxWidth: 720, mx: "auto", mb: 2.5, p: 1.75, textAlign: "left", borderRadius: 2.5, border: "1px solid #FEC84B", bgcolor: "#FFFAEB" }}>
      <Typography sx={{ fontSize: 14, fontWeight: 700, color: "#B54708" }}>{gap.months.join(", ")} DU DokSkene nepaskaičiuotas</Typography>
      <Typography sx={{ fontSize: 12.5, color: "#344054", mt: 0.5, lineHeight: 1.6 }}>
        Jei šių mėnesių atlyginimus skaičiavote kita programa, atnaujinkite perėjimą – DU DokSkene tęsite nuo <b>{start}</b>.
        {" "}Jūsų jau įvesti darbuotojų duomenys (profesijos, algos, NPD ir kt.) liks – reikės tik įkelti naujas Sodros ir VMI
        ataskaitas (arba įvesti sumas ranka).
        {gap.mode === "resume" && <> Jau patvirtinti DokSkene mėnesiai nesikeis.</>}</Typography>
      <Box sx={{ display: "flex", gap: 1, mt: 1.25, flexWrap: "wrap" }}>
        <Button size="small" variant="contained" disableElevation disabled={busy} sx={{ textTransform: "none" }}
          onClick={() => window.confirm(`Atnaujinti perėjimą – DU DokSkene nuo ${start}?`) && onAction({ action: "gap_resolve" })}>
          Atnaujinti perėjimą nuo {start}</Button>
        <Button size="small" disabled={busy} sx={{ textTransform: "none" }} onClick={() => onAction({ action: "gap_snooze" })}>
          Ne, skaičiuosiu DokSkene</Button>
      </Box>
    </Box>
  );
}

function LagChoice({ data, locked, onAction }) {
  const c = unpaidCalc(data);
  if (!c.lag_ambiguous) return null;
  const last = dayjs(data.du_start).subtract(1, "month").format("YYYY-MM");
  const start = dayjs(data.du_start).format("YYYY-MM");
  const opt = (v, title, sub, tip) => {
    const on = c.lag_choice === v;
    return (
      <Box onClick={() => !locked && !on && onAction({ action: "set_lag", lag: v })}
        sx={{ flex: "1 1 260px", p: 1.25, borderRadius: 2, border: "1.5px solid", cursor: locked || on ? "default" : "pointer",
          borderColor: on ? "primary.main" : "#D0D5DD", bgcolor: on ? "#EFF4FF" : "#fff", "&:hover": locked || on ? {} : { borderColor: "primary.main" } }}>
        <Box sx={{ display: "flex", alignItems: "flex-start", gap: 0.5 }}>
          <Typography sx={{ fontSize: 13.5, fontWeight: 700, flex: 1 }}>{on ? "✓ " : ""}{title}</Typography>
          <Tooltip arrow placement="top" title={<Box sx={{ fontSize: 12.5, lineHeight: 1.55, p: 0.25 }}>{tip}</Box>}>
            <HelpOutlineIcon onClick={(e) => e.stopPropagation()} sx={{ fontSize: 17, color: "#98A2B3", mt: 0.15, cursor: "help" }} />
          </Tooltip>
        </Box>
        <Typography sx={{ fontSize: 12, color: "text.secondary", mt: 0.25 }}>{sub}</Typography>
      </Box>
    );
  };
  return (
    <Box sx={{ mb: 1.5, p: 1.75, borderRadius: 2.5, border: "1px solid", borderColor: c.lag_choice == null ? "#FEC84B" : "#D1E0FF",
      bgcolor: c.lag_choice == null ? "#FFFAEB" : "#F5F8FF" }}>
      <Typography sx={{ fontSize: 13.5, fontWeight: 700, color: c.lag_choice == null ? "#B54708" : "#1849A9" }}>
        Kada išmokamas DU?{c.lag_choice == null ? " – pasirinkite" : ""}</Typography>
      <Typography sx={{ fontSize: 12.5, color: "#344054", mt: 0.5, mb: 1, lineHeight: 1.55 }}>
        {c.lag_reason === "no_313"
          ? <>Neįkelti GPM313 (arba jų per mažai), todėl nežinome, ar {last} DU jau išmokėtas. Įkelkite GPM313 nuo metų pradžios – nustatysime patys, arba pasirinkite:</>
          : <>Visų mėnesių sumos vienodos, todėl iš ataskaitų negalime nustatyti, ar {last} DU jau išmokėtas.</>}</Typography>
      <Box sx={{ display: "flex", gap: 1, flexWrap: "wrap" }}>
        {opt(0, `Tą patį mėnesį – ${last} DU jau išmokėtas`, "Neišmokėta perėjimo dienai nieko nėra",
          <>Pvz. {last} atlyginimą išmokate dar tą patį mėnesį (paskutinėmis dienomis).<br /><br />
            Tada perėjimo dieną darbuotojams nieko neskolinga: stulpelis „Neišmokėta“ bus 0, išmokėjimų DokSkenas nesukurs.
            {" "}{start} atlyginimą skaičiuosite ir išmokėsite jau DokSkene.</>)}
        {opt(1, `Kitą mėnesį – ${last} DU mokėsime ${start}`, "Lieka neišmokėtas – išmokėsite DokSkene",
          <>Pvz. {last} atlyginimą išmokate {start} 5–15 d.<br /><br />
            Tada perėjimo dieną darbuotojams liko neišmokėtas {last} atlyginimas: DokSkenas apskaičiuos sumas į rankas
            (stulpelis „Neišmokėta“), sukurs išmokėjimus {start} mėnesiui ir įtrauks juos į {start} GPM313.
            {" "}{last} DU iš naujo neskaičiuojamas – tik išmokamas.</>)}
      </Box>
      <Typography sx={{ fontSize: 11.5, color: "text.secondary", mt: 0.75 }}>
        Pasirinkus sumas stulpelyje „Neišmokėta“ galėsite pataisyti (pvz. jei dalis jau išmokėta).</Typography>
    </Box>
  );
}
const r2 = (v) => Math.round(Number(v || 0) * 100) / 100;

function UnpaidMonths({ months }) {
  if (!months?.length) return null;
  return (
    <Table size="small" sx={{ mt: 1, maxWidth: 560, "& td, & th": { fontSize: 12.5, py: 0.5 } }}>
      <TableHead><TableRow>
        <TableCell>GPM313</TableCell><TableCell align="right">Išmokėta (GPM313)</TableCell>
        <TableCell align="right">Pagal Sodrą</TableCell><TableCell align="right">Skirtumas</TableCell>
      </TableRow></TableHead>
      <TableBody>
        {months.map((x) => (
          <TableRow key={x.ym}>
            <TableCell>{x.ym}</TableCell><TableCell align="right">{money(x.g5)}</TableCell>
            <TableCell align="right">{money(x.inc)}</TableCell>
            <TableCell align="right" sx={{ color: Math.abs(Number(x.diff)) > 0.02 ? "#B54708" : "text.secondary" }}>
              {Number(x.diff) > 0 ? "+" : ""}{money(x.diff)}{x.sick ? " · liga" : ""}</TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

function UnpaidBanner({ data, onOpen }) {
  const [more, setMore] = useState(false);
  const c = unpaidCalc(data);
  if (!unpaidMismatch(data)) return null;
  const ahead = Number(c.paid_ahead || 0);
  return (
    <Box sx={{ mb: 1.5, p: 1.75, borderRadius: 2.5, border: "1px solid #D1E0FF", bgcolor: "#F5F8FF" }}>
      <Typography sx={{ fontSize: 13.5, fontWeight: 700, color: "#1849A9" }}>
        {c.paid_last ? "Paskutinio mėnesio DU jau išmokėjo ankstesnė programa"
          : c.last_missing ? `${c.last_missing} DU Sodroje dar nėra – neišmokėta apskaičiuota apytiksliai`
            : "GPM313 ir Sodros sumos nesutampa"}</Typography>
      {c.last_missing && <Typography sx={{ fontSize: 12.5, color: "#344054", mt: 0.5, lineHeight: 1.55 }}>
        Įkeltoje S50 nėra {c.last_missing} pajamų – mėnesio ataskaita Sodrai teikiama iki kito mėnesio 15 d.
        {" "}Neišmokėtą sumą perėjimo dienai apskaičiavome <b>apytiksliai</b> – pagal paskutinių mėnesių pajamas (jei jos pastovios) arba algą.
        {" "}Jei kas nors sirgo, atostogavo, gavo priedų ar avansą – pataisykite pagal ankstesnės programos žiniaraštį.
        {" "}Tiksliausia: palaukite ataskaitos pateikimo ir įkelkite naują S50.</Typography>}
      {c.paid_last && <Typography sx={{ fontSize: 12.5, color: "#344054", mt: 0.5, lineHeight: 1.55 }}>
        Įkeltas GPM313 už <b>{c.paid_last}</b> – jame jau išmokėtas {dayjs(data.du_start).subtract(1, "month").format("YYYY-MM")} DU,
        todėl antrą kartą jo nemokėsime. Neišmokėta lieka tik tai, ko pagal sumas trūksta.
        {" "}Šio mėnesio GPM313 DokSkene teikti nereikia – jį pateikė ankstesnė programa.</Typography>}
      {((!c.paid_last && !c.last_missing) || ahead < -0.02) && <Typography sx={{ fontSize: 12.5, color: "#344054", mt: 0.5, lineHeight: 1.55 }}>
        Išmokėta pagal GPM313 skiriasi nuo priskaičiuoto pagal Sodrą – dažniausiai dėl avansų.{" "}
        {ahead > 0 ? <>Jau išmokėta <b>{money(ahead)}</b> daugiau – tikėtina, avansai ar atostoginiai už paskutinį mėnesį. </>
          : ahead < 0 ? <>Išmokėta <b>{money(-ahead)}</b> mažiau – tikėtina, dalis DU dar neišmokėta. </> : null}
        {Number(c.advance_unassigned) > 0 && <><b>Kam išmokėta {money(c.advance_unassigned)} iš anksto, iš ataskaitų nustatyti negalime</b> – įrašykite
          {" "}stulpelyje „Jau išmokėta“ (mygtukas žemiau). </>}
        {c.arrears_unassigned && <><b>{money(c.arrears_unassigned.gross)} (bruto) už {c.arrears_unassigned.months.join(", ")} neišmokėta, bet nežinome kam</b> –
          {" "}suma nesutampa su jokiu darbuotoju. Jei ji tikrai dar neišmokėta, padidinkite „Neišmokėta“ tiems darbuotojams, kuriems priklauso. </>}
        {c.missing?.filter((x) => x !== c.last_missing).length > 0 && <><b>Trūksta GPM313 arba S50 už {c.missing.filter((x) => x !== c.last_missing).join(", ")}</b> – avansų neįvertinome, įkelkite trūkstamus arba įrašykite avansus ranka. </>}
        {c.short_small?.length > 0 && <>Nedideli trūkumai ({c.short_small.map((x) => `${x.ym}: ${money(x.gross)}`).join(", ")} bruto) nesutampa su jokiu darbuotoju – neišmokėtais nelaikome (dažniausiai išskaitos ar apvalinimai). Jei tai neišmokėtas DU – įrašykite ranka. </>}
        Neišmokėtą sumą perėjimo dienai (<b>{money(data.people.filter((p) => p.include).reduce((a, p) => a + Number(p.unpaid_amount || 0), 0))}</b> į rankas) paskirstėme darbuotojams – patikrinkite pagal ankstesnės programos žiniaraštį.
      </Typography>}
      <Box sx={{ display: "flex", gap: 1, mt: 1, alignItems: "center", flexWrap: "wrap" }}>
        <Button size="small" variant="contained" disableElevation onClick={onOpen} sx={{ textTransform: "none", borderRadius: 2 }}>
          Peržiūrėti neišmokėtas sumas</Button>
        <Button size="small" onClick={() => setMore((v) => !v)} endIcon={more ? <ExpandLessIcon /> : <ExpandMoreIcon />}
          sx={{ textTransform: "none", fontSize: 12.5 }}>Pagal mėnesius</Button>
      </Box>
      <Collapse in={more}><UnpaidMonths months={c.months} /></Collapse>
    </Box>
  );
}

const EMPTY_ROW = {};

const UnpaidRow = memo(function UnpaidRow({ p, x, r, hasArr, locked, onAdvance, onUnpaid }) {
  const noNet = r.net === null || r.net === undefined;
  return (
    <TableRow>
      <TableCell>{p.first_name} {p.last_name}{!p.employed && <Typography component="span" sx={{ fontSize: 11.5, color: "text.secondary" }}> · išėjo</Typography>}</TableCell>
      <TableCell align="right">{x ? money(x.income) : "–"}{x?.estimated && <Tooltip title="Apytiksliai pagal paskutinių mėnesių pajamas ar algą – Sodroje šio mėnesio pajamų dar nėra">
        <Typography component="span" sx={{ fontSize: 11.5, color: "warning.dark", cursor: "help" }}> ~</Typography></Tooltip>}</TableCell>
      <TableCell align="right" sx={{ color: "text.secondary" }}>{noNet ? "–" : money(r.net)}</TableCell>
      {hasArr && <TableCell align="right" sx={{ color: r.arr ? "#B54708" : "text.secondary" }}>{r.arr ? `+${money(r.arr)}` : "–"}</TableCell>}
      <TableCell align="right">
        <Num size="sm" align="right" suffix="€" value={r.advance ? String(r.advance) : ""} width={100} disabled={locked || noNet} placeholder="0"
          onSave={(v) => onAdvance(p.id, v)} /></TableCell>
      <TableCell align="right">
        <Num size="sm" align="right" suffix="€" value={r.unpaid === "" || r.unpaid === undefined ? "" : String(r.unpaid)} width={120} disabled={locked}
          onSave={(v) => onUnpaid(p.id, v)} /></TableCell>
    </TableRow>
  );
});

function UnpaidDialog(props) {
  return props.open ? <UnpaidDialogBody {...props} /> : null;     // uždarytas - nieko neskaičiuojame
}

function UnpaidDialogBody({ data, locked, busy, onClose, onAction }) {
  const c = unpaidCalc(data);
  const calc = c.people || {};
  const people = data.people.filter((p) => p.include && !(!p.employed && p.end_date && p.end_date >= data.du_start)
    && (calc[p.person_code] || Number(p.unpaid_amount) > 0 || (p.employed && !(p.start_date && p.start_date >= data.du_start))));
  const initRows = () => {
    const init = {};
    people.forEach((p) => {
      const x = calc[p.person_code];
      const net = x ? Number(x.net) : null;
      const arr = x ? Number(x.arrears || 0) : 0;
      const unpaid = p.unpaid_amount === null || p.unpaid_amount === undefined || p.unpaid_amount === "" ? "" : r2(p.unpaid_amount);
      init[p.id] = { net, arr, advance: net !== null && unpaid !== "" ? r2(Math.max(0, net + arr - unpaid)) : x ? Number(x.advance) : 0, unpaid };
    });
    return init;
  };
  const [rows, setRows] = useState(initRows);                // iš karto - be antro piešimo
  const [q, setQ] = useState("");
  const qq = q.trim().toLowerCase();
  const shown = qq ? people.filter((p) => `${p.first_name} ${p.last_name}`.toLowerCase().includes(qq)) : people;
  const onAdvance = useCallback((id, v) => setRows((s) => {   // stabilūs - memo eilutės
    const r = s[id];
    const adv = v === "" ? 0 : Number(toDot(v));
    return { ...s, [id]: { ...r, advance: adv, ...(r.net !== null ? { unpaid: r2(Math.max(0, r.net - adv + (r.arr || 0))) } : {}) } };
  }), []);
  const onUnpaid = useCallback((id, v) => setRows((s) => ({ ...s, [id]: { ...s[id], unpaid: v === "" ? "" : r2(v) } })), []);
  const noAdvances = () => setRows((s) => Object.fromEntries(Object.entries(s).map(([id, r]) =>
    [id, { ...r, advance: 0, unpaid: r.net !== null ? r2(r.net + (r.arr || 0)) : r.unpaid }])));
  const total = Object.values(rows).reduce((a, r) => a + Number(r.unpaid || 0), 0);
  const advTotal = Object.values(rows).reduce((a, r) => a + Number(r.advance || 0), 0);
  const ahead = Number(c.paid_ahead || 0);
  const hasArr = people.some((p) => Number(calc[p.person_code]?.arrears || 0) > 0);
  const save = () => {
    if (ahead > 0 && Number(c.advance_unassigned) > 0 && advTotal + 1 < ahead
      && !window.confirm(`Paskirstyta ${money(advTotal)} iš ${money(ahead)}. Likusią ${money(ahead - advTotal)} laikyti ne avansu (pvz. ligos dienos, kitos išmokos)?`)) return;
    const items = {};
    people.forEach((p) => { const r = rows[p.id]; if (r) items[p.id] = { advance: r.net !== null && r.net !== undefined ? String(r.advance || "") : undefined, unpaid: r.unpaid === "" ? null : String(r.unpaid) }; });
    onAction({ action: "unpaid_set", items }).then((d) => d && onClose());
  };
  return (
    <Dialog open onClose={onClose} fullWidth maxWidth="md" disableScrollLock PaperProps={{ sx: { borderRadius: 3 } }}>
      <DialogTitle sx={{ pb: 0.5 }}>Neišmokėta perėjimo dienai ({data.du_start})</DialogTitle>
      <DialogContent>
        <Typography sx={{ fontSize: 12.5, color: "text.secondary", mb: 1.5, lineHeight: 1.55 }}>
          Kiek DU į rankas darbuotojui dar neišmokėta – bus sukurti išmokėjimai DU pradžios mėnesiui.
          {ahead > 0 && <> Pagal GPM313 ir Sodros skirtumą jau išmokėta <b>{money(ahead)}</b> daugiau – tikėtina, avansai ar atostoginiai už paskutinį mėnesį.
            {Number(c.advance_unassigned) > 0 ? <> Kam ir kiek – iš ataskaitų nustatyti negalime: <b>įrašykite stulpelyje „Jau išmokėta“</b>.</> : <> Priskyrėme pagal sumas – patikrinkite.</>}</>}
          {c.arrears_unassigned && <> Dar <b>{money(c.arrears_unassigned.gross)}</b> (bruto) už {c.arrears_unassigned.months.join(", ")} neišmokėta, bet suma nesutampa
            su jokiu darbuotoju – jei ji dar neišmokėta, padidinkite „Neišmokėta“ tiems, kuriems priklauso.</>}
          {ahead < 0 && <> Pagal GPM313 ir Sodros skirtumą išmokėta <b>{money(-ahead)}</b> mažiau – priskyrėme tiems, kuriems tą mėnesį trūko (pagal sumas), stulpelyje „Anksčiau neišmokėta“ (į rankas).</>}
          {c.advance_pct && <> Avansas pasiūlytas pagal DU nustatymus – <b>{c.advance_pct} %</b> nuo grynojo. Jei mokate kitaip – pataisykite.</>}

          {" "}Į rankas apskaičiuota apytiksliai – tiksliai rasite ankstesnės programos žiniaraštyje.
        </Typography>
        {people.length > 20 && <TextField size="small" placeholder="Ieškoti darbuotojo" value={q} onChange={(e) => setQ(e.target.value)}
          sx={{ width: 260, mb: 1, "& input": { fontSize: 13 } }} />}
        <Table size="small" sx={{ "& td, & th": { fontSize: 13, px: 1 } }}>
          <TableHead><TableRow>
            <TableCell>Darbuotojas</TableCell><TableCell align="right">Paskutinio mėn. DU</TableCell>
            <TableCell align="right">Į rankas (apsk.)</TableCell>
            {hasArr && <TableCell align="right">Anksčiau neišmokėta</TableCell>}
            <TableCell align="right">Jau išmokėta</TableCell>
            <TableCell align="right">Neišmokėta</TableCell>
          </TableRow></TableHead>
          <TableBody>
            {shown.map((p) => (
              <UnpaidRow key={p.id} p={p} x={calc[p.person_code]} r={rows[p.id] || EMPTY_ROW} hasArr={hasArr} locked={locked}
                onAdvance={onAdvance} onUnpaid={onUnpaid} />
            ))}
            <TableRow sx={{ "& td": { fontWeight: 700, borderBottom: 0 } }}>
              <TableCell colSpan={hasArr ? 4 : 3}>Iš viso</TableCell>
              <TableCell align="right">
                {money(advTotal)}
                {ahead > 0 && <Typography sx={{ fontSize: 11.5, fontWeight: 400, color: Math.abs(advTotal - ahead) <= 1 ? "success.main" : "warning.dark" }}>
                  {Math.abs(advTotal - ahead) <= 1 ? "✓ sutampa su skirtumu" : `paskirstyta ${money(advTotal)} iš ${money(ahead)}`}</Typography>}
              </TableCell>
              <TableCell align="right">{money(total)}</TableCell>
            </TableRow>
          </TableBody>
        </Table>
        {c.months?.length > 0 && <Box sx={{ mt: 1.5 }}>
          <Typography sx={{ fontSize: 12.5, fontWeight: 600 }}>Skirtumai pagal mėnesius</Typography>
          <UnpaidMonths months={c.months} />
        </Box>}
      </DialogContent>
      <DialogActions sx={{ px: 3, pb: 2, gap: 1, flexWrap: "wrap" }}>
        {!locked && <Button size="small" onClick={noAdvances} sx={{ textTransform: "none" }}>Nieko neišmokėta iš anksto</Button>}
        {!locked && <Button size="small" disabled={busy} onClick={() => onAction({ action: "unpaid_reset" }).then((d) => d && onClose())}
          sx={{ textTransform: "none", mr: "auto" }}>Atkurti apskaičiuotas</Button>}
        <Button onClick={onClose} sx={{ textTransform: "none" }}>{locked ? "Uždaryti" : "Atšaukti"}</Button>
        {!locked && <Button variant="contained" disableElevation disabled={busy} onClick={save} sx={{ textTransform: "none", fontWeight: 700 }}>Išsaugoti</Button>}
      </DialogActions>
    </Dialog>
  );
}

// Ar darbuotojas iš tikrųjų dar dirba (yra S29 arba gavo pajamų už paskutinį mėnesį) - prieš žymint „nebedirba“
function workingSigns(p, data) {
  const inc = Number(unpaidCalc(data).people?.[p.person_code]?.income || 0);
  const hasS29 = (data.summary?.files || []).some((f) => String(f.form || "").replace(/-/g, "") === "S29");
  const s29 = hasS29 && !p.s29_missing;
  return inc > 0 || s29 ? { inc, s29, month: dayjs(data.du_start).subtract(1, "month").format("YYYY-MM") } : null;
}

function StillWorkingDialog({ ask, onClose }) {
  if (!ask) return null;
  const { p, signs, onYes } = ask;
  const why = [signs.s29 && "yra Sodros darbuotojų sąraše (S29)", signs.inc > 0 && `gavo atlyginimą už ${signs.month} (${money(signs.inc)})`]
    .filter(Boolean).join(" ir ");
  return (
    <Dialog open onClose={onClose} maxWidth="xs" fullWidth disableScrollLock>
      <DialogContent sx={{ pt: 2.5 }}>
        <Typography sx={{ fontSize: 16, fontWeight: 800, mb: 1 }}>{p.first_name} {p.last_name} tebedirba jūsų įmonėje?</Typography>
        <Typography sx={{ fontSize: 13.5, color: "#344054", lineHeight: 1.6 }}>
          Pagal ataskaitas jis {why}.<br /><br />
          Jei pažymėsite, kad nebedirba, DokSkenas jam <b>neskaičiuos atlyginimo</b>, o jo <b>nebus darbo apmokėjimo sistemoje
          (DAS), pareigybių grupėse ir SDUP</b> – juos teks pildyti ranka.<br /><br />
          Žymėkite tik tuo atveju, jei jis jau išėjo iš darbo arba jo atlyginimą skaičiuosite kitur.</Typography>
      </DialogContent>
      <Box sx={{ px: 3, pb: 2, display: "flex", gap: 1, justifyContent: "flex-end" }}>
        <Button color="inherit" onClick={() => { onYes(); onClose(); }} sx={{ textTransform: "none", color: "text.secondary" }}>
          Vis tiek – nebedirba</Button>
        <Button variant="contained" disableElevation onClick={onClose} sx={{ textTransform: "none", fontWeight: 700 }}>Palikti – dirba</Button>
      </Box>
    </Dialog>
  );
}

function PersonDialog({ p, data, locked, onPerson, onClose, onNext, onKids, onAskGone }) {
  // piešiama dalimis: pirma - viršus (langas atsidaro iš karto), kiti blokai - kituose kadruose
  const [stage, setStage] = useState(0);
  useEffect(() => {
    if (stage >= 3) return undefined;
    const t = requestAnimationFrame(() => setTimeout(() => setStage(3), 0));   // laukai lengvi - likusi dalis vienu kartu
    return () => cancelAnimationFrame(t);
  }, [stage]);
  if (!p) return null;
  const set = (patch) => onPerson(p.id, patch);
  const def = data.summary?.summed_default || data.summed_default || {};
  const summed = p.work_time_mode === "02";
  const hourly = p.pay_form === "hourly";
  const state = p.transition_state || "work";
  const sickGap = p.transition_from ? dayjs(data.du_start).diff(dayjs(p.transition_from), "day") : null;
  const req = requiredOf(p);
  const done = req.filter(Boolean).length;
  const vacDate = data.summary?.vacation_date || dayjs(data.du_start).subtract(1, "day").format("YYYY-MM-DD");
  const warn = salaryWarn(p, data);
  const adv = unpaidCalc(data).people?.[p.person_code];
  const vdu = vduPeriod(p, data);
  const rec = vduCheck(p) ? <Chip size="small" label="patikrinkite" sx={{ height: 20, fontSize: 11, fontWeight: 600, bgcolor: "#FFFAEB", color: "#B54708" }} />
    : !vdu && data.summary?.gpm_split_estimated ? <Chip size="small" label="nebūtina" sx={{ height: 20, fontSize: 11, fontWeight: 600, bgcolor: "#F2F4F7", color: "#475467" }} /> : null;
  return (
    <Dialog open onClose={onClose} fullWidth maxWidth="md" disableScrollLock transitionDuration={{ enter: 120, exit: 120 }}
      PaperProps={{ sx: { borderRadius: 3, height: "calc(100% - 64px)" } }}>
      <Box sx={{ px: 3, pt: 2.5, pb: 2, borderBottom: "1px solid", borderColor: "divider", display: "flex", gap: 2, alignItems: "flex-start" }}>
        <Box sx={{ flex: 1, minWidth: 0 }}>
          <Typography sx={{ fontSize: 18, fontWeight: 700 }}>{p.first_name} {p.last_name}</Typography>
          <Typography sx={{ fontSize: 13, color: "text.secondary" }}>
            {codeLabel(p)}{p.start_date ? ` · dirba nuo ${p.start_date}` : ""}
          </Typography>
          <Box sx={{ display: "flex", alignItems: "center", gap: 1.25, mt: 1 }}>
            <LinearProgress variant="determinate" value={(100 * done) / req.length} color={done === req.length ? "success" : "warning"}
              sx={{ width: 220, height: 6, borderRadius: 99, bgcolor: "#EAECF0" }} />
            <Typography sx={{ fontSize: 12, color: "text.secondary" }}>Būtini laukai: {done} iš {req.length}</Typography>
          </Box>
        </Box>
        <IconButton onClick={onClose} aria-label="Uždaryti"><CloseIcon /></IconButton>
      </Box>

      <DialogContent sx={{ px: 3, py: 2.5, bgcolor: "#F8FAFC", position: "relative" }}>
        {stage < 3 && <Box sx={{ position: "absolute", inset: 0, display: "flex", alignItems: "center", justifyContent: "center", zIndex: 1 }}>
          <CircularProgress size={30} /></Box>}
        <Box sx={{ display: "flex", flexDirection: "column", gap: 2, visibility: stage < 3 ? "hidden" : "visible" }}>
        {stage >= 1 && <>
        {isForeign(p) && <Block title="Asmens duomenys (užsienietis)">
          <Box sx={grid3}>
            <FL label="SD numeris" help="Sodros socialinio draudimo numeris – naudojamas vietoj asmens kodo.">
              <TextField size="small" fullWidth value={p.person_code.slice(2)} disabled /></FL>
            <FL label="Gimimo data" req><DateField value={p.birth_date} disabled={locked} error={!p.birth_date} width="100%"
              onChange={(v) => set({ birth_date: v })} /></FL>
            <FL label="Lytis" req help="Reikalinga SDUP ataskaitai."><Seg value={p.gender || ""} disabled={locked}
              options={[["M", "Vyras"], ["F", "Moteris"]]} onChange={(v) => set({ gender: v })} /></FL>
          </Box>
        </Block>}
        <Block title="Darbo sutartis">
          <Box sx={grid2}>
            <FL label="Darbo pradžia" req><DateField value={p.start_date} disabled={locked} error={!p.start_date} width="100%"
              onChange={(v) => set({ start_date: v })} /></FL>
            <FL label="Sutarties rūšis" req><Sel value={p.contract_type === "02" ? "02" : "01"} width="100%" disabled={locked}
              options={[["01", "Neterminuota"], ["02", "Terminuota"]]} onChange={(v) => set({ contract_type: v })} /></FL>
            <FL label="Profesija (LPK)" req help={HELP.profession} sx={{ gridColumn: { sm: "span 2" } }}>
              <ProfessionPicker p={p} locked={locked} onPerson={onPerson} width="100%" />
            </FL>
          </Box>
        </Block>

        <Block title="Atlyginimas ir darbo laikas">
          <Box sx={grid3}>
            <FL label="Apmokėjimas" req><Seg value={hourly ? "hourly" : "monthly"} disabled={locked}
              options={[["monthly", "Mėnesinis"], ["hourly", "Valandinis"]]} onChange={(v) => set({ pay_form: v, base_amount: "" })} /></FL>
            <FL label={hourly ? "Įkainis, € per val." : "Alga, € per mėn."} req help={HELP.salary}
              note={warn ? <Box component="span" sx={{ color: "warning.dark" }}>⚠ Pagal Sodrą – patikrinkite: {warn}</Box> : null}>
              <Num value={p.base_amount} width="100%" disabled={locked} error={!(Number(p.base_amount) > 0)} suffix="€"
                onSave={(v) => set({ base_amount: v })} /></FL>
            <FL label="Norma, val. per sav." req help={HELP.norm}
              note={lowPay(p, data.summary?.mva)?.text ? <Box component="span" sx={{ color: "error.main" }}>{lowPay(p, data.summary?.mva).text}</Box> : null}>
              <Num value={p.weekly_hours} width="100%" disabled={locked || (!summed && isMonthly(p.day_rules))}
              error={!(Number(p.weekly_hours) > 0) || !!lowPay(p, data.summary?.mva)} onSave={(v) => set({ weekly_hours: v })} /></FL>
          </Box>
          <Box sx={{ ...grid2, mt: 2 }}>
            <FL label="Kaip dirba?" req help={HELP.regime}
              note={!summed && data.summary?.summed_hint?.[p.person_code]
                ? <Box component="span" sx={{ color: "warning.dark" }}>Galbūt suminė: {data.summary.summed_hint[p.person_code]}. Patikrinkite darbo sutartyje</Box>
                : null}>
              <WorkModeSeg p={p} locked={locked} set={set} startDate={data.du_start} /></FL>
            {!summed && <FL label="Darbo laiko režimas (SDUP)" help={HELP.mode}><Sel value={p.work_time_mode || "01"} options={SDUP_MODES}
              width="100%" disabled={locked} onChange={(v) => set({ work_time_mode: v })} /></FL>}
          </Box>
          {!summed && <WeekEditor p={p} locked={locked} set={set} startDate={data.du_start} />}
          {summed && (
            <Box sx={{ mt: 2, p: 2, borderRadius: 2, bgcolor: "#F5F8FF", border: "1px solid #D1E0FF" }}>
              <Box sx={grid2}>
                <FL label="Apskaitinis laikotarpis"><Sel value={String(p.summed_period_months || def.months || 3)} width="100%" disabled={locked}
                  options={[["1", "1 mėn."], ["2", "2 mėn."], ["3", "3 mėn."]]} onChange={(v) => set({ summed_period_months: v })} /></FL>
                <FL label="Dabartinis laikotarpis prasidėjo"><DateField month value={p.summed_period_start || def.start} disabled={locked}
                  width="100%" onChange={(v) => set({ summed_period_start: v })} /></FL>
              </Box>
              {p.summed_mid_period ? (
                <>
                  <Typography sx={{ fontSize: 12.5, color: "#1849A9", mt: 1.75, mb: 1.25 }}>
                    Laikotarpis prasidėjo iki DU pradžios – įveskite jo valandas iki perėjimo iš senos programos.
                  </Typography>
                  <Box sx={grid3}>
                    <FL label="Dirbta, val." req help={HELP.summedWorked}><Num value={p.summed_worked_hours} width="100%" disabled={locked}
                      error={p.summed_worked_hours === null || p.summed_worked_hours === ""} onSave={(v) => set({ summed_worked_hours: v })} /></FL>
                    <FL label="Nebuvimai, val." help={HELP.summedAbsence}><Num value={p.summed_absence_hours} width="100%" disabled={locked}
                      onSave={(v) => set({ summed_absence_hours: v })} /></FL>
                    <FL label="Apmokėti viršvalandžiai, val." help={HELP.summedPaidOt}><Num value={p.summed_paid_overtime} width="100%"
                      disabled={locked} onSave={(v) => set({ summed_paid_overtime: v })} /></FL>
                  </Box>
                </>
              ) : (
                <Typography sx={{ fontSize: 12.5, color: "#1849A9", mt: 1.5 }}>Laikotarpis prasideda kartu su DU DokSkene – valandų iš senos programos nereikia.</Typography>
              )}
            </Box>
          )}
        </Block>

        </>}
        {stage >= 2 && <>
        <Block title="Atostogos">
          <Box sx={grid2}>
            <FL label={`Likutis ${vacDate}, d.`} req help={HELP.vacation}><Num value={p.vacation_balance} width="100%" disabled={locked}
              error={p.vacation_balance === null || p.vacation_balance === ""} onSave={(v) => set({ vacation_balance: v })} /></FL>
            <FL label="Priklauso per metus, d. d." help={HELP.leaveDays}><Num value={p.annual_leave_days || 20} width="100%" disabled={locked}
              onSave={(v) => set({ annual_leave_days: v || 20 })} /></FL>
          </Box>
        </Block>

        {(vdu || data.summary?.gpm_split_estimated) && (
          <Block title={vdu && data.summary?.gpm_split_estimated ? "VDU ir GPM" : vdu ? "VDU" : "GPM"} chip={rec}>
            <Box sx={grid2}>
              {vdu && <FL label={`VDU ${vdu.label}`} help={vduHelp(vdu, summed || hourly)} sx={{ gridColumn: "1 / -1" }}>
                <VduBlock p={p} locked={locked} set={set} /></FL>}
              {data.summary?.gpm_split_estimated && <FL label="GPM nuo sausio iki perėjimo, €" help={HELP.gpmYtd}>
                <Num value={p.gpm_ytd} width="100%" disabled={locked} suffix="€" onSave={(v) => set({ gpm_ytd: v })}
                  placeholder={data.summary?.gpm_ytd_calc?.[p.person_code] ? `Apskaičiuota: ${toComma(data.summary.gpm_ytd_calc[p.person_code])}` : undefined} /></FL>}
            </Box>
          </Block>
        )}

        <Block title={`Perėjimo dieną (${data.du_start})`}>
          <Box sx={grid2}>
            <FL label="Kur darbuotojas yra" help={HELP.transition}><Sel value={state} options={TRANSITION} width="100%" disabled={locked}
              onChange={(v) => set({ transition_state: v })} /></FL>
            {state === "sick" && <FL label="Liga nuo" req help={HELP.sickFrom}><DateField value={p.transition_from} disabled={locked}
              error={!p.transition_from || p.transition_from > data.du_start} width="100%" onChange={(v) => set({ transition_from: v })} /></FL>}
            {state !== "work" && <FL label="Iki" req><DateField value={p.transition_until} disabled={locked} error={!p.transition_until}
              width="100%" onChange={(v) => set({ transition_until: v })} /></FL>}
            {state === "vacation" && <FL label={`Jau išmokėti atostoginiai už ${MONTHS_GEN[dayjs(data.du_start).month()]} dienas, €`} help={HELP.prepaid}>
              <Num value={p.vacation_prepaid_amount} width="100%" disabled={locked} suffix="€" onSave={(v) => set({ vacation_prepaid_amount: v })} /></FL>}
            {state === "sick" && sickGap >= 1 && sickGap <= 14 && (
              <FL label={`Ligos išmoka už ${sickGap === 1 ? p.transition_from : `${p.transition_from} – ${dayjs(p.transition_from).add(1, "day").format("YYYY-MM-DD")}`}, išmokėta senoje programoje, €`}
                help={HELP.sickPaid}>
                <Num value={p.vacation_prepaid_amount} width="100%" disabled={locked} suffix="€" onSave={(v) => set({ vacation_prepaid_amount: v })} /></FL>)}
          </Box>
          {state === "sick" && p.transition_from && (sickGap < 0 ? (
            <Alert severity="error" sx={{ mt: 1.5, py: 0.25 }}>Liga prasidėjo jau DokSkene – čia pasirinkite „Dirba“, o ligą pažymėkite tabelyje.</Alert>
          ) : sickGap === 0 ? (
            <Alert severity="info" sx={{ mt: 1.5, py: 0.25 }}>
              Abi darbdavio apmokamas ligos dienas DokSkenas apmokės automatiškai {MONTHS_GEN[dayjs(data.du_start).month()]} atlyginimuose.
            </Alert>
          ) : sickGap === 1 ? (
            <Alert severity="info" sx={{ mt: 1.5, py: 0.25 }}>
              Antrą ligos dieną ({data.du_start}) DokSkenas apmokės automatiškai {MONTHS_GEN[dayjs(data.du_start).month()]} atlyginimuose
              (jei tai darbo diena pagal grafiką).
            </Alert>
          ) : (
            <Typography sx={{ fontSize: 12.5, color: "text.secondary", mt: 1 }}>Darbdavio apmokamos 2 pirmosios ligos dienos buvo iki perėjimo – jas apmokėjo sena programa.</Typography>
          ))}
          {["childcare", "maternity", "paternity"].includes(state) && <Typography sx={{ fontSize: 12.5, color: "text.secondary", mt: 1 }}>Išmoką moka Sodra – tik pažymime tabelyje.</Typography>}
        </Block>

        </>}
        {stage >= 3 && <>
        <Block title="Mokesčiai ir išmokėjimas">
          <Box sx={grid2}>
            <FL label="NPD" help={HELP.npd}
              note={data.summary?.npd_check?.[p.person_code]
                ? <Box component="span" sx={{ color: data.summary.npd_check[p.person_code].note ? "warning.dark" : "text.secondary" }}>
                    Pagal GPM313: NPD {data.summary.npd_check[p.person_code].mode === "none" ? "netaikytas" : "taikytas"}
                    {data.summary.npd_check[p.person_code].note ? ` – ${data.summary.npd_check[p.person_code].note}` : ""}</Box> : null}>
              <Sel value={p.npd_mode || "standard"} options={NPD} width="100%" disabled={locked}
              onChange={(v) => set({ npd_mode: v, has_disability: DALYV.includes(v) ? true : DALYV.includes(p.npd_mode) ? false : !!p.has_disability })} /></FL>
            <FL label="Sodros minimalios įmokos (nuo MMA)"
              note={data.summary?.grindys_check?.[p.person_code] === "exempt" ? "Pagal S50 išimtis taikyta – patikrinkite priežastį"
                : data.summary?.grindys_check?.[p.person_code] === "applies" ? "Pagal S50 minimalios įmokos taikytos" : null}>
              <Sel value={p.grindys_exempt_reason || "applies"} options={GRINDYS} width="100%" disabled={locked}
                onChange={(v) => set({ grindys_exempt_reason: v === "applies" ? null : v })} /></FL>
            <FL label="Dalyvumo lygis" help={HELP.disability} note={DALYV.includes(p.npd_mode) ? "Pagal pasirinktą NPD" : null}>
              <Sel value={String(!!p.has_disability || DALYV.includes(p.npd_mode))} width="100%" disabled={locked || DALYV.includes(p.npd_mode)}
                options={[["false", "Nenustatytas"], ["true", "Nustatytas (0–55 %)"]]} onChange={(v) => set({ has_disability: v === "true" })} /></FL>
            <FL label={`Neišmokėta perėjimo dienai, €`} help={HELP.unpaid}
              note={unpaidCalc(data).people?.[p.person_code] && !p.unpaid_edited && unpaidMismatch(data) ? (
                <Box component="span" sx={{ display: "inline-flex", alignItems: "center", gap: 0.75 }}>
                  <Chip size="small" label="Apskaičiuota – patikrinkite" sx={{ height: 18, fontSize: 10.5, bgcolor: "#F2F4F7", color: "#475467" }} />
                  {!locked && <Box component="span" onClick={() => set({ unpaid_amount: p.unpaid_amount ?? "" })}
                    sx={{ color: "primary.main", cursor: "pointer", fontSize: 11.5 }}>Tinka</Box>}
                </Box>) : null}>
              <Num value={p.unpaid_amount} width="100%" disabled={locked}
              suffix="€" onSave={(v) => set({ unpaid_amount: v })} /></FL>
            <FL label="IBAN"><TextOnBlur value={p.iban} disabled={locked} placeholder="LT…"
              transform={(x) => x.replace(/\s/g, "").toUpperCase()} onSave={(v) => set({ iban: v })} /></FL>
          </Box>
          <Box sx={{ mt: 1.5 }}>
            <Sw label="Pensijų kaupimas" src="iš Sodros" help={HELP.pension} checked={p.pension} disabled={locked} onChange={(v) => set({ pension: v })} />
            <Sw label="Vienas augina vaiką" help={HELP.singleParent} checked={p.single_parent} disabled={locked} onChange={(v) => set({ single_parent: v })} />
            <Sw label="Mokėti kartą per mėnesį (be avanso)" help={HELP.payOnce} checked={p.pay_once_a_month} disabled={locked}
              onChange={(v) => set({ pay_once_a_month: v })} />
            {!p.pay_once_a_month && <Box sx={{ ...grid2, mt: 1 }}>
              <FL label="Avanso suma, €" help={HELP.advance}>
                <Num value={p.advance_amount} width="100%" disabled={locked} suffix="€"
                  placeholder={adv?.advance_src === "settings" ? `${adv.advance} (pagal nustatymus)` : ""}
                  onSave={(v) => set({ advance_amount: v })} /></FL>
            </Box>}
          </Box>
        </Block>

        <Block title="Vaikai" chip={<Tooltip arrow title={<Typography sx={{ fontSize: 12.5 }}>{HELP.children}</Typography>}>
          <HelpOutlineIcon sx={{ fontSize: 15, color: "text.disabled", cursor: "help" }} /></Tooltip>}>
          <Box sx={{ display: "flex", gap: 1, flexWrap: "wrap", alignItems: "center" }}>
            {(p.children || []).map((c, i) => <Chip key={i} size="small" label={`${c.first_name || "Vaikas"} · ${c.birth_date}`} />)}
            {!locked && <Button size="small" startIcon={<AddIcon />} onClick={onKids} sx={{ textTransform: "none" }}>
              {(p.children || []).length ? "Keisti" : "Pridėti vaiką"}</Button>}
          </Box>
        </Block>

        <Block title="Kontaktai">
          <Box sx={grid2}>
            <FL label="El. paštas" help={HELP.email}><TextOnBlur value={p.email} disabled={locked} placeholder="vardas@imone.lt" validate={checkEmail}
              transform={(x) => x.toLowerCase()} onSave={(v) => set({ email: v })} /></FL>
            <FL label="Telefonas"><TextOnBlur value={p.phone} disabled={locked} placeholder="+37061234567" validate={checkPhone}
              transform={cleanPhone} onSave={(v) => set({ phone: v })} /></FL>
          </Box>
        </Block>
        </>}
        </Box>
      </DialogContent>

      <Box sx={{ px: 3, py: 1.5, borderTop: "1px solid", borderColor: "divider", display: "flex", alignItems: "center", gap: 1 }}>
        {!locked && <Tooltip arrow title={<Typography sx={{ fontSize: 12.5 }}>Jei darbuotojas jau išėjo iš darbo – jis bus perkeltas tik metinei GPM312, pildyti nieko nereikės.</Typography>}>
          <Button size="small" color="inherit" sx={{ textTransform: "none", color: "text.secondary" }}
            onClick={() => {
              const signs = workingSigns(p, data);
              if (signs) onAskGone({ p, signs, onYes: () => { set({ employed: false }); onClose(); } });
              else if (window.confirm(`${p.first_name} ${p.last_name} jau nebedirba įmonėje?`)) { set({ employed: false }); onClose(); }
            }}>
            Darbuotojas jau išėjo?
          </Button>
        </Tooltip>}
        <Typography sx={{ flex: 1, fontSize: 12.5, color: "text.secondary", textAlign: "right", pr: 1 }}>
          Išsaugoma iš karto · <Box component="span" sx={{ color: "error.main" }}>*</Box> – būtina
        </Typography>
        {onNext && <Button variant="contained" disableElevation endIcon={<ArrowForwardIcon />} onClick={onNext}
          sx={{ textTransform: "none", fontWeight: 700 }}>Kitas darbuotojas</Button>}
      </Box>
    </Dialog>
  );
}

// Viena darbuotojų lentelės eilutė - memo: atidarant dialogą ar keičiant kitą darbuotoją kitos eilutės nepiešiamos iš naujo
const PersonRow = memo(function PersonRow({ p, locked, onPerson, onAction, onOpen, warn, mva, sumAuto, sumHint, vacAuto, onGone }) {
  const set = (patch) => onPerson(p.id, patch);
  const miss = rowMissing(p);
  const hourly = p.pay_form === "hourly";
  const low = lowPay(p, mva);
  return (
    <TableRow hover>
      <TableCell onClick={() => onOpen(p.id)} sx={{ cursor: "pointer" }}>
        <Typography sx={{ fontSize: 13.5, fontWeight: 700 }}>{p.first_name} {p.last_name}</Typography>
        <Typography sx={{ fontSize: 11.5, color: "text.secondary" }}>
          {codeLabel(p)}{p.start_date ? ` · nuo ${p.start_date}` : ""}
        </Typography>
        {p.s29_missing && <Typography sx={{ fontSize: 11.5, color: "warning.dark", mt: 0.5 }}>
          Nebėra naujame S29 – {!locked ? <Box component="span" onClick={(e) => { e.stopPropagation(); onGone ? onGone(p) : set({ employed: false }); }}
            sx={{ textDecoration: "underline", cursor: "pointer" }}>nebedirba?</Box> : "nebedirba?"}
        </Typography>}
      </TableCell>
      <TableCell><ProfessionPicker p={p} locked={locked} onPerson={onPerson} width="100%" /></TableCell>
      <TableCell>
        <Box sx={{ display: "flex", gap: 0.75, alignItems: "center" }}>
          <Num value={p.base_amount} width={100} disabled={locked} error={!(Number(p.base_amount) > 0)}
            suffix={hourly ? "€/val." : "€"} onSave={(v) => set({ base_amount: v })} />
          <Seg value={hourly ? "hourly" : "monthly"} disabled={locked} options={[["monthly", "mėn."], ["hourly", "val."]]}
            onChange={(v) => set({ pay_form: v, base_amount: "" })} />
        </Box>
        {warn && <Tooltip arrow title={<Typography sx={{ fontSize: 12.5 }}>Pasiūlyta pagal Sodrą: {warn}. Įveskite algą iš darbo sutarties.</Typography>}>
          <Typography sx={{ fontSize: 11.5, color: "warning.dark", mt: 0.5, cursor: "help", display: "inline-block" }}>⚠ Pagal Sodrą – patikrinkite</Typography>
        </Tooltip>}
      </TableCell>
      <TableCell><Num value={p.weekly_hours} width={70} disabled={locked || (p.work_time_mode !== "02" && isMonthly(p.day_rules))}
        error={!(Number(p.weekly_hours) > 0)} onSave={(v) => set({ weekly_hours: v })} />
        {p.work_time_mode !== "02" && <Typography sx={{ fontSize: 11, color: "text.secondary", mt: 0.4, whiteSpace: "nowrap" }}>
          {isMonthly(p.day_rules) ? "mėnesio dienomis" : weekShort(weekOf(p))}</Typography>}
        {low && (
          <Tooltip arrow title={<Typography sx={{ fontSize: 12.5 }}>{low.text || "Valandinis atlygis mažesnis už minimalų."}</Typography>}>
            <Typography sx={{ fontSize: 11.5, color: "error.main", mt: 0.5, cursor: "help", whiteSpace: "nowrap" }}>
              ⚠ {low.maxHours ? `maks. ${low.maxHours} val./mėn.` : "< min. val. atlygis"}
            </Typography>
          </Tooltip>)}</TableCell>
      <TableCell><Seg value={p.work_time_mode === "02" ? "summed" : "standard"} disabled={locked}
        options={[["standard", "Stand."], ["summed", "Suminė"]]} onChange={(v) => set({ work_time_mode: v === "summed" ? "02" : "01" })} />
        {p.work_time_mode === "02" && sumAuto && (
          <Tooltip arrow title={<Typography sx={{ fontSize: 12.5 }}>Parinkta automatiškai: {sumAuto}. Jei darbo sutartyje nustatyta standartinė apskaita – perjunkite.</Typography>}>
            <Typography sx={{ fontSize: 11.5, color: "text.secondary", mt: 0.5, cursor: "help", display: "inline-block" }}>auto</Typography>
          </Tooltip>)}
        {p.work_time_mode !== "02" && sumHint && (
          <Tooltip arrow title={<Typography sx={{ fontSize: 12.5 }}>{sumHint}. Jei darbo sutartyje nustatyta suminė apskaita – perjunkite.</Typography>}>
            <Typography sx={{ fontSize: 11.5, color: "warning.dark", mt: 0.5, cursor: "help", display: "inline-block" }}>⚠ Galbūt suminė?</Typography>
          </Tooltip>)}</TableCell>
      <TableCell><Num value={p.vacation_balance} width={80} disabled={locked} suffix="d."
        error={p.vacation_balance === null || p.vacation_balance === ""} onSave={(v) => set({ vacation_balance: v })} />
        {vacAuto && !p.vacation_edited && (
          <Tip title={<Typography sx={{ fontSize: 12.5 }}>{vacAuto}</Typography>}>
            <Typography sx={{ fontSize: 11.5, color: "text.secondary", mt: 0.5, cursor: "help", display: "inline-block" }}>auto</Typography>
          </Tip>)}</TableCell>
      <TableCell>
        <Chip size="small" onClick={() => onOpen(p.id)} sx={{ cursor: "pointer", fontWeight: 600 }}
          label={miss ? `Trūksta ${miss}` : vduCheck(p) ? "Patikrinkite VDU" : "✓ Paruošta"}
          color={miss ? "error" : vduCheck(p) ? "warning" : "success"} variant={miss ? "filled" : "outlined"} />
        <Box onClick={() => onOpen(p.id)} sx={{ fontSize: 12.5, color: "primary.main", fontWeight: 600, cursor: "pointer", mt: 0.75 }}>Atidaryti →</Box>
      </TableCell>
      <TableCell padding="checkbox">
        {!locked && <Tooltip title="Pašalinti iš sąrašo">
          <IconButton size="small" onClick={() => window.confirm(`Pašalinti ${p.first_name} ${p.last_name}?`) && onAction({ action: "remove_person", id: p.id })}>
            <DeleteOutlineIcon sx={{ fontSize: 18 }} />
          </IconButton>
        </Tooltip>}
      </TableCell>
    </TableRow>
  );
});

function PeopleStep({ data, locked, busy, onPerson, onAction, onExcel }) {
  const fileRef = useRef(null);
  const [unpaidOpen, setUnpaidOpen] = useState(false);
  const [adding, setAdding] = useState(false);
  const [kids, setKids] = useState(null);
  const [askGone, setAskGone] = useState(null);
  const dataRef = useRef(data);
  dataRef.current = data;
  const onGone = useCallback((p) => {
    const signs = workingSigns(p, dataRef.current);
    if (signs) setAskGone({ p, signs, onYes: () => onPerson(p.id, { employed: false }) });
    else onPerson(p.id, { employed: false });
  }, [onPerson]);
  const [openId, setOpenId] = useState(null);
  const [showGone, setShowGone] = useState(false);
  const [q, setQ] = useState("");
  const [onlyMiss, setOnlyMiss] = useState(false);
  const [page, setPage] = useState(0);
  const [perPage, setPerPage] = useState(25);
  const active = data.people.filter((p) => p.include && p.employed);
  const missCount = active.filter((p) => rowMissing(p) > 0).length;
  const qq = q.trim().toLowerCase();
  const shown = active.filter((p) => (!onlyMiss || rowMissing(p) > 0)
    && (!qq || `${p.first_name} ${p.last_name} ${p.person_code} ${p.lpk_name || ""}`.toLowerCase().includes(qq)));
  const pageRows = shown.slice(page * perPage, page * perPage + perPage);   // didelėms įmonėms - ne visi iš karto (greičiau)
  const gone = data.people.filter((p) => !p.include || !p.employed);
  const goneWorking = gone.filter((p) => !(p.end_date && p.end_date < data.du_start) && workingSigns(p, data));
  const openP = data.people.find((p) => p.id === openId) || null;
  const download = async () => {
    const blob = await payrollApi.migrationExcel();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url; a.download = "darbuotojai_perejimas.xlsx"; a.click(); URL.revokeObjectURL(url);
  };
  const nextOf = (id) => {
    const i = active.findIndex((p) => p.id === id);
    const rest = [...active.slice(i + 1), ...active.slice(0, i)];
    return (rest.find((p) => rowMissing(p) > 0) || rest[0] || null);
  };
  const head = (label, help, w) => <TableCell sx={{ fontSize: 12, fontWeight: 600, color: "text.secondary", bgcolor: "#F9FAFB", width: w }}>
    <HeadHelp label={label} help={help} /></TableCell>;
  return (
    <Box>
      <Box sx={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 2, flexWrap: "wrap", mb: 1.5 }}>
        <Box>
          <Typography sx={{ fontSize: 17, fontWeight: 800 }}>Darbuotojai</Typography>
          <Typography sx={{ fontSize: 13, color: "text.secondary", mt: 0.25 }}>
            Užpildėme, ką radome Sodros ir VMI ataskaitose. Įveskite trūkstamus būtinus laukus – kitus rasite atidarę darbuotoją.
          </Typography>
        </Box>
        {!locked && (
          <Box sx={{ display: "flex", gap: 1, flexWrap: "wrap" }}>
            <Button size="small" variant="outlined" startIcon={<AddIcon />} onClick={() => setAdding(true)} sx={{ textTransform: "none" }}>Naujas darbuotojas</Button>
            <Tooltip arrow title={<Typography sx={{ fontSize: 12.5 }}>Visi laukai vienoje lentelėje: būtini – kairėje, nebūtini – dešinėje. Užpildykite ir įkelkite atgal.</Typography>}>
              <Button size="small" startIcon={<DownloadIcon />} onClick={download} sx={{ textTransform: "none" }}>Excel šablonas</Button>
            </Tooltip>
            <Button size="small" startIcon={<UploadFileIcon />} disabled={busy} onClick={() => fileRef.current?.click()} sx={{ textTransform: "none" }}>Įkelti Excel</Button>
            <input ref={fileRef} hidden type="file" accept=".xlsx" onChange={(e) => { onExcel(e.target.files?.[0]); e.target.value = ""; }} />
          </Box>
        )}
      </Box>

      <LagChoice data={data} locked={locked} onAction={onAction} />
      <AdvanceChoice data={data} locked={locked} onAction={onAction} />
      <UnpaidBanner data={data} onOpen={() => setUnpaidOpen(true)} />

      {!active.length && !gone.length ? (
        <Alert severity="info">Darbuotojų dar nėra – įkelkite ataskaitas, Excel šabloną arba pridėkite rankiniu būdu.</Alert>
      ) : (
        <>
        {active.length > 10 && (
          <Box sx={{ display: "flex", alignItems: "center", gap: 1.5, flexWrap: "wrap", mb: 1 }}>
            <TextField size="small" placeholder="Ieškoti: vardas, pavardė, profesija" value={q}
              onChange={(e) => { setQ(e.target.value); setPage(0); }} sx={{ width: 300, "& input": { fontSize: 13 } }} />
            <Chip size="small" clickable color={onlyMiss ? "error" : "default"} variant={onlyMiss ? "filled" : "outlined"}
              label={`Trūksta duomenų: ${missCount}`} onClick={() => { setOnlyMiss((v) => !v); setPage(0); }} disabled={!missCount && !onlyMiss} />
            <Typography sx={{ fontSize: 12.5, color: "text.secondary", ml: "auto" }}>Dirba: {active.length}</Typography>
          </Box>
        )}
        <TableContainer component={Paper} sx={{ ...surfaceSx }}>
          <Table size="small" sx={{ minWidth: 900, "& td": { verticalAlign: "top", py: 1.25, px: 1.25 }, "& th": { px: 1.25 },
            "& td:first-of-type": { minWidth: 150 } }}>
            <TableHead><TableRow>
              {head("Darbuotojas", null)}{head("Profesija", HELP.profession, "22%")}{head("Atlyginimas", HELP.salary, 190)}
              {head("Val./sav.", HELP.norm, 90)}{head("Apskaita", HELP.regime, 135)}{head("Atostogų likutis", HELP.vacation, 100)}
              {head("Būsena", null, 135)}<TableCell sx={{ width: 36, bgcolor: "#F9FAFB" }} />
            </TableRow></TableHead>
            <TableBody>
              {!active.length && <TableRow><TableCell colSpan={8}><Typography sx={{ fontSize: 13, color: "text.secondary" }}>Dirbančių darbuotojų nėra.</Typography></TableCell></TableRow>}
              {active.length > 0 && !shown.length && <TableRow><TableCell colSpan={8}><Typography sx={{ fontSize: 13, color: "text.secondary" }}>Nieko nerasta.</Typography></TableCell></TableRow>}
              {pageRows.map((p) => (
                <PersonRow key={p.id} p={p} locked={locked} onPerson={onPerson} onAction={onAction} onOpen={setOpenId}
                  warn={salaryWarn(p, data)} mva={data.summary?.mva} sumAuto={data.summary?.summed_auto?.[p.person_code]}
                  sumHint={data.summary?.summed_hint?.[p.person_code]} vacAuto={data.summary?.vacation_auto?.[p.person_code]}
                  onGone={onGone} />
              ))}
            </TableBody>
          </Table>
          {shown.length > 25 && (
            <TablePagination component="div" count={shown.length} page={Math.min(page, Math.max(0, Math.ceil(shown.length / perPage) - 1))}
              onPageChange={(_, v) => setPage(v)} rowsPerPage={perPage} rowsPerPageOptions={[25, 50, 100]}
              onRowsPerPageChange={(e) => { setPerPage(Number(e.target.value)); setPage(0); }}
              labelRowsPerPage="Eilučių:" labelDisplayedRows={({ from, to, count }) => `${from}–${to} iš ${count}`}
              SelectProps={{ MenuProps: { disableScrollLock: true } }} />
          )}
        </TableContainer>
        </>
      )}

      {active.length > 0 && (
        <Box sx={{ display: "flex", alignItems: "center", gap: 1, mt: 1 }}>
          <Typography sx={{ fontSize: 12.5, color: "text.secondary" }}>
            Neišmokėta perėjimo dienai: <b>{money(data.people.filter((p) => p.include).reduce((a, p) => a + Number(p.unpaid_amount || 0), 0))}</b>
          </Typography>
          <Button size="small" onClick={() => setUnpaidOpen(true)} sx={{ textTransform: "none", fontSize: 12.5, minWidth: 0 }}>
            {locked ? "peržiūrėti" : "peržiūrėti / keisti"}</Button>
        </Box>
      )}
      <UnpaidDialog open={unpaidOpen} data={data} locked={locked} busy={busy} onClose={() => setUnpaidOpen(false)} onAction={onAction} />

      {gone.length > 0 && (
        <Paper sx={{ ...surfaceSx, mt: 1.5 }}>
          <Box onClick={() => setShowGone((v) => !v)} sx={{ px: 2, py: 1.25, display: "flex", alignItems: "center", gap: 1, cursor: "pointer" }}>
            {showGone ? <ExpandLessIcon fontSize="small" /> : <ExpandMoreIcon fontSize="small" />}
            <Typography sx={{ fontSize: 13.5 }}><b>Nebedirba ({gone.length})</b> – perkeliami tik metinei GPM312, nieko pildyti nereikia
              {goneWorking.length > 0 && <Box component="span" sx={{ display: "block", fontSize: 12.5, color: "warning.dark", mt: 0.25 }}>
                ⚠ {goneWorking.length} iš jų pagal ataskaitas dar dirba – patikrinkite</Box>}</Typography>
            {!showGone && <Typography noWrap sx={{ fontSize: 12.5, color: "text.secondary", ml: "auto", minWidth: 0 }}>
              {gone.map((p) => `${p.first_name} ${p.last_name}`).join(", ")}</Typography>}
          </Box>
          <Collapse in={showGone} unmountOnExit>
            {gone.map((p) => (
              <Box key={p.id} sx={{ px: 2, py: 1, borderTop: "1px solid", borderColor: "divider", display: "flex", alignItems: "center", gap: 2 }}>
                <Typography sx={{ fontSize: 13, flex: 1 }}>{p.first_name} {p.last_name}
                  <Box component="span" sx={{ color: "text.secondary", ml: 1, fontSize: 12 }}>
                    {p.start_date ? `${p.start_date} – ` : ""}{p.end_date || "?"}</Box>
                  {p.end_date && p.end_date >= data.du_start && <Box component="span" sx={{ display: "block", fontSize: 11.5, color: "text.secondary", mt: 0.25 }}>
                    Išėjo po DU pradžios – galutinis atsiskaitymas ankstesnėje programoje: įtrauksime į {p.end_date.slice(0, 7)} GPM313 ir GPM312</Box>}</Typography>
                {goneWorking.includes(p) && <Typography sx={{ fontSize: 11.5, color: "warning.dark", maxWidth: 260 }}>
                  Pagal ataskaitas dar dirba – nebus DAS, pareigybių grupėse ir SDUP</Typography>}
                {!locked && <Button size="small" variant={goneWorking.includes(p) ? "outlined" : "text"}
                  onClick={() => onPerson(p.id, { employed: true, include: true })} sx={{ textTransform: "none" }}>Dirba</Button>}
              </Box>
            ))}
          </Collapse>
        </Paper>
      )}

      <StillWorkingDialog ask={askGone} onClose={() => setAskGone(null)} />
      {openP && <PersonDialog p={openP} data={data} locked={locked} onPerson={onPerson} onClose={() => setOpenId(null)}
        onAskGone={setAskGone}
        onKids={() => setKids(openP)} onNext={active.length > 1 ? () => setOpenId(nextOf(openP.id)?.id || null) : null} />}
      <ChildrenDialog person={kids} onClose={() => setKids(null)}
        onSave={(rows) => { const id = kids.id; setKids(null); onPerson(id, { children: rows }); }} />
      <AddPersonDialog open={adding} busy={busy} onClose={() => setAdding(false)}
        onAdd={(f) => { setAdding(false); onAction({ action: "add_person", data: f }); }} />
    </Box>
  );
}

// ----------------------------------------------------------------------------------------------------
// Patvirtinimas
// ----------------------------------------------------------------------------------------------------

// Naujas perėjimas po pertraukos: DU kurį laiką skaičiuotas kitoje programoje
function ResumeBox({ data, busy, onAction }) {
  const [open, setOpen] = useState(false);
  const [start, setStart] = useState(ym(data.resume_min));
  return (
    <Box sx={{ mt: 3, mx: "auto", maxWidth: 560, textAlign: "left", p: 2, borderRadius: 2, border: "1px solid #EAECF0", bgcolor: "#F9FAFB" }}>
      <Typography sx={{ fontSize: 14, fontWeight: 700 }}>Grįžtate po pertraukos?</Typography>
      <Typography sx={{ fontSize: 12.5, color: "text.secondary", mt: 0.5 }}>
        Jei kelis mėnesius DU skaičiavote kitoje programoje, pradėkite naują perėjimą: įkelsite tų mėnesių ataskaitas,
        darbuotojai bus užpildyti iš DokSkenas. Patvirtinti DokSkenas mėnesiai liks.
      </Typography>
      {!open ? (
        <Button size="small" variant="outlined" sx={{ mt: 1.25, textTransform: "none", borderRadius: 2 }} onClick={() => setOpen(true)}>
          Pradėti naują perėjimą
        </Button>
      ) : (
        <Box sx={{ display: "flex", alignItems: "center", gap: 1, mt: 1.5, flexWrap: "wrap" }}>
          <DateField month label="DU vėl skaičiuosite nuo" value={start ? `${start}-01` : null} minDate={data.resume_min}
            onChange={(v) => setStart(ym(v))} width={210} />
          <Button size="small" variant="contained" disableElevation disabled={busy || !start || `${start}-01` < data.resume_min}
            sx={{ textTransform: "none", borderRadius: 2 }}
            onClick={() => onAction({ action: "resume", du_start: `${start}-01` })}>Pradėti</Button>
          <Button size="small" color="inherit" sx={{ textTransform: "none" }} onClick={() => setOpen(false)}>Atšaukti</Button>
          <Typography sx={{ fontSize: 12, color: "text.secondary", flexBasis: "100%" }}>
            Mėnesiai nuo {ym(data.resume_min)} iki pasirinkto bus pažymėti „skaičiuota kitoje programoje“. SDUP už mėnesį DokSkenas
            suformuos tik jei to mėnesio DU skaičiuosite DokSkene.
          </Typography>
        </Box>
      )}
    </Box>
  );
}

function ConfirmStep({ data, busy, onAction }) {
  const navigate = useNavigate();
  const [unpaidOpen, setUnpaidOpen] = useState(false);
  const s = data.summary || {};
  const acct = s.accounting || {};
  const active = data.people.filter((p) => p.include && p.employed);
  const unpaid = data.people.filter((p) => p.include).reduce((a, p) => a + Number(p.unpaid_amount || 0), 0);
  const has313 = (s.files || []).some((f) => f.form === "GPM313");
  const checks = s.checks || [];
  const bad = checks.filter((c) => !c.ok);
  const miss = peopleMissing(data.people);

  if (data.status === "confirmed") {
    const resumeKind = data.kind === "resume";
    const gaps = [...(data.history || []).flatMap((h) => h.gap || []), ...(data.resume_gap || [])];
    return (
      <Box sx={{ textAlign: "center", py: 3 }}>
        <CheckCircleIcon sx={{ fontSize: 48, color: "success.main", mb: 1 }} />
        <Typography sx={{ fontSize: 18, fontWeight: 800 }}>DU perkeltas</Typography>
        <Typography sx={{ fontSize: 13, color: "text.secondary", mt: 0.5, mb: gaps.length ? 0.5 : 2.5 }}>
          {resumeKind ? `Po pertraukos DU DokSkenas skaičiuojamas nuo ${data.du_start}.` : `DU DokSkenas skaičiuojamas nuo ${data.du_start}.`}
        </Typography>
        {gaps.length > 0 && (
          <Typography sx={{ fontSize: 12.5, color: "text.secondary", mb: 2.5 }}>
            Skaičiuota kitoje programoje: {gaps.join(", ")}
          </Typography>
        )}
        <GapBox gap={data.gap} busy={busy} onAction={onAction} />
        <RecomputedReview data={data} busy={busy} onAction={onAction} />
        <Box sx={{ display: "flex", gap: 1, justifyContent: "center", flexWrap: "wrap" }}>
          <Button variant="contained" disableElevation onClick={() => navigate("/darbo-uzmokestis/darbo-apmokejimo-sistema")} sx={{ textTransform: "none" }}>
            Pareigybių grupės ir DAS
          </Button>
          <Button variant="outlined" onClick={() => navigate("/darbo-uzmokestis/darbuotojai")} sx={{ textTransform: "none" }}>Darbuotojai</Button>
          <Button color="error" disabled={busy} onClick={() => window.confirm(resumeKind
            ? "Atšaukti naują perėjimą? Bus ištrinta pertraukos mėnesių istorija ir įsipareigojimai. Ankstesnis perėjimas ir patvirtinti mėnesiai lieka."
            : "Atšaukti perėjimą? Bus ištrinta perkelta istorija, įsipareigojimai ir DK įrašai.")
            && onAction({ action: "reopen" })} sx={{ textTransform: "none" }}>Atšaukti perėjimą</Button>
        </Box>
        {data.resume_min && <ResumeBox data={data} busy={busy} onAction={onAction} />}
      </Box>
    );
  }
  const row = (label, value, ok) => (
    <TableRow key={label}>
      <TableCell sx={{ fontSize: 13 }}>{label}</TableCell>
      <TableCell sx={{ fontSize: 13, fontWeight: 800, color: ok === false ? "warning.dark" : "text.primary" }}>{value}</TableCell>
    </TableRow>
  );
  return (
    <Box>
      <Typography sx={{ fontSize: 17, fontWeight: 800 }}>Patikrinkite ir pradėkite</Typography>
      <Typography sx={{ fontSize: 13, color: "text.secondary", mt: 0.25, mb: 2 }}>
        Patvirtinus bus sukurti darbuotojai, sutartys ir pareigybių grupės (jas vėliau galėsite keisti „Darbo apmokėjimo sistema“).
      </Typography>
      <Table size="small" sx={{ maxWidth: 560, mb: 2 }}>
        <TableBody>
          {row(s.resume ? "DU vėl skaičiuosite nuo" : "DU skaičiuosite nuo", data.du_start)}
          {s.resume && row("Skaičiuota kitoje programoje", (s.resume.gap || []).join(", ") || "–")}
          {s.resume?.drafts?.length > 0 && row("Bus ištrinti DU juodraščiai", s.resume.drafts.join(", "), false)}
          {row("Dirbantys darbuotojai", `${active.length}`, active.length > 0)}
          {row("Trūkstami duomenys", miss.parts.length ? miss.parts.map(([n, c]) => `${n}: ${c}`).join(", ") : "Nėra", !miss.parts.length)}
          {row("GPM313 sutikrinta", s.lag_guessed ? "Nesutampa – neišmokėta apskaičiuota pagal skirtumą"
            : checks.length ? `${checks.length - bad.length} iš ${checks.length} mėn.`
              : has313 ? "Nepavyko sutikrinti su Sodros pajamomis (neprivaloma)" : "Neįkelta",
          checks.length && !s.lag_guessed ? !bad.length : false)}
          {row("VDU", active.filter(vduCheck).length
            ? `patikrinkite: ${active.filter(vduCheck).map((p) => `${p.first_name} ${p.last_name}`).join(", ")} (neprivaloma – bus naudojami Sodros duomenys)`
            : "Tikslus", !active.filter(vduCheck).length)}
          <TableRow>
            <TableCell sx={{ fontSize: 13 }}>Neišmokėta perėjimo dienai</TableCell>
            <TableCell sx={{ fontSize: 13, fontWeight: 800, color: unpaidMismatch(data) ? "warning.dark" : "text.primary" }}>
              {money(unpaid)}{unpaidMismatch(data) ? " · apskaičiuota apytiksliai" : ""}
              <Button size="small" onClick={() => setUnpaidOpen(true)} sx={{ textTransform: "none", fontSize: 12.5, ml: 1, minWidth: 0, py: 0 }}>
                patikrinti</Button>
            </TableCell>
          </TableRow>
        </TableBody>
      </Table>
      {!s.lag_guessed && bad.map((c) => (
        <Alert key={c.ym} severity="warning" sx={{ mb: 1, "& .MuiAlert-message": { fontSize: 12.5 } }}>
          GPM313 {c.ym}: išmokos {money(c.gpm313_income)}, pagal S50 {money(c.sam_income)} – trūksta failų arba duomenys skiriasi.
        </Alert>
      ))}
      <UnpaidDialog open={unpaidOpen} data={data} locked={false} busy={busy} onClose={() => setUnpaidOpen(false)} onAction={onAction} />
      {SHOW_ACCOUNTING && acct.mode === "gap" && (
        <Alert severity="info" sx={{ mb: 1.5, "& .MuiAlert-message": { fontSize: 12.5 } }}>
          Apskaita DokSkenas nuo {acct.cutover}. Tarpinių mėnesių ({(acct.gap_months || []).join(", ")}) DU įrašai DK:
          <RadioGroup row value={data.gap_mode} onChange={(e) => onAction({ action: "start", du_start: data.du_start, gap_mode: e.target.value })}>
            <FormControlLabel value="auto" control={<Radio size="small" />} label={<Typography sx={{ fontSize: 12.5 }}>Iš deklaracijų</Typography>} />
            <FormControlLabel value="manual" control={<Radio size="small" />} label={<Typography sx={{ fontSize: 12.5 }}>Įvesiu pats</Typography>} />
          </RadioGroup>
        </Alert>
      )}
      <Typography sx={{ fontSize: 12.5, color: "text.secondary", mb: 2 }}>
        {s.resume
          ? `SAM ir GPM313 už pertraukos mėnesius (${(s.resume.gap || []).join(", ")}) DokSkenas neteiks – jie pateikti kitoje programoje.`
          : `SAM ir GPM313 už mėnesius iki ${ym(data.du_start)} DokSkenas neteiks – jie pateikti ankstesnėje programoje.`}
      </Typography>
      <Button variant="contained" disableElevation disabled={busy || !active.length || miss.parts.length > 0}
        onClick={() => onAction({ action: "confirm" })} sx={{ textTransform: "none", fontWeight: 800 }}>
        {busy ? "Tvirtinama…" : "Pradėti DU apskaitą"}
      </Button>
    </Box>
  );
}

// ----------------------------------------------------------------------------------------------------

// Perėjimo eiga - horizontaliai virš turinio (turinys - per visą plotį)
function BusyOverlay({ text, sub }) {
  return (
    <Box sx={{ position: "fixed", inset: 0, zIndex: 1400, bgcolor: "rgba(16, 24, 40, 0.35)", backdropFilter: "blur(2px)",
      display: "flex", alignItems: "center", justifyContent: "center", p: 2 }}>
      <Paper elevation={8} sx={{ display: "flex", alignItems: "center", gap: 2, px: 3, py: 2.25, borderRadius: 3, maxWidth: 460 }}>
        <CircularProgress size={30} />
        <Box>
          <Typography sx={{ fontSize: 15, fontWeight: 700 }}>{text}</Typography>
          {sub && <Typography sx={{ fontSize: 12.5, color: "text.secondary", mt: 0.25 }}>{sub}</Typography>}
        </Box>
      </Paper>
    </Box>
  );
}

function Progress({ data, step, maxStep, onGo }) {
  const rows = reportRows(data).filter((r) => !r.optional);
  const reportsOk = rows.every((r) => r.state === "ok" || r.state === "notneeded");
  const miss = peopleMissing(data.people || []);
  const confirmed = data.status === "confirmed";
  const done = [reportsOk, miss.active > 0 && !miss.parts.length, confirmed];
  const hints = [
    reportsOk ? "Visos įkeltos" : `Įkelta ${rows.filter((r) => r.state === "ok" || r.state === "notneeded").length} iš ${rows.length} rekomenduojamų`,
    !miss.active ? "Nėra darbuotojų" : miss.parts.length ? `Trūksta: ${miss.parts.map(([n]) => n).join(", ")}` : `${miss.active} dirbantys`,
    confirmed ? "DU galima skaičiuoti" : "Paskutinis žingsnis",
  ];
  return (
    <Paper sx={{ ...surfaceSx, overflow: "hidden", borderColor: "#D1E0FF", background: "linear-gradient(180deg, #F5F8FF 0%, #FFFFFF 100%)" }}>
      <Box sx={{ px: 2.25, pt: 1.5, display: "flex", alignItems: "center", gap: 1.5 }}>
        <Typography sx={{ fontSize: 13, fontWeight: 800, color: "#1849A9", whiteSpace: "nowrap" }}>Perėjimo eiga</Typography>
        <LinearProgress variant="determinate" value={(100 * done.filter(Boolean).length) / STEPS.length}
          color={done.every(Boolean) ? "success" : "primary"} sx={{ flex: 1, height: 6, borderRadius: 99, bgcolor: "#DCE6FB" }} />
        <Typography sx={{ fontSize: 12.5, fontWeight: 700, color: "#1849A9", whiteSpace: "nowrap" }}>{done.filter(Boolean).length} iš {STEPS.length}</Typography>
      </Box>
      <Box sx={{ display: "flex", alignItems: "stretch", gap: 1, px: 1.5, py: 1.25, overflowX: "auto" }}>
        {STEPS.map((title, i) => {
          const can = i <= maxStep;
          const cur = i === step;
          const ok = done[i];
          return (
            <Fragment key={title}>
              {i > 0 && <Box sx={{ flex: "0 0 28px", alignSelf: "center", height: 2, borderRadius: 1, bgcolor: done[i - 1] ? "success.main" : "#C7D7F5" }} />}
              <Box component="button" type="button" disabled={!can} onClick={() => onGo(i)}
                sx={{ appearance: "none", font: "inherit", textAlign: "left", flex: 1, minWidth: 190,
                  display: "flex", alignItems: "center", gap: 1.25, px: 1.5, py: 1, borderRadius: 2.5, color: "text.primary",
                  border: "1.5px solid", borderColor: cur ? "primary.main" : ok ? "#ABEFC6" : "transparent",
                  bgcolor: cur ? "#FFFFFF" : ok ? "#ECFDF3" : "transparent",
                  boxShadow: cur ? "0 2px 8px rgba(21,94,239,.15)" : "none", cursor: can ? "pointer" : "default",
                  opacity: can ? 1 : 0.6, "&:hover": { bgcolor: can && !cur ? (ok ? "#DCFAE6" : "#EEF3FF") : undefined } }}>
                <Box sx={{ width: 28, height: 28, borderRadius: "50%", display: "grid", placeItems: "center", flexShrink: 0,
                  fontSize: 13, fontWeight: 800, fontFamily: "inherit",
                  bgcolor: ok ? "success.main" : cur ? "primary.main" : "#E4E9F2", color: ok || cur ? "#FFFFFF" : "#667085" }}>
                  {ok ? <CheckIcon sx={{ fontSize: 18 }} /> : i + 1}
                </Box>
                <Box sx={{ minWidth: 0 }}>
                  <Typography sx={{ fontSize: 13.5, fontWeight: 800, color: cur ? "primary.dark" : ok ? "success.dark" : "#344054" }}>{title}</Typography>
                  <Typography noWrap sx={{ fontSize: 12, color: ok ? "success.dark" : "text.secondary" }}>{hints[i]}</Typography>
                </Box>
              </Box>
            </Fragment>
          );
        })}
      </Box>
    </Paper>
  );
}

export default function DuPerejimasTab({ onStatus }) {
  const [data, setData] = useState(null);
  const [step, setStep] = useState(0);
  const [maxStep, setMaxStep] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [info, setInfo] = useState("");
  const [issues, setIssues] = useState([]);
  const [busyMsg, setBusyMsg] = useState("");
  const [switching, setSwitching] = useState("");
  const job = data?.summary?.job;
  const jobRunning = job?.state === "running" && Date.now() - Date.parse(job.since) < 10 * 60 * 1000;

  const apply = useCallback((d) => {
    setData((prev) => {                                   // nepakitę darbuotojai - tas pats objektas (eilutės nepiešiamos iš naujo)
      if (d?.partial && prev?.people) {                   // atsakyme tik pakeisti darbuotojai
        const upd = new Map(d.people.map((x) => [x.id, x]));
        return { ...prev, ...d, people: prev.people.map((x) => upd.get(x.id) || x) };
      }
      if (!prev?.people || !d?.people) return d;
      const old = new Map(prev.people.map((x) => [x.id, x]));
      const people = d.people.map((x) => { const o = old.get(x.id); return o && JSON.stringify(o) === JSON.stringify(x) ? o : x; });
      return { ...d, people };
    });
    onStatus?.(d.status === "confirmed" ? "confirmed" : (d.people?.length || d.summary?.files?.length) ? "draft" : "none");
  }, [onStatus]);

  const run = async (fn, msg) => {
    setBusy(true); setError(""); setInfo("");
    const t = msg === false ? null : setTimeout(() => setBusyMsg(msg || "Skaičiuojama…"), 600);   // greitiems veiksmams nerodome
    try { const d = await fn(); apply(d); return d; }
    catch (e) { setError(apiError(e)); return null; } finally { clearTimeout(t); setBusyMsg(""); setBusy(false); }
  };

  useEffect(() => {
    payrollApi.migration().then(async (d) => {
      let cur = d;
      if (d.mode !== "full" && d.status !== "confirmed") cur = await payrollApi.migrationAction({ action: "mode", mode: "full" });
      apply(cur);
      if (cur.status === "confirmed") { setStep(2); setMaxStep(2); }
      else if (cur.people?.length) setMaxStep(1);
    }).catch((e) => setError(apiError(e)));
  }, [apply]);

  useEffect(() => {                                     // analizė vyksta fone - tikriname kas 2 s
    if (!jobRunning) return undefined;
    const t = setTimeout(() => { payrollApi.migration().then(apply).catch(() => {}); }, 2000);
    return () => clearTimeout(t);
  }, [data, jobRunning, apply]);

  const actionRef = useRef(null);
  const personRef = useRef(null);
  const onAction = useCallback((payload) => actionRef.current(payload), []);       // stabilūs - memo eilutės
  const onPerson = useCallback((id, patch) => personRef.current(id, patch), []);
  actionRef.current = (payload) => run(() => payrollApi.migrationAction(payload)).then((d) => {
    if (!d) return d;
    if (["reopen", "reset", "resume", "gap_resolve"].includes(payload.action)) { setStep(0); setMaxStep(0); }
    if (payload.action === "cancel_resume") { setStep(2); setMaxStep(2); }
    return d;
  });
  personRef.current = (id, patch) => run(() => payrollApi.migrationAction({ action: "person", id, data: patch }), false);
  const onUpload = async (incoming) => {
    const all = Array.from(incoming || []);
    if (!all.length) return;
    const ok = all.filter((f) => /\.(xml|ffdata|zip)$/i.test(f.name));
    const bad = all.filter((f) => !/\.(xml|ffdata|zip)$/i.test(f.name)).map((f) => ({ name: f.name, reason: "netinkamas formatas (XML, FFDATA, ZIP)" }));
    if (!ok.length) { setIssues(bad); return; }
    const d = await run(() => payrollApi.migrationUpload(ok), `Įkeliama ir analizuojama ataskaitų: ${ok.length}…`);
    if (!d) return;
    setIssues([...bad, ...(d.skipped || []).map((x) => ({ name: x.name, reason: x.reason }))]);
    if (d.uploaded) setInfo(`Įkelta: ${d.uploaded}.`);
  };
  const onExcel = async (file) => {
    if (!file) return;
    const d = await run(() => payrollApi.migrationExcelUpload(file), "Įkeliamas Excel failas…");
    if (d?.excel) setInfo(`Excel: atnaujinta ${d.excel.updated}, pridėta ${d.excel.added}.${d.excel.errors?.length ? ` Klaidos: ${d.excel.errors.slice(0, 8).join("; ")}` : ""}`);
  };
  const go = (i) => {                                   // pirmiau parodomas užkrovimas, tada piešiamas (didelis) žingsnis
    if (i === step || (i > 0 && reportsBlock)) return;
    setSwitching(i === 1 && (data?.people?.length || 0) > 30 ? "Ruošiamas darbuotojų sąrašas…" : "");
    requestAnimationFrame(() => setTimeout(() => { setStep(i); setMaxStep((x) => Math.max(x, i)); setSwitching(""); }, 0));
  };

  if (!data) return error ? <Alert severity="error">{error}</Alert> : <Box sx={{ textAlign: "center", py: 5 }}><CircularProgress size={28} /></Box>;
  const locked = data.status === "confirmed";
  const miss = peopleMissing(data.people);
  const lagPending = !locked && ((!!unpaidCalc(data).lag_ambiguous && unpaidCalc(data).lag_choice == null)
    || (!!unpaidCalc(data).advance_q && unpaidCalc(data).advance_q.answer == null));
  // trūksta privalomų duomenų (nei failo, nei įvesta ranka) - toliau neleidžiama
  const reportsBlock = !locked && (data.summary?.files?.length > 0 || data.people?.length > 0)
    && reportRows(data).some((r) => !r.optional && r.block);

  return (
    <LocalizationProvider dateAdapter={AdapterDayjs} adapterLocale="lt">
    <Box sx={{ pb: 6 }}>
      {!locked && (data.summary?.files?.length || data.people?.length) ? (
        <Box sx={{ display: "flex", justifyContent: "flex-end", mb: 1 }}>
          <Button size="small" color="inherit" sx={{ textTransform: "none", fontSize: 12.5, color: "text.secondary" }}
            onClick={() => window.confirm("Pradėti iš naujo? Bus ištrintos įkeltos ataskaitos ir darbuotojų sąrašas.") && onAction({ action: "reset" })}>
            Pradėti iš naujo
          </Button>
        </Box>
      ) : null}
      {error && <Alert severity="error" sx={{ mb: 2 }} onClose={() => setError("")}>{error}</Alert>}
      {info && <Alert severity="info" sx={{ mb: 2 }} onClose={() => setInfo("")}>{info}</Alert>}
      {job?.state === "error" && !busy && (
        <Alert severity="error" sx={{ mb: 2 }} action={!locked && <Button size="small" color="inherit" sx={{ textTransform: "none" }}
          onClick={() => onAction({ action: "analyze" })}>Bandyti dar kartą</Button>}>
          Ataskaitų analizė nepavyko: {job.error}</Alert>
      )}
      {job?.state === "running" && !jobRunning && !busy && (
        <Alert severity="warning" sx={{ mb: 2 }} action={!locked && <Button size="small" color="inherit" sx={{ textTransform: "none" }}
          onClick={() => onAction({ action: "analyze" })}>Analizuoti iš naujo</Button>}>
          Ataskaitų analizė užtruko per ilgai.</Alert>
      )}
      {jobRunning ? <BusyOverlay text="Analizuojamos ataskaitos…" sub="Didelės įmonės ataskaitos gali užtrukti iki minutės – neuždarykite lango" />
        : switching ? <BusyOverlay text={switching} />
          : busy && busyMsg ? <BusyOverlay text={busyMsg} /> : null}
      {!locked && data.kind === "resume" && (
        <Alert severity="info" sx={{ mb: 2, "& .MuiAlert-message": { fontSize: 13, width: "100%" } }}
          action={<Button size="small" color="inherit" disabled={busy} sx={{ textTransform: "none", whiteSpace: "nowrap" }}
            onClick={() => window.confirm("Atšaukti naują perėjimą ir grįžti prie ankstesnio?") && onAction({ action: "cancel_resume" })}>
            Atšaukti ir grįžti</Button>}>
          <b>Naujas perėjimas po pertraukos</b> – DU vėl skaičiuosite nuo {ym(data.du_start)}.
          {data.summary?.resume?.last_dok && ` Paskutinis DokSkenas mėnuo: ${data.summary.resume.last_dok}.`}
          {data.summary?.resume?.gap?.length > 0 && ` Įkelkite ataskaitas už ${data.summary.resume.gap.join(", ")} – šie mėnesiai bus pažymėti „skaičiuota kitoje programoje“.`}
          {" "}Esamų darbuotojų duomenys užpildyti iš DokSkenas – patikrinkite, kas pasikeitė.
        </Alert>
      )}

      <Box sx={{ mb: 2 }}>
        <Progress data={data} step={step} maxStep={Math.max(maxStep, data.people?.length ? 1 : 0, locked ? 2 : 0)} onGo={go} />
      </Box>
      <Box>
        <Box sx={{ minWidth: 0 }}>
          <Paper sx={{ ...surfaceSx, p: { xs: 2, md: 3 } }}>
            {step === 0 && <ReportsStep data={data} busy={busy || jobRunning} locked={locked} onUpload={onUpload} onAction={onAction} issues={issues} />}
            {step === 1 && <PeopleStep data={data} busy={busy || jobRunning} locked={locked} onPerson={onPerson} onAction={onAction} onExcel={onExcel} />}
            {step === 2 && <ConfirmStep data={data} busy={busy || jobRunning} onAction={onAction} />}
          </Paper>
          {step < 2 && (
            <Box sx={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 1.5, flexWrap: "wrap", mt: 1.5 }}>
              <Typography sx={{ fontSize: 13, color: (step === 1 && (miss.parts.length || lagPending)) || (step === 0 && reportsBlock) ? "error.main" : "text.secondary" }}>
                {step === 0 ? (reportsBlock ? "Įkelkite trūkstamas ataskaitas arba įveskite sumas ranka" : "Trūkstamus duomenis galėsite įvesti kitame žingsnyje")
                  : !miss.active ? "Pridėkite bent vieną dirbantį darbuotoją"
                    : lagPending ? "Atsakykite į klausimą viršuje"
                    : miss.parts.length ? `Trūksta: ${miss.parts.map(([n, c]) => `${n} – ${c}`).join(", ")}` : `Visi duomenys užpildyti (${miss.active} dirbantys)`}
              </Typography>
              <Button variant="contained" disableElevation endIcon={<ArrowForwardIcon />}
                disabled={busy || jobRunning || (step === 0 && reportsBlock) || (step === 1 && (!miss.active || miss.parts.length > 0 || lagPending))}
                onClick={() => go(step + 1)} sx={{ textTransform: "none", fontWeight: 700 }}>
                Toliau: {STEPS[step + 1].toLowerCase()}
              </Button>
            </Box>
          )}
        </Box>
      </Box>
    </Box>
    </LocalizationProvider>
  );
}
