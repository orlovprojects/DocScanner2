// Apžvalgai: DU DokSkene praleistas (tikėtina - skaičiuota kita programa) -> atnaujinti perėjimą.
// Įdėkite į DU Apžvalgos puslapį: <PayrollGapNotice />
import { useEffect, useState } from "react";
import { Box, Button, Typography } from "@mui/material";
import { useNavigate } from "react-router-dom";
import { payrollApi } from "../../api/payroll";

const PEREJIMAS_PATH = "/perejimas?tab=du";

export default function PayrollGapNotice() {
  const [gap, setGap] = useState(null);
  const [stale, setStale] = useState(null);
  const [busy, setBusy] = useState(false);
  const navigate = useNavigate();
  useEffect(() => { payrollApi.payrollGap().then((r) => { setGap(r.gap); setStale(r.stale || null); }).catch(() => setGap(null)); }, []);
  const post = (body) => { setBusy(true); return payrollApi.payrollGapAction(body).finally(() => setBusy(false)); };
  if (stale) {                                          // nepatvirtinto perėjimo pradžia pasenusi
    const ns = String(stale.new_start).slice(0, 7);
    return (
      <Box sx={{ mb: 2, p: 1.75, borderRadius: 2.5, border: "1px solid #FEC84B", bgcolor: "#FFFAEB" }}>
        <Typography sx={{ fontSize: 14, fontWeight: 700, color: "#B54708" }}>DU perėjimo pradžia {stale.old} pasenusi</Typography>
        <Typography sx={{ fontSize: 12.5, color: "#344054", mt: 0.5, lineHeight: 1.6 }}>
          {stale.months.join(", ")} DU greičiausiai jau skaičiavote ankstesnėje programoje. Perkelkite pradžią į <b>{ns}</b> –
          įvesti duomenys liks, reikės įkelti naujesnes ataskaitas ir dar kartą sutikrinti sumas.</Typography>
        <Box sx={{ display: "flex", gap: 1, mt: 1.25, flexWrap: "wrap" }}>
          <Button size="small" variant="contained" disableElevation disabled={busy} sx={{ textTransform: "none" }}
            onClick={() => post({ action: "stale_move" }).then(() => navigate(PEREJIMAS_PATH))}>Perkelti į {ns}</Button>
          <Button size="small" disabled={busy} sx={{ textTransform: "none" }}
            onClick={() => post({ action: "stale_keep" }).then(() => setStale(null))}>Ne, nuo {stale.old} skaičiuosiu DokSkene</Button>
        </Box>
      </Box>
    );
  }
  if (!gap) return null;
  const start = String(gap.new_start).slice(0, 7);
  return (
    <Box sx={{ mb: 2, p: 1.75, borderRadius: 2.5, border: "1px solid #FEC84B", bgcolor: "#FFFAEB" }}>
      <Typography sx={{ fontSize: 14, fontWeight: 700, color: "#B54708" }}>{gap.months.join(", ")} DU DokSkene nepaskaičiuotas</Typography>
      <Typography sx={{ fontSize: 12.5, color: "#344054", mt: 0.5, lineHeight: 1.6 }}>
        Jei šių mėnesių atlyginimus skaičiavote kita programa, atnaujinkite perėjimą – DU DokSkene tęsite nuo <b>{start}</b>.
        {" "}Jūsų jau įvesti darbuotojų duomenys liks – reikės tik įkelti naujas Sodros ir VMI ataskaitas (arba įvesti sumas ranka).
        {gap.mode === "resume" && <> Jau patvirtinti DokSkene mėnesiai nesikeis.</>}
      </Typography>
      <Box sx={{ display: "flex", gap: 1, mt: 1.25, flexWrap: "wrap" }}>
        <Button size="small" variant="contained" disableElevation disabled={busy} sx={{ textTransform: "none" }}
          onClick={() => window.confirm(`Atnaujinti perėjimą – DU DokSkene nuo ${start}?`)
            && post({ action: "resolve" }).then(() => navigate(PEREJIMAS_PATH))}>
          Atnaujinti perėjimą nuo {start}</Button>
        <Button size="small" disabled={busy} sx={{ textTransform: "none" }}
          onClick={() => post({ action: "snooze" }).then(() => setGap(null))}>Ne, skaičiuosiu DokSkene</Button>
      </Box>
    </Box>
  );
}
