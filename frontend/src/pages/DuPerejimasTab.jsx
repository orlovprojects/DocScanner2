import { Fragment, cloneElement, memo, useCallback, useEffect, useRef, useState } from "react";
import {
  Alert, Autocomplete, Box, Button, Checkbox, Chip, CircularProgress, Collapse, Dialog, DialogActions, DialogContent,
  DialogTitle, FormControlLabel, IconButton, InputAdornment, LinearProgress, MenuItem, Paper, Popover, Radio, RadioGroup, Table, TableBody,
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
// atostogos, nepanaudotos per 3 metus, nebeperkeliamos - didesnis likutis greičiausiai klaida (kalendorinės d. ar neatimtos)
const vacTooBig = (p) => p.vacation_balance !== null && p.vacation_balance !== "" && p.vacation_balance !== undefined
  && Number(String(p.vacation_balance).replace(",", ".")) > 3 * Number(p.annual_leave_days || 20) + Number(p.annual_leave_days || 20);
const VAC_BIG_TIP = "Likutis didesnis nei 4 metų atostogos. Nepanaudotos atostogos galioja 3 metus, vėliau nebeperkeliamos. "
  + "Patikrinkite, ar ankstesnėje programoje likutis ne kalendorinėmis dienomis ir ar atimtos panaudotos atostogos.";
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
  // MVA = MMA / vidutinis mėn. darbo valandų skaičius (~163,6 val. dirbant 40 val./sav.), todėl ir čia - ne 52/12 savaitės
  const monthHours = Number(p.weekly_hours || 40) * 4.09;
  if (base / monthHours >= m * 0.995) return null;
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

// GPM312 už šiuos metus iš ankstesnės programos (suformuota iki perėjimo) - tiksli metinė GPM312; sutikrinama su GPM313
function gpm312Row(s, files, year, du) {
  const c = s.gpm312_check;
  const last = du.subtract(1, "month");
  const base = { code: "GPM312", name: `GPM312 už ${year} m. – iš ankstesnės programos`, src: "Ankstesnė programa · FFDATA",
    why: "Tiksli GPM312: kiekvieno darbuotojo pajamos ir GPM", period: `${year}-01-01 – ${last.endOf("month").format("YYYY-MM-DD")}`,
    optional: true, recommended: true, files };
  if (!files.length || !c) {
    return { ...base, state: "optional", text: "Neįkelta",
      issue: `Ankstesnėje programoje suformuokite GPM312 už ${year} m. laikotarpiui nuo sausio 1 d. iki ${last.endOf("month").format("MM-DD")} `
        + "(VMI jos neteikite) ir įkelkite čia. Be jos kiekvieno darbuotojo GPM apskaičiuosime iš GPM313 – apytiksliai." };
  }
  const diffs = (c.people || []).slice(0, 5).map((p) => `${p.name} ${Number(p.diff) > 0 ? "+" : ""}${money(p.diff)}`).join(", ");
  const extra = [Number(c.sick) > 0 && `Darbdavio ligos išmokos (03): ${money(c.sick)}.`,
    diffs && `Skiriasi nuo Sodros pajamų: ${diffs}${c.people.length > 5 ? "…" : ""} (premijos, ligos ar išmokėjimo laikas – informacijai).`]
    .filter(Boolean).join(" ");
  if (c.status === "ok" && c.late_included) {
    const prev = last.format("YYYY-MM");
    return { ...base, state: "ok", text: `Sutampa su GPM313 (+ ${prev} DU)`,
      issue: `${c.persons} gyv. · ${money(c.amount)} · GPM ${money(c.gpm)} – naudosime GPM312 metinei deklaracijai. `
        + `GPM312 apima ir ${prev} DU, kurį ankstesnė programa jau išmokėjo ${c.until} (GPM313 už ${c.until} dar nepateikta) – `
        + `Išmokėjimuose pažymėkite jį kaip išmokėtą, į ${c.until} GPM313 įtrauksime. ${extra}`.trim() };
  }
  if (c.status === "ok") {
    return { ...base, state: "ok", text: `Sutampa su GPM313 (iki ${c.until})`,
      issue: `${c.persons} gyv. · ${money(c.amount)} · GPM ${money(c.gpm)} – naudosime GPM312 metinei deklaracijai. ${extra}`.trim() };
  }
  if (c.status === "unverified") {
    return { ...base, state: c.use ? "ok" : "partial", text: "Įkelta · nepatikrinta",
      issue: `GPM313 neįkelta, todėl patikrinti negalime – laikome, kad GPM312 apima išmokas iki ${c.until}. ${extra}`.trim() };
  }
  return { ...base, state: "partial", text: c.use ? "Nesutampa · naudojama" : "Nesutampa su GPM313",
    issue: `GPM312 – ${money(c.amount)} (GPM ${money(c.gpm)}), o GPM313 už sausį–${monAcc(c.until)} – ${money(c.g313_amount)} `
      + `(GPM ${money(c.g313_gpm)}), skirtumas ${money(Number(c.amount) - Number(c.g313_amount))}. Patikrinkite, ar GPM312 suformuota nuo sausio 1 d. iki perėjimo. ${c.use
        ? "Pasirinkta naudoti GPM312." : "Kol nepasirinksite (2 žingsnyje), GPM skaičiuosime iš GPM313."}` };
}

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
  const manualPeople = (data.people || []).filter((p) => p.source === "manual").length;
  const s29 = !forms("S29").length && manualPeople && !files.length
    ? { state: "partial", text: "Darbuotojai pridėti ranka", issue: "Be S29 patikrinkite kiekvieno darbuotojo darbo pradžios datą, profesiją ir sutarties rūšį (2 žingsnis)." }
    : !forms("S29").length ? { state: "missing", text: "Neįkelta", block: true }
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
    ...(du.month() > 0 ? [gpm312Row(s, forms("GPM312").filter((f) => Number(f.year) === year), year, du)] : []),
    { code: "GPM312P", name: "GPM312 – praėjusių metų", src: "VMI EDS · FFDATA", why: "Kitos išmokos gyventojams (nuoma ir pan.)",
      period: `${year - 1} m.`, optional: true,
      ...(forms("GPM312").filter((f) => Number(f.year) !== year).length ? { state: "ok", text: "Įkelta" } : { state: "optional", text: "Neįkelta" }),
      files: forms("GPM312").filter((f) => Number(f.year) !== year) },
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
  const [adding, setAdding] = useState(false);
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
              {" "}<b>6 + 7 laukeliai</b> – GPM. Jei tą mėnesį atlyginimų nemokėjote – įveskite 0.
              {" "}GPM313 ir failuose yra tik visos įmonės sumos – kiekvieno darbuotojo pajamas (GPM312) imsime iš Sodros pajamų.</>
            : <>Kiekvieno darbuotojo atlyginimas (bruto), nuo kurio skaičiuotos Sodros įmokos – rasite ankstesnėje programoje
              arba SAM deklaracijoje (atleidimo mėnesį – 2-SD pranešime). Nedirbusiems tą mėnesį palikite tuščią.</>}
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
            {!people.length && (
              <Alert severity="info" sx={{ mb: 1, fontSize: 13 }}>
                Darbuotojų dar nėra. Paprasčiausia – įkelkite <b>S29</b> (apdraustųjų sąrašas iš Sodros EDAS): darbuotojus užpildysime patys.
                {" "}Arba pridėkite juos čia po vieną.</Alert>
            )}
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
            <Button size="small" startIcon={<AddIcon />} onClick={() => setAdding(true)} sx={{ textTransform: "none", mt: 1 }}>
              Pridėti darbuotoją</Button>
            <AddPersonDialog open={adding} busy={busy} onClose={() => setAdding(false)}
              onAdd={(f) => { setAdding(false); onAction({ action: "add_person", data: f }); }} />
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

// Ką galės daryti po perėjimo - kad nemanytų, jog perėjimas tik DAS dokumentui
const DU_CAN = ["Sugeneruoti DAS dokumentą", "Formuoti darbo grafikus", "Pildyti darbo laiko žiniaraščius (tabelius)",
  "Skaičiuoti atlyginimus ir atostoginius", "Teikti deklaracijas VMI ir Sodrai", "Teikti SDUP"];

function DuCanStrip({ done }) {
  return (
    <Box sx={{ mb: 2, px: 2, py: 1.5, borderRadius: 3, border: "1px solid #D1E9FF", bgcolor: "#F5FAFF" }}>
      <Typography sx={{ fontSize: 13.5, fontWeight: 800, color: "#1849A9" }}>
        {done ? "Dabar DokSkene galite" : "Po perėjimo DokSkene galėsite"}</Typography>
      <Typography sx={{ fontSize: 12.5, color: "text.secondary", mb: 1 }}>
        Perėjimas – ne tik DAS: perkėlus darbuotojus ir DU istoriją, visą darbo užmokestį galite vesti DokSkene.</Typography>
      <Box sx={{ display: "grid", gridTemplateColumns: { xs: "1fr", sm: "1fr 1fr", md: "repeat(3, 1fr)" }, columnGap: 2, rowGap: 0.5 }}>
        {DU_CAN.map((t) => (
          <Box key={t} sx={{ display: "flex", alignItems: "center", gap: 0.75 }}>
            <CheckIcon sx={{ fontSize: 16, color: "#1570EF" }} />
            <Typography sx={{ fontSize: 13 }}>{t}</Typography>
          </Box>
        ))}
      </Box>
    </Box>
  );
}

function ReportsStep({ data, busy, locked, onUpload, onAction, issues }) {
  const navigate = useNavigate();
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
      {!locked && !files.length && (
        <Alert severity="info" icon={false} sx={{ mb: 1.5, fontSize: 13, borderRadius: 2.5 }}
          action={<Button size="small" onClick={() => navigate("/darbo-uzmokestis/darbuotojai")} sx={{ textTransform: "none", whiteSpace: "nowrap" }}>
            Pridėti darbuotojus →</Button>}>
          <b>Įmonė nauja arba šiais metais dar nemokėjo atlyginimų?</b> Perėjimo nereikia – tiesiog pridėkite darbuotojus ir skaičiuokite DU DokSkene.
          {" "}Perėjimas reikalingas, jei šiais metais atlyginimus jau skaičiavo kita programa (dėl GPM312, atostogų likučių ir VDU).
        </Alert>
      )}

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
          <div><b>GPM312 iš ankstesnės programos:</b> Rivilėje, Centas, Finvaldoje ir kt. suformuokite metinę GPM312 už šiuos metus,
            laikotarpį nurodę nuo sausio 1 d. iki perėjimo (pvz. Rivilė: „Operacijos data“), išsaugokite .ffdata failą ir įkelkite čia.
            VMI jos <b>neteikite</b> – metinę GPM312 po metų pabaigos suformuos DokSkenas.</div>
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
const MONTHS_ACC = ["sausį", "vasarį", "kovą", "balandį", "gegužę", "birželį", "liepą", "rugpjūtį", "rugsėjį", "spalį",
  "lapkritį", "gruodį"];
const monGen = (ym) => MONTHS_GEN[Number(String(ym).slice(5, 7)) - 1] || ym;       // „lapkričio“
const monAcc = (ym) => MONTHS_ACC[Number(String(ym).slice(5, 7)) - 1] || ym;       // „lapkritį“
const cap = (t) => String(t).charAt(0).toUpperCase() + String(t).slice(1);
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

// VDU pagal mėnesius: kiekvieno iš 3 mėn. uždarbis ir dirbtos dienos (valandos) - iš Sodros arba iš senos programos.
// VDU = visų 3 mėn. uždarbis / visos dirbtos dienos (ne mėnesių VDU vidurkis), todėl prašome ir dirbto laiko.
// Neaiškūs mėnesiai pažymimi - patikrinti rekomenduojama, bet perėjimo neblokuoja.
const VDU_COLS = "96px minmax(0, 1fr) minmax(0, 0.8fr) 64px";
const VDU_HELP = {
  income: "Mėnesio uždarbis VDU skaičiavimui (bruto). Įeina: alga ar valandinis atlygis už dirbtą laiką, priedai, priemokos, "
    + "viršvalandžiai, mėnesio premija. Neįeina: atostoginiai, ligos išmokos, mamadieniai, ketvirtinės / metinės premijos, išeitinė, "
    + "kompensacijos, dienpinigiai. Rasite ankstesnės programos VDU pažymoje.",
  days: "Faktiškai dirbtos darbo dienos tą mėnesį – be atostogų, ligos, mamadienių ir kitų nebuvimų. "
    + "Pvz. mėnesyje 21 darbo diena, iš jų 5 d. atostogų – įrašykite 16.",
  hours: "Faktiškai dirbtos valandos tą mėnesį (darbo laiko apskaitos žiniaraštis) – be atostogų, ligos ir nebuvimų, viršvalandžiai įeina.",
  title: "VDU = 3 mėnesių uždarbis ÷ 3 mėnesių dirbtos dienos. Valandinis atlygis ar suminė apskaita – skaičiuojama €/val., "
    + "kitais atvejais – €/d. Užpildėme iš Sodros ir kalendoriaus; pažymėtus mėnesius palyginkite su ankstesnės programos VDU pažyma.",
};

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
  const hourUnit = a.unit === "hour";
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
        <Box sx={{ display: "grid", gridTemplateColumns: VDU_COLS, gap: 1, px: 1.5, py: 0.75, bgcolor: "#F9FAFB", alignItems: "center" }}>
          {[["Mėnuo"], ["Bruto VDU, €", VDU_HELP.income], [hourUnit ? "Dirbta val." : "Dirbta d.", hourUnit ? VDU_HELP.hours : VDU_HELP.days],
            [empUnit]].map(([t, h]) => (
            <Box key={t} sx={{ display: "flex", alignItems: "center", gap: 0.4 }}>
              <Typography sx={{ fontSize: 12, fontWeight: 600, color: "text.secondary" }}>{t}</Typography>
              {h && <Tooltip arrow title={<Typography sx={{ fontSize: 12.5, lineHeight: 1.5 }}>{h}</Typography>}>
                <HelpOutlineIcon sx={{ fontSize: 15, color: "text.secondary", cursor: "help" }} /></Tooltip>}
            </Box>
          ))}
        </Box>
        {a.rows.map((x) => {
          const e = edits[x.ym] || {};
          const uKey = hourUnit ? "hours" : "days";
          const autoUnits = hourUnit ? x.auto_hours : x.auto_days;
          const short = x.flag ? String(x.flag).split(/ – |\. /)[0] : "";
          return (
            <Box key={x.ym} sx={{ px: 1.5, py: 1, borderTop: "1px solid #EAECF0", ...(x.flag ? hl : {}) }}>
              <Box sx={{ display: "grid", gridTemplateColumns: VDU_COLS, gap: 1, alignItems: "center" }}>
                <Typography sx={{ fontSize: 13, fontWeight: 600 }}>{ymLabel(x.ym)}</Typography>
                {locked ? <>
                  <Typography sx={{ fontSize: 13 }}>{x.income ? toComma(x.income) : "–"}</Typography>
                  <Typography sx={{ fontSize: 13 }}>{toComma(hourUnit ? x.hours : x.days) || "–"}</Typography>
                </> : <>
                  <Num value={e.income ?? ""} width="100%" suffix="€" placeholder={x.sodra_income ? toComma(x.sodra_income) : "bruto"}
                    onSave={(v) => saveMonth(x.ym, { income: v, rate: "" })} />
                  <Num value={e[uKey] ?? ""} width="100%" suffix={hourUnit ? "val." : "d."} placeholder={toComma(autoUnits)}
                    onSave={(v) => saveMonth(x.ym, { [uKey]: v, rate: "" })} />
                </>}
                <Typography sx={{ fontSize: 13, fontWeight: 700 }}>{x.rate ? toComma(x.rate) : "–"}</Typography>
              </Box>
              <Box sx={{ display: "flex", alignItems: "center", gap: 1, mt: 0.5, flexWrap: "wrap" }}>
                <Typography sx={{ fontSize: 11.5, color: "text.secondary", flex: 1 }}>
                  {x.sodra_rate ? `Sodra: ${toComma(x.sodra_income)} € · ${toComma(autoUnits)} ${hourUnit ? "val." : "d."} pagal kalendorių` : "Sodroje nėra"}
                  {x.excluded > 0 && ` · be ${x.excluded} d. ligos / nebuvimo`}
                  {e.rate && !e.income && ` · anksčiau įvesta ${toComma(e.rate)} ${empUnit}`}
                </Typography>
                {x.ok && !x.flag && !x.edited && <Typography sx={{ fontSize: 12, color: "#067647" }}>✓ Patikrinta
                  {!locked && <Box component="span" onClick={() => saveMonth(x.ym, { ok: false })}
                    sx={{ color: "primary.main", cursor: "pointer", ml: 1 }}>atšaukti</Box>}</Typography>}
              </Box>
              {x.flag && (
                <Box sx={{ display: "flex", alignItems: "center", gap: 1, mt: 0.5 }}>
                  <Typography sx={{ fontSize: 12, color: "#B54708", flex: 1 }}>⚠ {cap(short)}
                    {short !== x.flag && <Tooltip arrow title={<Typography sx={{ fontSize: 12.5 }}>{x.flag}</Typography>}>
                      <HelpOutlineIcon sx={{ fontSize: 14, ml: 0.5, verticalAlign: "-2px", cursor: "help" }} /></Tooltip>}</Typography>
                  {!locked && <Button size="small" variant="outlined" onClick={() => saveMonth(x.ym, { ok: true })}
                    sx={{ textTransform: "none", py: 0, minWidth: 0, fontSize: 12 }}>Tinka</Button>}
                </Box>
              )}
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
// Perskaičiuotas patvirtintas perėjimas - ką vartotojui patikrinti. Seni įrašai (tik "text") - išskaidomi iš teksto.
const ymGen = (ym) => { const [y, m] = String(ym || "").split("-").map(Number); return m ? `${y} m. ${MONTHS_GEN[m - 1]}` : ym; };
function reviewPeople(x) {
  if (x.working || x.gone) return x;
  const out = { working: [], gone: [], new: [], base: [] };
  String(x.text || "").replace(/^Pasikeitė darbuotojų duomenys:\s*/, "").split(/;\s*/).forEach((t) => {
    const name = t.split(":")[0].trim();
    if (!name) return;
    if (/pagal ataskaitas dirba, perėjime/.test(t)) out.working.push(name);
    else if (/pagal ataskaitas nebedirba/.test(t)) out.gone.push(name);
    else if (/perėjime jo nebuvo/.test(t)) out.new.push(name);
  });
  return out;
}
const names = (a) => (a.length > 4 ? `${a.slice(0, 4).join(", ")} ir dar ${a.length - 4}` : a.join(", "));

function RecomputedReview({ data, busy, onAction }) {
  const navigate = useNavigate();
  const [dlg, setDlg] = useState(null);                 // "gpm" | "last"
  const rc = data.summary?.recomputed;
  const items = rc?.review || [];
  if (!items.length) return null;
  const last = dayjs(data.du_start).subtract(1, "month").format("YYYY-MM");
  const start = dayjs(data.du_start).format("YYYY-MM");
  const btn = { textTransform: "none", fontWeight: 600 };
  const ok = (code, label) => (
    <Tooltip arrow title="Pranešimas dings – nieko nekeičiame">
      <span><Button size="small" variant="outlined" disabled={busy} sx={btn}
        onClick={() => onAction({ action: "review_dismiss", code })}>{label}</Button></span>
    </Tooltip>
  );
  const go = (to, label) => <Button size="small" disabled={busy} sx={btn} onClick={() => navigate(to)}>{label} →</Button>;

  const render = (x) => {
    if (x.code === "advance") return {
      title: `Ar ${monAcc(x.ym)} mokėjote avansą (dalį ${monGen(x.ym)} algos iš anksto)?`,
      body: <>{cap(monAcc(x.ym))} darbuotojams išmokėta <b>{money(x.amount)}</b> daugiau, nei priskaičiuota. Dažniausiai tai avansas.</>,
      actions: <>
        <Button size="small" variant="outlined" disabled={busy} sx={btn}
          onClick={() => onAction({ action: "review_advance", ym: x.ym, answer: "yes" })}>Taip – liko išmokėti tik likutį</Button>
        <Button size="small" variant="outlined" disabled={busy} sx={btn}
          onClick={() => onAction({ action: "review_advance", ym: x.ym, answer: "no" })}>Ne, avanso nemokėjome</Button>
      </>,
    };
    if (x.code === "lag") return {
      title: `Kada mokate ${monGen(last)} atlyginimus?`,
      body: <>Iš ataskaitų to nustatyti nepavyko. Pagal tai žinosime, ar {monGen(last)} atlyginimus jau sumokėjo ankstesnė programa,
        ar juos reikia išmokėti DokSkene ir įtraukti į {monGen(start)} GPM313.</>,
      actions: <>
        <Button size="small" variant="outlined" disabled={busy} sx={btn}
          onClick={() => onAction({ action: "review_lag", lag: 0 })}>{cap(monAcc(last))} – jau išmokėti</Button>
        <Button size="small" variant="outlined" disabled={busy} sx={btn}
          onClick={() => onAction({ action: "review_lag", lag: 1 })}>{cap(monAcc(start))} – išmokėti arba dar bus išmokėti</Button>
      </>,
    };
    if (x.code === "estimated") {
      const ym = x.ym || (String(x.text).match(/(\d{4}-\d{2})/) || [])[1];
      const n = x.count ?? (String(x.text).match(/–\s*(\d+)\s*darbuotoj/) || [])[1];
      return {
        title: `${ymGen(ym)} atlyginimo sumos – apytikslės`,
        body: <>Įkeltose ataskaitose nėra {ymGen(ym)} pajamų (Sodros S50), todėl {n ? <b>{n} darbuotojų</b> : "darbuotojų"} dar
          neišmokėtą atlyginimą įvertinome pagal algą arba ankstesnių mėnesių pajamas. Šios sumos jau sukurtos išmokėjimuose –
          prieš mokėdami patikrinkite jas ir, jei reikia, pataisykite.</>,
        actions: <>{go("/darbo-uzmokestis/atlyginimai", "Atidaryti išmokėjimus")}{ok(x.code, "Sumos patikrintos")}</>,
      };
    }
    if (x.code === "people") {
      const p = reviewPeople(x);
      return {
        title: "Patikrinkite darbuotojų sąrašą",
        body: <>
          {p.working.length > 0 && <Box sx={{ mb: 0.5 }}>Pagal Sodros ataskaitas <b>dar dirba</b>, bet perėjime pažymėti kaip nedirbantys:{" "}
            <b>{names(p.working)}</b>. Jiems nebus skaičiuojamas DU ir jie nepateks į DAS / SDUP.</Box>}
          {p.gone.length > 0 && <Box sx={{ mb: 0.5 }}>Pagal Sodros ataskaitas <b>jau išėję</b>, bet perėjime pažymėti kaip dirbantys:{" "}
            <b>{names(p.gone)}</b>. Jei jie išėjo – atleiskite juos darbuotojo kortelėje.</Box>}
          {p.new.length > 0 && <Box sx={{ mb: 0.5 }}>Ataskaitose atsirado nauji darbuotojai: <b>{names(p.new)}</b>. Jei jie dirba – pridėkite juos.</Box>}
          {!p.working.length && !p.gone.length && !p.new.length && x.text}
        </>,
        actions: <>{go("/darbo-uzmokestis/darbuotojai", "Atidaryti darbuotojus")}{ok(x.code, "Sąrašas teisingas")}</>,
      };
    }
    if (x.code === "sick_pay") return {
      title: `Išmokėta daugiau nei Sodroje – ${money(x.sum)}`,
      body: <>Pagal GPM313 išmokėta daugiau, nei rodo Sodros pajamos (dažniausiai darbdavio apmokėtos ligos dienos). Nurodykite, kam –
        be to šios sumos nepateks į <b>GPM312</b>.</>,
      actions: <Button size="small" variant="contained" disableElevation disabled={busy} sx={btn} onClick={() => setDlg("sick")}>Nurodyti</Button>,
    };
    if (x.code === "gpm_check") return {
      title: `GPM nuo sausio – sutikrinkite (${x.count} gyv., ir išėję)`,
      body: <>Kiek GPM išskaičiuota nuo išmokų, išmokėtų <b>{x.from} – {x.to}</b>, ataskaitose tiksliai nematyti – apskaičiavome.
        Reikia metinei GPM312: kol nesutikrinsite su ankstesne programa, GPM312 pateikti nepavyks.</>,
      actions: <Button size="small" variant="contained" disableElevation disabled={busy} sx={btn} onClick={() => setDlg("gpm")}>Sutikrinti</Button>,
    };
    if (x.code === "last_check") return {
      title: `${cap(monGen(last))} DU – sutikrinkite su žiniaraščiu (${x.count} darb.)`,
      body: <>{cap(monGen(last))} atlyginimas išmokamas {monAcc(start)} ir pateks į <b>{start} GPM313</b>. Bruto, GPM ir sumą į rankas
        apskaičiavome – kol nesutikrinsite su ankstesnės programos žiniaraščiu, šios GPM313 pateikti nepavyks.</>,
      actions: <Button size="small" variant="contained" disableElevation disabled={busy} sx={btn} onClick={() => setDlg("last")}>Sutikrinti</Button>,
    };
    if (x.code === "garnish") return {
      title: "Ar kuriems nors darbuotojams daromos išskaitos (antstoliai, alimentai)?",
      body: "Sodros ir VMI ataskaitose išskaitų nėra. Jei jos daromos – įveskite jas darbuotojo kortelėje (skiltis „Išskaitos“), "
        + "kitaip DokSkenas apskaičiuos per didelę sumą į rankas, o antstoliui nieko nepervesite.",
      actions: <>{go("/darbo-uzmokestis/darbuotojai", "Atidaryti darbuotojus")}{ok(x.code, "Ne, išskaitų nėra")}</>,
    };
    if (x.code === "unassigned") return {
      title: "Dalies sumų nepavyko priskirti darbuotojams",
      body: "Pagal GPM313 išmokėta suma nesutampa su priskaičiuota, bet negalime nustatyti, kuriems darbuotojams tai tenka. "
        + "Patikrinkite, ar išmokėjimuose sumos teisingos.",
      actions: <>{go("/darbo-uzmokestis/atlyginimai", "Atidaryti išmokėjimus")}{ok(x.code, "Sumos patikrintos")}</>,
    };
    if (x.code === "missing") return {
      title: "Trūksta kai kurių mėnesių ataskaitų",
      body: <>{String(x.text).replace(/ – neišmokėta gali būti netiksli$/, "")}. Be jų neišmokėtos sumos gali būti netikslios.</>,
      actions: <>{go("/darbo-uzmokestis/atlyginimai", "Atidaryti išmokėjimus")}{ok(x.code, "Supratau")}</>,
    };
    return { title: x.text, body: null, actions: ok(x.code, "Supratau") };
  };

  return (
    <Box sx={{ maxWidth: 720, mx: "auto", mb: 2.5, p: 1.75, textAlign: "left", borderRadius: 2.5, border: "1px solid #FEC84B", bgcolor: "#FFFAEB" }}>
      <Typography sx={{ fontSize: 14.5, fontWeight: 700, color: "#B54708" }}>Perėjimą perskaičiavome – patikrinkite {items.length} {items.length === 1 ? "dalyką" : "dalykus"}</Typography>
      <Typography sx={{ fontSize: 12.5, color: "#475467", mt: 0.25, mb: 1, lineHeight: 1.55 }}>
        Patobulinome skaičiavimą ir jūsų perėjimą perskaičiavome iš naujo. Jūsų įvesti pakeitimai išliko.
        {rc.unpaid_before !== rc.unpaid_after
          ? <> Darbuotojams perėjimo dieną liko išmokėti <b>{money(rc.unpaid_after)}</b> (anksčiau buvo {money(rc.unpaid_before)}).</> : null}
      </Typography>
      {items.map((x) => {
        const r = render(x);
        return (
          <Box key={x.code} sx={{ py: 1, borderTop: "1px solid #FEDF89" }}>
            <Typography sx={{ fontSize: 13.5, fontWeight: 700, color: "#101828" }}>{r.title}</Typography>
            {r.body && <Typography component="div" sx={{ fontSize: 13, color: "#344054", mt: 0.25, lineHeight: 1.55 }}>{r.body}</Typography>}
            <Box sx={{ display: "flex", gap: 1, mt: 0.75, flexWrap: "wrap", alignItems: "center" }}>{r.actions}</Box>
          </Box>
        );
      })}
      <GpmCheckDialog open={dlg === "gpm"} data={data} locked={false} busy={busy} onClose={() => setDlg(null)} onAction={onAction}
        onSick={reviewHas(data, "sick_pay") ? () => setDlg("sick") : undefined} />
      <SickPayDialog open={dlg === "sick"} data={data} locked={false} busy={busy} onClose={() => setDlg(null)} onAction={onAction} />
      <UnpaidDialog open={dlg === "last"} data={data} locked={false} busy={busy} onClose={() => setDlg(null)} onAction={onAction} />
    </Box>
  );
}

// Paskutinį mėnesį išmokėta daugiau nei pagal Sodrą: avansas ar ligos dienos / kitos išmokos?
// Klausimas eilute: numeris (✓ atsakius), klausimas, atsakymų mygtukai; foot - papildomas turinys (pvz. išskaitų forma)
function QWrap({ n, done, title, tip, sub, children, foot }) {
  return (
    <Box sx={{ display: "flex", gap: 1.25, alignItems: "flex-start", p: 1.25, mb: 1, borderRadius: 2, border: "1px solid",
      borderColor: done ? "#ABEFC6" : "#FECDCA", bgcolor: done ? "#F6FEF9" : "#FEF3F2", "&:last-of-type": { mb: 0 } }}>
      <Box sx={{ width: 22, height: 22, borderRadius: "50%", flexShrink: 0, display: "grid", placeItems: "center", mt: 0.25,
        fontSize: 12, fontWeight: 700, color: "#fff", bgcolor: done ? "#079455" : "#D92D20" }}>{done ? "✓" : n}</Box>
      <Box sx={{ flex: 1, minWidth: 0 }}>
        <Box sx={{ display: "flex", alignItems: "center", gap: 1, flexWrap: "wrap" }}>
          <Box sx={{ flex: "1 1 240px", minWidth: 0 }}>
            <Typography sx={{ fontSize: 13.5, fontWeight: 700, color: "#101828" }}>{title}
              {tip && <Tooltip arrow placement="top" title={<Box sx={{ fontSize: 12.5, lineHeight: 1.55, p: 0.25 }}>{tip}</Box>}>
                <HelpOutlineIcon sx={{ fontSize: 16, color: "#98A2B3", cursor: "help", ml: 0.5, verticalAlign: "-3px" }} />
              </Tooltip>}
            </Typography>
            {sub && <Typography component="div" sx={{ fontSize: 12.5, color: "#475467", mt: 0.25, lineHeight: 1.5 }}>{sub}</Typography>}
          </Box>
          {children}
        </Box>
        {foot}
      </Box>
    </Box>
  );
}

function QOpt({ on, label, sub, tip, onClick, disabled }) {
  return (
    <Box component="button" type="button" disabled={disabled} onClick={() => !disabled && !on && onClick()}
      sx={{ display: "flex", alignItems: "center", gap: 0.75, px: 1.25, py: 0.75, borderRadius: 2, border: "1.5px solid",
        borderColor: on ? "primary.main" : "#D0D5DD", bgcolor: on ? "#EFF4FF" : "#fff", font: "inherit", textAlign: "left",
        cursor: disabled || on ? "default" : "pointer", "&:hover": disabled || on ? {} : { borderColor: "primary.main" } }}>
      <Box>
        <Typography sx={{ fontSize: 13, fontWeight: 600, color: on ? "primary.main" : "#101828" }}>{on ? "✓ " : ""}{label}</Typography>
        {sub && <Typography sx={{ fontSize: 11.5, color: "text.secondary" }}>{sub}</Typography>}
      </Box>
      {tip && <Tooltip arrow placement="top" title={<Box sx={{ fontSize: 12.5, lineHeight: 1.55, p: 0.25 }}>{tip}</Box>}>
        <HelpOutlineIcon onClick={(e) => e.stopPropagation()} sx={{ fontSize: 16, color: "#98A2B3", cursor: "help" }} />
      </Tooltip>}
    </Box>
  );
}

function AdvanceChoice({ data, locked, onAction, confirmed, n }) {
  const q = unpaidCalc(data).advance_q;
  if (!q || (confirmed && q.answer)) return null;
  const opt = (v, label, tip) => (
    <QOpt on={q.answer === v} label={label} tip={tip} disabled={locked}
      onClick={() => onAction(confirmed ? { action: "review_advance", ym: q.ym, answer: v } : { action: "set_advance", ym: q.ym, answer: v })} />
  );
  return (
    <QWrap n={n} done={q.answer != null} title={`Ar ${monAcc(q.ym)} mokėjote avansą (dalį ${monGen(q.ym)} algos iš anksto)?`}
      sub={<>{cap(monAcc(q.ym))} darbuotojams išmokėta <b>{money(q.amount)}</b> daugiau, nei priskaičiuota. Dažniausiai tai avansas.</>}>
      {opt("yes", "Taip – liko tik likutis",
        <>Ši suma darbuotojams jau išmokėta, todėl DokSkenas išmokės tik {monGen(q.ym)} algos likutį.<br /><br />
          Lange „Neišmokėta“ (stulpelis „Jau išmokėta“) įrašysite, kam ir kiek avanso išmokėta – iš ataskaitų to nustatyti negalime.</>)}
      {opt("no", "Ne",
        <>Skirtumas – kitos išmokos (pvz. darbdavio apmokėtos ligos dienos).<br /><br />Bus išmokėtas visas {monGen(q.ym)} atlyginimas.</>)}
    </QWrap>
  );
}

// Nepatvirtinto perėjimo pradžia pasenusi (M+1 jau baigėsi) - pradžios mėnesius tikriausiai skaičiavo ankstesnė programa
function StaleBox({ stale, busy, onAction }) {
  const start = String(stale.new_start).slice(0, 7);
  const prev = dayjs(stale.new_start).subtract(1, "month").format("YYYY-MM");
  const tip = <Typography sx={{ fontSize: 12.5, lineHeight: 1.6 }}>
    Perkėlus pradžią į {start}:<br />• liks: darbuotojai, profesijos, algos, IBAN, VDU pataisymai;<br />
    • reikės įkelti: S29 šiai dienai, S50 ir GPM313 iki {prev} (įkeltos lieka);<br />
    • iš naujo: {monGen(prev)} DU sutikrinimas, GPM nuo sausio, atostogų likučiai {dayjs(stale.new_start).subtract(1, "day").format("YYYY-MM-DD")} dienai.</Typography>;
  return (
    <Box sx={{ mb: 2, p: 1.75, borderRadius: 2.5, border: "1px solid #FEC84B", bgcolor: "#FFFAEB", display: "flex", gap: 1.5, alignItems: "flex-start", flexWrap: "wrap" }}>
      <Box sx={{ flex: 1, minWidth: 280 }}>
        <Typography sx={{ fontSize: 14, fontWeight: 700, color: "#B54708", display: "flex", alignItems: "center", gap: 0.5 }}>
          Perėjimo pradžia {stale.old} pasenusi
          <Tooltip arrow title={tip}><HelpOutlineIcon sx={{ fontSize: 17, cursor: "help" }} /></Tooltip></Typography>
        <Typography sx={{ fontSize: 12.5, color: "#344054", mt: 0.25 }}>
          {stale.months.join(", ")} DU greičiausiai jau skaičiavote ankstesnėje programoje. Įvesti duomenys liks.</Typography>
      </Box>
      <Box sx={{ display: "flex", gap: 1, flexWrap: "wrap" }}>
        <Button size="small" variant="contained" disableElevation disabled={busy} sx={{ textTransform: "none", fontWeight: 700 }}
          onClick={() => onAction({ action: "stale_move" })}>Perkelti į {start}</Button>
        <Button size="small" disabled={busy} sx={{ textTransform: "none" }} onClick={() => onAction({ action: "stale_keep" })}>
          Ne, nuo {stale.old} skaičiuosiu DokSkene</Button>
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

// Išskaitos (antstoliai, alimentai): Sodros ir VMI ataskaitose jų nėra - klausiame visada
const G_KINDS = [["ordinary", "Antstolio patvarkymas (skola)"], ["maintenance", "Alimentai per antstolį"], ["voluntary", "Alimentai darbuotojo prašymu"]];
const G_METHODS = [["max", "Kiek leidžia įstatymas"], ["percent", "% nuo DU į rankas"], ["fixed", "Fiksuota suma per mėn."]];
const G_EMPTY = { person_code: "", kind: "ordinary", method: "max" };

function GarnishChoice({ data, locked, busy, onAction, n }) {
  const g = data.summary?.choices?.garnish || {};
  const saved = g.items || [];
  const [rows, setRows] = useState(null);           // null - neredaguojama
  const ppl = (data.people || []).filter((p) => p.include && p.employed);
  if (!ppl.length || (locked && g.answer == null)) return null;
  const last = dayjs(data.du_start).subtract(1, "month").format("YYYY-MM");
  const lag1 = Number(data.summary?.lag) === 1;
  const nameOf = (c) => { const p = ppl.find((x) => x.person_code === c); return p ? `${p.first_name} ${p.last_name}` : c; };
  const editing = rows !== null;
  const answered = g.answer != null && !editing;
  const upd = (i, k) => (e) => setRows((r) => r.map((x, j) => (j === i ? { ...x, [k]: e.target.value } : x)));
  const sel = { size: "small", select: true, SelectProps: { MenuProps: { disableScrollLock: true } } };
  const save = () => onAction({ action: "set_garnish", answer: "yes", items: rows }).then((d) => d && setRows(null));
  const tip = "Išskaitų Sodros ir VMI ataskaitose nėra, todėl jas reikia nurodyti. Jos bus išskaičiuojamos skaičiuojant DU DokSkene, "
    + "o antstoliui ar alimentų gavėjui bus sukurtas atskiras išmokėjimas.";
  return (
    <QWrap n={n} done={answered} title="Ar kuriems nors darbuotojams daromos išskaitos (antstoliai, alimentai)?" tip={tip}
      sub={answered ? (g.answer === "no" ? "Išskaitų nėra" : saved.map((x) => nameOf(x.person_code)).join(", ")) : null}
      foot={editing && (
        <Box sx={{ mt: 1 }}>
          {rows.map((x, i) => (
            <Box key={i} sx={{ p: 1.25, mb: 1, borderRadius: 2, bgcolor: "#fff", border: "1px solid #EAECF0",
              display: "grid", gridTemplateColumns: { xs: "1fr", md: "repeat(4, minmax(0, 1fr))" }, gap: 1 }}>
              <TextField {...sel} label="Darbuotojas" value={x.person_code} onChange={upd(i, "person_code")}>
                {ppl.map((p) => <MenuItem key={p.person_code} value={p.person_code}>{p.first_name} {p.last_name}</MenuItem>)}
              </TextField>
              <TextField {...sel} label="Rūšis" value={x.kind} onChange={upd(i, "kind")}>
                {G_KINDS.map(([v, l]) => <MenuItem key={v} value={v}>{l}</MenuItem>)}
              </TextField>
              <TextField {...sel} label="Kiek išskaitoma" value={x.method} onChange={upd(i, "method")}>
                {G_METHODS.map(([v, l]) => <MenuItem key={v} value={v}>{l}</MenuItem>)}
              </TextField>
              {x.method === "percent" ? <TextField size="small" label="Procentas, %" value={x.percent || ""} onChange={upd(i, "percent")} />
                : x.method === "fixed" ? <TextField size="small" label="Suma per mėn., €" value={x.amount || ""} onChange={upd(i, "amount")} />
                  : <Box />}
              <TextField size="small" label={x.kind === "voluntary" ? "Gavėjas" : "Antstolis"} value={x.recipient_name || ""} onChange={upd(i, "recipient_name")} />
              <TextField size="small" label="Gavėjo sąskaita (IBAN)" value={x.recipient_iban || ""} onChange={upd(i, "recipient_iban")} />
              {x.kind !== "voluntary" ? <TextField size="small" label="Bylos nr. (nebūtina)" value={x.case_no || ""} onChange={upd(i, "case_no")} /> : <Box />}
              {x.kind === "ordinary" ? <TextField size="small" label="Liko išieškoti, €" required value={x.total_debt || ""} onChange={upd(i, "total_debt")}
                helperText={lag1 ? `Patvarkymo suma, atėmus jau išskaitytas (ir iš ${monGen(last)} algos). Išskaičius – sustos`
                  : "Patvarkymo suma, atėmus jau išskaitytas. Išskaičius – išskaita sustos"} />
                : x.kind === "voluntary" ? <TextField size="small" label="Liko skolos, € (nebūtina)" value={x.total_debt || ""} onChange={upd(i, "total_debt")}
                  helperText="Išskaičius – išskaita sustos" /> : <Box />}
              {lag1 && <TextField size="small" label={`Išskaityta iš ${monGen(last)} algos, €`} value={x.last_amount || ""} onChange={upd(i, "last_amount")}
                helperText={`Bus pervesta gavėjui, o darbuotojui – ${monGen(last)} alga be šios sumos`} sx={{ gridColumn: { md: "span 2" } }} />}
              <Box sx={{ display: "flex", alignItems: "center", justifyContent: "flex-end", gridColumn: { md: lag1 ? "span 2" : "4" } }}>
                <Button size="small" color="inherit" startIcon={<DeleteOutlineIcon />} sx={{ textTransform: "none", color: "text.secondary" }}
                  onClick={() => setRows((r) => r.filter((_, j) => j !== i))}>Pašalinti</Button>
              </Box>
            </Box>
          ))}
          <Box sx={{ display: "flex", gap: 1, flexWrap: "wrap", alignItems: "center" }}>
            <Button size="small" startIcon={<AddIcon />} sx={{ textTransform: "none" }} onClick={() => setRows((r) => [...r, { ...G_EMPTY }])}>
              Pridėti dar vieną išskaitą</Button>
            <Box sx={{ flex: 1 }} />
            <Button size="small" disabled={busy} sx={{ textTransform: "none", color: "text.secondary" }} onClick={() => setRows(null)}>Atšaukti</Button>
            {g.answer !== "no" && <Button size="small" disabled={busy} sx={{ textTransform: "none" }}
              onClick={() => onAction({ action: "set_garnish", answer: "no" }).then((d) => d && setRows(null))}>Išskaitų nėra</Button>}
            <Button size="small" variant="contained" disableElevation disabled={busy || !rows.length} sx={{ textTransform: "none", fontWeight: 600 }}
              onClick={save}>Išsaugoti išskaitas</Button>
          </Box>
        </Box>
      )}>
      {answered && !locked && <Button size="small" disabled={busy} sx={{ textTransform: "none", minWidth: 0 }}
        onClick={() => setRows(saved.length ? saved.map((x) => ({ ...x })) : [{ ...G_EMPTY }])}>Keisti</Button>}
      {!answered && !editing && !locked && <>
        <QOpt label="Ne, išskaitų nėra" disabled={busy} onClick={() => onAction({ action: "set_garnish", answer: "no" })} />
        <QOpt label="Taip – nurodyti" disabled={busy} onClick={() => setRows([{ ...G_EMPTY }])} />
      </>}
    </QWrap>
  );
}

function LagChoice({ data, locked, onAction, n }) {
  const c = unpaidCalc(data);
  if (!c.lag_ambiguous) return null;
  const last = dayjs(data.du_start).subtract(1, "month").format("YYYY-MM");
  const start = dayjs(data.du_start).format("YYYY-MM");
  const opt = (v, label, sub, tip) => (
    <QOpt on={c.lag_choice === v} label={label} sub={sub} tip={tip} disabled={locked} onClick={() => onAction({ action: "set_lag", lag: v })} />
  );
  return (
    <QWrap n={n} done={c.lag_choice != null} title={`Kada mokate ${monGen(last)} atlyginimus?`}
      sub={c.lag_reason === "no_313" ? "Neįkelti GPM313, todėl to nežinome (arba įkelkite GPM313 nuo metų pradžios)." : "Iš ataskaitų to nustatyti nepavyko."}>
      {opt(0, `${cap(monAcc(last))} – jau išmokėti`, "DokSkene mokėti nereikės",
        <>{cap(monGen(last))} atlyginimai išmokami tą patį mėnesį (pvz. {monGen(last)} 30 d.).<br /><br />
          Juos jau sumokėjo ankstesnė programa, todėl DokSkene jų mokėti nereikės.
          {" "}{cap(monGen(start))} atlyginimus skaičiuosite ir mokėsite jau DokSkene.</>)}
      {opt(1, `${cap(monAcc(start))} – išmokėti arba dar bus`, "DokSkenas sukurs išmokėjimus",
        <>{cap(monGen(last))} atlyginimai išmokami kitą mėnesį (pvz. {monGen(start)} 10 d.).<br /><br />
          DokSkenas sukurs išmokėjimus darbuotojams ir įtrauks juos į {monGen(start)} GPM313.
          {" "}Jei jau sumokėjote – išmokėjimuose tik pažymėkite „Sumokėta“.</>)}
    </QWrap>
  );
}

// GPM312 iš ankstesnės programos nesutampa su GPM313 - kurią naudoti
function Gpm312Choice({ data, locked, onAction, n }) {
  const c = data.summary?.gpm312_check;
  if (!c || c.status !== "mismatch") return null;
  const ch = data.summary?.choices?.gpm312_use;
  return (
    <QWrap n={n} done={ch != null} title="GPM312 iš ankstesnės programos nesutampa su GPM313 – kurią naudoti?"
      sub={`GPM312: ${money(c.amount)} (GPM ${money(c.gpm)}) · GPM313 už sausį–${monAcc(c.until)}: ${money(c.g313_amount)} (GPM ${money(c.g313_gpm)})`}
      tip="Įkeltoje GPM312 sumos turi sutapti su visų GPM313 nuo sausio iki perėjimo suma. Jei nesutampa – GPM312 gal suformuota kitam laikotarpiui arba ne visoms išmokoms. Geriausia suformuokite ją iš naujo ir įkelkite.">
      <QOpt on={ch === true} label="Naudoti GPM312" sub="esu tikras, kad ji teisinga" disabled={locked}
        onClick={() => onAction({ action: "gpm312_use", use: true })} />
      <QOpt on={ch === false} label="Skaičiuoti iš GPM313" sub="GPM pagal darbuotojus – apytiksliai" disabled={locked}
        onClick={() => onAction({ action: "gpm312_use", use: false })} />
    </QWrap>
  );
}

// Klausimai, į kuriuos atsakymų ataskaitose nėra: kada mokamas DU, avansas, išskaitos
function QuestionsBox({ data, locked, busy, onAction }) {
  const c = unpaidCalc(data);
  const g = data.summary?.choices?.garnish || {};
  const hasG = (data.people || []).some((p) => p.include && p.employed) && !(locked && g.answer == null);
  const g312 = data.summary?.gpm312_check?.status === "mismatch";
  const g312open = g312 && data.summary?.choices?.gpm312_use == null;
  const list = [c.lag_ambiguous && "lag", c.advance_q && "adv", hasG && "g", g312 && "g312"].filter(Boolean);
  if (!list.length) return null;
  const n = (k) => list.indexOf(k) + 1;
  const open = (c.lag_ambiguous && c.lag_choice == null ? 1 : 0) + (c.advance_q && c.advance_q.answer == null ? 1 : 0) + (hasG && g.answer == null ? 1 : 0)
    + (g312open ? 1 : 0);
  return (
    <Paper id="perejimas-klausimai" sx={{ ...surfaceSx, p: 2, mb: 1.5 }}>
      <Typography sx={{ fontSize: 15, fontWeight: 700 }}>
        {open ? `Atsakykite į ${open === 1 ? "klausimą" : `${open} klausimus`}` : "✓ Atsakyta į visus klausimus"}</Typography>
      <Typography sx={{ fontSize: 12.5, color: "text.secondary", mt: 0.25, mb: 1.25 }}>
        Šių dalykų Sodros ir VMI ataskaitose nėra – nuo jų priklauso, kiek darbuotojams liko išmokėti.</Typography>
      {list.includes("lag") && <LagChoice n={n("lag")} data={data} locked={locked} onAction={onAction} />}
      {list.includes("adv") && <AdvanceChoice n={n("adv")} data={data} locked={locked} onAction={onAction} />}
      {list.includes("g") && <GarnishChoice n={n("g")} data={data} locked={locked} busy={busy} onAction={onAction} />}
      {list.includes("g312") && <Gpm312Choice n={n("g312")} data={data} locked={locked} onAction={onAction} />}
    </Paper>
  );
}
const r2 = (v) => Math.round(Number(v || 0) * 100) / 100;

function UnpaidMonths({ months }) {
  if (!months?.length) return null;
  const shifted = months.some((x) => x.src && x.src !== x.ym);
  const incs = months.map((x) => Number(x.inc)).filter((v) => v > 0).sort((a, b) => a - b);
  const typical = incs.length ? incs[Math.floor(incs.length / 2)] : 0;
  const sickLike = (x) => Number(x.inc) > 0 && Number(x.sick_diff ?? x.diff) <= typical * 0.2;     // ~2 ligos dienos, ne skola
  return (
    <Table size="small" sx={{ mt: 1, maxWidth: 640, "& td, & th": { fontSize: 12.5, py: 0.5 } }}>
      <TableHead><TableRow>
        <TableCell>Mėnuo</TableCell><TableCell align="right">Išmokėta (GPM313)</TableCell>
        <TableCell align="right">{shifted ? "Už praėjusio mėn. algą (Sodra)" : "Alga (Sodra)"}</TableCell><TableCell align="right">Skirtumas</TableCell>
      </TableRow></TableHead>
      <TableBody>
        {months.map((x) => (
          <TableRow key={x.ym}>
            <TableCell>{x.ym}</TableCell><TableCell align="right">{money(x.g5)}</TableCell>
            <TableCell align="right">{money(x.inc)}{shifted && x.src ? <Box component="span" sx={{ color: "text.secondary" }}> · už {x.src}</Box> : null}</TableCell>
            <TableCell align="right" sx={{ color: Math.abs(Number(x.diff)) > 0.02 ? "#B54708" : "text.secondary" }}>
              {Number(x.diff) > 0 ? "+" : ""}{money(x.diff)}
              {Number(x.late) > 0.02 && <Tooltip arrow title={<Typography sx={{ fontSize: 12.5 }}>
                Anksčiau trūkusi suma ({money(x.late)}) išmokėta vėliau – sumos sutampa, nieko daryti nereikia.</Typography>}>
                <Box component="span" sx={{ cursor: "help", textDecoration: "underline dotted", color: "text.secondary" }}> · vėliau išmokėta</Box></Tooltip>}
              {x.sick && <Tooltip arrow title={<Typography sx={{ fontSize: 12.5 }}>{sickLike(x)
                ? "Išmokėta šiek tiek daugiau, nei rodo Sodra. Tikėtina, tai darbdavio apmokėtos 2 pirmosios ligos dienos – jos apmokestinamos GPM, bet Sodros pajamose nerodomos."
                : "Išmokėta daugiau, nei priskaičiuota už praėjusį mėnesį – per daug ligos dienoms. Greičiausiai išmokėtas senesnis DU (skola) ar kita išmoka."}
                {" "}Kam ji priklauso (GPM312) – „Ką reikia padaryti“ → „Paskirstyti permokas darbuotojams“.</Typography>}>
                <Box component="span" sx={{ cursor: "help", textDecoration: "underline dotted" }}> · {sickLike(x) ? "liga?" : "kam?"}</Box></Tooltip>}</TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

// Išmokėta daugiau nei Sodroje: vartotojas nurodo, kas tai per išmoka ir kam priklauso (GPM312 pajamoms)
const EXTRA_KINDS = [
  ["sick", "Ligos dienos (moka darbdavys)", true],
  ["prev_year", "Praėjusių metų DU (skola)", true],
  ["other", "Kita išmoka (premija ir pan.)", true],
  ["late", "Šių metų DU, išmokėtas vėliau", false],
  ["advance", "Avansas už kitą mėnesį", false],
];
const EXTRA_ASSIGN = new Set(EXTRA_KINDS.filter((k) => k[2]).map((k) => k[0]));
const extraChoice = (v) => (v && typeof v === "object" && ("split" in v || "kind" in v) ? [v.kind || "", v.split || {}] : ["sick", v || {}]);
const EXTRA_NOTE = {
  late: "Ši suma jau įskaičiuota į to mėnesio DU – priskirti nereikia.",
  advance: "Tai kito mėnesio DU dalis – priskirti nereikia.",
  "": "Liks nepriskirta – GPM312 bus mažesnė už GPM313 šia suma.",
};

// vartotojo nurodymas -> eilutės [{kind, code, amount}] (senas formatas: {kind, split} arba {kodas: suma})
// GPM313 > Sodra tik šiais (perėjimo) metais išmokėtos sumos - ankstesnių metų GPM312 jau pateikė ankstesnė programa
const sickItems = (data) => (data.summary?.sick_pay || []).filter((it) => String(it.paid).slice(0, 4) >= String(data.du_start).slice(0, 4));

const extraRows = (v) => {
  if (v && typeof v === "object" && Array.isArray(v.rows)) return v.rows.map((x) => ({ ...x }));
  const [kind, split] = extraChoice(v);
  const rows = Object.entries(split).map(([code, amount]) => ({ kind: kind || "sick", code, amount: String(amount) }));
  return rows.length ? rows : [{ kind, code: "", amount: "" }];
};

function SickPayDialog({ open, data, locked, busy, onAction, onClose }) {
  const items = sickItems(data);
  const manual = data.summary?.choices?.sick_pay || {};
  const [rows, setRows] = useState({});
  const [dirty, setDirty] = useState({});
  const [missing, setMissing] = useState(false);
  useEffect(() => {
    if (!open) return;
    setMissing(false);
    setRows(Object.fromEntries(items.map((it) => {
      if (it.ym in manual) return [it.ym, extraRows(manual[it.ym])];
      const auto = Object.entries(it.auto || {}).map(([code, amount]) => ({ kind: "sick", code, amount: String(amount) }));
      return [it.ym, auto.length ? auto : [{ kind: it.likely === "sick" ? "sick" : "", code: "", amount: String(it.diff) }]];
    })));
    setDirty({});
  }, [open]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!open) return null;
  const people = (data.people || []).filter((p) => p.include || p.employed);
  const num = (x) => Number(String(x ?? "").replace(",", ".")) || 0;
  const upd = (ym, fn) => { setRows((o) => ({ ...o, [ym]: fn([...(o[ym] || [])]) })); setDirty((d) => ({ ...d, [ym]: true })); };
  const setRow = (ym, i, k, v) => upd(ym, (r) => { r[i] = { ...r[i], [k]: v }; if (k === "kind" && !EXTRA_ASSIGN.has(v)) r[i].code = ""; return r; });
  const save = async () => {
    for (const it of items.filter((x) => dirty[x.ym])) {
      const list = (rows[it.ym] || []).filter((r) => num(r.amount) > 0 && r.kind)
        .map((r) => ({ kind: r.kind, code: EXTRA_ASSIGN.has(r.kind) ? r.code : "", amount: String(num(r.amount)) }));
      if (list.some((r) => EXTRA_ASSIGN.has(r.kind) && !r.code)) { setMissing(true); return; }
      if (!(await onAction({ action: "set_sick_pay", ym: it.ym, rows: list }))) return;
    }
    onClose();
  };
  const tip = <Typography sx={{ fontSize: 12.5, lineHeight: 1.5 }}>
    Pagal GPM313 išmokėta daugiau, nei rodo Sodros pajamos. Dažniausiai tai darbdavio apmokėtos pirmosios ligos dienos
    (Sodroje jų nematyti), rečiau – praėjusių metų skola, premija ar kita išmoka. Vienas mėnuo gali būti ir kelios išmokos, ir keli
    darbuotojai – pridėkite eilutes. Rasite ankstesnės programos žiniaraštyje. Nepriskirta suma nepateks į GPM312; VDU ir neišmokėtai
    sumai įtakos neturi. Jei tai ligos dienos – įkelkite S15 nuo sausio 1 d., kas sirgo nustatysime patys.</Typography>;
  return (
    <Dialog open onClose={onClose} fullWidth maxWidth="md" disableScrollLock PaperProps={{ sx: { borderRadius: 3 } }}>
      <DialogTitle sx={{ pb: 0.5, display: "flex", alignItems: "center", gap: 0.75 }}>
        Išmokėta daugiau nei Sodroje
        <Tooltip arrow title={tip}><HelpOutlineIcon sx={{ fontSize: 19, color: "text.secondary", cursor: "help" }} /></Tooltip>
      </DialogTitle>
      <DialogContent>
        <Typography sx={{ fontSize: 13, color: "text.secondary", mb: 1.5 }}>Nurodykite, kas tai ir kam – reikia GPM312.</Typography>
        {items.map((it) => {
          const list = rows[it.ym] || [];
          const cand = Object.fromEntries((it.cand || []).map((c) => [c.code, c]));
          const sum = list.reduce((a, r) => a + (r.kind ? num(r.amount) : 0), 0);
          const left = num(it.diff) - sum;
          return (
            <Box key={it.ym} sx={{ border: "1px solid #EAECF0", borderRadius: 2, p: 1.5, mb: 1.25 }}>
              <Box sx={{ display: "flex", alignItems: "baseline", gap: 1, mb: 1, flexWrap: "wrap" }}>
                <Typography sx={{ fontSize: 14, fontWeight: 700 }}>{money(it.diff)}</Typography>
                <Typography sx={{ fontSize: 13, color: "text.secondary", flex: 1 }}>išmokėta {it.paid} (už {it.ym} DU)</Typography>
                {it.how === "dip" && !(it.ym in manual) && <Chip size="small" label="Pasiūlyta pagal Sodros pajamas"
                  sx={{ height: 22, fontSize: 11.5, bgcolor: "#FFFAEB", color: "#B54708" }} />}
                {it.how === "single" && !(it.ym in manual) && <Chip size="small" label="Pagal S15"
                  sx={{ height: 22, fontSize: 11.5, bgcolor: "#ECFDF3", color: "#067647" }} />}
              </Box>
              {list.map((r, i) => {
                const c = cand[r.code];
                return (
                  <Box key={i} sx={{ display: "flex", gap: 1, alignItems: "flex-start", mb: 0.75, flexWrap: { xs: "wrap", sm: "nowrap" } }}>
                    <TextField select size="small" value={r.kind} disabled={locked} sx={{ width: 260, flexShrink: 0 }}
                      SelectProps={{ displayEmpty: true, MenuProps: { disableScrollLock: true } }} onChange={(e) => setRow(it.ym, i, "kind", e.target.value)}>
                      <MenuItem value="" disabled><em>Kas tai?</em></MenuItem>
                      {EXTRA_KINDS.map(([k, l]) => <MenuItem key={k} value={k} sx={{ fontSize: 13.5 }}>{l}</MenuItem>)}
                    </TextField>
                    <Box sx={{ flex: 1, minWidth: 180 }}>
                      {EXTRA_ASSIGN.has(r.kind) ? (
                        <TextField select size="small" fullWidth value={r.code} disabled={locked} error={!!missing && !r.code}
                          SelectProps={{ displayEmpty: true, MenuProps: { disableScrollLock: true } }} onChange={(e) => setRow(it.ym, i, "code", e.target.value)}>
                          <MenuItem value="" disabled><em>Kam?</em></MenuItem>
                          {people.map((p) => <MenuItem key={p.person_code} value={p.person_code} sx={{ fontSize: 13.5 }}>
                            {p.first_name} {p.last_name}{cand[p.person_code] ? " ★" : ""}</MenuItem>)}
                        </TextField>
                      ) : <Typography sx={{ fontSize: 12.5, color: "text.secondary", pt: 1 }}>{EXTRA_NOTE[r.kind] ?? ""}</Typography>}
                      {c && r.kind === "sick" && <Typography sx={{ fontSize: 11.5, color: "text.secondary", mt: 0.25 }}>
                        {c.days ? `S15: ${c.days} d. apmoka darbdavys` : `Sodroje ${it.ym} ${money(c.dip)} mažiau nei įprastai`}</Typography>}
                    </Box>
                    <TextField size="small" disabled={locked} value={toComma(r.amount ?? "")} onChange={(e) => setRow(it.ym, i, "amount", e.target.value)}
                      sx={{ width: 120, flexShrink: 0 }} inputProps={{ style: { textAlign: "right" } }}
                      InputProps={{ endAdornment: <InputAdornment position="end">€</InputAdornment> }} />
                    {!locked && <IconButton size="small" onClick={() => upd(it.ym, (x) => x.filter((_, j) => j !== i))} sx={{ mt: 0.5 }}>
                      <DeleteOutlineIcon fontSize="small" /></IconButton>}
                  </Box>
                );
              })}
              <Box sx={{ display: "flex", alignItems: "center", gap: 1, mt: 0.5 }}>
                {!locked && <Button size="small" startIcon={<AddIcon />} sx={{ textTransform: "none" }}
                  onClick={() => upd(it.ym, (x) => [...x, { kind: x[x.length - 1]?.kind || "sick", code: "", amount: left > 0.009 ? String(r2(left)) : "" }])}>
                  Pridėti eilutę</Button>}
                <Box sx={{ flex: 1 }} />
                <Typography sx={{ fontSize: 12.5, color: Math.abs(left) < 0.02 ? "#067647" : left < 0 ? "error.main" : "#B54708" }}>
                  {Math.abs(left) < 0.02 ? "✓ Paskirstyta visa suma" : left < 0 ? `Viršija ${money(-left)}` : `Nepaskirstyta ${money(left)} – nepateks į GPM312`}
                </Typography>
              </Box>
            </Box>
          );
        })}
        {missing && <Typography sx={{ fontSize: 12.5, color: "error.main" }}>Nurodykite, kam priklauso kiekviena suma.</Typography>}
      </DialogContent>
      <DialogActions sx={{ px: 3, pb: 2 }}>
        <Button onClick={onClose} sx={{ textTransform: "none" }}>{locked ? "Uždaryti" : "Atšaukti"}</Button>
        {!locked && <Button variant="contained" disableElevation disabled={busy} onClick={save} sx={{ textTransform: "none", fontWeight: 700 }}>
          Išsaugoti</Button>}
      </DialogActions>
    </Dialog>
  );
}

function UnpaidBanner({ data, locked, onOpen }) {
  const [more, setMore] = useState(false);
  const c = unpaidCalc(data);
  if (!unpaidMismatch(data)) return null;
  const ahead = Number(c.paid_ahead || 0);
  return (
    <Box sx={{ mb: 1.5, p: 1.75, borderRadius: 2.5, border: "1px solid #D1E0FF", bgcolor: "#F5F8FF" }}>
      <Typography sx={{ fontSize: 13.5, fontWeight: 700, color: "#1849A9" }}>
        {c.paid_last ? "Paskutinio mėnesio DU jau išmokėjo ankstesnė programa"
          : c.last_missing ? `${c.last_missing} DU Sodroje dar nėra – neišmokėta apskaičiuota apytiksliai`
            : "Patikrinkite, kiek darbuotojams liko išmokėti"}</Typography>
      {c.last_missing && <Typography sx={{ fontSize: 12.5, color: "#344054", mt: 0.5, lineHeight: 1.55 }}>
        Įkeltoje S50 nėra {c.last_missing} pajamų – mėnesio ataskaita Sodrai teikiama iki kito mėnesio 15 d.
        {" "}Neišmokėtą sumą perėjimo dienai apskaičiavome <b>apytiksliai</b> – pagal paskutinių mėnesių pajamas (jei jos pastovios) arba algą.
        {" "}Jei kas nors sirgo, atostogavo, gavo priedų ar avansą – pataisykite pagal ankstesnės programos žiniaraštį.
        {" "}Tiksliausia: palaukite ataskaitos pateikimo ir įkelkite naują S50.</Typography>}
      {c.paid_last && <Typography sx={{ fontSize: 12.5, color: "#344054", mt: 0.5, lineHeight: 1.55 }}>
        Įkeltas GPM313 už <b>{c.paid_last}</b> – jame jau išmokėtas {dayjs(data.du_start).subtract(1, "month").format("YYYY-MM")} DU,
        todėl antrą kartą jo nemokėsime. Neišmokėta lieka tik tai, ko pagal sumas trūksta.
        {" "}Šio mėnesio GPM313 DokSkene teikti nereikia – jį pateikė ankstesnė programa.</Typography>}
      {((!c.paid_last && !c.last_missing) || ahead < -0.02) && (() => {
        const other = (c.missing || []).filter((x) => x !== c.last_missing);
        const issues = [];
        if (Number(c.advance_unassigned) > 0) {
          issues.push(<>Darbuotojams jau išmokėta <b>{money(c.advance_unassigned)}</b> daugiau, nei priskaičiuota (dažniausiai – avansai),
            bet iš ataskaitų negalime nustatyti, kam. {locked ? "Jei žinote kam – pataisykite sumas išmokėjimuose."
              : <>Spauskite „Peržiūrėti / taisyti sumas“ ir stulpelyje „Jau išmokėta“ įrašykite, kam kiek išmokėta.</>}</>);
        } else if (ahead > 0) {
          issues.push(<>Darbuotojams jau išmokėta <b>{money(ahead)}</b> daugiau, nei priskaičiuota (avansai ar atostoginiai) – tai jau įvertinome.</>);
        }
        if (ahead < -0.02 && !c.arrears_unassigned) {
          issues.push(<>Išmokėta <b>{money(-ahead)}</b> mažiau, nei priskaičiuota – ši dalis atlyginimo dar neišmokėta, ją pridėjome prie neišmokėtų sumų.</>);
        }
        if (c.arrears_unassigned) {
          issues.push(<><b>{money(c.arrears_unassigned.gross)}</b> (bruto) už {c.arrears_unassigned.months.join(", ")} dar neišmokėta, bet nežinome kam –
            suma netinka nė vienam darbuotojui. {locked ? "Jei tai tikrai skola – pridėkite ją išmokėjimuose („Pridėti įmonės skolą darbuotojui“)."
              : "Jei tai tikrai skola – padidinkite neišmokėtą sumą tam darbuotojui, kuriam priklauso."}</>);
        }
        if (other.length) {
          issues.push(<>Trūksta GPM313 arba S50 už {other.join(", ")} – be jų avansų nustatyti negalime.{locked ? "" : " Įkelkite trūkstamas ataskaitas."}</>);
        }
        if (c.short_small?.length) {
          issues.push(<>Nedideli skirtumai ({c.short_small.map((x) => `${x.ym}: ${money(x.gross)}`).join(", ")} bruto) – greičiausiai išskaitos ar
            apvalinimai, neišmokėtais nelaikome.</>);
        }
        const total = data.people.filter((p) => p.include).reduce((a, p) => a + Number(p.unpaid_amount || 0), 0);
        return (
          <Typography component="div" sx={{ fontSize: 12.5, color: "#344054", mt: 0.5, lineHeight: 1.55 }}>
            {issues.length > 0 && <Box component="ul" sx={{ m: 0, pl: 2.25, "& li": { mb: 0.4 } }}>{issues.map((x, k) => <li key={k}>{x}</li>)}</Box>}
            <Box sx={{ mt: 0.5 }}>Iš viso darbuotojams perėjimo dieną liko išmokėti <b>{money(total)}</b> į rankas –
              patikrinkite pagal ankstesnės programos žiniaraštį.</Box>
          </Typography>
        );
      })()}
      <Box sx={{ display: "flex", gap: 1, mt: 1, alignItems: "center", flexWrap: "wrap" }}>
        <Button size="small" variant="contained" disableElevation onClick={onOpen} sx={{ textTransform: "none", borderRadius: 2 }}>
          {locked ? "Peržiūrėti sumas" : "Peržiūrėti / taisyti sumas"}</Button>
        <Button size="small" onClick={() => setMore((v) => !v)} endIcon={more ? <ExpandLessIcon /> : <ExpandMoreIcon />}
          sx={{ textTransform: "none", fontSize: 12.5 }}>Pagal mėnesius</Button>
      </Box>
      <Collapse in={more}><UnpaidMonths months={c.months} /></Collapse>
    </Box>
  );
}

const EMPTY_ROW = {};

const UnpaidRow = memo(function UnpaidRow({ p, x, r, hasArr, showAdv, sheet, locked, onAdvance, onUnpaid, onSheet }) {
  const noNet = r.net === null || r.net === undefined;
  const tax = x && !noNet ? Number(x.income) - Number(r.net) : null;
  const chip = x && <Tooltip arrow title={<Typography sx={{ fontSize: 12.5 }}>{x.estimated
    ? "Sodroje šio mėnesio pajamų dar nėra – bruto paėmėme pagal algą ar paskutinių mėnesių pajamas"
    : "Bruto – iš Sodros pajamų"}</Typography>}>
    <Box component="span" sx={{ ml: 0.75, fontSize: 11, px: 0.75, py: 0.1, borderRadius: 5, cursor: "help",
      bgcolor: x.estimated ? "#F2F4F7" : "#ECFDF3", color: x.estimated ? "#475467" : "#067647" }}>
      {x.estimated ? "pagal algą" : "iš Sodros"}</Box></Tooltip>;
  return (
    <TableRow>
      <TableCell>{p.first_name} {p.last_name}{!p.employed && <Typography component="span" sx={{ fontSize: 11.5, color: "text.secondary" }}> · išėjo</Typography>}</TableCell>
      {sheet ? <>
        <TableCell align="right" sx={{ whiteSpace: "nowrap" }}>
          {r.gross == null ? "–" : <Num size="sm" align="right" suffix="€" value={String(r.gross)} width={108} disabled={locked}
            onSave={(v) => onSheet(p.id, "gross", v)} />}{r.gross != null && chip}</TableCell>
        <TableCell align="right">{r.gpm == null ? "–" : <Num size="sm" align="right" suffix="€" value={String(r.gpm)} width={96} disabled={locked}
          onSave={(v) => onSheet(p.id, "gpm", v)} />}</TableCell>
        <TableCell align="right" sx={{ color: "text.secondary" }}>{r.sodra == null ? "–" : money(r.sodra)}</TableCell>
      </> : <>
        <TableCell align="right" sx={{ whiteSpace: "nowrap" }}>{x ? money(x.income) : "–"}{chip}</TableCell>
        <TableCell align="right" sx={{ color: "text.secondary" }}>{tax === null ? "–" : `−${money(tax)}`}</TableCell>
      </>}
      {hasArr && <TableCell align="right" sx={{ color: r.arr ? "#B54708" : "text.secondary" }}>{r.arr ? `+${money(r.arr)}` : "–"}</TableCell>}
      {showAdv && <TableCell align="right">
        <Num size="sm" align="right" suffix="€" value={r.advance ? String(r.advance) : ""} width={100} disabled={locked || noNet} placeholder="0"
          onSave={(v) => onAdvance(p.id, v)} /></TableCell>}
      <TableCell align="right">
        <Num size="sm" align="right" suffix="€" value={r.unpaid === "" || r.unpaid === undefined ? "0" : String(r.unpaid)} width={120} disabled={locked}
          onSave={(v) => onUnpaid(p.id, v)} /></TableCell>
    </TableRow>
  );
});

function UnpaidDialog(props) {
  if (!props.open) return null;                                    // uždarytas - nieko neskaičiuojame
  const sheet = Number(props.data.summary?.lag) === 1 && Object.keys(props.data.summary?.last_month || {}).length > 0;
  return sheet ? <LastMonthDialogBody {...props} /> : <UnpaidDialogBody {...props} />;
}

// Paskutinio mėnesio DU (mokamas perėjimo mėnesį) - kaip ankstesnės programos žiniaraštyje:
// bruto, GPM, Sodra (iš S50), į rankas; liko išmokėti = į rankas - jau išmokėta + ankstesnė skola.
// Bruto ir GPM pateks į pirmą GPM313, liko išmokėti - į DokSkeno išmokėjimą.
const LastMonthRow = memo(function LastMonthRow({ p, r, showAdv, hasArr, locked, onCell }) {
  const calcNet = r2(r.gross - r.sodra - r.gpm);
  const netDiff = r.netManual ? r2(r.net - calcNet) : 0;
  const extra = r2(r.gross - r.gross0);
  const cell = (k, w = 104) => <Num size="sm" align="right" suffix="€" value={r[k] == null ? "" : String(r[k])} width={w} disabled={locked}
    onSave={(v) => onCell(p.id, k, v)} />;
  const hint = (t, c = "#B54708") => <Typography sx={{ fontSize: 11, color: c, mt: 0.25, whiteSpace: "nowrap" }}>{t}</Typography>;
  return (
    <TableRow sx={{ "& td": { verticalAlign: "top" } }}>
      <TableCell sx={{ pt: 1.4 }}>{p.first_name} {p.last_name}
        {r.est && hint("Sodroje dar nėra – pagal algą", "#475467")}</TableCell>
      <TableCell align="right">{cell("gross")}
        {extra > 0.009 && Math.abs(r.sodra - r.sodra0) < 0.01 && r.sodraSrc === "S50" && hint(`+${money(extra)} be Sodros (ligos išmoka?)`)}</TableCell>
      <TableCell align="right">{cell("gpm", 96)}</TableCell>
      <TableCell align="right">{cell("sodra", 96)}</TableCell>
      <TableCell align="right">{cell("net")}{Math.abs(netDiff) > 0.009 && hint(`skiriasi ${money(netDiff)} (išskaitos?)`)}</TableCell>
      {hasArr && <TableCell align="right" sx={{ pt: 1.4, color: r.arr ? "#B54708" : "text.secondary" }}>{r.arr ? `+${money(r.arr)}` : "–"}</TableCell>}
      {showAdv && <TableCell align="right">{cell("advance", 96)}</TableCell>}
      <TableCell align="right" sx={{ pt: 1.4, fontWeight: 700 }}>{money(r.unpaid)}</TableCell>
    </TableRow>
  );
});

function LastMonthDialogBody({ data, locked, busy, onClose, onAction }) {
  const c = unpaidCalc(data);
  const last = dayjs(data.du_start).subtract(1, "month").format("YYYY-MM");
  const start = dayjs(data.du_start).format("YYYY-MM");
  const calc = c.people || {};
  const lastRows = data.summary?.last_month || {};
  const lastOver = data.summary?.choices?.last_month || {};
  const people = data.people.filter((p) => p.include && (lastRows[p.person_code] || Number(p.unpaid_amount) > 0));
  const liko = (r, mode) => (mode === "paid" ? 0 : r2(Math.max(0, r.net - (mode === "part" ? Number(r.advance || 0) : 0) + (r.arr || 0))));
  const [rows, setRows] = useState(() => {
    const init = {};
    people.forEach((p) => {
      const lr = lastRows[p.person_code] || {};
      const ov = lastOver[p.person_code] || {};
      const x = calc[p.person_code] || {};
      const gross = r2(ov.gross ?? lr.gross ?? x.income ?? 0);
      const gpm = r2(ov.gpm ?? lr.gpm ?? 0);
      const sodra = r2(ov.sodra ?? lr.sodra ?? 0);
      const netManual = ov.net != null;
      const net = netManual ? r2(ov.net) : r2(gross - sodra - gpm);
      const arr = Number(x.arrears || 0);
      const unpaid = p.unpaid_amount == null || p.unpaid_amount === "" ? null : r2(p.unpaid_amount);
      init[p.id] = { code: p.person_code, gross, gpm, sodra, net, netManual, arr, rate: lr.pension ? 22.5 : 19.5,
        gross0: r2(lr.gross ?? gross), gpm0: r2(lr.gpm ?? gpm), sodra0: r2(lr.sodra ?? sodra), sodraSrc: lr.sodra_src,
        est: lr.gross_src === "estimated", advance: unpaid != null ? r2(Math.max(0, net + arr - unpaid)) : Number(x.advance || 0), unpaid };
    });
    return init;
  });
  const vals = Object.values(rows);
  const [mode, setMode] = useState(() => (vals.length && vals.every((r) => r.unpaid != null && r.unpaid < 0.01) ? "paid"
    : vals.some((r) => r.advance > 0.009) ? "part" : "no"));
  const [more, setMore] = useState(false);
  const [q, setQ] = useState("");
  const qq = q.trim().toLowerCase();
  const shown = qq ? people.filter((p) => `${p.first_name} ${p.last_name}`.toLowerCase().includes(qq)) : people;
  const modeRef = useRef(mode);
  modeRef.current = mode;
  const onCell = useCallback((id, k, v) => setRows((s) => {
    const r = { ...s[id] };
    const n = v === "" ? null : r2(toDot(v));
    if (k === "gross") { r.gross = n ?? r.gross0; if (Math.abs(r.sodra - r.sodra0) < 0.01 && r.sodraSrc !== "S50") r.sodra = r.sodra0 = r2(r.gross * r.rate / 100); }
    if (k === "gpm") r.gpm = n ?? r.gpm0;
    if (k === "sodra") r.sodra = n ?? r.sodra0;
    if (k === "advance") r.advance = n ?? 0;
    if (k === "net") { r.netManual = n != null; r.net = n ?? r2(r.gross - r.sodra - r.gpm); }
    else if (!r.netManual) r.net = r2(r.gross - r.sodra - r.gpm);
    r.unpaid = liko(r, modeRef.current);
    return { ...s, [id]: r };
  }), []);
  // pirmą kartą - liko išmokėti pagal pasirinkimą
  useEffect(() => { setRows((s) => Object.fromEntries(Object.entries(s).map(([id, r]) => [id, { ...r, unpaid: r.unpaid ?? liko(r, mode) }]))); }, []); // eslint-disable-line
  const pick = (m) => { setMode(m); setRows((s) => Object.fromEntries(Object.entries(s).map(([id, r]) => [id, { ...r, unpaid: liko(r, m) }]))); };
  const sum = (k) => vals.reduce((a, r) => a + Number(r[k] || 0), 0);
  const hasArr = vals.some((r) => r.arr > 0);
  const showAdv = mode === "part";
  const save = () => {
    const sheet = {}, items = {};
    people.forEach((p) => {
      const r = rows[p.id];
      if (!r) return;
      sheet[r.code] = { gross: String(r.gross), gpm: String(r.gpm), sodra: String(r.sodra), net: r.netManual ? String(r.net) : "" };
      items[p.id] = { advance: mode === "part" ? String(r.advance || "") : mode === "paid" ? String(r2(r.net + (r.arr || 0))) : "", unpaid: String(r.unpaid ?? 0) };
    });
    onAction({ action: "last_check_save", sheet, unpaid: items }).then((d) => d && onClose());
  };
  const notes = [
    Number(c.paid_ahead) > 0 && <>Pagal GPM313 ir Sodros skirtumą {money(c.paid_ahead)} jau išmokėta anksčiau (avansai ar atostoginiai) – jei tai {monGen(last)} avansas,
      pasirinkite „Tik dalis“ ir įrašykite stulpelyje „Jau išmokėta“.</>,
    c.arrears_unassigned && <>Dar {money(c.arrears_unassigned.gross)} (bruto) už {c.arrears_unassigned.months.join(", ")} neišmokėta, bet nežinome kam –
      jei dar neišmokėta, pakoreguokite sumas.</>,
    Number(c.paid_ahead) < 0 && <>Anksčiau išmokėta {money(-Number(c.paid_ahead))} mažiau, nei priskaičiuota – pridėjome stulpelyje „Ankstesnė skola“.</>,
  ].filter(Boolean);
  const seg = (k, t) => (
    <Box component="button" type="button" key={k} disabled={locked} onClick={() => pick(k)}
      sx={{ all: "unset", fontFamily: "inherit", cursor: locked ? "default" : "pointer", px: 1.75, py: 0.6, fontSize: 13, fontWeight: mode === k ? 700 : 500,
        bgcolor: mode === k ? "#EFF8FF" : "#fff", color: mode === k ? "#175CD3" : "#344054",
        "&:not(:last-of-type)": { borderRight: "1px solid #D0D5DD" } }}>{t}</Box>
  );
  const tip = <Typography sx={{ fontSize: 12.5, lineHeight: 1.5 }}>
    {cap(monGen(last))} atlyginimą mokate {monAcc(start)}, todėl jį deklaruos jau DokSkenas: bruto ir GPM pateks į {start} GPM313
    (ir į metinę GPM312), o neišmokėtą sumą išmokėsite per DokSkenas. Sodros įmokas už {monAcc(last)} jau deklaravo ankstesnė programa –
    jos čia tik sumai į rankas apskaičiuoti.</Typography>;
  return (
    <Dialog open onClose={onClose} fullWidth maxWidth="lg" disableScrollLock PaperProps={{ sx: { borderRadius: 3 } }}>
      <DialogTitle sx={{ pb: 0.5, display: "flex", alignItems: "center", gap: 0.75 }}>
        {cap(monGen(last))} DU – pateks į {monGen(start)} GPM313
        <Tooltip arrow title={tip}><HelpOutlineIcon sx={{ fontSize: 19, color: "text.secondary", cursor: "help" }} /></Tooltip>
      </DialogTitle>
      <DialogContent>
        <Typography sx={{ fontSize: 13, color: "text.secondary", mb: 1.5 }}>
          Sutikrinkite su ankstesnės programos {monGen(last)} žiniaraščiu – jei kitaip, pataisykite.</Typography>
        <Box sx={{ display: "flex", alignItems: "center", gap: 1.25, mb: 1.5, flexWrap: "wrap" }}>
          <Typography sx={{ fontSize: 13, color: "text.secondary" }}>Ar jau išmokėtas?</Typography>
          <Box sx={{ display: "inline-flex", border: "1px solid #D0D5DD", borderRadius: 2, overflow: "hidden" }}>
            {seg("no", "Ne")}{seg("paid", "Taip")}{seg("part", "Tik dalis")}
          </Box>
          <Typography sx={{ fontSize: 12.5, color: "text.secondary" }}>
            {mode === "no" ? `Išmokėsite per DokSkenas ${monAcc(start)}` : mode === "paid" ? "Išmokėta ankstesnėje programoje – DokSkenas tik deklaruos"
              : `Dalį išmokėjote ${monAcc(last)} (avansą) – likutį išmokėsite per DokSkenas`}</Typography>
        </Box>
        {notes.length > 0 && <Box component="ul" sx={{ m: 0, mb: 1, pl: 2.25, fontSize: 12.5, color: "#344054" }}>
          {notes.map((x, k) => <li key={k}>{x}</li>)}</Box>}
        {people.length > 20 && <TextField size="small" placeholder="Ieškoti darbuotojo" value={q} onChange={(e) => setQ(e.target.value)}
          sx={{ width: 260, mb: 1, "& input": { fontSize: 13 } }} />}
        <Table size="small" sx={{ "& td, & th": { fontSize: 13, px: 0.75 } }}>
          <TableHead><TableRow>
            <TableCell>Darbuotojas</TableCell><TableCell align="right">Bruto</TableCell><TableCell align="right">GPM</TableCell>
            <TableCell align="right">Sodra</TableCell><TableCell align="right">Į rankas</TableCell>
            {hasArr && <TableCell align="right">Ankstesnė skola</TableCell>}
            {showAdv && <TableCell align="right">Jau išmokėta</TableCell>}
            <TableCell align="right">Liko išmokėti</TableCell>
          </TableRow></TableHead>
          <TableBody>
            {shown.map((p) => rows[p.id] && <LastMonthRow key={p.id} p={p} r={rows[p.id]} showAdv={showAdv} hasArr={hasArr} locked={locked} onCell={onCell} />)}
            <TableRow sx={{ "& td": { fontWeight: 700, borderBottom: 0 } }}>
              <TableCell>Iš viso <Typography component="span" sx={{ fontSize: 12, fontWeight: 400, color: "text.secondary" }}>({people.length} darb.)</Typography></TableCell>
              <TableCell align="right">{money(sum("gross"))}</TableCell><TableCell align="right">{money(sum("gpm"))}</TableCell>
              <TableCell align="right">{money(sum("sodra"))}</TableCell><TableCell align="right">{money(sum("net"))}</TableCell>
              {hasArr && <TableCell align="right">{money(sum("arr"))}</TableCell>}
              {showAdv && <TableCell align="right">{money(sum("advance"))}</TableCell>}
              <TableCell align="right">{money(sum("unpaid"))}</TableCell>
            </TableRow>
          </TableBody>
        </Table>
        <Box sx={{ display: "flex", alignItems: "center", gap: 1, mt: 1, flexWrap: "wrap" }}>
          <Typography sx={{ fontSize: 12, color: "text.secondary" }}>
            Bruto ir Sodra – iš Sodros {monGen(last)} duomenų (S50), GPM – apskaičiuotas. Pakeitus bruto, GPM ar Sodrą suma į rankas perskaičiuojama.</Typography>
          {c.months?.length > 0 && <Button size="small" onClick={() => setMore((v) => !v)} endIcon={more ? <ExpandLessIcon /> : <ExpandMoreIcon />}
            sx={{ textTransform: "none", fontSize: 12, px: 0.5 }}>Kaip skaičiavome</Button>}
        </Box>
        <Collapse in={more}>
          <Typography sx={{ fontSize: 12, color: "text.secondary", mt: 0.5 }}>
            Kiek kas mėnesį išmokėta (GPM313) ir kiek priskaičiuota už praėjusį mėnesį (Sodra): jei sutampa – skolų ir avansų nėra.</Typography>
          <UnpaidMonths months={c.months} />
        </Collapse>
      </DialogContent>
      <DialogActions sx={{ px: 3, pb: 2, gap: 1, flexWrap: "wrap" }}>
        <Typography sx={{ mr: "auto", fontSize: 13.5 }}>DokSkenas išmokės {monAcc(start)}: <b>{money(sum("unpaid"))}</b></Typography>
        <Button onClick={onClose} sx={{ textTransform: "none" }}>{locked ? "Uždaryti" : "Atšaukti"}</Button>
        {!locked && <Button variant="contained" disableElevation disabled={busy} onClick={save} sx={{ textTransform: "none", fontWeight: 700 }}>
          Sumos teisingos</Button>}
      </DialogActions>
    </Dialog>
  );
}

// Neišmokėta perėjimo dienai: vienas klausimas (ar paskutinio mėnesio DU jau išmokėtas), aiškus sumų šaltinis,
// redaguojama tik „Liko išmokėti į rankas“ (ir „Jau išmokėta“ - kai išmokėta dalis / avansas).
function UnpaidDialogBody({ data, locked, busy, onClose, onAction }) {
  const c = unpaidCalc(data);
  const last = dayjs(data.du_start).subtract(1, "month").format("YYYY-MM");
  const start = dayjs(data.du_start).format("YYYY-MM");
  const nextMonth = Number(data.summary?.lag) === 1;
  const calc = c.people || {};
  const lastRows = data.summary?.last_month || {};               // paskutinio mėn. bruto / GPM / Sodra (lag 1)
  const lastOver = data.summary?.choices?.last_month || {};
  const sheet = nextMonth && Object.keys(lastRows).length > 0;
  const people = data.people.filter((p) => p.include && !(!p.employed && p.end_date && p.end_date >= data.du_start)
    && (calc[p.person_code] || Number(p.unpaid_amount) > 0 || (p.employed && !(p.start_date && p.start_date >= data.du_start))));
  const initRows = () => {
    const init = {};
    people.forEach((p) => {
      const x = calc[p.person_code];
      const net = x ? Number(x.net) : null;
      const arr = x ? Number(x.arrears || 0) : 0;
      const unpaid = p.unpaid_amount === null || p.unpaid_amount === undefined || p.unpaid_amount === "" ? "" : r2(p.unpaid_amount);
      const lr = lastRows[p.person_code];
      const ov = lastOver[p.person_code] || {};
      const gross = lr ? r2(ov.gross ?? lr.gross) : null;
      const rate = lr ? (lr.pension ? 22.5 : 19.5) : 0;
      init[p.id] = { net, arr, advance: net !== null && unpaid !== "" ? r2(Math.max(0, net + arr - unpaid)) : x ? Number(x.advance) : 0, unpaid,
        code: p.person_code, gross, gpm: lr ? r2(ov.gpm ?? lr.gpm) : null, rate, sodra: lr ? r2(gross * rate / 100) : null,
        gross0: lr ? r2(lr.gross) : null, gpm0: lr ? r2(lr.gpm) : null };
    });
    return init;
  };
  const [rows, setRows] = useState(initRows);                // iš karto - be antro piešimo
  const anyAdv = Object.values(rows).some((r) => Number(r.advance || 0) > 0.009);
  const allPaid = Object.values(rows).some((r) => r.net !== null && r.net > 0)
    && Object.values(rows).every((r) => r.net === null || Number(r.unpaid || 0) < 0.01);
  const [mode, setMode] = useState(nextMonth && allPaid ? "paid" : anyAdv ? "part" : "no");
  const [more, setMore] = useState(false);
  const [q, setQ] = useState("");
  const qq = q.trim().toLowerCase();
  // žiniaraštis: tik tie, kam paskutinį mėnesį priskaičiuota (ar dar liko skola)
  const base = sheet ? people.filter((p) => lastRows[p.person_code] || Number(p.unpaid_amount) > 0) : people;
  const shown = qq ? base.filter((p) => `${p.first_name} ${p.last_name}`.toLowerCase().includes(qq)) : base;
  const onAdvance = useCallback((id, v) => setRows((s) => {   // stabilūs - memo eilutės
    const r = s[id];
    const adv = v === "" ? 0 : Number(toDot(v));
    return { ...s, [id]: { ...r, advance: adv, ...(r.net !== null ? { unpaid: r2(Math.max(0, r.net - adv + (r.arr || 0))) } : {}) } };
  }), []);
  const onUnpaid = useCallback((id, v) => setRows((s) => ({ ...s, [id]: { ...s[id], unpaid: v === "" ? "" : r2(v) } })), []);
  // žiniaraštis: pakeitus bruto ar GPM - Sodra ir į rankas perskaičiuojami
  const onSheet = useCallback((id, key, v) => setRows((s) => {
    const r = { ...s[id], [key]: v === "" ? (key === "gross" ? s[id].gross0 : s[id].gpm0) : r2(toDot(v)) };
    r.sodra = r2(r.gross * r.rate / 100);
    r.net = r2(r.gross - r.sodra - r.gpm);
    r.unpaid = mode === "paid" ? 0 : r2(Math.max(0, r.net - (r.advance || 0) + (r.arr || 0)));
    return { ...s, [id]: r };
  }), [mode]);
  const noAdvances = () => setRows((s) => Object.fromEntries(Object.entries(s).map(([id, r]) =>
    [id, { ...r, advance: 0, unpaid: r.net !== null ? r2(r.net + (r.arr || 0)) : r.unpaid }])));
  const allPaidRows = () => setRows((s) => Object.fromEntries(Object.entries(s).map(([id, r]) =>
    [id, r.net !== null ? { ...r, advance: r2(r.net + (r.arr || 0)), unpaid: 0 } : r])));
  const pick = (m) => { setMode(m); if (m === "paid") allPaidRows(); else if (m === "no") noAdvances(); };
  const total = Object.values(rows).reduce((a, r) => a + Number(r.unpaid || 0), 0);
  const advTotal = Object.values(rows).reduce((a, r) => a + Number(r.advance || 0), 0);
  const ahead = Number(c.paid_ahead || 0);
  const hasArr = people.some((p) => Number(calc[p.person_code]?.arrears || 0) > 0);
  const showAdv = mode === "part" || (!nextMonth && anyAdv);
  const advLabel = mode === "paid" ? `Išmokėta ${monAcc(start)}` : "Jau išmokėta";
  const estimated = people.some((p) => calc[p.person_code]?.estimated);
  const save = () => {
    if (ahead > 0 && Number(c.advance_unassigned) > 0 && advTotal + 1 < ahead
      && !window.confirm(`Paskirstyta ${money(advTotal)} iš ${money(ahead)}. Likusią ${money(ahead - advTotal)} laikyti ne avansu (pvz. ligos dienos, kitos išmokos)?`)) return;
    const items = {};
    people.forEach((p) => { const r = rows[p.id]; if (r) items[p.id] = { advance: r.net !== null && r.net !== undefined ? String(r.advance || "") : undefined, unpaid: r.unpaid === "" ? null : String(r.unpaid) }; });
    const sheetItems = {};
    if (sheet) people.forEach((p) => {
      const r = rows[p.id];
      if (!r || r.gross == null) return;
      sheetItems[r.code] = { gross: String(r.gross), gpm: String(r.gpm) };     // kaip matė - tas pats ir patvirtinant
    });
    (sheet ? onAction({ action: "last_check_save", sheet: sheetItems, unpaid: items })
      : onAction({ action: "unpaid_set", items }).then((d) => d && onAction({ action: "set_checked", key: "unpaid", value: true })))
      .then((d) => d && onClose());
  };
  const choice = (k, title, sub) => (
    <Box key={k} onClick={() => !locked && pick(k)} sx={{ flex: "1 1 170px", p: 1.25, borderRadius: 2, cursor: locked ? "default" : "pointer",
      border: mode === k ? "2px solid #1570EF" : "1px solid #D0D5DD", m: mode === k ? 0 : "1px", bgcolor: mode === k ? "#F5F8FF" : "#fff" }}>
      <Typography sx={{ fontSize: 13.5, fontWeight: 700 }}>{title}</Typography>
      <Typography sx={{ fontSize: 12, color: "text.secondary" }}>{sub}</Typography>
    </Box>
  );
  const notes = [
    ahead > 0 && <>Pagal GPM313 ir Sodros skirtumą jau išmokėta <b>{money(ahead)}</b> daugiau, nei priskaičiuota (avansai ar atostoginiai).
      {Number(c.advance_unassigned) > 0 ? <> Kam – nežinome: įrašykite stulpelyje „Jau išmokėta“.</> : <> Priskyrėme pagal sumas – patikrinkite.</>}</>,
    c.arrears_unassigned && <>Dar <b>{money(c.arrears_unassigned.gross)}</b> (bruto) už {c.arrears_unassigned.months.join(", ")} neišmokėta, bet suma nesutampa
      su jokiu darbuotoju – jei ji dar neišmokėta, padidinkite sumą tiems, kuriems priklauso.</>,
    ahead < 0 && <>Anksčiau išmokėta <b>{money(-ahead)}</b> mažiau, nei priskaičiuota – pridėjome stulpelyje „Anksčiau neišmokėta“.</>,
    c.advance_pct && <>Avansas pasiūlytas pagal DU nustatymus – <b>{c.advance_pct} %</b> nuo grynojo. Jei mokate kitaip – pataisykite.</>,
  ].filter(Boolean);
  return (
    <Dialog open onClose={onClose} fullWidth maxWidth="md" disableScrollLock PaperProps={{ sx: { borderRadius: 3 } }}>
      <DialogTitle sx={{ pb: 0.5 }}>{nextMonth ? `${cap(monGen(last))} atlyginimas – ar jau išmokėtas?` : `Neišmokėta perėjimo dienai (${data.du_start})`}</DialogTitle>
      <DialogContent>
        <Typography sx={{ fontSize: 13, color: "text.secondary", mb: 1.5, lineHeight: 1.55 }}>
          {nextMonth
            ? <>{cap(monGen(last))} atlyginimą mokate {monAcc(start)}, todėl šios sumos pateks į <b>{start} GPM313</b>, kurią teiks DokSkenas.
              Atsiverskite ankstesnės programos {monGen(last)} žiniaraštį ir sutikrinkite kiekvieną eilutę – jei kitaip, pataisykite.</>
            : <>{cap(monGen(last))} atlyginimą mokate dar {monAcc(last)}, todėl neišmokėta lieka tik tai, ko pagal sumas trūksta.</>}
        </Typography>
        {nextMonth && <Box sx={{ display: "flex", gap: 1, flexWrap: "wrap", mb: 1.5 }}>
          {choice("no", "Dar neišmokėjau", "išmokėsiu per DokSkenas")}
          {choice("paid", `Jau išmokėjau ${monAcc(start)}`, "ankstesnėje programoje")}
          {choice("part", `Išmokėjau dalį ${monAcc(last)}`, "pvz. avansą")}
        </Box>}
        {mode === "paid" && <Alert severity="success" sx={{ mb: 1.5, "& .MuiAlert-message": { fontSize: 12.5 } }}>
          Gerai – DokSkenas {monGen(last)} DU nemokės, bet įtrauks jį į {start} GPM313 (išmokėtas {monAcc(start)}).
          Jei kuriam nors darbuotojui dar liko išmokėti – įrašykite sumą.</Alert>}
        {Object.keys(calc).length > 0 && <Typography component="div" sx={{ mb: 1, px: 1.5, py: 1, borderRadius: 2, fontSize: 12.5, lineHeight: 1.5,
          bgcolor: estimated ? "#FFFAEB" : "#F6FEF9", color: estimated ? "#B54708" : "#067647" }}>
          {estimated
            ? <>Sodra {monGen(last)} duomenų dar neturi (atsiras po {dayjs(data.du_start).format("MM")}-15) – kai kurių bruto paėmėme pagal algą.
              Jei kas nors sirgo, atostogavo ar gavo priedų – pataisykite pagal ankstesnės programos žiniaraštį.</>
            : <>Bruto – iš Sodros {monGen(last)} duomenų, mokesčiai apskaičiuoti pagal NPD ir pensijų kaupimą. Jei ankstesnės programos
              žiniaraštyje suma į rankas kita – pataisykite.</>}
        </Typography>}
        {notes.length > 0 && <Box component="ul" sx={{ m: 0, mb: 1, pl: 2.25, fontSize: 12.5, color: "#344054", "& li": { mb: 0.3 } }}>
          {notes.map((x, k) => <li key={k}>{x}</li>)}</Box>}
        {people.length > 20 && <TextField size="small" placeholder="Ieškoti darbuotojo" value={q} onChange={(e) => setQ(e.target.value)}
          sx={{ width: 260, mb: 1, "& input": { fontSize: 13 } }} />}
        <Table size="small" sx={{ "& td, & th": { fontSize: 13, px: 1 } }}>
          <TableHead><TableRow>
            <TableCell>Darbuotojas</TableCell><TableCell align="right">{cap(monGen(last))} bruto</TableCell>
            {sheet ? <><TableCell align="right">GPM</TableCell><TableCell align="right">Sodra (darb.)</TableCell></>
              : <TableCell align="right">Mokesčiai</TableCell>}
            {hasArr && <TableCell align="right">Anksčiau neišmokėta</TableCell>}
            {showAdv && <TableCell align="right">{advLabel}</TableCell>}
            <TableCell align="right">Liko išmokėti į rankas</TableCell>
          </TableRow></TableHead>
          <TableBody>
            {shown.map((p) => (
              <UnpaidRow key={p.id} p={p} x={calc[p.person_code]} r={rows[p.id] || EMPTY_ROW} hasArr={hasArr} showAdv={showAdv} locked={locked}
                sheet={sheet} onAdvance={onAdvance} onUnpaid={onUnpaid} onSheet={onSheet} />
            ))}
            <TableRow sx={{ "& td": { fontWeight: 700, borderBottom: 0 } }}>
              <TableCell colSpan={(hasArr ? 4 : 3) + (sheet ? 1 : 0)}>Iš viso
                <Typography component="span" sx={{ fontSize: 12, fontWeight: 400, color: "text.secondary", ml: 1 }}>({base.length} darb.)</Typography></TableCell>
              {showAdv && <TableCell align="right">
                {money(advTotal)}
                {ahead > 0 && <Typography sx={{ fontSize: 11.5, fontWeight: 400, color: Math.abs(advTotal - ahead) <= 1 ? "success.main" : "warning.dark" }}>
                  {Math.abs(advTotal - ahead) <= 1 ? "✓ sutampa su skirtumu" : `paskirstyta ${money(advTotal)} iš ${money(ahead)}`}</Typography>}
              </TableCell>}
              <TableCell align="right">{money(total)}</TableCell>
            </TableRow>
          </TableBody>
        </Table>
        {nextMonth && <Typography sx={{ mt: 1, fontSize: 13.5 }}>
          DokSkenas išmokės {monAcc(start)}: <b>{money(total)}</b>
          {showAdv && advTotal > 0 && <Box component="span" sx={{ color: "text.secondary", fontSize: 12.5 }}>
            {" "}· jau išmokėta ankstesnėje programoje {money(advTotal)}</Box>}</Typography>}
        {c.months?.length > 0 && <Box sx={{ mt: 1.5 }}>
          <Button size="small" onClick={() => setMore((v) => !v)} endIcon={more ? <ExpandLessIcon /> : <ExpandMoreIcon />}
            sx={{ textTransform: "none", fontSize: 12.5, px: 0 }}>Kaip patikrinome (kiek kas mėnesį išmokėta)</Button>
          <Collapse in={more}>
            <Typography sx={{ fontSize: 12, color: "text.secondary", mt: 0.25 }}>
              Jei sumos sutampa – atlyginimai išmokėti laiku ir skolų nėra. Skirtumas rodo avansus, skolas ar kitas išmokas.</Typography>
            <UnpaidMonths months={c.months} />
          </Collapse>
        </Box>}
      </DialogContent>
      <DialogActions sx={{ px: 3, pb: 2, gap: 1, flexWrap: "wrap" }}>
        {!locked && <Button size="small" disabled={busy} onClick={() => onAction({ action: "unpaid_reset" }).then((d) => d && onClose())}
          sx={{ textTransform: "none", mr: "auto" }}>Atkurti apskaičiuotas</Button>}
        <Button onClick={onClose} sx={{ textTransform: "none" }}>{locked ? "Uždaryti" : "Atšaukti"}</Button>
        {!locked && <Button variant="contained" disableElevation disabled={busy} onClick={save} sx={{ textTransform: "none", fontWeight: 700 }}>
          {sheet ? "Sutampa – išsaugoti" : "Išsaugoti"}</Button>}
      </DialogActions>
    </Dialog>
  );
}

// patvirtintame perėjime sutikrinti dar galima, kol punktas yra „Perėjime reikia patikslinti“
const reviewHas = (data, code) => (data.summary?.recomputed?.review || []).some((x) => x.code === code);

// „GPM nuo sausio“: kiekvienam (ir išėjusiems), kam šiais metais iki perėjimo išmokėta - GPM pagal išmokėjimo datą.
// Reikia metinei GPM312. Sutikrinama su ankstesnės programos GPM / išmokų ataskaita (privaloma prieš patvirtinant).

function GpmCheckDialog({ open, data, locked, busy, onClose, onAction, onReports, onSick }) {
  const gc = data.summary?.gpm_check || {};
  const rowsIn = gc.people || [];
  const [vals, setVals] = useState({});
  useEffect(() => { if (open) setVals({}); }, [open]);
  if (!open) return null;
  const year = String(gc.to || "").slice(0, 4);
  const valOf = (x) => (x.id in vals ? (vals[x.id] === "" ? x.calc : vals[x.id]) : x.gpm);
  const total = rowsIn.reduce((a, x) => a + Number(toDot(valOf(x) || 0)), 0);
  const incTotal = rowsIn.reduce((a, x) => a + Number(x.income || 0), 0);
  const g313 = Number(gc.g313_gpm || 0);
  const diff = total - g313;
  const save = () => {
    const items = Object.fromEntries(Object.entries(vals).map(([id, v]) => [id, v === "" ? null : String(toDot(v))]));
    onAction({ action: "gpm_check_save", items }).then((d) => d && onClose());
  };
  const metric = (label, value, color) => (
    <Box sx={{ flex: 1, bgcolor: "#F9FAFB", borderRadius: 2, px: 1.5, py: 1 }}>
      <Typography sx={{ fontSize: 12, color: "text.secondary" }}>{label}</Typography>
      <Typography sx={{ fontSize: 18, fontWeight: 700, color }}>{value}</Typography>
    </Box>
  );
  const chip = (t, green) => <Box component="span" sx={{ ml: 0.75, fontSize: 11, px: 0.75, py: 0.1, borderRadius: 5, whiteSpace: "nowrap",
    bgcolor: green ? "#ECFDF3" : "#F2F4F7", color: green ? "#067647" : "#475467" }}>{t}</Box>;
  return (
    <Dialog open onClose={onClose} fullWidth maxWidth="md" disableScrollLock PaperProps={{ sx: { borderRadius: 3 } }}>
      <DialogTitle sx={{ pb: 0.5 }}>GPM nuo sausio</DialogTitle>
      <DialogContent>
        <Typography sx={{ fontSize: 13, color: "text.secondary", mb: 1.5, lineHeight: 1.55 }}>
          Šias sumas DokSkenas naudos <b>{year} m. GPM312</b> – metinė deklaracija apims ir išmokas ankstesnėje programoje
          (<b>{gc.from} – {gc.to}</b>, pagal išmokėjimo datą), ir išmokas DokSkene. Sutikrinkite su ankstesnės programos GPM ar išmokų
          ataskaita už šį laikotarpį – jei kitaip, pataisykite.</Typography>
        <Box sx={{ display: "flex", gap: 1, mb: 0.75 }}>
          {metric("Išmokėta bruto", money(incTotal))}
          {metric("GPM", money(total))}
        </Box>
        {g313 > 0 && !gc.use312 && <Typography sx={{ mb: 1.25, fontSize: 12.5, color: Math.abs(diff) <= 0.05 ? "success.main" : "warning.dark" }}>
          {Math.abs(diff) <= 0.05 ? `✓ Sutampa su GPM313 už sausį–${monAcc(gc.to)} (${money(g313)})`
            : `GPM313 už sausį–${monAcc(gc.to)}: ${money(g313)} – skiriasi ${money(diff)}. Patikrinkite, ar įtraukti visi (ir išėję).`}</Typography>}
        {gc.use312 && <Typography sx={{ mb: 1.25, fontSize: 12.5, color: "success.main" }}>✓ Sumos – iš įkeltos ankstesnės programos GPM312</Typography>}
        {((gc.excluded || []).length > 0 || (gc.unassigned || []).length > 0) && (
          <Box sx={{ mb: 1.5, p: 1.25, borderRadius: 2, bgcolor: "#FFFAEB", border: "1px solid #FEDF89" }}>
            <Typography sx={{ fontSize: 13, fontWeight: 700, color: "#B54708", mb: 0.5 }}>Į GPM312 dar nepateks:</Typography>
            {(gc.excluded || []).map((x) => (
              <Box key={x.code} sx={{ display: "flex", alignItems: "center", gap: 1, py: 0.25 }}>
                <Typography sx={{ fontSize: 13, flex: 1 }}>{x.name} – neįtrauktas į perėjimą, bet šiais metais išmokėta {money(x.income)}
                  {x.gpm ? ` (GPM ${money(x.gpm)})` : ""}</Typography>
                {!locked && <Button size="small" disabled={busy} onClick={() => onAction({ action: "include_gpm312", id: x.id })}
                  sx={{ textTransform: "none" }}>Įtraukti</Button>}
              </Box>
            ))}
            {(gc.unassigned || []).map((x) => (
              <Box key={x.ym} sx={{ display: "flex", alignItems: "center", gap: 1, py: 0.25 }}>
                <Typography sx={{ fontSize: 13, flex: 1 }}>{x.paid} išmokėta {money(x.diff)} daugiau nei Sodroje (už {x.ym}) – nenurodyta kam</Typography>
                {!locked && onSick && <Button size="small" onClick={() => { onClose(); onSick(); }} sx={{ textTransform: "none" }}>Nurodyti</Button>}
              </Box>
            ))}
          </Box>
        )}
        <Table size="small" sx={{ "& td, & th": { fontSize: 13, px: 1 } }}>
          <TableHead><TableRow>
            <TableCell>Darbuotojas</TableCell><TableCell align="right">Išmokėta bruto</TableCell><TableCell align="right">GPM</TableCell>
          </TableRow></TableHead>
          <TableBody>
            {rowsIn.map((x) => {
              const edited = x.id in vals ? vals[x.id] !== "" : x.src === "edited";
              return (
                <TableRow key={x.code}>
                  <TableCell>{x.name}
                    {!x.employed && chip(`išėjo${x.end_date ? ` ${x.end_date.slice(5)}` : ""}`)}
                    {x.src === "none" && chip("be NPD")}</TableCell>
                  <TableCell align="right">{money(x.income)}
                    {x.extra && <Typography sx={{ fontSize: 11, color: "text.secondary" }}>įsk. {money(x.extra)} be Sodros</Typography>}</TableCell>
                  <TableCell align="right" sx={{ whiteSpace: "nowrap" }}>
                    {edited && x.calc != null && <Typography component="span" sx={{ mr: 1, fontSize: 12, color: "text.disabled", textDecoration: "line-through" }}>
                      {money(x.calc)}</Typography>}
                    <Num size="sm" align="right" suffix="€" value={valOf(x) == null ? "" : String(valOf(x))} width={112}
                      disabled={locked || gc.use312} onSave={(v) => setVals((s) => ({ ...s, [x.id]: v }))} /></TableCell>
                </TableRow>
              );
            })}
          </TableBody>
        </Table>
      </DialogContent>
      <DialogActions sx={{ px: 3, pb: 2, gap: 1, flexWrap: "wrap" }}>
        {!gc.use312 && !locked && onReports && <Button size="small" startIcon={<UploadFileIcon />} onClick={() => { onClose(); onReports(); }}
          sx={{ textTransform: "none", mr: "auto" }}>Įkelti GPM312 iš ankstesnės programos</Button>}
        <Button onClick={onClose} sx={{ textTransform: "none" }}>{locked ? "Uždaryti" : "Atšaukti"}</Button>
        {!locked && <Button variant="contained" disableElevation disabled={busy} onClick={save} sx={{ textTransform: "none", fontWeight: 700 }}>
          Sumos teisingos</Button>}
      </DialogActions>
    </Dialog>
  );
}

// Ar darbuotojas iš tikrųjų dar dirba (yra S29 arba gavo pajamų už paskutinį mėnesį) - prieš žymint „nebedirba“
function workingSigns(p, data) {
  if (p.end_date) return null;                    // išėjimo data žinoma (Sodroje) - atlyginimas / S29 iki išėjimo, ne ženklas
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
              error={p.vacation_balance === null || p.vacation_balance === ""} onSave={(v) => set({ vacation_balance: v })} />
              {vacTooBig(p) && <Typography sx={{ fontSize: 12, color: "#B54708", mt: 0.5 }}>⚠ {VAC_BIG_TIP}</Typography>}</FL>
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
const IBAN_RE = /^[A-Z]{2}\d{2}[A-Z0-9]{10,30}$/;
const ibanErr = (x) => (!x || IBAN_RE.test(x.replace(/\s/g, "").toUpperCase()) ? "" : "Neteisingas IBAN, pvz. LT121000011101001000");
const rowCheck = (p, data) => !!(salaryWarn(p, data) || vduCheck(p) || lowPay(p, data.summary?.mva));
const summedMiss = (p) => !!p.summed_mid_period && (p.summed_worked_hours === null || p.summed_worked_hours === "");
const vduUnit = (a) => (a?.unit === "hour" ? "€/val." : "€/d.");

const PersonRow = memo(function PersonRow({ p, locked, onPerson, onAction, onOpen, warn, mva, sumAuto, sumHint, vacAuto, onGone,
  onVdu, showUnpaid, unpaidEst, unpaidCalcVal, showGpm, gpmCalc, gpmFrom312, gpmUntil, gpmMissing }) {
  const set = (patch) => onPerson(p.id, patch);
  const miss = rowMissing(p);
  const hourly = p.pay_form === "hourly";
  const low = lowPay(p, mva);
  const v = p.vdu_auto;
  const check = !!(warn || vduCheck(p) || low);
  const small = { fontSize: 11.5, mt: 0.5 };
  const gpmField = showGpm ? (<>
    <Num value={p.gpm_ytd ?? ""} width={100} align="right" suffix="€" disabled={locked}
      placeholder={gpmCalc ? toComma(gpmCalc) : "0"} onSave={(x) => set({ gpm_ytd: x === "" ? null : x })} />
    {(p.gpm_ytd === null || p.gpm_ytd === undefined || p.gpm_ytd === "") && gpmCalc && (
      <Tooltip arrow title={<Typography sx={{ fontSize: 12.5 }}>Išskaičiuotas GPM už šių metų mėnesius – reikia metinei GPM312.
        Apskaičiuota iš GPM313 (visos įmonės sumos) pagal kiekvieno pajamas ir NPD. Jei turite tikslią sumą iš ankstesnės programos – įrašykite.</Typography>}>
        <Typography sx={{ ...small, color: "text.secondary", cursor: "help" }}>{gpmFrom312 ? "iš GPM312"
          : `apskaičiuota${gpmUntil ? ` (išmokos iki ${gpmUntil})` : ""}`}</Typography></Tooltip>)}
    {!gpmFrom312 && gpmMissing?.length > 0 && (p.gpm_ytd === null || p.gpm_ytd === undefined || p.gpm_ytd === "") && (
      <Tooltip arrow title={<Typography sx={{ fontSize: 12.5 }}>Šių mėnesių GPM313 dar neįkelta, todėl jų GPM į sumą neįtrauktas.
        Įkelkite GPM313 (kai pateiksite) arba įrašykite tikslią sumą iš ankstesnės programos.</Typography>}>
        <Typography sx={{ ...small, color: "warning.dark", cursor: "help" }}>be {gpmMissing.join(", ")}</Typography></Tooltip>)}
  </>) : null;
  return (
    <TableRow hover>
      <TableCell onClick={() => onOpen(p.id)} sx={{ cursor: "pointer" }}>
        <Typography sx={{ fontSize: 13.5, fontWeight: 700 }}>{p.first_name} {p.last_name}</Typography>
        <Typography sx={{ fontSize: 11.5, color: "text.secondary" }}>
          {codeLabel(p)}{p.start_date ? ` · nuo ${p.start_date}` : ""}
        </Typography>
        {p.s29_missing && <Typography sx={{ ...small, color: "warning.dark" }}>
          Nebėra naujame S29 – {!locked ? <Box component="span" onClick={(e) => { e.stopPropagation(); onGone ? onGone(p) : set({ employed: false }); }}
            sx={{ textDecoration: "underline", cursor: "pointer" }}>nebedirba?</Box> : "nebedirba?"}
        </Typography>}
        <Box onClick={(e) => e.stopPropagation()} sx={{ mt: 0.75, maxWidth: 210, cursor: "default", "& input": { fontSize: 12 } }}>
          <TextOnBlur value={p.iban} disabled={locked} placeholder="IBAN (nebūtina)" validate={ibanErr}
            transform={(x) => x.replace(/\s/g, "").toUpperCase()} onSave={(x) => set({ iban: x })} />
        </Box>
      </TableCell>
      <TableCell><ProfessionPicker p={p} locked={locked} onPerson={onPerson} width="100%" /></TableCell>
      <TableCell>
        <Num value={p.base_amount} width={112} disabled={locked} error={!(Number(p.base_amount) > 0)}
          suffix={hourly ? "€/val." : "€"} onSave={(x) => set({ base_amount: x })} />
        <Box sx={{ mt: 0.5 }}><Seg value={hourly ? "hourly" : "monthly"} disabled={locked} options={[["monthly", "mėn."], ["hourly", "val."]]}
          onChange={(x) => set({ pay_form: x, base_amount: "" })} /></Box>
        {warn && <Tooltip arrow title={<Typography sx={{ fontSize: 12.5 }}>Pasiūlyta pagal Sodrą: {warn}. Įveskite algą iš darbo sutarties.</Typography>}>
          <Typography sx={{ ...small, color: "warning.dark", cursor: "help", display: "inline-block" }}>⚠ Pagal Sodrą – patikrinkite</Typography>
        </Tooltip>}
      </TableCell>
      <TableCell>
        <Box sx={{ display: "flex", gap: 0.75, alignItems: "center" }}>
          <Num value={p.weekly_hours} width={60} disabled={locked || (p.work_time_mode !== "02" && isMonthly(p.day_rules))}
            error={!(Number(p.weekly_hours) > 0)} onSave={(x) => set({ weekly_hours: x })} />
          <Typography sx={{ fontSize: 11.5, color: "text.secondary", whiteSpace: "nowrap" }}>val./sav.</Typography>
        </Box>
        <Box sx={{ mt: 0.5 }}><Seg value={p.work_time_mode === "02" ? "summed" : "standard"} disabled={locked}
          options={[["standard", "Stand."], ["summed", "Suminė"]]} onChange={(x) => set({ work_time_mode: x === "summed" ? "02" : "01" })} /></Box>
        {p.work_time_mode !== "02" && <Typography sx={{ fontSize: 11, color: "text.secondary", mt: 0.4, whiteSpace: "nowrap" }}>
          {isMonthly(p.day_rules) ? "mėnesio dienomis" : weekShort(weekOf(p))}</Typography>}
        {p.summed_mid_period && (
          <Box sx={{ mt: 0.75 }}>
            <Typography sx={{ fontSize: 11.5, color: summedMiss(p) ? "error.main" : "text.secondary", mb: 0.25 }}>
              Dirbta nuo {String(p.summed_period_start || "").slice(5) || "laikotarpio pradžios"}:</Typography>
            <Num value={p.summed_worked_hours} width={110} disabled={locked} suffix="val." error={summedMiss(p)}
              placeholder={p.summed_norm_hours ? toComma(p.summed_norm_hours) : ""} onSave={(x) => set({ summed_worked_hours: x })} />
            {summedMiss(p) && p.summed_norm_hours && !locked && (
              <Box component="span" onClick={() => set({ summed_worked_hours: p.summed_norm_hours })}
                sx={{ display: "block", fontSize: 11.5, color: "primary.main", cursor: "pointer", mt: 0.25 }}>
                Pagal normą ({toComma(p.summed_norm_hours)} val.)</Box>
            )}
          </Box>
        )}
        {p.work_time_mode === "02" && sumAuto && (
          <Tooltip arrow title={<Typography sx={{ fontSize: 12.5 }}>Parinkta automatiškai: {sumAuto}. Jei darbo sutartyje nustatyta standartinė apskaita – perjunkite.</Typography>}>
            <Typography sx={{ ...small, color: "text.secondary", cursor: "help", display: "inline-block" }}>suminė – auto</Typography>
          </Tooltip>)}
        {p.work_time_mode !== "02" && sumHint && (
          <Tooltip arrow title={<Typography sx={{ fontSize: 12.5 }}>{sumHint}. Jei darbo sutartyje nustatyta suminė apskaita – perjunkite.</Typography>}>
            <Typography sx={{ ...small, color: "warning.dark", cursor: "help", display: "inline-block" }}>⚠ Galbūt suminė?</Typography>
          </Tooltip>)}
        {low && (
          <Tooltip arrow title={<Typography sx={{ fontSize: 12.5 }}>{low.text || "Valandinis atlygis mažesnis už minimalų."}</Typography>}>
            <Typography sx={{ ...small, color: "error.main", cursor: "help", whiteSpace: "nowrap" }}>
              ⚠ {low.maxHours ? `maks. ${low.maxHours} val./mėn.` : "< min. val. atlygis"}
            </Typography>
          </Tooltip>)}
      </TableCell>
      <TableCell>
        {v ? (
          <Box component="button" type="button" onClick={(e) => onVdu(p.id, e.currentTarget)}
            sx={{ all: "unset", cursor: "pointer", display: "block", "&:hover .vdu": { textDecoration: "underline" } }}>
            <Typography className="vdu" sx={{ fontSize: 13, fontWeight: 600, whiteSpace: "nowrap" }}>
              {v.effective ? `${toComma(v.effective)} ${vduUnit(v)}` : "–"}</Typography>
            {v.check
              ? <Typography sx={{ ...small, color: "warning.dark", whiteSpace: "nowrap" }}>⚠ {v.check_count ? `${v.check_count} mėn.` : ""} patikrinti</Typography>
              : <Typography sx={{ ...small, color: "#067647", whiteSpace: "nowrap" }}>✓ tinka</Typography>}
          </Box>
        ) : <Tooltip arrow title={<Typography sx={{ fontSize: 12.5 }}>VDU nereikia – darbuotojas pradeda dirbti jau DokSkene arba Sodroje nėra šio laikotarpio duomenų.</Typography>}>
          <Typography sx={{ fontSize: 13, color: "text.secondary", cursor: "help" }}>–</Typography></Tooltip>}
      </TableCell>
      <TableCell><Num value={p.vacation_balance} width={84} disabled={locked} suffix="d."
        error={p.vacation_balance === null || p.vacation_balance === ""} onSave={(x) => set({ vacation_balance: x })} />
        {vacTooBig(p) && <Tip title={<Typography sx={{ fontSize: 12.5 }}>{VAC_BIG_TIP}</Typography>}>
          <Typography sx={{ ...small, color: "#B54708", cursor: "help" }}>⚠ per didelis?</Typography></Tip>}
        {vacAuto && !p.vacation_edited && (
          <Tip title={<Typography sx={{ fontSize: 12.5 }}>{vacAuto}</Typography>}>
            <Typography sx={{ ...small, color: "text.secondary", cursor: "help", display: "inline-block" }}>auto</Typography>
          </Tip>)}</TableCell>
      {showUnpaid && <TableCell>
        {showGpm && <Typography sx={{ ...small, mt: 0, color: "text.secondary", mb: 0.25 }}>Neišmokėta į rankas</Typography>}
        <Num value={p.unpaid_amount === null || p.unpaid_amount === undefined ? "" : String(p.unpaid_amount)} width={100} align="right"
          suffix="€" disabled={locked} placeholder="0" onSave={(x) => set({ unpaid_amount: x === "" ? "0" : x })} />
        {unpaidEst && !p.unpaid_edited && <Tooltip arrow title={<Typography sx={{ fontSize: 12.5 }}>Apytiksliai – paskutinio mėnesio Sodros pajamų dar nėra. Patikrinkite pagal ankstesnės programos žiniaraštį.</Typography>}>
          <Typography sx={{ ...small, color: "warning.dark", cursor: "help" }}>~ apytiksliai</Typography></Tooltip>}
        {p.unpaid_edited && unpaidCalcVal !== undefined && Math.abs(Number(unpaidCalcVal) - Number(p.unpaid_amount || 0)) >= 0.01 && (
          <Tooltip arrow title={<Typography sx={{ fontSize: 12.5 }}>Įrašyta ranka. Pagal Sodros ir VMI ataskaitas apskaičiavome {money(unpaidCalcVal)} –
            tiek DU į rankas perėjimo dieną dar nebuvo išmokėta. Jei jau išmokėjote – palikite 0.</Typography>}>
            <Typography sx={{ ...small, color: "text.secondary", cursor: "help" }}>apskaičiuota {money(unpaidCalcVal)}</Typography></Tooltip>)}
        {showGpm && <Box sx={{ mt: 1.5, pt: 1, borderTop: "1px dashed", borderColor: "divider" }}><Typography sx={{ ...small, color: "text.secondary", mb: 0.25 }}>GPM nuo sausio</Typography>{gpmField}</Box>}
      </TableCell>}
      {showGpm && !showUnpaid && <TableCell>{gpmField}</TableCell>}
      <TableCell>
        <Chip size="small" onClick={() => onOpen(p.id)} sx={{ cursor: "pointer", fontWeight: 600 }}
          label={miss ? `Įvesti ${miss}` : check ? "Patikrinti" : "✓ Paruošta"}
          color={miss ? "error" : check ? "warning" : "success"} variant={miss ? "filled" : "outlined"} />
        <Box onClick={() => onOpen(p.id)} sx={{ fontSize: 12, color: "primary.main", fontWeight: 600, cursor: "pointer", mt: 0.75, whiteSpace: "nowrap" }}>Visi duomenys →</Box>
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

// „Ką reikia padaryti“ - visas perėjimo darbas vienoje vietoje: ką įvesti, ką patikrinti, kas nebūtina
function Checklist({ data, locked, busy, onAction, onFilter, onUnpaid, onGone, onSickPay, onGpm, active, goneWorking }) {
  const c = unpaidCalc(data);
  const g = data.summary?.choices?.garnish || {};
  const chk = data.summary?.choices?.checked || {};
  const last = dayjs(data.du_start).subtract(1, "month").format("YYYY-MM");
  const scrollQ = () => document.getElementById("perejimas-klausimai")?.scrollIntoView({ behavior: "smooth", block: "center" });
  const mark = (key) => onAction({ action: "set_checked", key, value: true });
  const n = (f) => active.filter(f).length;
  const lpkN = n((p) => !p.lpk_code);
  const sumAny = active.some((p) => p.summed_mid_period);
  const sumN = n(summedMiss);
  const otherN = n((p) => rowMissing(p) - (!p.lpk_code ? 1 : 0) - (summedMiss(p) ? 1 : 0) > 0);
  const salN = n((p) => salaryWarn(p, data));
  const vduN = n(vduCheck);
  const vacN = n((p) => data.summary?.vacation_auto?.[p.person_code] && !p.vacation_edited);
  const moved = data.summary?.choices?.start_moved;
  const dayBefore = (iso) => dayjs(iso).subtract(1, "day").format("YYYY-MM-DD");
  const vacBigN = n(vacTooBig);
  const ibanN = n((p) => !p.iban);
  const sp = sickItems(data);
  const spManual = data.summary?.choices?.sick_pay || {};
  const spOpen = sp.filter((it) => !(it.ym in spManual) && it.how !== "single").length;
  const total = data.people.filter((p) => p.include).reduce((a, p) => a + Number(p.unpaid_amount || 0), 0);
  const gc = data.summary?.gpm_check || {};
  const lastN = Object.keys(data.summary?.last_month || {}).length;
  const recheck = data.summary?.recheck || [];
  const vduHourN = n((p) => vduCheck(p) && (p.pay_form === "hourly" || p.work_time_mode === "02"));
  const req = [
    c.lag_ambiguous && { done: c.lag_choice != null, title: `Kada mokate ${monGen(last)} DU`, sub: "klausimas viršuje", go: scrollQ },
    c.advance_q && { done: c.advance_q.answer != null, title: "Avansas", sub: "klausimas viršuje", go: scrollQ },
    active.length > 0 && { done: g.answer != null, title: "Išskaitos (antstoliai, alimentai)", sub: "klausimas viršuje", go: scrollQ },
    { done: !lpkN, title: lpkN ? `Profesija – ${lpkN} darb.` : "Profesijos", sub: "Sodra nurodo tik grupę", go: () => onFilter("lpk") },
    sumAny && { done: !sumN, title: sumN ? `Suminė: dirbtos valandos – ${sumN}` : "Suminės valandos",
      sub: "nuo laikotarpio pradžios", go: () => onFilter("summed"),
      act: sumN && !locked ? ["Pagal normą", () => onAction({ action: "bulk", op: "summed_norm" })] : null },
    otherN > 0 && { done: false, title: `Kiti būtini laukai – ${otherN} darb.`, sub: "pažymėti raudonai", go: () => onFilter("need") },
  ].filter(Boolean);
  // sutikrinti su ankstesne programa - privaloma (be to patvirtinti negalima)
  const verify = [
    gc.needed && { done: !!gc.auto_ok || !!chk.gpm || (locked && !reviewHas(data, "gpm_check")), title: gc.auto_ok ? "GPM nuo sausio – sutampa" : `GPM nuo sausio – ${gc.people.length} gyv. (ir išėję)`,
      sub: recheck.includes("gpm") && !chk.gpm ? "duomenys pasikeitė – sutikrinkite dar kartą" : `išmokos ${gc.from} – ${gc.to} · GPM312`, go: onGpm },
    lastN > 0 && { done: !!chk.unpaid || (locked && !reviewHas(data, "last_check")), title: `${cap(monGen(last))} DU – ${lastN} darb.`, sub: recheck.includes("unpaid") && !chk.unpaid ? "duomenys pasikeitė – sutikrinkite dar kartą" : "bruto, GPM, į rankas pagal žiniaraštį", go: onUnpaid },
    vduHourN > 0 && { done: false, title: `VDU valandos – ${vduHourN} darb.`, sub: "valandinis / suminė: įrašykite dirbtas valandas arba pažymėkite „tinka“", go: () => onFilter("vdu") },
  ].filter(Boolean);
  const check = [
    salN > 0 && { done: !!chk.salary, title: `Algos – ${salN} paimtos iš Sodros`, sub: "sutikrinkite su darbo sutartimi",
      go: () => onFilter("salary"), act: !chk.salary && !locked ? ["Patikrinau", () => mark("salary")] : null },
    { done: !vduN, title: vduN ? `VDU – ${vduN} darb.` : "VDU", sub: "svarbu, jei artimiausiu metu atostogaus ar išeis",
      go: () => onFilter("vdu"),
      act: vduN && !locked ? ["Visi tinka", () => window.confirm(`Pažymėti, kad VDU tinka visiems (${vduN})?`) && onAction({ action: "bulk", op: "vdu_ok" })] : null },
    !lastN && (total > 0 || unpaidMismatch(data)) && { done: !!chk.unpaid, title: `Neišmokėta – ${money(total)}`,
      sub: "palyginkite su ankstesnės programos žiniaraščiu", go: onUnpaid,
      act: !chk.unpaid && !locked ? ["Patikrinau", () => mark("unpaid")] : null },
    vacBigN > 0 && { done: false, title: `Atostogų likutis per didelis – ${vacBigN} darb.`,
      sub: "daugiau nei 4 metų atostogos – patikrinkite", go: () => onFilter("all") },
    moved && !chk.vacation ? { done: false, title: "Atostogų likučiai – pradžia pakeista",
      sub: `buvo įvesti ${dayBefore(moved.from)} – patikrinkite ${dayBefore(moved.to)} dienai`,
      go: () => onFilter("all"), act: !locked ? ["Patikrinau", () => mark("vacation")] : null }
      : vacN > 0 && { done: !!chk.vacation, title: `Atostogų likučiai – ${vacN} apskaičiuoti`, sub: "palyginkite su ankstesne programa",
      go: () => onFilter("all"), act: !chk.vacation && !locked ? ["Patikrinau", () => mark("vacation")] : null },
    sp.length > 0 && { done: !spOpen || !!chk.sickpay, title: spOpen ? `Paskirstyti permokas darbuotojams – ${spOpen} mėn.` : "Permokos paskirstytos",
      sub: "GPM313 išmokėta daugiau nei Sodroje – kam (dėl GPM312)", go: onSickPay,
      act: spOpen && !chk.sickpay && !locked ? ["Palikti", () => mark("sickpay")] : null },
    goneWorking.length > 0 && { done: !!chk.gone, title: `Nedirbantys – ${goneWorking.length} pagal Sodrą dar dirba`,
      sub: "jiems nebus DAS ir SDUP", go: onGone, act: !chk.gone && !locked ? ["Patikrinau", () => mark("gone")] : null },
  ].filter(Boolean);
  const opt = [active.length > 0 && { done: !ibanN, title: ibanN ? `IBAN – ${ibanN} trūksta` : "IBAN", sub: "be jų nebus SEPA mokėjimų failo",
    go: () => onFilter("iban") }].filter(Boolean);
  const all = [...req, ...verify, ...check, ...opt];
  const done = all.filter((x) => x.done).length;
  const COL = { req: ["#B42318", "#FEF3F2", "#D92D20"], verify: ["#B42318", "#FEF3F2", "#D92D20"], check: ["#B54708", "#FFFAEB", "#DC6803"], opt: ["#475467", "#F9FAFB", "#98A2B3"] };
  const group = (key, label, items) => items.length > 0 && (
    <Box sx={{ display: "flex", flexDirection: "column", gap: 0.6 }}>
      <Typography sx={{ fontSize: 11, fontWeight: 700, color: COL[key][0], letterSpacing: ".05em" }}>{label}</Typography>
      {items.map((x) => x.done ? (
        // atlikta - galima atidaryti dar kartą ir pakeisti
        <Box key={x.title} component={x.go ? "button" : "div"} type={x.go ? "button" : undefined} onClick={x.go}
          sx={{ all: "unset", display: "flex", gap: 1, px: 1.25, py: 0.6, borderRadius: 2, color: "text.secondary",
            cursor: x.go ? "pointer" : "default", "&:hover": x.go ? { bgcolor: "#F9FAFB", "& .k": { visibility: "visible" } } : {} }}>
          <Box component="span" sx={{ color: "#079455", fontWeight: 700 }}>✓</Box>
          <Typography component="span" sx={{ fontSize: 13, flex: 1 }}>{x.title}</Typography>
          {x.go && <Typography className="k" component="span" sx={{ fontSize: 12, color: "primary.main", fontWeight: 600, visibility: "hidden" }}>keisti</Typography>}
        </Box>
      ) : (
        <Box key={x.title} sx={{ display: "flex", gap: 1, alignItems: "flex-start", px: 1.25, py: 0.9, borderRadius: 2, bgcolor: COL[key][1] }}>
          <Box component="span" sx={{ color: COL[key][2], fontWeight: 700, lineHeight: 1.4 }}>○</Box>
          <Box component="button" type="button" onClick={x.go} sx={{ all: "unset", cursor: "pointer", flex: 1, minWidth: 0,
            "&:hover .t": { textDecoration: "underline" } }}>
            <Typography className="t" sx={{ fontSize: 13, fontWeight: 700, color: "#101828" }}>{x.title}</Typography>
            <Typography sx={{ fontSize: 12, color: "#475467" }}>{x.sub}</Typography>
          </Box>
          {x.act && <Button size="small" disabled={busy} onClick={x.act[1]}
            sx={{ textTransform: "none", fontSize: 12, minWidth: 0, px: 1, py: 0.25, whiteSpace: "nowrap" }}>{x.act[0]}</Button>}
        </Box>
      ))}
    </Box>
  );
  return (
    <Paper sx={{ ...surfaceSx, p: 2, display: "flex", flexDirection: "column", gap: 1.75 }}>
      <Box>
        <Typography sx={{ fontSize: 15, fontWeight: 700 }}>Ką reikia padaryti</Typography>
        <Box sx={{ display: "flex", alignItems: "center", gap: 1.25, mt: 1 }}>
          <LinearProgress variant="determinate" value={all.length ? (done / all.length) * 100 : 100}
            sx={{ flex: 1, height: 8, borderRadius: 99, bgcolor: "#F2F4F7" }} />
          <Typography sx={{ fontSize: 12.5, fontWeight: 600, color: "#344054", whiteSpace: "nowrap" }}>{done} iš {all.length}</Typography>
        </Box>
      </Box>
      {group("req", "ĮVESKITE – PRIVALOMA", req)}
      {group("verify", "SUTIKRINKITE SU ANKSTESNE PROGRAMA", verify)}
      {group("check", "PATIKRINKITE", check)}
      {group("opt", "NEBŪTINA", opt)}
      <Box sx={{ borderTop: "1px solid #EAECF0", pt: 1.25 }}>
        <Typography sx={{ fontSize: 11, fontWeight: 700, color: "#067647", letterSpacing: ".05em", mb: 0.5 }}>UŽPILDĖME PATYS</Typography>
        <Typography sx={{ fontSize: 12.5, color: "#475467", lineHeight: 1.6 }}>
          Vardai, asmens kodai, darbo pradžia · NPD ir pensijų kaupimas · atlyginimų istorija · ligos (S15) · išėję darbuotojai</Typography>
      </Box>
    </Paper>
  );
}

const FILTERS = { need: "Reikia įvesti", check: "Patikrinti", ok: "Paruošta", lpk: "be profesijos", summed: "be suminės valandų",
  salary: "algos iš Sodros", vdu: "patikrinti VDU", iban: "be IBAN" };

function PeopleStep({ data, locked, busy, onPerson, onAction, onExcel, onReports }) {
  const fileRef = useRef(null);
  const [unpaidOpen, setUnpaidOpen] = useState(false);
  const [sickOpen, setSickOpen] = useState(false);
  const [gpmOpen, setGpmOpen] = useState(false);
  const [adding, setAdding] = useState(false);
  const [kids, setKids] = useState(null);
  const [askGone, setAskGone] = useState(null);
  const [vduAt, setVduAt] = useState(null);
  const dataRef = useRef(data);
  dataRef.current = data;
  const onGone = useCallback((p) => {
    const signs = workingSigns(p, dataRef.current);
    if (signs) setAskGone({ p, signs, onYes: () => onPerson(p.id, { employed: false }) });
    else onPerson(p.id, { employed: false });
  }, [onPerson]);
  const onVdu = useCallback((id, el) => setVduAt({ id, el }), []);
  const [openId, setOpenId] = useState(null);
  const [showGone, setShowGone] = useState(false);
  const [q, setQ] = useState("");
  const [filter, setFilter] = useState("all");
  const [page, setPage] = useState(0);
  const [perPage, setPerPage] = useState(25);
  const active = data.people.filter((p) => p.include && p.employed);
  const isNeed = (p) => rowMissing(p) > 0;
  const isCheck = (p) => !isNeed(p) && rowCheck(p, data);
  const PRED = { all: () => true, need: isNeed, check: isCheck, ok: (p) => !isNeed(p) && !isCheck(p), lpk: (p) => !p.lpk_code,
    summed: summedMiss, salary: (p) => !!salaryWarn(p, data), vdu: vduCheck, iban: (p) => !p.iban };
  const cnt = { need: active.filter(isNeed).length, check: active.filter(isCheck).length };
  cnt.ok = active.length - cnt.need - cnt.check;
  const qq = q.trim().toLowerCase();
  const shown = active.filter((p) => (PRED[filter] || PRED.all)(p)
    && (!qq || `${p.first_name} ${p.last_name} ${p.person_code} ${p.lpk_name || ""}`.toLowerCase().includes(qq)));
  const pageRows = shown.slice(page * perPage, page * perPage + perPage);   // didelėms įmonėms - ne visi iš karto (greičiau)
  const gone = data.people.filter((p) => !p.include || !p.employed);
  const owners = data.summary?.owners || {};
  const goneWorking = gone.filter((p) => !owners[p.person_code] && workingSigns(p, data));
  const openP = data.people.find((p) => p.id === openId) || null;
  const vduP = vduAt ? data.people.find((p) => p.id === vduAt.id) : null;
  const calcPeople = unpaidCalc(data).people || {};
  const showUnpaid = false;           // neišmokėta ir GPM - „Ką reikia padaryti“ languose (ne pagrindinėje lentelėje)
  const vduN = active.filter(vduCheck).length;
  const sumN = active.filter(summedMiss).length;
  const pickFilter = (f) => {
    setFilter(f); setPage(0);
    document.getElementById("perejimas-lentele")?.scrollIntoView({ behavior: "smooth", block: "start" });
  };
  // ta pati LPK grupė: dalis jau su profesija - pasiūlome ją kitiems be profesijos
  const groupHints = (() => {
    const by = {};
    active.forEach((p) => {
      if (!p.lpk4) return;
      const g = by[p.lpk4] || (by[p.lpk4] = { missing: 0, codes: {}, name: {} });
      if (!p.lpk_code) g.missing += 1;
      else { g.codes[p.lpk_code] = (g.codes[p.lpk_code] || 0) + 1; g.name[p.lpk_code] = p.lpk_name || p.position_name || p.lpk_code; }
    });
    return Object.entries(by).filter(([, g]) => g.missing > 0 && Object.keys(g.codes).length).map(([lpk4, g]) => {
      const code = Object.entries(g.codes).sort((a, b) => b[1] - a[1])[0][0];
      return { lpk4, code, name: g.name[code], n: g.missing };
    });
  })();
  // įkeltos Sodros ataskaitos -> trumpas šablonas (tik ko ataskaitose nėra), be jų - pilnas
  const hasReports = (data.summary?.files || []).some((f) => ["S29", "S50", "SAM"].includes(String(f.form || "").replace(/-/g, "")));
  const download = async (kind) => {
    const blob = await payrollApi.migrationExcel(kind);
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url; a.download = kind === "full" || !hasReports ? "darbuotojai_perejimas.xlsx" : "perejimas_patikslinimai.xlsx";
    a.click(); URL.revokeObjectURL(url);
  };
  const nextOf = (id) => {
    const i = active.findIndex((p) => p.id === id);
    const rest = [...active.slice(i + 1), ...active.slice(0, i)];
    return (rest.find((p) => rowMissing(p) > 0) || rest[0] || null);
  };
  const head = (label, help, w) => <TableCell sx={{ fontSize: 12, fontWeight: 600, color: "text.secondary", bgcolor: "#F9FAFB", width: w }}>
    <HeadHelp label={label} help={help} /></TableCell>;
  const gpmCalcAll = data.summary?.gpm_ytd_calc || {};
  const showGpm = false;
  const cols = 8 + (showUnpaid || showGpm ? 1 : 0);
  const chip = (key, label, n, c) => {
    const on = filter === key;
    return <Chip key={key} size="small" clickable label={`${label} · ${n}`} onClick={() => pickFilter(on && key !== "all" ? "all" : key)}
      sx={{ fontWeight: 600, fontSize: 12.5, borderRadius: 99, bgcolor: on ? c[0] : c[1], color: on ? "#fff" : c[0],
        border: "1px solid", borderColor: on ? c[0] : c[2], "&:hover": { bgcolor: on ? c[0] : c[2] } }} />;
  };
  return (
    <Box>
      <Box sx={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 2, flexWrap: "wrap", mb: 1.5 }}>
        <Box>
          <Typography sx={{ fontSize: 17, fontWeight: 800 }}>Darbuotojai</Typography>
          <Typography sx={{ fontSize: 13, color: "text.secondary", mt: 0.25 }}>
            Užpildėme, ką radome Sodros ir VMI ataskaitose. Dešinėje – ką dar reikia įvesti ir ką patikrinti.
          </Typography>
        </Box>
        {!locked && (
          <Box sx={{ display: "flex", gap: 1, flexWrap: "wrap" }}>
            <Button size="small" variant="outlined" startIcon={<AddIcon />} onClick={() => setAdding(true)} sx={{ textTransform: "none" }}>Naujas darbuotojas</Button>
            {hasReports ? (<>
              <Tooltip arrow title={<Typography sx={{ fontSize: 12.5 }}>Trumpas Excel – tik tai, ko Sodros ir VMI ataskaitose nėra arba kas
                apskaičiuota apytiksliai: alga, atostogų likutis, neišmokėta, VDU, GPM nuo sausio. Užpildykite iš senos programos ir įkelkite atgal.</Typography>}>
                <Button size="small" startIcon={<DownloadIcon />} onClick={() => download("short")} sx={{ textTransform: "none" }}>Excel patikslinimams</Button>
              </Tooltip>
              <Tooltip arrow title={<Typography sx={{ fontSize: 12.5 }}>Pilnas šablonas – visi darbuotojų laukai (profesija, darbo laikas, suminė, vaikai ir kt.).</Typography>}>
                <Button size="small" onClick={() => download("full")} sx={{ textTransform: "none", minWidth: 0, color: "text.secondary" }}>pilnas</Button>
              </Tooltip>
            </>) : (
              <Tooltip arrow title={<Typography sx={{ fontSize: 12.5 }}>Visi laukai vienoje lentelėje: būtini – kairėje, nebūtini – dešinėje. Užpildykite ir įkelkite atgal.</Typography>}>
                <Button size="small" startIcon={<DownloadIcon />} onClick={() => download("full")} sx={{ textTransform: "none" }}>Excel šablonas</Button>
              </Tooltip>)}
            <Button size="small" startIcon={<UploadFileIcon />} disabled={busy} onClick={() => fileRef.current?.click()} sx={{ textTransform: "none" }}>Įkelti Excel</Button>
            <input ref={fileRef} hidden type="file" accept=".xlsx" onChange={(e) => { onExcel(e.target.files?.[0]); e.target.value = ""; }} />
          </Box>
        )}
      </Box>

      <Box sx={{ display: "flex", flexWrap: "wrap", gap: 2, alignItems: "flex-start" }}>
      <Box sx={{ flex: "999 1 760px", minWidth: 0 }}>
      <QuestionsBox data={data} locked={locked} busy={busy} onAction={onAction} />
      <UnpaidBanner data={data} locked={locked} onOpen={() => setUnpaidOpen(true)} />

      {!active.length && !gone.length ? (
        <Alert severity="info">Darbuotojų dar nėra – įkelkite ataskaitas, Excel šabloną arba pridėkite rankiniu būdu.</Alert>
      ) : (
        <TableContainer id="perejimas-lentele" component={Paper} sx={{ ...surfaceSx }}>
          <Box sx={{ display: "flex", alignItems: "center", gap: 1, flexWrap: "wrap", px: 1.5, py: 1.25, borderBottom: "1px solid", borderColor: "divider" }}>
            {chip("all", "Visi", active.length, ["#101828", "#F2F4F7", "#E4E7EC"])}
            {cnt.need > 0 && chip("need", "Reikia įvesti", cnt.need, ["#B42318", "#FEF3F2", "#FECDCA"])}
            {cnt.check > 0 && chip("check", "Patikrinti", cnt.check, ["#B54708", "#FFFAEB", "#FEDF89"])}
            {chip("ok", "Paruošta", cnt.ok, ["#067647", "#ECFDF3", "#ABEFC6"])}
            {!["all", "need", "check", "ok"].includes(filter) && (
              <Chip size="small" label={`Rodoma: ${FILTERS[filter]}`} onDelete={() => pickFilter("all")} color="primary" sx={{ fontWeight: 600 }} />)}
            {active.length > 10 && <TextField size="small" placeholder="Ieškoti: vardas, profesija" value={q}
              onChange={(e) => { setQ(e.target.value); setPage(0); }} sx={{ width: 220, "& input": { fontSize: 13, py: 0.75 } }} />}
            <Box sx={{ flex: 1 }} />
            {!locked && vduN > 0 && <Button size="small" variant="outlined" disabled={busy} sx={{ textTransform: "none" }}
              onClick={() => window.confirm(`Pažymėti, kad VDU tinka visiems (${vduN})?`) && onAction({ action: "bulk", op: "vdu_ok" })}>✓ Visi VDU tinka</Button>}
            {!locked && sumN > 0 && <Button size="small" variant="outlined" disabled={busy} sx={{ textTransform: "none" }}
              onClick={() => onAction({ action: "bulk", op: "summed_norm" })}>Suminė – visiems pagal normą</Button>}
          </Box>
          <Table size="small" sx={{ minWidth: 960, "& td": { verticalAlign: "top", py: 1.25, px: 1 }, "& th": { px: 1 },
            "& td:first-of-type": { minWidth: 170 }, "& td:nth-of-type(2)": { minWidth: 170 } }}>
            <TableHead><TableRow>
              {head("Darbuotojas", "IBAN – darbuotojo sąskaita atlyginimui. Sodros ir VMI ataskaitose jos nėra – reikalinga SEPA mokėjimų failui (nebūtina).", 200)}
              {head("Profesija", HELP.profession)}{head("Atlyginimas", HELP.salary, 140)}
              {head("Darbo laikas", HELP.regime, 140)}
              {head("VDU", "Vidutinis darbo užmokestis – atostoginiams, ligos išmokai, išeitinei pirmus mėnesius DokSkene. Apskaičiavome iš Sodros duomenų – paspaudę matysite kiekvieną mėnesį.", 105)}
              {head("Atostogų likutis", HELP.vacation, 95)}
              {showUnpaid && head(showGpm ? "Neišmokėta / GPM" : "Neišmokėta", "Kiek DU į rankas perėjimo dieną darbuotojui dar neišmokėta – DokSkenas sukurs išmokėjimą."
                + (showGpm ? " Po juo – GPM nuo sausio: išskaičiuotas GPM už šių metų mėnesius (metinei GPM312)." : ""), 115)}
              {showGpm && !showUnpaid && head("GPM nuo sausio", "Išskaičiuotas GPM už šių metų mėnesius iki perėjimo – reikia metinei GPM312. Apskaičiuojame iš GPM313; tikslią sumą galite įrašyti iš ankstesnės programos.", 110)}
              {head("Būsena", null, 110)}<TableCell sx={{ width: 36, bgcolor: "#F9FAFB" }} />
            </TableRow></TableHead>
            <TableBody>
              {!active.length && <TableRow><TableCell colSpan={cols}><Typography sx={{ fontSize: 13, color: "text.secondary" }}>Dirbančių darbuotojų nėra.</Typography></TableCell></TableRow>}
              {active.length > 0 && !shown.length && <TableRow><TableCell colSpan={cols}><Typography sx={{ fontSize: 13, color: "text.secondary" }}>
                {filter !== "all" ? "✓ Tokių darbuotojų nebėra." : "Nieko nerasta."}</Typography></TableCell></TableRow>}
              {pageRows.map((p) => (
                <PersonRow key={p.id} p={p} locked={locked} onPerson={onPerson} onAction={onAction} onOpen={setOpenId}
                  warn={salaryWarn(p, data)} mva={data.summary?.mva} sumAuto={data.summary?.summed_auto?.[p.person_code]}
                  sumHint={data.summary?.summed_hint?.[p.person_code]} vacAuto={data.summary?.vacation_auto?.[p.person_code]}
                  onGone={onGone} onVdu={onVdu} showUnpaid={showUnpaid} unpaidEst={!!calcPeople[p.person_code]?.estimated}
                  unpaidCalcVal={calcPeople[p.person_code]?.unpaid}
                  showGpm={showGpm} gpmCalc={gpmCalcAll[p.person_code]} gpmFrom312={!!data.summary?.gpm312_check?.use}
                  gpmUntil={data.summary?.gpm313_until} gpmMissing={data.summary?.gpm313_missing} />
              ))}
            </TableBody>
          </Table>
          {!locked && groupHints.map((g) => (
            <Box key={g.lpk4} sx={{ display: "flex", alignItems: "center", gap: 1, flexWrap: "wrap", px: 1.5, py: 1, bgcolor: "#FFFAEB", borderTop: "1px solid #FEDF89" }}>
              <Typography sx={{ fontSize: 13, color: "#344054" }}>Grupė {g.lpk4} – {g.n} darb. be profesijos.</Typography>
              <Button size="small" variant="outlined" disabled={busy} sx={{ textTransform: "none", bgcolor: "#fff" }}
                onClick={() => onAction({ action: "bulk", op: "lpk_group", lpk4: g.lpk4, lpk_code: g.code })}>Visiems – „{g.name}“</Button>
            </Box>
          ))}
          {shown.length > 25 && (
            <TablePagination component="div" count={shown.length} page={Math.min(page, Math.max(0, Math.ceil(shown.length / perPage) - 1))}
              onPageChange={(_, v) => setPage(v)} rowsPerPage={perPage} rowsPerPageOptions={[25, 50, 100]}
              onRowsPerPageChange={(e) => { setPerPage(Number(e.target.value)); setPage(0); }}
              labelRowsPerPage="Eilučių:" labelDisplayedRows={({ from, to, count }) => `${from}–${to} iš ${count}`}
              SelectProps={{ MenuProps: { disableScrollLock: true } }} />
          )}
        </TableContainer>
      )}

      {active.length > 0 && (
        <Box sx={{ display: "flex", alignItems: "center", gap: 1, mt: 1 }}>
          <Typography sx={{ fontSize: 12.5, color: "text.secondary" }}>
            Neišmokėta perėjimo dienai: <b>{money(data.people.filter((p) => p.include).reduce((a, p) => a + Number(p.unpaid_amount || 0), 0))}</b>
          </Typography>
          <Button size="small" onClick={() => setUnpaidOpen(true)} sx={{ textTransform: "none", fontSize: 12.5, minWidth: 0 }}>
            {locked ? "peržiūrėti" : "peržiūrėti / keisti avansus"}</Button>
        </Box>
      )}
      <UnpaidDialog open={unpaidOpen} data={data} locked={locked && !reviewHas(data, "last_check")} busy={busy} onClose={() => setUnpaidOpen(false)} onAction={onAction} />
      <SickPayDialog open={sickOpen} data={data} locked={locked && !reviewHas(data, "sick_pay")} busy={busy} onClose={() => setSickOpen(false)} onAction={onAction} />

      {gone.length > 0 && (
        <Paper id="perejimas-nedirba" sx={{ ...surfaceSx, mt: 1.5 }}>
          <Box onClick={() => setShowGone((v) => !v)} sx={{ px: 2, py: 1.25, display: "flex", alignItems: "center", gap: 1, cursor: "pointer" }}>
            {showGone ? <ExpandLessIcon fontSize="small" /> : <ExpandMoreIcon fontSize="small" />}
            <Typography sx={{ fontSize: 13.5 }}><b>{gone.some((p) => owners[p.person_code]) ? "Nebedirba / ne pagal darbo sutartį" : "Nebedirba"} ({gone.length})</b> – perkeliami tik metinei GPM312, nieko pildyti nereikia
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
                    Išėjo po DU pradžios – galutinis atsiskaitymas ankstesnėje programoje: įtrauksime į {p.end_date.slice(0, 7)} GPM313 ir GPM312</Box>}
                  {owners[p.person_code] && <Box component="span" sx={{ display: "block", fontSize: 11.5, color: "text.secondary", mt: 0.25 }}>
                    {owners[p.person_code].role} – dirba ne pagal darbo sutartį: DU, DAS, pareigybių grupių ir SDUP nereikia</Box>}</Typography>
                {goneWorking.includes(p) && <Typography sx={{ fontSize: 11.5, color: "warning.dark", maxWidth: 260 }}>
                  Pagal ataskaitas dar dirba – nebus DAS, pareigybių grupėse ir SDUP</Typography>}
                {!locked && <Button size="small" variant={goneWorking.includes(p) ? "outlined" : "text"}
                  onClick={() => onPerson(p.id, { employed: true, include: true })} sx={{ textTransform: "none" }}>Dirba</Button>}
              </Box>
            ))}
          </Collapse>
        </Paper>
      )}
      </Box>

      {(active.length > 0 || gone.length > 0) && (
        <Box sx={{ flex: "1 1 280px", maxWidth: { xs: "100%", lg: 340 }, minWidth: 0 }}>
          <Checklist data={data} locked={locked} busy={busy} onAction={onAction} active={active} goneWorking={goneWorking}
            onFilter={pickFilter} onUnpaid={() => setUnpaidOpen(true)} onSickPay={() => setSickOpen(true)} onGpm={() => setGpmOpen(true)}
            onGone={() => { setShowGone(true); setTimeout(() => document.getElementById("perejimas-nedirba")?.scrollIntoView({ behavior: "smooth", block: "center" }), 50); }} />
        </Box>
      )}
      </Box>

      <Popover open={!!vduP} anchorEl={vduAt?.el} onClose={() => setVduAt(null)} disableScrollLock
        anchorOrigin={{ vertical: "bottom", horizontal: "left" }} transformOrigin={{ vertical: "top", horizontal: "left" }}
        PaperProps={{ sx: { p: 2, width: 540, maxWidth: "95vw", borderRadius: 2.5 } }}>
        {vduP && <>
          <Box sx={{ display: "flex", alignItems: "center", gap: 0.75 }}>
            <Typography sx={{ fontSize: 14.5, fontWeight: 700 }}>VDU – {vduP.first_name} {vduP.last_name}</Typography>
            <Tooltip arrow title={<Typography sx={{ fontSize: 12.5, lineHeight: 1.5 }}>{VDU_HELP.title}</Typography>}>
              <HelpOutlineIcon sx={{ fontSize: 17, color: "text.secondary", cursor: "help" }} /></Tooltip>
          </Box>
          <Typography sx={{ fontSize: 12.5, color: "text.secondary", mt: 0.25, mb: 1 }}>
            Pažymėtus mėnesius palyginkite su ankstesnės programos VDU pažyma.</Typography>
          <VduBlock p={vduP} locked={locked} set={(patch) => onPerson(vduP.id, patch)} />
        </>}
      </Popover>
      <StillWorkingDialog ask={askGone} onClose={() => setAskGone(null)} />
      <GpmCheckDialog open={gpmOpen} data={data} locked={locked && !reviewHas(data, "gpm_check")} busy={busy} onReports={onReports} onSick={() => setSickOpen(true)} onClose={() => setGpmOpen(false)} onAction={onAction} />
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
        <Box sx={{ maxWidth: 820, mx: "auto", textAlign: "left" }}><DuCanStrip done /></Box>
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
  // „Kas perkelta“: kas tikslu iš ataskaitų, ką sutikrinote patys, kas apytiksliai
  const chk = s.choices?.checked || {};
  const gc = s.gpm_check || {};
  const lastN = Object.keys(s.last_month || {}).length;
  const vduBad = active.filter(vduCheck).length;
  const kp = { exact: [], you: [], approx: [] };
  kp.exact.push("Darbuotojai ir sutartys (Sodra)", "Pajamos pagal mėnesius (Sodra)");
  if (gc.needed) (gc.auto_ok ? kp.exact : chk.gpm ? kp.you : kp.approx).push(`GPM nuo sausio (${gc.people.length} gyv.)`);
  if (lastN) (chk.unpaid ? kp.you : kp.approx).push(`Paskutinio mėn. DU (${lastN} darb.)`);
  else if (unpaid > 0) (chk.unpaid ? kp.you : kp.approx).push("Neišmokėta perėjimo dienai");
  (vduBad ? kp.approx : kp.exact).push(vduBad ? `VDU – ${vduBad} darb. pagal Sodrą ir kalendorių` : "VDU (3 mėn.)");
  (chk.vacation ? kp.you : kp.approx).push("Atostogų likučiai");
  const KP = [["exact", "Tikslu iš ataskaitų", "#067647", "#ECFDF3"], ["you", "Sutikrinote jūs", "#175CD3", "#EFF8FF"],
    ["approx", "Apytiksliai – patikrinkite", "#B54708", "#FFFAEB"]];
  const keptBox = (
    <Box sx={{ display: "grid", gridTemplateColumns: { xs: "1fr", sm: "repeat(3, 1fr)" }, gap: 1, mb: 2, maxWidth: 820 }}>
      {KP.map(([k, title, fg, bg]) => (
        <Box key={k} sx={{ bgcolor: bg, borderRadius: 2, p: 1.25 }}>
          <Typography sx={{ fontSize: 12, fontWeight: 800, color: fg, mb: 0.5 }}>{title}</Typography>
          {kp[k].length ? kp[k].map((t) => <Typography key={t} sx={{ fontSize: 12.5, lineHeight: 1.6 }}>• {t}</Typography>)
            : <Typography sx={{ fontSize: 12.5, color: "text.secondary" }}>–</Typography>}
        </Box>
      ))}
    </Box>
  );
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
      <Typography sx={{ fontSize: 13.5, fontWeight: 800, mb: 0.75 }}>Kas perkelta</Typography>
      {keptBox}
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
    if (["reopen", "reset", "resume", "gap_resolve", "stale_move"].includes(payload.action)) { setStep(0); setMaxStep(0); }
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
    || (!!unpaidCalc(data).advance_q && unpaidCalc(data).advance_q.answer == null)
    || ((data.people || []).some((p) => p.include && p.employed) && data.summary?.choices?.garnish?.answer == null)
    || (data.summary?.gpm312_check?.status === "mismatch" && data.summary?.choices?.gpm312_use == null));
  const verifyPending = !locked && (((data.summary?.gpm_check?.needed && !data.summary?.gpm_check?.auto_ok)
    && !data.summary?.choices?.checked?.gpm)
    || (Object.keys(data.summary?.last_month || {}).length > 0 && !data.summary?.choices?.checked?.unpaid)
    || data.people.some((p) => p.include && p.employed && vduCheck(p) && (p.pay_form === "hourly" || p.work_time_mode === "02")));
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

      {data.stale && <StaleBox stale={data.stale} busy={busy} onAction={onAction} />}
      {step < 2 && !locked && <DuCanStrip />}
      <Box sx={{ mb: 2 }}>
        <Progress data={data} step={step} maxStep={Math.max(maxStep, data.people?.length ? 1 : 0, locked ? 2 : 0)} onGo={go} />
      </Box>
      <Box>
        <Box sx={{ minWidth: 0 }}>
          <Paper sx={{ ...surfaceSx, p: { xs: 2, md: 3 } }}>
            {step === 0 && <ReportsStep data={data} busy={busy || jobRunning} locked={locked} onUpload={onUpload} onAction={onAction} issues={issues} />}
            {step === 1 && <PeopleStep data={data} busy={busy || jobRunning} locked={locked} onPerson={onPerson} onAction={onAction} onExcel={onExcel} onReports={() => go(0)} />}
            {step === 2 && <ConfirmStep data={data} busy={busy || jobRunning} onAction={onAction} />}
          </Paper>
          {step < 2 && (
            <Box sx={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 1.5, flexWrap: "wrap", mt: 1.5 }}>
              <Typography sx={{ fontSize: 13, color: (step === 1 && (miss.parts.length || lagPending || verifyPending)) || (step === 0 && reportsBlock) ? "error.main" : "text.secondary" }}>
                {step === 0 ? (reportsBlock ? "Įkelkite trūkstamas ataskaitas arba įveskite sumas ranka" : "Trūkstamus duomenis galėsite įvesti kitame žingsnyje")
                  : !miss.active ? "Pridėkite bent vieną dirbantį darbuotoją"
                    : lagPending ? "Atsakykite į klausimus viršuje"
                    : verifyPending ? "Sutikrinkite su ankstesne programa (Ką reikia padaryti)"
                    : miss.parts.length ? `Trūksta: ${miss.parts.map(([n, c]) => `${n} – ${c}`).join(", ")}` : `Visi duomenys užpildyti (${miss.active} dirbantys)`}
              </Typography>
              <Button variant="contained" disableElevation endIcon={<ArrowForwardIcon />}
                disabled={busy || jobRunning || (step === 0 && reportsBlock) || (step === 1 && (!miss.active || miss.parts.length > 0 || lagPending || verifyPending))}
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
