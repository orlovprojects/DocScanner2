// Admin: perėjimų patikrinimas - visi vartotojų perėjimai, automatiniai patikrinimai, „sausas“ perskaičiavimas
// dabartiniu kodu (nieko neišsaugo) ir failų ZIP klaidai atkartoti.
import { Fragment, useEffect, useMemo, useState } from "react";
import {
  Alert, Box, Button, Chip, CircularProgress, Dialog, DialogContent, DialogTitle, FormControlLabel, IconButton,
  InputAdornment, MenuItem, Switch, Table, TableBody, TableCell, TableHead, TableRow, TextField, Tooltip, Typography,
} from "@mui/material";
import SearchIcon from "@mui/icons-material/Search";
import CloseIcon from "@mui/icons-material/Close";
import RefreshIcon from "@mui/icons-material/Refresh";
import KeyboardArrowDownIcon from "@mui/icons-material/KeyboardArrowDown";
import KeyboardArrowUpIcon from "@mui/icons-material/KeyboardArrowUp";
import DownloadOutlinedIcon from "@mui/icons-material/DownloadOutlined";
import VisibilityOutlinedIcon from "@mui/icons-material/VisibilityOutlined";
import ScienceOutlinedIcon from "@mui/icons-material/ScienceOutlined";
import ErrorOutlineIcon from "@mui/icons-material/ErrorOutline";
import WarningAmberOutlinedIcon from "@mui/icons-material/WarningAmberOutlined";
import InfoOutlinedIcon from "@mui/icons-material/InfoOutlined";
import dayjs from "dayjs";
import { api } from "../../api/endpoints";
import { startViewAs } from "../../admin/viewAs";

const BASE = "/admin/du";
const fmt = (d) => (d ? dayjs(d).format("YYYY-MM-DD HH:mm") : "–");
const money = (v) => `${Number(v || 0).toLocaleString("lt-LT", { minimumFractionDigits: 2, maximumFractionDigits: 2 })} €`;
const STATUS = { draft: ["Nepatvirtintas", "warning"], sdup_ready: ["SDUP paruošta", "info"], confirmed: ["Patvirtintas", "success"] };
const LEVEL = {
  error: { icon: <ErrorOutlineIcon sx={{ fontSize: 17, color: "error.main" }} />, color: "error.main" },
  warn: { icon: <WarningAmberOutlinedIcon sx={{ fontSize: 17, color: "warning.main" }} />, color: "warning.dark" },
  info: { icon: <InfoOutlinedIcon sx={{ fontSize: 17, color: "text.disabled" }} />, color: "text.secondary" },
};
const FIELD = {
  employed: "Dirba", include: "Įtrauktas", start_date: "Pradžia", end_date: "Pabaiga", base_amount: "Alga", pay_form: "Apmokėjimas",
  unpaid_amount: "Neišmokėta", lpk4: "LPK grupė", work_time_mode: "Apskaita (02 - suminė)", npd_mode: "NPD", pension: "Pensija",
  transition_state: "Perėjimo dieną", transition_until: "Iki", advance_amount: "Avansas", vacation_balance: "Atostogų likutis",
  first_name: "Vardas", last_name: "Pavardė",
};

const SUM = { total: "Neišmokėta iš viso, €", paid_ahead: "Išmokėta iš anksto (skirtumas), €", arrears_gross: "Įsiskolinimai (bruto), €",
  paid_last: "Paskutinį mėnesį išmokėjo sena programa", missing: "Trūkstami mėnesiai", lag: "Išmokama (0 - tą patį mėn., 1 - kitą)" };

function Checks({ items }) {
  if (!items?.length) return <Typography sx={{ fontSize: 13, color: "success.main" }}>✓ Problemų nerasta</Typography>;
  return items.map((c, i) => (
    <Box key={i} sx={{ display: "flex", gap: 1, alignItems: "flex-start", py: 0.4 }}>
      <Box sx={{ mt: "1px" }}>{LEVEL[c.level].icon}</Box>
      <Typography sx={{ fontSize: 13, color: LEVEL[c.level].color, wordBreak: "break-word" }}>{c.text}</Typography>
    </Box>
  ));
}

function RecomputeBox({ row, onDone }) {
  const [busy, setBusy] = useState(false);
  const [res, setRes] = useState(null);
  const run = (apply) => {
    setBusy(true);
    api.post(`${BASE}/migrations/${row.id}/recompute/`, { apply }).then((r) => {
      setRes({ ...r.data, applied: apply });
      if (apply && r.data.status === "ok") onDone?.();
    }).catch((e) => setRes({ status: "error", reason: String(e?.response?.data?.detail || e) })).finally(() => setBusy(false));
  };
  if (row.status !== "confirmed") return null;
  return (
    <Box sx={{ mt: 2, p: 1.5, borderRadius: 2, border: "1px solid #D0D5DD", bgcolor: "#F9FAFB" }}>
      <Typography sx={{ fontSize: 14, fontWeight: 700 }}>Patvirtintą perėjimą perskaičiuoti</Typography>
      <Typography sx={{ fontSize: 12.5, color: "text.secondary", mb: 1 }}>
        Atšaukiama → analizuojama dabartiniu kodu → patvirtinama iš naujo (istorija, neišmokėta, išmokėjimai). Vartotojo
        pakeitimai, darbuotojai, sutartys ir DAS lieka. Negalima, jei DokSkene jau yra patvirtintų DU.</Typography>
      <Box sx={{ display: "flex", gap: 1 }}>
        <Button size="small" variant="outlined" disabled={busy} onClick={() => run(false)}>Patikrinti (neišsaugoti)</Button>
        <Button size="small" variant="contained" disabled={busy || res?.status === "skip"} onClick={() => run(true)}>
          Perskaičiuoti ir išsaugoti</Button>
        {busy && <CircularProgress size={20} sx={{ ml: 1, alignSelf: "center" }} />}
      </Box>
      {res && (
        <Box sx={{ mt: 1.25 }}>
          {res.status !== "ok" ? (
            <Alert severity={res.status === "skip" ? "info" : "error"} sx={{ fontSize: 13 }}>
              {res.status === "skip" ? "Negalima automatiškai: " : "Klaida: "}{res.reason}</Alert>
          ) : (
            <>
              <Typography sx={{ fontSize: 13 }}>
                {res.applied ? "✓ Išsaugota. " : "Peržiūra (neišsaugota). "}Neišmokėta: {res.before.unpaid_total} → <b>{res.after.unpaid_total} €</b>
                {" "}· išmokėjimų: {res.before.obligations} → <b>{res.after.obligations}</b></Typography>
              {(res.review || []).map((x) => (
                <Typography key={x.code} sx={{ fontSize: 12.5, color: "#B54708", mt: 0.5 }}>⚠ Vartotojui: {x.text}</Typography>
              ))}
            </>
          )}
        </Box>
      )}
    </Box>
  );
}

function DryRunDialog({ row, onClose, onDone }) {
  const [res, setRes] = useState(null);
  useEffect(() => {
    setRes(null);
    api.post(`${BASE}/migrations/${row.id}/dry-run/`).then((r) => setRes(r.data))
      .catch((e) => setRes({ error: String(e?.response?.data?.detail || e) }));
  }, [row.id]);
  return (
    <Dialog open onClose={onClose} fullWidth maxWidth="lg" disableScrollLock>
      <DialogTitle sx={{ display: "flex", alignItems: "center", gap: 1, pr: 1 }}>
        <Box sx={{ flex: 1 }}>
          <Typography sx={{ fontSize: 18, fontWeight: 700 }}>Perskaičiavimas dabartiniu kodu: {row.company_name}</Typography>
          <Typography sx={{ fontSize: 12.5, color: "text.secondary" }}>
            Nieko neišsaugoma – parodoma, kas pasikeistų. Rankiniai vartotojo pakeitimai (pažymėti ✎) analizė neperrašo.
          </Typography>
        </Box>
        <IconButton onClick={onClose}><CloseIcon /></IconButton>
      </DialogTitle>
      <DialogContent dividers sx={{ minHeight: 300 }}>
        {!res ? (
          <Box sx={{ display: "flex", alignItems: "center", gap: 1.5, py: 6, justifyContent: "center" }}>
            <CircularProgress size={26} /><Typography sx={{ fontSize: 14 }}>Analizuojama… (didelėms įmonėms – iki minutės)</Typography>
          </Box>
        ) : (
          <>
            {res.error && <Alert severity="error" sx={{ mb: 2 }}>{res.error}</Alert>}
            {res.seconds !== undefined && <Typography sx={{ fontSize: 12.5, color: "text.secondary", mb: 1.5 }}>
              Analizė užtruko {res.seconds} s{res.confirmed ? " · perėjimas patvirtintas – pakeitimai jau sukurtiems DokSkenas duomenims įtakos neturėtų" : ""}</Typography>}
            {res.summary && Object.keys(res.summary).length > 0 && (
              <Box sx={{ mb: 2 }}>
                <Typography sx={{ fontSize: 14, fontWeight: 700, mb: 0.5 }}>Neišmokėta / bendri skaičiai</Typography>
                {Object.entries(res.summary).map(([k, [a, b]]) => (
                  <Typography key={k} sx={{ fontSize: 13 }}>{SUM[k] || k}: {String(a)} → <b>{String(b)}</b></Typography>
                ))}
              </Box>
            )}
            {(res.added?.length > 0 || res.removed?.length > 0) && (
              <Box sx={{ mb: 2 }}>
                {res.added?.length > 0 && <Typography sx={{ fontSize: 13 }}><b>Atsirastų:</b> {res.added.join(", ")}</Typography>}
                {res.removed?.length > 0 && <Typography sx={{ fontSize: 13 }}><b>Dingtų:</b> {res.removed.join(", ")}</Typography>}
              </Box>
            )}
            <Typography sx={{ fontSize: 14, fontWeight: 700, mb: 0.5 }}>
              Darbuotojų pakeitimai {res.changed ? `(${res.changed.length})` : ""}</Typography>
            {res.changed?.length ? (
              <Table size="small" sx={{ mb: 2, "& td, & th": { fontSize: 12.5, py: 0.5 } }}>
                <TableHead><TableRow><TableCell>Darbuotojas</TableCell><TableCell>Laukas</TableCell>
                  <TableCell>Išsaugota</TableCell><TableCell>Dabartinis kodas</TableCell></TableRow></TableHead>
                <TableBody>
                  {res.changed.map((c) => Object.entries(c.diff).map(([f, [a, b]], i) => (
                    <TableRow key={c.code + f}>
                      {i === 0 && <TableCell rowSpan={Object.keys(c.diff).length} sx={{ verticalAlign: "top" }}>
                        <b>{c.name}</b><Typography sx={{ fontSize: 11, color: "text.secondary" }}>{c.code}</Typography></TableCell>}
                      <TableCell>{FIELD[f] || f}{c.edited.includes(f) && <Tooltip title="Vartotojas keitė ranka – analizė neperrašys">
                        <span> ✎</span></Tooltip>}</TableCell>
                      <TableCell sx={{ color: "text.secondary" }}>{a ?? "–"}</TableCell>
                      <TableCell sx={{ fontWeight: 600 }}>{b ?? "–"}</TableCell>
                    </TableRow>
                  )))}
                </TableBody>
              </Table>
            ) : !res.error && <Typography sx={{ fontSize: 13, color: "success.main", mb: 2 }}>✓ Niekas nepasikeistų</Typography>}
            {res.checks && <>
              <Typography sx={{ fontSize: 14, fontWeight: 700, mb: 0.5 }}>Patikrinimai po perskaičiavimo</Typography>
              <Checks items={res.checks} />
            </>}
            <RecomputeBox row={row} onDone={onDone} />
          </>
        )}
      </DialogContent>
    </Dialog>
  );
}

export default function AdminMigrationsTab() {
  const [rows, setRows] = useState(null);
  const [q, setQ] = useState("");
  const [onlyBad, setOnlyBad] = useState(false);
  const [status, setStatus] = useState("");
  const [open, setOpen] = useState({});
  const [dry, setDry] = useState(null);
  const load = () => { setRows(null); api.get(`${BASE}/migrations/`).then((r) => setRows(r.data)).catch(() => setRows([])); };
  useEffect(load, []);
  const shown = useMemo(() => (rows || []).filter((r) => (!onlyBad || r.errors > 0 || r.warns > 0)
    && (!status || r.status === status)
    && (!q.trim() || `${r.company_name} ${r.company_code} ${r.user_email}`.toLowerCase().includes(q.trim().toLowerCase()))), [rows, q, onlyBad, status]);
  const download = async (r) => {
    const res = await api.get(`${BASE}/migrations/${r.id}/bundle/`, { responseType: "blob" });
    const url = URL.createObjectURL(res.data);
    const a = document.createElement("a");
    a.href = url; a.download = `perejimas_${r.company_code || r.company_id}_${r.id}.zip`; a.click(); URL.revokeObjectURL(url);
  };
  const stats = rows ? { all: rows.length, err: rows.filter((r) => r.errors).length, warn: rows.filter((r) => !r.errors && r.warns).length } : null;
  return (
    <Box>
      <Box sx={{ display: "flex", alignItems: "center", gap: 1.5, flexWrap: "wrap", mb: 1.5 }}>
        <TextField size="small" placeholder="Įmonė, kodas, el. paštas" value={q} onChange={(e) => setQ(e.target.value)} sx={{ width: 300 }}
          InputProps={{ startAdornment: <InputAdornment position="start"><SearchIcon fontSize="small" /></InputAdornment> }} />
        <TextField select size="small" value={status} onChange={(e) => setStatus(e.target.value)} sx={{ width: 180 }}
          SelectProps={{ displayEmpty: true, MenuProps: { disableScrollLock: true } }}>
          <MenuItem value="">Visos būsenos</MenuItem>
          {Object.entries(STATUS).map(([k, [l]]) => <MenuItem key={k} value={k}>{l}</MenuItem>)}
        </TextField>
        <FormControlLabel control={<Switch size="small" checked={onlyBad} onChange={(e) => setOnlyBad(e.target.checked)} />}
          label={<Typography sx={{ fontSize: 13 }}>Tik su problemomis</Typography>} />
        {stats && <Typography sx={{ fontSize: 13, color: "text.secondary" }}>
          Iš viso {stats.all} · <Box component="span" sx={{ color: "error.main" }}>su klaidomis {stats.err}</Box> ·{" "}
          <Box component="span" sx={{ color: "warning.dark" }}>su įspėjimais {stats.warn}</Box></Typography>}
        <IconButton onClick={load} sx={{ ml: "auto" }}><RefreshIcon /></IconButton>
      </Box>
      {!rows ? <Box sx={{ py: 4, textAlign: "center" }}><CircularProgress size={24} /></Box> : (
        <Table size="small" sx={{ "& td, & th": { fontSize: 13 }, "& th": { fontWeight: 600, color: "text.secondary", bgcolor: "#F9FAFB" } }}>
          <TableHead><TableRow>
            <TableCell sx={{ width: 36 }} /><TableCell>Įmonė</TableCell><TableCell>Būsena</TableCell><TableCell>DU nuo</TableCell>
            <TableCell align="right">Failai</TableCell><TableCell align="right">Darbuotojai</TableCell><TableCell align="right">Neišmokėta</TableCell>
            <TableCell>Patikrinimai</TableCell><TableCell>Atnaujinta</TableCell><TableCell align="right" sx={{ width: 130 }} />
          </TableRow></TableHead>
          <TableBody>
            {shown.map((r) => {
              const [label, color] = STATUS[r.status] || [r.status, "default"];
              const isOpen = !!open[r.id];
              return (
                <Fragment key={r.id}>
                  <TableRow hover sx={{ cursor: "pointer", "& td": { borderBottom: isOpen ? 0 : undefined } }}
                    onClick={() => setOpen((o) => ({ ...o, [r.id]: !o[r.id] }))}>
                    <TableCell>{isOpen ? <KeyboardArrowUpIcon fontSize="small" /> : <KeyboardArrowDownIcon fontSize="small" />}</TableCell>
                    <TableCell>
                      <Typography sx={{ fontSize: 13.5, fontWeight: 700 }}>{r.company_name}</Typography>
                      <Typography sx={{ fontSize: 12, color: "text.secondary" }}>{r.company_code} · {r.user_email}</Typography>
                    </TableCell>
                    <TableCell><Chip size="small" label={label} color={color} sx={{ height: 20, fontSize: 11 }} />
                      {r.kind === "resume" && <Typography sx={{ fontSize: 11.5, color: "text.secondary" }}>po pertraukos</Typography>}</TableCell>
                    <TableCell>{r.du_start?.slice(0, 7)}</TableCell>
                    <TableCell align="right">{r.files}</TableCell>
                    <TableCell align="right">{r.active}<Typography component="span" sx={{ fontSize: 12, color: "text.secondary" }}> / {r.people}</Typography></TableCell>
                    <TableCell align="right">{money(r.unpaid)}</TableCell>
                    <TableCell>
                      <Box sx={{ display: "flex", gap: 0.5, flexWrap: "wrap" }}>
                        {r.errors > 0 && <Chip size="small" color="error" label={`${r.errors} klaid.`} sx={{ height: 20, fontSize: 11 }} />}
                        {r.warns > 0 && <Chip size="small" color="warning" variant="outlined" label={`${r.warns} įspėj.`} sx={{ height: 20, fontSize: 11 }} />}
                        {!r.errors && !r.warns && <Chip size="small" color="success" variant="outlined" label="OK" sx={{ height: 20, fontSize: 11 }} />}
                      </Box>
                    </TableCell>
                    <TableCell sx={{ whiteSpace: "nowrap" }}>{fmt(r.updated_at)}</TableCell>
                    <TableCell align="right" onClick={(e) => e.stopPropagation()} sx={{ whiteSpace: "nowrap" }}>
                      <Tooltip title="Perskaičiuoti dabartiniu kodu (nieko neišsaugo)"><IconButton size="small" onClick={() => setDry(r)}>
                        <ScienceOutlinedIcon fontSize="small" /></IconButton></Tooltip>
                      <Tooltip title="Atsisiųsti failus (ZIP) – klaidai atkartoti"><IconButton size="small" onClick={() => download(r)}>
                        <DownloadOutlinedIcon fontSize="small" /></IconButton></Tooltip>
                      <Tooltip title="Žiūrėti kaip vartotojas"><IconButton size="small"
                        onClick={() => startViewAs({ userId: r.user_id, email: r.user_email, companyId: r.company_id, companyName: r.company_name })}>
                        <VisibilityOutlinedIcon fontSize="small" /></IconButton></Tooltip>
                    </TableCell>
                  </TableRow>
                  {isOpen && (
                    <TableRow>
                      <TableCell />
                      <TableCell colSpan={9} sx={{ pb: 2 }}><Checks items={r.checks} /></TableCell>
                    </TableRow>
                  )}
                </Fragment>
              );
            })}
            {!shown.length && <TableRow><TableCell colSpan={10}><Typography sx={{ fontSize: 13, color: "text.secondary", py: 2 }}>Nieko nerasta</Typography></TableCell></TableRow>}
          </TableBody>
        </Table>
      )}
      {dry && <DryRunDialog row={dry} onClose={() => setDry(null)} onDone={load} />}
    </Box>
  );
}
