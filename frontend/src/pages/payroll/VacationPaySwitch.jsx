import { useEffect, useState } from "react";
import { Box, Button, Chip, FormControlLabel, Stack, Switch, Typography } from "@mui/material";

import { payrollApi } from "../../api/payroll";

// DU nustatymų numatytoji reikšmė (vienas užklausimas visam puslapiui)
let defaultPromise = null;
export function vacationPayBeforeDefault() {
  if (!defaultPromise) {
    defaultPromise = payrollApi.settings().then((s) => s.vacation_pay_with_salary === false).catch(() => false);
  }
  return defaultPromise;
}

// naujoms atostogoms: [payBefore, setPayBefore] pagal DU nustatymus
export function useVacationPayBefore() {
  const [v, setV] = useState(false);
  useEffect(() => {
    let alive = true;
    vacationPayBeforeDefault().then((x) => { if (alive) setV(x); });
    return () => { alive = false; };
  }, []);
  return [v, setV];
}

const money = (v) => `${Number(v || 0).toLocaleString("lt-LT", { minimumFractionDigits: 2, maximumFractionDigits: 2 })} €`;
const STATUS = {
  open: { bg: "#FFFAEB", color: "#B54708" }, sent: { bg: "#EFF8FF", color: "#175CD3" },
  partial: { bg: "#FFFAEB", color: "#B54708" }, paid: { bg: "#ECFDF3", color: "#027A48" },
};

export default function VacationPaySwitch({ payBefore, onChange, disabled, payments = [] }) {
  return (
    <Box sx={{ p: 1.25, borderRadius: 2, border: "1px solid #EAECF0", bgcolor: "#FFFFFF" }}>
      <FormControlLabel sx={{ m: 0, alignItems: "flex-start", gap: 1 }}
        control={<Switch size="small" checked={!payBefore} disabled={disabled} onChange={(e) => onChange(!e.target.checked)} />}
        label={
          <Box sx={{ pt: .25 }}>
            <Typography sx={{ fontSize: 13, fontWeight: 600, color: "#101828" }}>Atostogines išmokėti su darbo užmokesčiu</Typography>
            <Typography sx={{ fontSize: 12, color: "#667085", lineHeight: 1.45 }}>
              {payBefore
                ? "Išmokama prieš atostogas – bus sukurtas išmokėjimas iki paskutinės darbo dienos prieš jas (DK 127 str.)"
                : "Darbuotojo prašymu – kartu su mėnesio atlyginimu"}
            </Typography>
          </Box>
        } />
      {payments.length > 0 && (
        <Stack gap={.5} sx={{ mt: 1, pl: 5.5 }}>
          {payments.map((p) => {
            const c = STATUS[p.status] || STATUS.open;
            return (
              <Stack key={p.id} direction="row" alignItems="center" gap={1} flexWrap="wrap">
                <Typography sx={{ fontSize: 12.5, color: "#344054" }}>
                  {p.year}-{String(p.month).padStart(2, "0")}: <b>{money(p.amount)}</b>{p.due_date ? ` iki ${p.due_date.slice(5)}` : ""}
                </Typography>
                <Chip size="small" label={p.status_display} sx={{ height: 20, fontSize: 11, fontWeight: 500, bgcolor: c.bg, color: c.color }} />
              </Stack>
            );
          })}
          <Typography sx={{ fontSize: 11.5, color: "#98A2B3" }}>
            Suma preliminari (į rankas, be NPD). Mėnesio DU skaičiavime sumokėta suma išskaičiuojama kaip avansas.
          </Typography>
        </Stack>
      )}
    </Box>
  );
}

// esamos atostogos: jungiklis išsaugomas iškart (išmokėjimas sukuriamas / pašalinamas)
export function VacationPayEditor({ eventId, busy, run }) {
  const [ev, setEv] = useState(null);
  useEffect(() => {
    let alive = true;
    payrollApi.getAbsence(eventId).then((x) => { if (alive) setEv(x); }).catch(() => setEv(false));
    return () => { alive = false; };
  }, [eventId]);
  if (!ev || ev.kind !== "vacation") return null;
  const paid = (ev.advance_payments || []).some((p) => Number(p.paid) > 0 || p.status === "sent");
  return (
    <Box sx={{ mt: 1.5 }}>
      <VacationPaySwitch payBefore={!!ev.pay_before} disabled={busy || paid} payments={ev.advance_payments || []}
        onChange={(v) => run(() => payrollApi.updateAbsence(ev.id, { pay_before: v }))} />
      {paid && (
        <Typography sx={{ fontSize: 11.5, color: "#667085", mt: .5 }}>
          Atostoginiai jau išmokėti arba išsiųsti į banką – jungiklio pakeisti nebegalima.
        </Typography>
      )}
      {!paid && ev.pay_before && !(ev.advance_payments || []).length && (
        <Stack direction="row" alignItems="center" gap={1} sx={{ mt: .5 }}>
          <Typography sx={{ fontSize: 11.5, color: "#667085" }}>Išmokėjimas nesukurtas (pvz. mėnuo jau patvirtintas).</Typography>
          <Button size="small" disabled={busy} onClick={() => run(() => payrollApi.updateAbsence(ev.id, { pay_before: true }))}
            sx={{ textTransform: "none", fontSize: 11.5, minWidth: 0, py: 0 }}>Bandyti dar kartą</Button>
        </Stack>
      )}
    </Box>
  );
}
