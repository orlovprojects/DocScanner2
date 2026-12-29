import { useEffect, useRef, useState } from "react";
import { Link as RouterLink } from "react-router-dom";
import {
  Alert, Box, Button, Chip, CircularProgress, Dialog, DialogActions, DialogContent, DialogTitle,
  FormControlLabel, LinearProgress, Stack, Switch, Typography,
} from "@mui/material";
import LtDatePicker from "./LtDatePicker";
import { C, darkSwitch, inputs, mainBtn, lineBtn, textBtn } from "./shopifyStyles";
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
  { key: "all", range: () => ({ from: "", to: "" }) },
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

const TEXT = {
  import: {
    title: "Sinchronizuoti užsakymus", all: "Visi nauji", action: "Sinchronizuoti",
    loading: "Ieškome naujų užsakymų...", empty: "Šiuo laikotarpiu naujų užsakymų nėra",
    failed: "Nepavyko gauti užsakymų iš parduotuvės", progress: "Kuriamos sąskaitos",
    done: "Sinchronizavimas baigtas",
  },
  recalc: {
    title: "Perskaičiuoti sąskaitas", all: "Visos", action: "Perskaičiuoti",
    loading: "Tikriname sąskaitas...", empty: "Šiuo laikotarpiu nėra ką perskaičiuoti",
    failed: "Nepavyko patikrinti sąskaitų", progress: "Perskaičiuojama",
    done: "Perskaičiavimas baigtas",
  },
};

const ETSY_TEXT = {
  import: {
    ...TEXT.import, title: "Sukurti sąskaitas", action: "Sukurti", empty: "Šiuo laikotarpiu sąskaitų kurti nereikia",
    failed: "Nepavyko patikrinti užsakymų", done: "Sąskaitos sukurtos",
  },
  recalc: TEXT.recalc,
};

export default function ShopifySyncDialog({ store, mode = "import", onClose, onDone }) {
  const recalc = mode === "recalc";
  const etsy = store.platform === "etsy";
  const text = (etsy ? ETSY_TEXT : TEXT)[mode];
  const source = store.platform === "woo" ? "WooCommerce" : "Shopify";
  const [includeExported, setIncludeExported] = useState(false);
  const [period, setPeriod] = useState("all");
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
        const load = recalc ? shopifyApi.recalcPreview : shopifyApi.preview;
        const result = await load(store.id, params, ctrl.signal);
        if (!ctrl.signal.aborted) setPreview(result);
      } catch (e) {
        if (!ctrl.signal.aborted) setError(shopifyError(e, text.failed));
      }
    }, 400);
    return () => {
      clearTimeout(timer);
      ctrl.abort();
    };
  }, [store.id, range.from, range.to, started, recalc, text]);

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

  const exported = preview?.exported || 0;
  const recalcTotal = preview ? (preview.documents || 0) + (includeExported ? exported : 0) : 0;
  const total = !preview ? 0 : recalc ? recalcTotal : preview.orders + preview.refunds + (preview.additions || 0);
  const short = !recalc && Boolean(preview) && total > 0 && !preview.enough;
  const nothing = recalc ? total === 0 && !exported && !preview?.skipped?.length : total === 0;

  const start = async () => {
    setStarting(true);
    setError("");
    try {
      const body = {};
      if (range.from) body.date_from = range.from;
      if (range.to) body.date_to = range.to;
      if (recalc) Object.assign(body, { mode, include_exported: includeExported });
      if (short) body.max_documents = preview.affordable;
      setSync(await shopifyApi.sync(store.id, body));
    } catch (e) {
      setError(shopifyError(e, "Nepavyko pradėti"));
    } finally {
      setStarting(false);
    }
  };

  const setDate = (key) => (value) => {
    setPeriod("custom");
    setRange((prev) => ({ ...prev, [key]: value || "" }));
  };

  return (
    <Dialog open onClose={onClose} maxWidth="xs" fullWidth disableScrollLock slotProps={{ paper: { sx: { borderRadius: "12px" } } }}>
      <DialogTitle sx={{ fontWeight: 700, color: C.text }}>{text.title}</DialogTitle>
      <DialogContent sx={inputs}>
        {!started && (
          <>
            <Stack direction="row" sx={{ flexWrap: "wrap", gap: 1, mb: 2 }}>
              {PERIODS.map((p) => (
                <Chip
                  key={p.key}
                  label={p.label || text.all}
                  variant={period === p.key ? "filled" : "outlined"}
                  sx={period === p.key ? { bgcolor: C.dark, color: "#fff", "&&:hover, &&:focus-visible": { bgcolor: "#393F44" } } : undefined}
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
              sx={{ border: "1px solid", borderColor: C.line, borderRadius: "10px", px: 2, py: 1, backgroundColor: "#F9FAFB", minHeight: 150 }}
            >
              {!preview && !error && (
                <Box sx={{ display: "flex", alignItems: "center", justifyContent: "center", gap: 1.5, minHeight: 132 }}>
                  <CircularProgress size={20} />
                  <Typography variant="body2" color="text.secondary">{text.loading}</Typography>
                </Box>
              )}
              {preview && nothing && (
                <Box sx={{ display: "flex", alignItems: "center", justifyContent: "center", minHeight: 132 }}>
                  <Typography variant="body2" color="text.secondary">{text.empty}</Typography>
                </Box>
              )}
              {preview && recalc && !nothing && (
                <>
                  <Row label="Bus perskaičiuota" value={total} strong />
                  {exported > 0 && !includeExported && <Row label="Neliečiama: eksportuota" value={exported} />}
                  {preview.skipped.map((s) => (
                    <Row key={s.reason} label={`Neliečiama: ${s.reason}`} value={s.count} />
                  ))}
                  <Row label="Kaina" value="Nemokamai" color="success.dark" strong />
                </>
              )}
              {preview && !recalc && total > 0 && (
                <>
                  <Row label="Nauji užsakymai" value={preview.orders} />
                  {preview.additions > 0 && <Row label="Papildyti užsakymai" value={preview.additions} />}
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

            {recalc && (
              <Typography variant="caption" color="text.secondary" component="p" sx={{ mt: 1.5 }}>
                Taikomi dabartiniai nustatymai ir naujausi pirkėjo duomenys iš {etsy ? "įkeltų failų" : source}. Ką pakeitėte patys, lieka
              </Typography>
            )}
            {recalc && exported > 0 && (
              <FormControlLabel
                sx={{ mt: 1.5 }}
                control={<Switch checked={includeExported} onChange={(e) => setIncludeExported(e.target.checked)} sx={darkSwitch} />}
                label="Perskaičiuoti ir eksportuotas"
              />
            )}
            {recalc && includeExported && (
              <Alert severity="warning" sx={{ mt: 1 }}>
                Ištrinkite senas šių sąskaitų versijas apskaitos programoje ir eksportuokite iš naujo
              </Alert>
            )}
            {recalc && preview && !nothing && (
              <Typography variant="caption" color="text.secondary" sx={{ display: "block", mt: 1.5 }}>
                Suma, data ir apmokėjimai nesikeičia, o numeris keičiasi tik tada, kai tinka kita serija. Neperskaičiuokite laikotarpio, kurio PVM jau deklaruotas
              </Typography>
            )}
            {short && (
              <Alert severity="warning" sx={{ mt: 2 }}>
                {preview.affordable > 0
                  ? `Kreditų užteks ${preview.affordable} iš ${total} dokumentų. Likusius galėsite ${etsy ? "sukurti" : "sinchronizuoti"} papildę kreditus`
                  : "Nepakanka kreditų"}
              </Alert>
            )}
            {!recalc && preview?.shop_invoices > 0 && (
              <Alert severity="warning" sx={{ mt: 2 }}>
                Užsakymų, kuriems sąskaitą jau išrašė pati parduotuvė: {preview.shop_invoices}. Sukūrę čia, tam pačiam pardavimui turėsite dvi sąskaitas. Sąskaitų išrašymą parduotuvėje išjunkite
              </Alert>
            )}
            {!recalc && preview?.vat_unexpected > 0 && (
              <Alert severity="warning" sx={{ mt: 2 }}>
                Užsakymų, kuriuose parduotuvė paėmė PVM, nors įmonė nurodyta kaip ne PVM mokėtoja: {preview.vat_unexpected}. Sąskaitos bus be PVM visai sumai. Patikrinkite nustatymus čia ir parduotuvėje
              </Alert>
            )}
            {!recalc && preview?.vat_missing > 0 && (
              <Alert severity="info" sx={{ mt: 2 }}>
                Užsakymų Lietuvos pirkėjams be PVM: {preview.vat_missing}. Jei prekei nenurodytas 0 %, PVM išskaičiuosime iš sumokėtos sumos
              </Alert>
            )}
            {preview?.history_warning && (
              <Alert severity="info" sx={{ mt: 2 }}>
                Shopify leidžia gauti tik paskutinių 60 dienų užsakymus. Senesni čia nerodomi
              </Alert>
            )}
            {!recalc && preview && total > 0 && (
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
              sx={{ height: 8, borderRadius: 4, mb: 1.5, bgcolor: C.line, "& .MuiLinearProgress-bar": { bgcolor: C.dark } }}
            />
            <Typography variant="body2" sx={{ fontWeight: 600 }}>
              {sync.total ? `${text.progress}: ${sync.processed} iš ${sync.total}` : "Ruošiamasi..."}
            </Typography>
            <Typography variant="caption" color="text.secondary">
              Langą galite uždaryti, darbas tęsis
            </Typography>
          </Box>
        )}

        {started && !running && (
          <>
            {sync.status === "done" && <Alert severity="success" sx={{ mb: 1.5 }}>{text.done}</Alert>}
            {sync.status === "no_credits" && (
              <Alert severity="warning" sx={{ mb: 1.5 }}>Pritrūko kreditų. Papildykite ir {etsy ? "tęskite" : "sinchronizuokite dar kartą"}</Alert>
            )}
            {sync.status === "failed" && (
              <Alert severity="error" sx={{ mb: 1.5 }}>{sync.error || "Darbas nutrūko. Bandykite dar kartą"}</Alert>
            )}
            <Row label={recalc ? "Pakeista sąskaitų" : "Sukurta sąskaitų"} value={sync.created_count} strong />
            {recalc && sync.status === "done" && (
              <Row label="Jau atitiko nustatymus" value={sync.processed - sync.created_count - sync.review_count} />
            )}
            {sync.review_count > 0 && (
              <Row label={recalc ? "Nepakeista" : "Reikia patikrinti"} value={sync.review_count} strong color="warning.dark" />
            )}
            {!recalc && <Row label="Panaudota kreditų" value={credits(sync.credits_used)} />}
            {sync.details?.slice(0, 5).map((item) => (
              <Typography key={`${item.order_name}${item.reason}`} variant="body2" color="text.secondary" sx={{ mt: 1 }}>
                {item.order_name && <b>{item.order_name} </b>}{item.reason}
              </Typography>
            ))}
            {sync.details?.length > 5 && (
              <Typography variant="body2" color="text.secondary" sx={{ mt: 1 }}>
                Dar {sync.details.length - 5}. Visus rasite {store.platform === "shopify" ? "sinchronizavimo istorijoje" : "istorijoje"}
              </Typography>
            )}
          </>
        )}
      </DialogContent>

      <DialogActions sx={{ px: 3, pb: 2.5, flexWrap: "wrap", rowGap: 1 }}>
        <Button onClick={onClose} sx={textBtn}>{started ? "Uždaryti" : "Atšaukti"}</Button>
        {!started && short && (
          <Button component={RouterLink} to="/papildyti" sx={preview.affordable > 0 ? lineBtn : mainBtn}>
            Papildyti
          </Button>
        )}
        {!started && !(short && preview.affordable === 0) && (
          <Button variant="contained" onClick={start} disabled={starting || !preview || total === 0} sx={mainBtn}>
            {starting ? "Pradedama..." : short ? `${text.action} ${preview.affordable}` : text.action}
          </Button>
        )}
        {started && !running && sync.created_count > 0 && (
          <Button component={RouterLink} to="/israsymas" variant="contained" sx={mainBtn}>Peržiūrėti sąskaitas</Button>
        )}
      </DialogActions>
    </Dialog>
  );
}
