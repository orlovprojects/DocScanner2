import { useEffect, useRef, useState } from "react";
import { Link as RouterLink } from "react-router-dom";
import {
  Alert, Box, Button, Chip, CircularProgress, Dialog, DialogActions, DialogContent, DialogTitle,
  LinearProgress, Stack, Typography,
} from "@mui/material";
import LtDatePicker from "./LtDatePicker";
import { shopifyApi, shopifyError } from "../api/shopify";

const pad = (n) => String(n).padStart(2, "0");
const iso = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const month = (shift) => {
  const now = new Date();
  return {
    from: iso(new Date(now.getFullYear(), now.getMonth() + shift, 1)),
    to: iso(new Date(now.getFullYear(), now.getMonth() + shift + 1, 0)),
  };
};
const PERIODS = [
  { key: "new", label: "Visi nauji", range: () => ({ from: "", to: "" }) },
  { key: "this", label: "Šis mėnuo", range: () => month(0) },
  { key: "last", label: "Praėjęs mėnuo", range: () => month(-1) },
];
const credits = (v) => Number(v || 0).toLocaleString("lt-LT", { maximumFractionDigits: 2 });
const RUNNING = ["queued", "processing"];

function Row({ label, value, strong, color }) {
  return (
    <Box sx={{ display: "flex", justifyContent: "space-between", gap: 2, py: 0.75 }}>
      <Typography variant="body2" color="text.secondary">{label}</Typography>
      <Typography variant="body2" sx={{ fontWeight: strong ? 700 : 500, color, fontVariantNumeric: "tabular-nums" }}>
        {value}
      </Typography>
    </Box>
  );
}

export default function ShopifySyncDialog({ store, onClose, onDone }) {
  const [period, setPeriod] = useState("new");
  const [range, setRange] = useState({ from: "", to: "" });
  const [preview, setPreview] = useState(null);
  const [error, setError] = useState("");
  const [starting, setStarting] = useState(false);
  const [sync, setSync] = useState(null);
  const onDoneRef = useRef(onDone);
  onDoneRef.current = onDone;

  const started = Boolean(sync);
  const running = started && RUNNING.includes(sync.status);

  // ─── Kiek naujų dokumentų ───
  useEffect(() => {
    if (started) return undefined;
    const ctrl = new AbortController();
    setPreview(null);
    setError("");
    const timer = setTimeout(async () => {
      try {
        const params = {};
        if (range.from) params.date_from = range.from;
        if (range.to) params.date_to = range.to;
        const result = await shopifyApi.preview(store.id, params, ctrl.signal);
        if (!ctrl.signal.aborted) setPreview(result);
      } catch (e) {
        if (!ctrl.signal.aborted) setError(shopifyError(e, "Nepavyko gauti užsakymų iš Shopify"));
      }
    }, 400);
    return () => {
      clearTimeout(timer);
      ctrl.abort();
    };
  }, [store.id, range.from, range.to, started]);

  // ─── Eiga ───
  const syncId = sync?.id;
  useEffect(() => {
    if (!syncId || !running) return undefined;
    let alive = true;
    let timer;
    const tick = async () => {
      try {
        const result = await shopifyApi.syncStatus(store.id, syncId);
        if (!alive) return;
        setSync(result);
        if (!RUNNING.includes(result.status)) {
          onDoneRef.current?.();
          return;
        }
      } catch { /* ryšio sutrikimas - bandome toliau */ }
      if (alive) timer = setTimeout(tick, 1500);
    };
    timer = setTimeout(tick, 1000);
    return () => {
      alive = false;
      clearTimeout(timer);
    };
  }, [store.id, syncId, running]);

  const total = preview ? preview.orders + preview.refunds : 0;

  const start = async () => {
    setStarting(true);
    setError("");
    try {
      const body = {};
      if (range.from) body.date_from = range.from;
      if (range.to) body.date_to = range.to;
      if (!preview.enough) body.max_documents = preview.affordable;
      setSync(await shopifyApi.sync(store.id, body));
    } catch (e) {
      setError(shopifyError(e, "Nepavyko pradėti sinchronizavimo"));
    } finally {
      setStarting(false);
    }
  };

  const setDate = (key) => (value) => {
    setPeriod("custom");
    setRange((prev) => ({ ...prev, [key]: value || "" }));
  };

  return (
    <Dialog open onClose={onClose} maxWidth="xs" fullWidth disableScrollLock>
      <DialogTitle>Sinchronizuoti užsakymus</DialogTitle>
      <DialogContent>
        {!started && (
          <>
            <Stack direction="row" sx={{ flexWrap: "wrap", gap: 1, mb: 2 }}>
              {PERIODS.map((p) => (
                <Chip
                  key={p.key}
                  label={p.label}
                  color={period === p.key ? "primary" : "default"}
                  variant={period === p.key ? "filled" : "outlined"}
                  onClick={() => {
                    setPeriod(p.key);
                    setRange(p.range());
                  }}
                />
              ))}
            </Stack>
            <Box sx={{ display: "flex", gap: 1.5, pt: 0.5, mb: 2 }}>
              <LtDatePicker label="Nuo" value={range.from} onChange={setDate("from")} />
              <LtDatePicker label="Iki" value={range.to} onChange={setDate("to")} minDate={range.from || undefined} />
            </Box>

            <Box
              aria-live="polite"
              sx={{ border: "1px solid", borderColor: "divider", borderRadius: 2, px: 2, py: 1, backgroundColor: "grey.50", minHeight: 150 }}
            >
              {!preview && !error && (
                <Box sx={{ display: "flex", alignItems: "center", justifyContent: "center", gap: 1.5, minHeight: 132 }}>
                  <CircularProgress size={20} />
                  <Typography variant="body2" color="text.secondary">Ieškome naujų užsakymų...</Typography>
                </Box>
              )}
              {preview && total === 0 && (
                <Box sx={{ display: "flex", alignItems: "center", justifyContent: "center", minHeight: 132 }}>
                  <Typography variant="body2" color="text.secondary">Šiuo laikotarpiu naujų užsakymų nėra</Typography>
                </Box>
              )}
              {preview && total > 0 && (
                <>
                  <Row label="Nauji užsakymai" value={preview.orders} />
                  <Row label="Grąžinimai" value={preview.refunds} />
                  <Row label={`Reikia kreditų (po ${credits(preview.credit_cost)})`} value={credits(preview.credits_needed)} strong />
                  <Row
                    label="Turite kreditų"
                    value={credits(preview.credits_available)}
                    strong
                    color={preview.enough ? "success.dark" : "error.main"}
                  />
                </>
              )}
              {error && <Alert severity="error" sx={{ my: 1 }}>{error}</Alert>}
            </Box>

            {preview && total > 0 && !preview.enough && (
              <Alert severity="warning" sx={{ mt: 2 }}>
                {preview.affordable > 0
                  ? `Kreditų užteks ${preview.affordable} iš ${total} dokumentų. Likusius galėsite sinchronizuoti papildę kreditus`
                  : "Nepakanka kreditų"}
              </Alert>
            )}
            {preview?.history_warning && (
              <Alert severity="info" sx={{ mt: 2 }}>
                Shopify leidžia gauti tik paskutinių 60 dienų užsakymus. Senesni čia nerodomi
              </Alert>
            )}
            {preview && total > 0 && (
              <Typography variant="caption" color="text.secondary" sx={{ display: "block", mt: 1.5 }}>
                Kreditai nuskaičiuojami tik už sukurtas sąskaitas
              </Typography>
            )}
          </>
        )}

        {running && (
          <Box aria-live="polite" sx={{ py: 2 }}>
            <LinearProgress
              variant={sync.total ? "determinate" : "indeterminate"}
              value={sync.total ? (sync.processed / sync.total) * 100 : 0}
              sx={{ height: 8, borderRadius: 4, mb: 1.5 }}
            />
            <Typography variant="body2" sx={{ fontWeight: 600 }}>
              {sync.total ? `Kuriamos sąskaitos: ${sync.processed} iš ${sync.total}` : "Gauname užsakymus iš Shopify..."}
            </Typography>
            <Typography variant="caption" color="text.secondary">
              Langą galite uždaryti, sinchronizavimas tęsis
            </Typography>
          </Box>
        )}

        {started && !running && (
          <>
            {sync.status === "done" && <Alert severity="success" sx={{ mb: 1.5 }}>Sinchronizavimas baigtas</Alert>}
            {sync.status === "no_credits" && (
              <Alert severity="warning" sx={{ mb: 1.5 }}>Pritrūko kreditų. Papildykite ir sinchronizuokite dar kartą</Alert>
            )}
            {sync.status === "failed" && (
              <Alert severity="error" sx={{ mb: 1.5 }}>{sync.error || "Sinchronizavimas nutrūko. Bandykite dar kartą"}</Alert>
            )}
            <Row label="Sukurta sąskaitų" value={sync.created_count} strong />
            {sync.review_count > 0 && (
              <Row label="Reikia patikrinti" value={sync.review_count} strong color="warning.dark" />
            )}
            <Row label="Panaudota kreditų" value={credits(sync.credits_used)} />
          </>
        )}
      </DialogContent>

      <DialogActions sx={{ px: 3, pb: 2, flexWrap: "wrap", rowGap: 1, "& .MuiButton-root": { px: 2, whiteSpace: "nowrap" } }}>
        <Button onClick={onClose}>{started ? "Uždaryti" : "Atšaukti"}</Button>
        {!started && preview && total > 0 && !preview.enough && (
          <Button component={RouterLink} to="/papildyti" variant={preview.affordable > 0 ? "outlined" : "contained"}>
            Papildyti
          </Button>
        )}
        {!started && !(preview && total > 0 && preview.affordable === 0) && (
          <Button variant="contained" onClick={start} disabled={starting || !preview || total === 0}>
            {starting ? "Pradedama..." : preview && total > 0 && !preview.enough
              ? `Sinchronizuoti ${preview.affordable}`
              : "Sinchronizuoti"}
          </Button>
        )}
        {started && !running && sync.created_count > 0 && (
          <Button component={RouterLink} to="/israsymas" variant="contained">Peržiūrėti sąskaitas</Button>
        )}
      </DialogActions>
    </Dialog>
  );
}
