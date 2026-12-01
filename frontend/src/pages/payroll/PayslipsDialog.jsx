import { useEffect, useMemo, useState } from "react";
import {
  Alert, Box, Button, Checkbox, Chip, CircularProgress, Dialog, DialogActions, DialogContent, DialogTitle, IconButton,
  Stack, Table, TableBody, TableCell, TableHead, TableRow, Tooltip, Typography,
} from "@mui/material";
import PictureAsPdfOutlinedIcon from "@mui/icons-material/PictureAsPdfOutlined";
import SendRoundedIcon from "@mui/icons-material/SendRounded";
import FileDownloadOutlinedIcon from "@mui/icons-material/FileDownloadOutlined";

import { MONTHS, apiError, payrollApi } from "../../api/payroll";

const CLOSED = ["approved", "paid", "closed"];

// blob užklausos klaida -> tekstas (axios su responseType: "blob" klaidą irgi grąžina kaip Blob)
async function blobError(e) {
  const d = e?.response?.data;
  if (d instanceof Blob) {
    try {
      const j = JSON.parse(await d.text());
      return Array.isArray(j) ? j.join(" ") : j.detail || Object.values(j).flat().join(" ");
    } catch { /* ne JSON */ }
  }
  return apiError(e);
}

const fmtDate = (iso) => (iso ? iso.slice(0, 10) : "");

function statusOf(r) {
  if (r.payslip_sent_at) return { label: `Išsiųsta ${fmtDate(r.payslip_sent_at)}`, bg: "#ECFDF3", color: "#027A48", tip: r.payslip_sent_to };
  if (!(r.employee_email || "").trim()) return { label: "Nėra el. pašto", bg: "#F2F4F7", color: "#667085", tip: "Įrašykite el. paštą darbuotojo kortelėje" };
  if (r.payslip_email === false) return { label: "Išjungta kortelėje", bg: "#F2F4F7", color: "#667085", tip: "Kortelėje išjungta „Siųsti algalapius el. paštu“" };
  if (r.has_savitarna) return { label: "Mato eSavitarnoje", bg: "#EFF8FF", color: "#175CD3", tip: "Algalapis jau matomas esavitarna.lt – siųsti nebūtina" };
  return { label: "Neišsiųsta", bg: "#FFFAEB", color: "#B54708" };
}

// pagal nutylėjimą pažymimi: yra el. paštas, kortelėje įjungta, dar nesiųsta ir nėra eSavitarnos
const defaultPick = (r) => !!(r.employee_email || "").trim() && r.payslip_email !== false && !r.payslip_sent_at && !r.has_savitarna;

export default function PayslipsDialog({ open, onClose, run }) {
  const [rows, setRows] = useState(null);
  const [sel, setSel] = useState(new Set());
  const [busy, setBusy] = useState("");          // "pdf" | "send" | "pdf:<id>"
  const [error, setError] = useState("");
  const [result, setResult] = useState(null);    // {sent, failed}
  const approved = CLOSED.includes(run?.status);

  const apply = (list) => {
    setRows(list);
    setSel(new Set(list.filter(defaultPick).map((r) => r.employee)));
  };

  useEffect(() => {
    if (!open || !run) return;
    setRows(null); setError(""); setResult(null);
    payrollApi.runResults(run.id).then(apply).catch((e) => { setError(apiError(e)); setRows([]); });
  }, [open, run?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  const canMail = (r) => !!(r.employee_email || "").trim();
  const mailable = useMemo(() => (rows || []).filter(canMail), [rows]);
  const picked = (rows || []).filter((r) => sel.has(r.employee));
  const pickedMail = picked.filter(canMail);
  const resend = pickedMail.filter((r) => r.payslip_sent_at).length;
  const allOn = mailable.length > 0 && mailable.every((r) => sel.has(r.employee));

  const toggle = (id) => {
    const s = new Set(sel);
    if (s.has(id)) s.delete(id); else s.add(id);
    setSel(s);
  };
  const toggleAll = () => setSel(allOn ? new Set() : new Set(mailable.map((r) => r.employee)));

  const openPdf = async (ids, key) => {
    setBusy(key); setError("");
    const w = window.open("", "_blank");          // atidarom iš karto - kitaip naršyklė blokuoja iššokantį langą
    try {
      const blob = await payrollApi.runPayslipsPdf(run.id, ids);
      const url = URL.createObjectURL(new Blob([blob], { type: "application/pdf" }));
      if (w) w.location.href = url;
      else {
        const a = document.createElement("a");
        a.href = url; a.download = `Algalapiai_${run.year}-${String(run.month).padStart(2, "0")}.pdf`; a.click();
      }
      setTimeout(() => URL.revokeObjectURL(url), 60000);
    } catch (e) {
      if (w) w.close();
      setError(await blobError(e));
    } finally { setBusy(""); }
  };

  const send = async () => {
    setBusy("send"); setError(""); setResult(null);
    try {
      const r = await payrollApi.sendPayslips(run.id, pickedMail.map((x) => x.employee));
      setResult({ sent: r.sent, failed: r.failed || [] });
      if (r.results) apply(r.results);
    } catch (e) { setError(apiError(e)); } finally { setBusy(""); }
  };

  const title = run ? `Algalapiai – ${run.year} m. ${MONTHS[run.month - 1].toLowerCase()}` : "Algalapiai";

  return (
    <Dialog open={open} onClose={busy ? undefined : onClose} fullWidth maxWidth="md" disableScrollLock>
      <DialogTitle sx={{ fontSize: 17, fontWeight: 600, pb: .5 }}>{title}</DialogTitle>
      <DialogContent>
        <Typography sx={{ fontSize: 13, color: "#667085", mb: 1.5 }}>
          Atsiskaitymo lapeliai darbuotojams be eSavitarnos: atsisiųskite PDF spausdinimui arba išsiųskite el. paštu (kiekvienam – tik jo lapelis).
        </Typography>

        {!approved && (
          <Alert severity="info" sx={{ mb: 1.5, py: .25 }}>
            Atlyginimai dar nepatvirtinti – galite atsisiųsti juodraštį patikrinimui. Siųsti el. paštu bus galima patvirtinus.
          </Alert>
        )}
        {error && <Alert severity="error" sx={{ mb: 1.5 }} onClose={() => setError("")}>{error}</Alert>}
        {result && (
          <Alert severity={result.failed.length ? "warning" : "success"} sx={{ mb: 1.5 }} onClose={() => setResult(null)}>
            Išsiųsta: {result.sent}.
            {result.failed.map((f) => <Box key={f.id} sx={{ fontSize: 13 }}>{f.name} – {f.reason}</Box>)}
          </Alert>
        )}

        {rows === null ? (
          <Box sx={{ py: 6, textAlign: "center" }}><CircularProgress size={26} /></Box>
        ) : rows.length === 0 ? (
          <Typography sx={{ py: 4, textAlign: "center", color: "#667085" }}>Nėra apskaičiuotų atlyginimų</Typography>
        ) : (
          <Box sx={{ border: "1px solid #EAECF0", borderRadius: 2, overflowX: "auto" }}>
            <Table size="small">
              <TableHead>
                <TableRow sx={{ "& th": { bgcolor: "#F9FAFB", color: "#475467", fontSize: 12.5, fontWeight: 600 } }}>
                  <TableCell padding="checkbox">
                    {approved && (
                      <Checkbox size="small" checked={allOn} indeterminate={!allOn && pickedMail.length > 0}
                        disabled={!mailable.length} onChange={toggleAll} />
                    )}
                  </TableCell>
                  <TableCell>Darbuotojas</TableCell>
                  <TableCell sx={{ display: { xs: "none", sm: "table-cell" } }}>El. paštas</TableCell>
                  <TableCell>Būsena</TableCell>
                  <TableCell align="right">PDF</TableCell>
                </TableRow>
              </TableHead>
              <TableBody>
                {rows.map((r) => {
                  const st = statusOf(r);
                  return (
                    <TableRow key={r.employee} hover sx={{ "& td": { fontSize: 13.5 } }}>
                      <TableCell padding="checkbox">
                        {approved && (
                          <Checkbox size="small" checked={sel.has(r.employee)} disabled={!canMail(r)} onChange={() => toggle(r.employee)} />
                        )}
                      </TableCell>
                      <TableCell sx={{ fontWeight: 500, color: "#101828" }}>{r.employee_name}</TableCell>
                      <TableCell sx={{ color: "#475467", display: { xs: "none", sm: "table-cell" } }}>{r.employee_email || "–"}</TableCell>
                      <TableCell>
                        <Tooltip title={st.tip || ""} disableInteractive>
                          <Chip size="small" label={st.label} sx={{ height: 24, borderRadius: 1.5, fontWeight: 500, bgcolor: st.bg, color: st.color }} />
                        </Tooltip>
                      </TableCell>
                      <TableCell align="right">
                        <Tooltip title="Atidaryti PDF">
                          <span>
                            <IconButton size="small" disabled={!!busy} onClick={() => openPdf([r.employee], `pdf:${r.employee}`)}>
                              {busy === `pdf:${r.employee}` ? <CircularProgress size={16} /> : <PictureAsPdfOutlinedIcon fontSize="small" />}
                            </IconButton>
                          </span>
                        </Tooltip>
                      </TableCell>
                    </TableRow>
                  );
                })}
              </TableBody>
            </Table>
          </Box>
        )}
        {approved && resend > 0 && (
          <Typography sx={{ fontSize: 12.5, color: "#B54708", mt: 1 }}>
            {resend} iš pažymėtų jau gavo algalapį – jiems bus išsiųsta dar kartą.
          </Typography>
        )}
      </DialogContent>
      <DialogActions sx={{ px: 3, pb: 2, gap: 1, flexWrap: "wrap" }}>
        <Button onClick={onClose} disabled={!!busy} sx={{ textTransform: "none", color: "#344054", mr: "auto" }}>Uždaryti</Button>
        <Button variant="outlined" startIcon={busy === "pdf" ? <CircularProgress size={16} /> : <FileDownloadOutlinedIcon />}
          disabled={!!busy || !rows?.length} onClick={() => openPdf(picked.length && approved ? picked.map((r) => r.employee) : [], "pdf")}
          sx={{ textTransform: "none", fontWeight: 600, borderRadius: 2, color: "#344054", borderColor: "#D0D5DD" }}>
          {picked.length && approved ? `PDF pažymėtų (${picked.length})` : "PDF visų"}
        </Button>
        {approved && (
          <Button variant="contained" disableElevation startIcon={busy === "send" ? <CircularProgress size={16} color="inherit" /> : <SendRoundedIcon />}
            disabled={!!busy || !pickedMail.length} onClick={send}
            sx={{ textTransform: "none", fontWeight: 600, borderRadius: 2 }}>
            Siųsti pažymėtiems ({pickedMail.length})
          </Button>
        )}
      </DialogActions>
    </Dialog>
  );
}
