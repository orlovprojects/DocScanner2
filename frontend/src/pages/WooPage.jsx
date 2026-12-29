import { useCallback, useEffect, useRef, useState } from "react";
import { Navigate, Link as RouterLink, useNavigate, useSearchParams } from "react-router-dom";
import { Alert, Box, Button, Collapse, Grid2, MenuItem, Stack, TextField, Typography } from "@mui/material";
import AddIcon from "@mui/icons-material/Add";
import ExpandMoreIcon from "@mui/icons-material/ExpandMore";
import SyncIcon from "@mui/icons-material/Sync";
import LtDatePicker from "../components/LtDatePicker";
import ShopifySyncDialog from "../components/ShopifySyncDialog";
import VideoButton from "../components/VideoButton";
import { C, card, dangerBtn, heading, hint, inputs, lineBtn, mainBtn, textBtn } from "../components/shopifyStyles";
import { Loader, ReviewList, StoreTabs } from "./ShopifyPage";
import { shopifyApi, shopifyError } from "../api/shopify";
import { useAuth } from "../contexts/useAuth";
import { useCompanyProfiles } from "../contexts/useCompanyProfiles";

// Įklijuokite YouTube nuorodą. Kol tuščia, video mygtukas nerodomas
const VIDEO_URL = "";

const PATH = "/integracijos/woocommerce";
const pad = (n) => String(n).padStart(2, "0");
const monthStart = () => {
  const d = new Date();
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-01`;
};
const dateTime = (v) => new Date(v).toLocaleString("lt-LT", { dateStyle: "short", timeStyle: "short" });

// ──── Prijungimas ────
function ConnectStore({ store, profiles, activeId, onLinked, onCancel }) {
  const [url, setUrl] = useState(store?.title || "");
  const [companyId, setCompanyId] = useState(store?.company_profile || activeId || profiles[0]?.id || "");
  const [importFrom, setImportFrom] = useState(store?.import_from || monthStart());
  const [manual, setManual] = useState(false);
  const [keys, setKeys] = useState({ consumer_key: "", consumer_secret: "" });
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  const save = async (e) => {
    e.preventDefault();
    if (!url.trim()) {
      setError("Įrašykite parduotuvės adresą");
      return;
    }
    if (manual && !(keys.consumer_key.trim() && keys.consumer_secret.trim())) {
      setError("Įrašykite abu raktus");
      return;
    }
    setSaving(true);
    setError("");
    try {
      const result = await shopifyApi.wooConnect({
        url, company_profile_id: companyId, import_from: importFrom || null, ...(manual ? keys : {}),
      });
      if (result.authorize_url) {
        window.location.assign(result.authorize_url);
        return;
      }
      await onLinked(companyId);
    } catch (err) {
      setError(shopifyError(err, "Nepavyko prijungti parduotuvės"));
      setSaving(false);
    }
  };

  const keyField = (name, label) => (
    <Grid2 size={{ xs: 12, sm: 6 }}>
      <TextField
        fullWidth size="small" label={label} value={keys[name]}
        onChange={(e) => setKeys((prev) => ({ ...prev, [name]: e.target.value }))}
        slotProps={{ htmlInput: { autoComplete: "off", spellCheck: false, maxLength: 100 } }}
      />
    </Grid2>
  );

  return (
    <Box component="form" noValidate onSubmit={save} sx={{ ...card, ...inputs, px: { xs: 2, sm: 3 }, py: 2.5, mb: 3 }}>
      <Typography component="h2" sx={heading}>{store ? "Atnaujinkite prieigą" : "Prijunkite WooCommerce parduotuvę"}</Typography>
      <Grid2 container spacing={2} sx={{ mt: 2.5 }}>
        <Grid2 size={{ xs: 12, sm: store ? 12 : 4 }}>
          <TextField
            fullWidth size="small" label="Parduotuvės adresas" placeholder="parduotuve.lt" value={url} disabled={Boolean(store)}
            onChange={(e) => {
              setUrl(e.target.value);
              setError("");
            }}
            slotProps={{ htmlInput: { inputMode: "url", autoCapitalize: "none", spellCheck: false, maxLength: 240 } }}
          />
        </Grid2>
        {!store && (
          <>
            <Grid2 size={{ xs: 12, sm: 4 }}>
              <TextField
                select fullWidth size="small" label="Įmonė" value={companyId}
                onChange={(e) => setCompanyId(e.target.value)}
                slotProps={{ select: { MenuProps: { disableScrollLock: true } } }}
              >
                {profiles.map((p) => <MenuItem key={p.id} value={p.id}>{p.name}</MenuItem>)}
              </TextField>
            </Grid2>
            <Grid2 size={{ xs: 12, sm: 4 }}>
              <LtDatePicker label="Importuoti užsakymus nuo" value={importFrom} onChange={(v) => setImportFrom(v || "")} />
            </Grid2>
          </>
        )}
      </Grid2>
      <Collapse in={manual}>
        <Box sx={{ pt: 2.5 }}>
          <Typography sx={{ ...hint, mb: 2 }}>WooCommerce → Settings → Advanced → REST API → Add key, teisė Read</Typography>
          <Grid2 container spacing={2}>
            {keyField("consumer_key", "Consumer key")}
            {keyField("consumer_secret", "Consumer secret")}
          </Grid2>
        </Box>
      </Collapse>
      {error && <Alert severity="error" sx={{ mt: 2 }}>{error}</Alert>}
      <Stack direction="row" sx={{ mt: 2.5, flexWrap: "wrap", gap: 1 }}>
        <Button type="submit" variant="contained" disabled={saving || !companyId} sx={mainBtn}>
          {saving ? "Jungiamasi..." : "Prijungti"}
        </Button>
        <Button
          onClick={() => {
            setManual(!manual);
            setError("");
          }}
          disabled={saving}
          aria-expanded={manual}
          endIcon={<ExpandMoreIcon sx={{ transform: manual ? "rotate(180deg)" : "none", transition: "transform .2s" }} />}
          sx={textBtn}
        >
          Turiu API raktus
        </Button>
        {onCancel && <Button onClick={onCancel} disabled={saving} sx={textBtn}>Atšaukti</Button>}
      </Stack>
    </Box>
  );
}

// ──── Parduotuvė ────
function StoreCard({ store, onSync, onRecalc, onReconnect, onChanged }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const remove = async () => {
    if (!window.confirm("Atjungti parduotuvę? Jau sukurtos sąskaitos liks. Prieigos raktą DokSkenas galite ištrinti ir WooCommerce nustatymuose.")) return;
    setBusy(true);
    setError("");
    try {
      await shopifyApi.unlink(store.id);
      onChanged();
    } catch (e) {
      setError(shopifyError(e, "Nepavyko atjungti parduotuvės"));
      setBusy(false);
    }
  };

  return (
    <Box sx={{ ...card, px: { xs: 2, sm: 3 }, py: 2.5, mb: 3 }}>
      <Box sx={{ display: "flex", alignItems: "center", gap: 2, flexWrap: "wrap" }}>
        <Box sx={{ flex: "1 1 260px", minWidth: 0 }}>
          <Typography component="h2" sx={{ ...heading, overflowWrap: "anywhere" }}>{store.title}</Typography>
          <Typography sx={{ ...hint, mt: 0.25 }}>
            {store.company_name}
            {store.last_sync_at && <><br />Sinchronizuota {dateTime(store.last_sync_at)}</>}
          </Typography>
        </Box>
        <Box
          sx={{
            display: { xs: "grid", sm: "flex" }, gridTemplateColumns: "auto 1fr", gap: 1, width: { xs: "100%", sm: "auto" },
            "& > :last-child": { gridColumn: "1 / -1", gridRow: 1 },
          }}
        >
          <Button onClick={remove} disabled={busy} sx={dangerBtn}>Atjungti</Button>
          {store.is_installed && store.created_count > 0 && <Button onClick={onRecalc} disabled={busy} sx={lineBtn}>Perskaičiuoti</Button>}
          {store.is_installed ? (
            <Button variant="contained" startIcon={<SyncIcon />} onClick={onSync} disabled={busy} sx={mainBtn}>Sinchronizuoti</Button>
          ) : (
            <Button variant="contained" onClick={onReconnect} disabled={busy} sx={mainBtn}>Atnaujinti prieigą</Button>
          )}
        </Box>
      </Box>
      {!store.is_installed && (
        <Alert severity="warning" sx={{ mt: 2 }}>Parduotuvė nebepriima DokSkeno prieigos rakto</Alert>
      )}
      {error && <Alert severity="error" sx={{ mt: 2 }}>{error}</Alert>}
    </Box>
  );
}

export default function WooPage() {
  const { isAuthenticated, loading: authLoading } = useAuth();
  const { profiles, activeId, initialized, switchCompany } = useCompanyProfiles();
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const [connecting, setConnecting] = useState(null);     // true - nauja, parduotuvė - atnaujinama prieiga
  const [stores, setStores] = useState(null);
  const [error, setError] = useState("");
  const [dialog, setDialog] = useState(null);
  const [refreshKey, setRefreshKey] = useState(0);
  const [returned] = useState(() => ({ token: params.get("user_id") || "", ok: params.get("success") === "1" }));
  const [finishing, setFinishing] = useState(Boolean(returned.token && returned.ok));
  const [finishError, setFinishError] = useState(returned.token && !returned.ok ? "Prieiga nesuteikta. Norėdami prijungti, WooCommerce lange paspauskite „Approve“" : "");
  const finishStarted = useRef(false);

  const load = useCallback(async () => {
    try {
      setStores(await shopifyApi.wooStores());
      setError("");
    } catch (e) {
      setStores((prev) => prev || []);
      setError(shopifyError(e, "Nepavyko gauti parduotuvių"));
    }
    setRefreshKey((k) => k + 1);
  }, []);

  const linked = useCallback(async (companyId) => {
    if (companyId && companyId !== activeId) await switchCompany(companyId);
    else {
      await load();
      setConnecting(null);
    }
  }, [activeId, switchCompany, load]);

  // ─── Vartotojas grįžo iš parduotuvės ───
  useEffect(() => {
    if (!returned.token || !isAuthenticated || !initialized || finishStarted.current) return;
    finishStarted.current = true;
    navigate(PATH, { replace: true });
    if (!returned.ok) return;
    shopifyApi.wooFinish(returned.token)
      .then((store) => linked(store.company_profile))
      .catch((e) => setFinishError(shopifyError(e, "Nepavyko prijungti parduotuvės")))
      .finally(() => setFinishing(false));
  }, [returned, isAuthenticated, initialized, navigate, linked]);

  useEffect(() => {
    if (!isAuthenticated || !initialized) return;
    setStores(null);
    setDialog(null);
    setConnecting(null);
    load();
  }, [isAuthenticated, initialized, activeId, load]);

  if (authLoading) return <Loader />;
  if (!isAuthenticated) return <Navigate to="/prisijungti" replace />;
  if (!initialized) return <Loader />;

  const companies = profiles.filter((p) => !p.archived_at);
  const open = (value) => {
    setConnecting(value);
    window.scrollTo({ top: 0 });
  };

  return (
    <Box sx={{ bgcolor: "#F7F8FA", minHeight: "100vh" }}>
      <Box sx={{ maxWidth: 1080, mx: "auto", px: { xs: 1.5, sm: 3 }, pt: { xs: 3, md: 5 }, pb: 8 }}>
        <Box sx={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 2, mb: { xs: 2, md: 3 } }}>
          <Typography component="h1" sx={{ fontSize: { xs: 26, md: 34 }, fontWeight: 800, color: C.text, letterSpacing: "-.02em", lineHeight: 1.2 }}>
            WooCommerce
          </Typography>
          <VideoButton url={VIDEO_URL} />
        </Box>

        {companies.length === 0 ? (
          <Box sx={{ ...card, p: 3 }}>
            <Typography sx={{ mb: 2, color: C.text }}>Pirmiausia pridėkite įmonę, kurios vardu bus išrašomos sąskaitos</Typography>
            <Button component={RouterLink} to="/profiliai" variant="contained" sx={mainBtn}>Pridėti įmonę</Button>
          </Box>
        ) : finishing ? (
          <Loader />
        ) : (
          <>
            {finishError && <Alert severity="error" sx={{ mb: 3 }}>{finishError}</Alert>}
            {(connecting || (stores?.length === 0 && !error)) && (
              <ConnectStore
                key={connecting?.id || "new"}
                store={connecting?.id ? connecting : null}
                profiles={companies}
                activeId={activeId}
                onCancel={connecting ? () => setConnecting(null) : null}
                onLinked={linked}
              />
            )}
            {error && <Alert severity="error" sx={{ mb: 3 }}>{error}</Alert>}
            {!stores && <Loader />}
            {stores?.map((store) => (
              <Box key={store.id}>
                <StoreCard
                  store={store}
                  onSync={() => setDialog({ store, mode: "import" })}
                  onRecalc={() => setDialog({ store, mode: "recalc" })}
                  onReconnect={() => open(store)}
                  onChanged={load}
                />
                <ReviewList store={store} refreshKey={refreshKey} />
                <StoreTabs store={store} refreshKey={refreshKey} onSaved={load} onRecalc={() => setDialog({ store, mode: "recalc" })} />
              </Box>
            ))}
            {stores?.length > 0 && !connecting && (
              <Button startIcon={<AddIcon />} onClick={() => open(true)} sx={textBtn}>Prijungti kitą parduotuvę</Button>
            )}
          </>
        )}

        {dialog && (
          <ShopifySyncDialog
            {...dialog}
            onClose={() => {
              setDialog(null);
              load();     // jei raktai atšaukti, kortelėje atsiras „Atnaujinti prieigą“
            }}
            onDone={load}
          />
        )}
      </Box>
    </Box>
  );
}
