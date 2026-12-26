import { useCallback, useEffect, useState } from "react";
import { Navigate, Link as RouterLink } from "react-router-dom";
import {
  Alert, Box, Button, Chip, CircularProgress, FormControlLabel, Grid2, MenuItem, Paper,
  Stack, Switch, TextField, ToggleButton, ToggleButtonGroup, Typography,
} from "@mui/material";
import SyncIcon from "@mui/icons-material/Sync";
import LtDatePicker from "../components/LtDatePicker";
import ShopifySyncDialog from "../components/ShopifySyncDialog";
import { getShopifyToken, setShopifyToken } from "../components/ShopifyLinkReturn";
import { shopifyApi, shopifyError } from "../api/shopify";
import { useAuth } from "../contexts/useAuth";
import { useCompanyProfiles } from "../contexts/useCompanyProfiles";

const SELECT_PROPS = { MenuProps: { disableScrollLock: true } };
const pad = (n) => String(n).padStart(2, "0");
const monthStart = () => {
  const d = new Date();
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-01`;
};
const dateTime = (v) => new Date(v).toLocaleString("lt-LT", { dateStyle: "short", timeStyle: "short" });

const Loader = () => (
  <Box sx={{ display: "flex", justifyContent: "center", py: 6 }}><CircularProgress size={28} /></Box>
);

// ──── Susiejimas ────
function LinkStore({ token, profiles, activeId, onLinked, onCancel }) {
  const [shop, setShop] = useState("");
  const [companyId, setCompanyId] = useState(activeId || profiles[0]?.id || "");
  const [importFrom, setImportFrom] = useState(monthStart());
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    let alive = true;
    shopifyApi.linkInfo(token)
      .then((r) => alive && setShop(r.shop))
      .catch((e) => alive && setError(shopifyError(e)));
    return () => { alive = false; };
  }, [token]);

  const save = async () => {
    setSaving(true);
    setError("");
    try {
      await shopifyApi.link({ token, company_profile_id: companyId, import_from: importFrom || null });
      await onLinked(companyId);
    } catch (e) {
      setError(shopifyError(e, "Nepavyko susieti parduotuvės"));
      setSaving(false);
    }
  };

  return (
    <Paper sx={{ p: 3, mb: 3 }}>
      <Typography variant="h6" sx={{ fontWeight: 600 }}>Susieti parduotuvę</Typography>
      {shop && <Typography color="text.secondary" sx={{ mb: 2.5, overflowWrap: "anywhere" }}>{shop}</Typography>}
      {!shop && !error && <Loader />}
      {shop && (
        <Grid2 container spacing={2}>
          <Grid2 size={{ xs: 12, sm: 7 }}>
            <TextField
              select fullWidth size="small" label="Įmonė" value={companyId}
              onChange={(e) => setCompanyId(e.target.value)}
              slotProps={{ select: SELECT_PROPS }}
              helperText="Šios įmonės vardu bus išrašomos sąskaitos"
            >
              {profiles.map((p) => <MenuItem key={p.id} value={p.id}>{p.name}</MenuItem>)}
            </TextField>
          </Grid2>
          <Grid2 size={{ xs: 12, sm: 5 }}>
            <LtDatePicker label="Importuoti užsakymus nuo" value={importFrom} onChange={(v) => setImportFrom(v || "")} />
          </Grid2>
        </Grid2>
      )}
      {error && <Alert severity="error" sx={{ mt: 2 }}>{error}</Alert>}
      <Stack direction="row" spacing={1.5} sx={{ mt: 2.5 }}>
        {shop && (
          <Button variant="contained" onClick={save} disabled={saving || !companyId}>
            {saving ? "Susiejama..." : "Susieti"}
          </Button>
        )}
        <Button onClick={onCancel} disabled={saving}>{shop ? "Atšaukti" : "Uždaryti"}</Button>
      </Stack>
    </Paper>
  );
}

// ──── Ką reikia patikrinti ────
function ReviewList({ store, refreshKey }) {
  const [docs, setDocs] = useState([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(null);

  useEffect(() => {
    let alive = true;
    shopifyApi.documents(store.id, { status: "review" })
      .then((r) => alive && setDocs(r))
      .catch(() => alive && setError("Nepavyko gauti sąrašo"));
    return () => { alive = false; };
  }, [store.id, refreshKey]);

  const skip = async (doc) => {
    if (!window.confirm(`Praleisti užsakymą ${doc.order_name}? Sąskaita jam nebus kuriama.`)) return;
    setBusy(doc.id);
    setError("");
    try {
      await shopifyApi.skip(store.id, doc.id);
      setDocs((prev) => prev.filter((d) => d.id !== doc.id));
    } catch (e) {
      setError(shopifyError(e));
    } finally {
      setBusy(null);
    }
  };

  if (!docs.length && !error) return null;
  return (
    <Paper sx={{ p: 3, mb: 3 }}>
      <Typography variant="h6" sx={{ fontWeight: 600 }}>Reikia patikrinti</Typography>
      <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>
        Šiems užsakymams sąskaitos nesukurtos. Pataisykite priežastį ir sinchronizuokite dar kartą, arba išrašykite sąskaitą patys ir užsakymą praleiskite
      </Typography>
      {error && <Alert severity="error" sx={{ mb: 1.5 }}>{error}</Alert>}
      {docs.map((doc) => (
        <Box
          key={doc.id}
          sx={{ display: "flex", alignItems: "center", gap: 2, py: 1.25, borderTop: "1px solid", borderColor: "divider" }}
        >
          <Box sx={{ flex: 1, minWidth: 0 }}>
            <Typography variant="body2" sx={{ fontWeight: 600 }}>
              {doc.order_name} {doc.kind === "refund" && "(grąžinimas)"}
            </Typography>
            <Typography variant="body2" color="text.secondary" sx={{ overflowWrap: "anywhere" }}>{doc.reason}</Typography>
          </Box>
          <Button size="small" onClick={() => skip(doc)} disabled={busy === doc.id}>Praleisti</Button>
        </Box>
      ))}
    </Paper>
  );
}

// ──── Nustatymai ────
const FIELDS = [
  "import_from", "sf_series", "credit_series", "vat_payer_mode", "vat_payer_until", "former_vat_code",
  "vat_country_source", "oss_enabled", "buyer_vat_attribute",
];
const toForm = (store) => ({
  ...Object.fromEntries(FIELDS.map((k) => [k, store[k] ?? ""])),
  former_vat_code: store.former_vat_code || store.company_vat_code || "",
});
// Kas keičia pačias sąskaitas
const INVOICE_FIELDS = FIELDS.filter((k) => k !== "import_from");

// Kol vartotojas nepasirinko pats, sprendžiame pagal įmonės profilį
const payerStatus = (store) => {
  if (store.vat_payer_mode === "non_payer") return "no";
  if (store.vat_payer_until) return "former";
  return store.vat_payer_mode === "payer" || store.company_vat_code ? "yes" : "no";
};
const PAYER_HINT = {
  yes: "PVM išskaičiuojamas iš sumos, kurią sumokėjo pirkėjas, net jei Shopify jo nerodo",
  no: "Sąskaitos išrašomos be PVM",
  former: "Iki nurodytos datos sąskaitos su PVM, vėliau - be PVM",
};
const SERIES_TYPES = { yes: ["pvm_saskaita"], no: ["saskaita"], former: ["pvm_saskaita", "saskaita"] };

function StoreSettings({ store, onSaved, onRecalc }) {
  const [form, setForm] = useState(() => toForm(store));
  const [payer, setPayer] = useState(() => payerStatus(store));
  const [series, setSeries] = useState([]);
  const [errors, setErrors] = useState({});
  const [message, setMessage] = useState(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    let alive = true;
    shopifyApi.series().then((r) => alive && setSeries(r)).catch(() => {});
    return () => { alive = false; };
  }, [store.id]);

  const set = (key) => (value) => {
    setForm((prev) => ({ ...prev, [key]: value }));
    setErrors((prev) => ({ ...prev, [key]: undefined }));
    setMessage(null);
  };
  const field = (key) => ({
    fullWidth: true,
    size: "small",
    value: form[key],
    onChange: (e) => set(key)(e.target.value),
    error: Boolean(errors[key]),
    helperText: errors[key]?.[0],
  });
  const seriesField = (key, label, types) => {
    const options = series.filter((s) => types.includes(s.invoice_type)).map((s) => s.prefix);
    if (form[key] && !series.some((x) => x.prefix === form[key])) options.unshift(form[key]);
    return (
      <TextField select label={label} slotProps={{ select: { ...SELECT_PROPS, displayEmpty: true }, inputLabel: { shrink: true } }} {...field(key)} value={options.includes(form[key]) ? form[key] : ""}>
        <MenuItem value="">Numatytoji serija</MenuItem>
        {options.map((p) => <MenuItem key={p} value={p}>{p}</MenuItem>)}
      </TextField>
    );
  };

  const save = async () => {
    const vat = payer !== "no";
    const missing = {};
    if (vat && !form.former_vat_code.trim()) missing.former_vat_code = ["Įrašykite PVM kodą"];
    if (payer === "former" && !form.vat_payer_until) missing.vat_payer_until = ["Nurodykite datą"];
    setErrors(missing);
    setMessage(null);
    if (Object.keys(missing).length) return;

    const chosen = series.find((x) => x.prefix === form.sf_series);
    setSaving(true);
    try {
      const saved = await shopifyApi.update(store.id, {
        ...form,
        import_from: form.import_from || null,
        sf_series: !chosen || SERIES_TYPES[payer].includes(chosen.invoice_type) ? form.sf_series : "",
        vat_payer_mode: vat ? "payer" : "non_payer",
        vat_payer_until: payer === "former" ? form.vat_payer_until : null,
        former_vat_code: vat ? form.former_vat_code : "",
        oss_enabled: vat && Boolean(form.oss_enabled),
      });
      const recalc = saved.created_count > 0 && INVOICE_FIELDS.some((k) => (saved[k] ?? "") !== (store[k] ?? ""));
      setForm(toForm(saved));
      setPayer(payerStatus(saved));
      setMessage({
        severity: "success",
        recalc,
        text: recalc
          ? "Nustatymai išsaugoti ir bus taikomi naujiems užsakymams. Jau sukurtas sąskaitas galite perskaičiuoti nemokamai"
          : "Nustatymai išsaugoti",
      });
      onSaved();
    } catch (e) {
      const d = e?.response?.data;
      if (e?.response?.status === 400 && d && !d.detail) {
        setErrors(d);
        setMessage({ severity: "error", text: "Patikrinkite pažymėtus laukus" });
      } else {
        setMessage({ severity: "error", text: shopifyError(e, "Nepavyko išsaugoti") });
      }
    } finally {
      setSaving(false);
    }
  };

  const title = (text) => (
    <Typography variant="subtitle2" sx={{ fontWeight: 600, mt: 3, mb: 1.5 }}>{text}</Typography>
  );

  return (
    <Paper sx={{ p: 3, mb: 3 }}>
      <Typography variant="h6" sx={{ fontWeight: 600 }}>Nustatymai</Typography>

      {title("Sąskaitos")}
      <Grid2 container spacing={2}>
        <Grid2 size={{ xs: 12, sm: 4 }}>{seriesField("sf_series", "Sąskaitų serija", SERIES_TYPES[payer])}</Grid2>
        <Grid2 size={{ xs: 12, sm: 4 }}>{seriesField("credit_series", "Kreditinių serija", ["kreditine"])}</Grid2>
        <Grid2 size={{ xs: 12, sm: 4 }}>
          <LtDatePicker
            label="Importuoti užsakymus nuo"
            value={form.import_from}
            onChange={(v) => set("import_from")(v || "")}
            error={Boolean(errors.import_from)}
            helperText={errors.import_from?.[0]}
          />
        </Grid2>
      </Grid2>

      {title("Ar įmonė PVM mokėtoja?")}
      <ToggleButtonGroup
        exclusive
        size="small"
        color="primary"
        value={payer}
        onChange={(_, v) => {
          if (!v) return;
          setPayer(v);
          setErrors({});
          setMessage(null);
        }}
        sx={{ "& .MuiToggleButton-root": { textTransform: "none", px: 2 } }}
      >
        <ToggleButton value="yes">Taip</ToggleButton>
        <ToggleButton value="no">Ne</ToggleButton>
        <ToggleButton value="former">Buvo, bet išsiregistravo</ToggleButton>
      </ToggleButtonGroup>
      <Typography variant="body2" color="text.secondary" sx={{ mt: 1 }}>{PAYER_HINT[payer]}</Typography>

      {payer !== "no" && (
        <>
          <Grid2 container spacing={2} sx={{ mt: 2 }}>
            <Grid2 size={{ xs: 12, sm: 4 }}>
              <TextField label="PVM kodas" placeholder="LT..." {...field("former_vat_code")} />
            </Grid2>
            {payer === "former" && (
              <Grid2 size={{ xs: 12, sm: 4 }}>
                <LtDatePicker
                  label="PVM mokėtoja iki (imtinai)"
                  value={form.vat_payer_until}
                  onChange={(v) => set("vat_payer_until")(v || "")}
                  error={Boolean(errors.vat_payer_until)}
                  helperText={errors.vat_payer_until?.[0]}
                />
              </Grid2>
            )}
            <Grid2 size={{ xs: 12, sm: 4 }}>
              <TextField select label="PVM tarifas pagal" slotProps={{ select: SELECT_PROPS }} {...field("vat_country_source")}>
                <MenuItem value="shipping">Pristatymo šalį</MenuItem>
                <MenuItem value="billing">Mokėtojo šalį</MenuItem>
              </TextField>
            </Grid2>
          </Grid2>
          <FormControlLabel
            sx={{ mt: 1.5 }}
            control={<Switch checked={Boolean(form.oss_enabled)} onChange={(e) => set("oss_enabled")(e.target.checked)} />}
            label="Taikau OSS (parduodu ES gyventojams jų šalies PVM tarifu)"
          />
          {title("Pirkėjai įmonės")}
          <Grid2 container spacing={2}>
            <Grid2 size={{ xs: 12, sm: 6 }}>
              <TextField
                label="Užsakymo laukas su PVM kodu"
                placeholder="pvz. VAT number"
                {...field("buyer_vat_attribute")}
                helperText={errors.buyer_vat_attribute?.[0] || "Jei pirkėjas PVM kodą įveda užsakymo metu. Kitu atveju palikite tuščią"}
              />
            </Grid2>
          </Grid2>
        </>
      )}

      {message && (
        <Alert
          severity={message.severity}
          sx={{ mt: 2.5 }}
          action={message.recalc && <Button color="inherit" size="small" onClick={onRecalc}>Perskaičiuoti</Button>}
        >
          {message.text}
        </Alert>
      )}
      <Button variant="contained" onClick={save} disabled={saving} sx={{ mt: 2.5 }}>
        {saving ? "Saugoma..." : "Išsaugoti"}
      </Button>
    </Paper>
  );
}

// ──── Parduotuvė ────
function StoreCard({ store, onSync, onRecalc, onUnlinked }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const unlink = async () => {
    if (!window.confirm("Atsieti parduotuvę? Jau sukurtos sąskaitos liks.")) return;
    setBusy(true);
    setError("");
    try {
      await shopifyApi.unlink(store.id);
      onUnlinked();
    } catch (e) {
      setError(shopifyError(e, "Nepavyko atsieti"));
      setBusy(false);
    }
  };

  return (
    <Paper sx={{ p: 3, mb: 3 }}>
      <Box sx={{ display: "flex", alignItems: "center", gap: 2, flexWrap: "wrap" }}>
        <Box sx={{ flex: "1 1 260px", minWidth: 0 }}>
          <Box sx={{ display: "flex", alignItems: "center", gap: 1, flexWrap: "wrap" }}>
            <Typography sx={{ fontWeight: 700, overflowWrap: "anywhere" }}>{store.shop_domain}</Typography>
            {!store.is_installed && <Chip size="small" color="error" variant="outlined" label="Programėlė pašalinta" />}
          </Box>
          <Typography variant="body2" color="text.secondary">
            {store.company_name}
            <br />
            {store.last_sync_at ? `Sinchronizuota ${dateTime(store.last_sync_at)}` : "Dar nesinchronizuota"}
          </Typography>
        </Box>
        <Stack direction="row" sx={{ flexWrap: "wrap", gap: 1 }}>
          <Button color="error" onClick={unlink} disabled={busy}>Atsieti</Button>
          {store.created_count > 0 && (
            <Button onClick={onRecalc} disabled={!store.is_installed || busy}>Perskaičiuoti</Button>
          )}
          <Button variant="contained" startIcon={<SyncIcon />} onClick={onSync} disabled={!store.is_installed || busy}>
            Sinchronizuoti
          </Button>
        </Stack>
      </Box>
      {!store.is_installed && (
        <Alert severity="warning" sx={{ mt: 2 }}>
          DokSkeno programėlė pašalinta iš Shopify. Įdiekite ją iš naujo, kad galėtumėte sinchronizuoti užsakymus
        </Alert>
      )}
      {error && <Alert severity="error" sx={{ mt: 2 }}>{error}</Alert>}
    </Paper>
  );
}

export default function ShopifyPage() {
  const { isAuthenticated, loading: authLoading } = useAuth();
  const { profiles, activeId, initialized, switchCompany } = useCompanyProfiles();
  const [token, setToken] = useState(getShopifyToken);
  const [stores, setStores] = useState(null);
  const [error, setError] = useState("");
  const [dialog, setDialog] = useState(null);
  const [refreshKey, setRefreshKey] = useState(0);

  const load = useCallback(async () => {
    try {
      setStores(await shopifyApi.stores());
      setError("");
    } catch (e) {
      setStores((prev) => prev || []);
      setError(shopifyError(e, "Nepavyko gauti parduotuvių"));
    }
    setRefreshKey((k) => k + 1);
  }, []);

  useEffect(() => {
    if (!isAuthenticated || !initialized) return;
    setStores(null);
    setDialog(null);
    load();
  }, [isAuthenticated, initialized, activeId, load]);

  const clearToken = () => {
    setShopifyToken("");
    setToken("");
  };

  if (authLoading) return <Loader />;
  if (!isAuthenticated) return <Navigate to="/prisijungti" replace />;
  if (!initialized) return <Loader />;

  const companies = profiles.filter((p) => !p.archived_at);

  return (
    <Box sx={{ maxWidth: 900, mx: "auto", px: { xs: 2, sm: 3 }, py: 4 }}>
      <Typography variant="h5" component="h1" sx={{ fontWeight: 700, mb: 0.5 }}>Shopify</Typography>
      <Typography color="text.secondary" sx={{ mb: 3 }}>
        Iš apmokėtų užsakymų sukuriamos sąskaitos, iš grąžinimų - kreditinės
      </Typography>

      {companies.length === 0 ? (
        <Paper sx={{ p: 3 }}>
          <Typography sx={{ mb: 2 }}>Pirmiausia pridėkite įmonę, kurios vardu bus išrašomos sąskaitos</Typography>
          <Button component={RouterLink} to="/profiliai" variant="contained">Pridėti įmonę</Button>
        </Paper>
      ) : (
        <>
          {token && (
            <LinkStore
              token={token}
              profiles={companies}
              activeId={activeId}
              onCancel={clearToken}
              onLinked={async (companyId) => {
                clearToken();
                if (companyId !== activeId) await switchCompany(companyId);
                else await load();
              }}
            />
          )}
          {error && <Alert severity="error" sx={{ mb: 3 }}>{error}</Alert>}
          {!stores && <Loader />}
          {stores?.length === 0 && !token && !error && (
            <Paper sx={{ p: 3 }}>
              <Typography sx={{ fontWeight: 600, mb: 1 }}>Šiai įmonei Shopify parduotuvė nesusieta</Typography>
              <Typography variant="body2" color="text.secondary">
                Shopify paskyroje įdiekite DokSkeno programėlę, atidarykite ją ir paspauskite „Susieti su DokSkenu“
              </Typography>
            </Paper>
          )}
          {stores?.map((store) => (
            <Box key={store.id}>
              <StoreCard store={store} onSync={() => setDialog({ store, mode: "import" })} onRecalc={() => setDialog({ store, mode: "recalc" })} onUnlinked={load} />
              <ReviewList store={store} refreshKey={refreshKey} />
              <StoreSettings store={store} onSaved={load} onRecalc={() => setDialog({ store, mode: "recalc" })} />
            </Box>
          ))}
        </>
      )}

      {dialog && <ShopifySyncDialog {...dialog} onClose={() => setDialog(null)} onDone={load} />}
    </Box>
  );
}
