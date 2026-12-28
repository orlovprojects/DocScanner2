import { useCallback, useEffect, useRef, useState } from "react";
import { Navigate, Link as RouterLink } from "react-router-dom";
import { Alert, Box, Button, Collapse, Grid2, MenuItem, Stack, TextField, Typography } from "@mui/material";
import AddIcon from "@mui/icons-material/Add";
import UploadFileIcon from "@mui/icons-material/UploadFile";
import ExpandMoreIcon from "@mui/icons-material/ExpandMore";
import ShopifySyncDialog from "../components/ShopifySyncDialog";
import VideoButton from "../components/VideoButton";
import { C, card, dangerBtn, heading, hint, inputs, lineBtn, mainBtn, textBtn } from "../components/shopifyStyles";
import { Loader, ReviewList, StoreTabs } from "./ShopifyPage";
import { shopifyApi, shopifyError } from "../api/shopify";
import { useAuth } from "../contexts/useAuth";
import { useCompanyProfiles } from "../contexts/useCompanyProfiles";

// Įklijuokite YouTube nuorodą. Kol tuščia, video mygtukas nerodomas
const VIDEO_URL = "";

const dateTime = (v) => new Date(v).toLocaleString("lt-LT", { dateStyle: "short", timeStyle: "short" });

// ──── Nauja parduotuvė ────
function AddStore({ profiles, activeId, onAdded, onCancel }) {
  const [title, setTitle] = useState("");
  const [companyId, setCompanyId] = useState(activeId || profiles[0]?.id || "");
  const [saving, setSaving] = useState(false);
  const [titleError, setTitleError] = useState("");
  const [error, setError] = useState("");

  const save = async (e) => {
    e.preventDefault();
    if (!title.trim()) {
      setTitleError("Įrašykite parduotuvės pavadinimą");
      return;
    }
    setSaving(true);
    setError("");
    try {
      await shopifyApi.etsyCreate({ title, company_profile_id: companyId });
      await onAdded(companyId);
    } catch (err) {
      const message = err?.response?.data?.title?.[0];
      if (message) setTitleError(message);
      else setError(shopifyError(err, "Nepavyko pridėti parduotuvės"));
      setSaving(false);
    }
  };

  return (
    <Box component="form" noValidate onSubmit={save} sx={{ ...card, ...inputs, px: { xs: 2, sm: 3 }, py: 2.5, mb: 3 }}>
      <Typography component="h2" sx={heading}>Pridėkite Etsy parduotuvę</Typography>
      <Grid2 container spacing={2} sx={{ mt: 2.5 }}>
        <Grid2 size={{ xs: 12, sm: 6 }}>
          <TextField
            fullWidth size="small" label="Parduotuvės pavadinimas" value={title}
            onChange={(e) => {
              setTitle(e.target.value);
              setTitleError("");
            }}
            error={Boolean(titleError)}
            helperText={titleError}
            slotProps={{ htmlInput: { maxLength: 100, autoComplete: "off" } }}
          />
        </Grid2>
        <Grid2 size={{ xs: 12, sm: 6 }}>
          <TextField
            select fullWidth size="small" label="Įmonė" value={companyId}
            onChange={(e) => setCompanyId(e.target.value)}
            slotProps={{ select: { MenuProps: { disableScrollLock: true } } }}
          >
            {profiles.map((p) => <MenuItem key={p.id} value={p.id}>{p.name}</MenuItem>)}
          </TextField>
        </Grid2>
      </Grid2>
      {error && <Alert severity="error" sx={{ mt: 2 }}>{error}</Alert>}
      <Stack direction="row" spacing={1} sx={{ mt: 2.5 }}>
        <Button type="submit" variant="contained" disabled={saving || !companyId} sx={mainBtn}>
          {saving ? "Pridedama..." : "Pridėti"}
        </Button>
        {onCancel && <Button onClick={onCancel} disabled={saving} sx={textBtn}>Atšaukti</Button>}
      </Stack>
    </Box>
  );
}

// ──── Failai ────
const FILES = [
  { name: "Orders ir Order Items", where: "Settings → Options → Download Data" },
  { name: "Mėnesio ataskaita, jei buvo grąžinimų", where: "Finances → Monthly statements → Download CSV" },
];

function UploadBox({ store, onUploaded, onCreate }) {
  const input = useRef(null);
  const [over, setOver] = useState(false);
  const [help, setHelp] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState(null);

  const upload = async (list) => {
    const files = Array.from(list || []);
    if (!files.length || busy) return;
    setBusy(true);
    setError("");
    setResult(null);
    try {
      setResult(await shopifyApi.etsyUpload(store.id, files));
      onUploaded();
    } catch (e) {
      setError(shopifyError(e, "Nepavyko įkelti failų"));
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <Box
        onDragOver={(e) => {
          e.preventDefault();
          setOver(true);
        }}
        onDragLeave={() => setOver(false)}
        onDrop={(e) => {
          e.preventDefault();
          setOver(false);
          upload(e.dataTransfer.files);
        }}
        sx={{
          border: "1.5px dashed", borderColor: over ? C.dark : "#CCD1D5", borderRadius: "10px", bgcolor: over ? C.head : "#F9FAFB",
          px: 2, py: 3, textAlign: "center",
        }}
      >
        <Typography sx={{ fontSize: 15, fontWeight: 600, color: C.text, mb: 1.5 }}>Nutempkite Etsy failus čia</Typography>
        <Button startIcon={<UploadFileIcon />} onClick={() => input.current?.click()} disabled={busy} sx={lineBtn}>
          {busy ? "Įkeliama..." : "Pasirinkti failus"}
        </Button>
        <input
          ref={input} type="file" multiple hidden accept=".csv,.xlsx" data-testid="etsy-files"
          onChange={(e) => {
            upload(e.target.files);
            e.target.value = "";
          }}
        />
        <Box sx={{ mt: 1 }}>
          <Button
            onClick={() => setHelp(!help)}
            aria-expanded={help}
            endIcon={<ExpandMoreIcon sx={{ transform: help ? "rotate(180deg)" : "none", transition: "transform .2s" }} />}
            sx={textBtn}
          >
            Kur rasti failus?
          </Button>
        </Box>
        <Collapse in={help}>
          <Box sx={{ display: "grid", gridTemplateColumns: { xs: "minmax(0, 1fr)", sm: "auto auto" }, justifyContent: "center", columnGap: 6, rowGap: 2, pt: 1, textAlign: "left" }}>
            {FILES.map((f) => (
              <Box key={f.name}>
                <Typography sx={{ fontSize: 14, fontWeight: 600, color: C.text }}>{f.name}</Typography>
                <Typography sx={hint}>{f.where}</Typography>
              </Box>
            ))}
          </Box>
        </Collapse>
      </Box>
      <Box aria-live="polite">
        {error && <Alert severity="error" sx={{ mt: 2 }}>{error}</Alert>}
        {result && (
          <Alert
            severity={result.warnings.length ? "warning" : "success"}
            sx={{ mt: 2, "& .MuiAlert-action": { alignItems: "center", pt: 0 } }}
            action={<Button color="inherit" size="small" onClick={onCreate} sx={{ textTransform: "none", fontWeight: 600, whiteSpace: "nowrap" }}>Sukurti sąskaitas</Button>}
          >
            Nauji užsakymai: {result.new}, pasikeitę: {result.changed}, jau buvo: {result.known}
            {result.warnings.map((w) => <Box key={w} sx={{ mt: 0.5 }}>{w}</Box>)}
          </Alert>
        )}
      </Box>
    </>
  );
}

// ──── Parduotuvė ────
function StoreCard({ store, onCreate, onRecalc, onChanged }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const remove = async () => {
    if (!window.confirm("Pašalinti parduotuvę ir jos įkeltus užsakymus? Jau sukurtos sąskaitos liks.")) return;
    setBusy(true);
    setError("");
    try {
      await shopifyApi.unlink(store.id);
      onChanged();
    } catch (e) {
      setError(shopifyError(e, "Nepavyko pašalinti parduotuvės"));
      setBusy(false);
    }
  };

  return (
    <Box sx={{ ...card, px: { xs: 2, sm: 3 }, py: 2.5, mb: 3 }}>
      <Box sx={{ display: "flex", alignItems: "center", gap: 2, flexWrap: "wrap", mb: 2.5 }}>
        <Box sx={{ flex: "1 1 260px", minWidth: 0 }}>
          <Typography component="h2" sx={{ ...heading, overflowWrap: "anywhere" }}>{store.title}</Typography>
          <Typography sx={{ ...hint, mt: 0.25 }}>
            {store.company_name}
            {store.last_sync_at && <><br />Sąskaitos kurtos {dateTime(store.last_sync_at)}</>}
          </Typography>
        </Box>
        <Box
          sx={{
            display: { xs: "grid", sm: "flex" }, gridTemplateColumns: "auto 1fr", gap: 1, width: { xs: "100%", sm: "auto" },
            "& > :last-child": { gridColumn: "1 / -1", gridRow: 1 },
          }}
        >
          <Button onClick={remove} disabled={busy} sx={dangerBtn}>Pašalinti</Button>
          {store.created_count > 0 && <Button onClick={onRecalc} disabled={busy} sx={lineBtn}>Perskaičiuoti</Button>}
          <Button variant="contained" onClick={onCreate} disabled={busy} sx={mainBtn}>Sukurti sąskaitas</Button>
        </Box>
      </Box>
      <UploadBox store={store} onUploaded={onChanged} onCreate={onCreate} />
      {error && <Alert severity="error" sx={{ mt: 2 }}>{error}</Alert>}
    </Box>
  );
}

export default function EtsyPage() {
  const { isAuthenticated, loading: authLoading } = useAuth();
  const { profiles, activeId, initialized, switchCompany } = useCompanyProfiles();
  const [adding, setAdding] = useState(false);
  const [stores, setStores] = useState(null);
  const [error, setError] = useState("");
  const [dialog, setDialog] = useState(null);
  const [refreshKey, setRefreshKey] = useState(0);

  const load = useCallback(async () => {
    try {
      setStores(await shopifyApi.etsyStores());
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
    setAdding(false);
    load();
  }, [isAuthenticated, initialized, activeId, load]);

  if (authLoading) return <Loader />;
  if (!isAuthenticated) return <Navigate to="/prisijungti" replace />;
  if (!initialized) return <Loader />;

  const companies = profiles.filter((p) => !p.archived_at);

  return (
    <Box sx={{ bgcolor: "#F7F8FA", minHeight: "100vh" }}>
      <Box sx={{ maxWidth: 1080, mx: "auto", px: { xs: 1.5, sm: 3 }, pt: { xs: 3, md: 5 }, pb: 8 }}>
        <Box sx={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 2, mb: { xs: 2, md: 3 } }}>
          <Typography component="h1" sx={{ fontSize: { xs: 26, md: 34 }, fontWeight: 800, color: C.text, letterSpacing: "-.02em", lineHeight: 1.2 }}>
            Etsy
          </Typography>
          <VideoButton url={VIDEO_URL} />
        </Box>

        {companies.length === 0 ? (
          <Box sx={{ ...card, p: 3 }}>
            <Typography sx={{ mb: 2, color: C.text }}>Pirmiausia pridėkite įmonę, kurios vardu bus išrašomos sąskaitos</Typography>
            <Button component={RouterLink} to="/profiliai" variant="contained" sx={mainBtn}>Pridėti įmonę</Button>
          </Box>
        ) : (
          <>
            {(adding || (stores?.length === 0 && !error)) && (
              <AddStore
                profiles={companies}
                activeId={activeId}
                onCancel={adding ? () => setAdding(false) : null}
                onAdded={async (companyId) => {
                  if (companyId !== activeId) await switchCompany(companyId);
                  else {
                    await load();
                    setAdding(false);
                  }
                }}
              />
            )}
            {error && <Alert severity="error" sx={{ mb: 3 }}>{error}</Alert>}
            {!stores && <Loader />}
            {stores?.map((store) => (
              <Box key={store.id}>
                <StoreCard
                  store={store}
                  onCreate={() => setDialog({ store, mode: "import" })}
                  onRecalc={() => setDialog({ store, mode: "recalc" })}
                  onChanged={load}
                />
                <ReviewList store={store} refreshKey={refreshKey} />
                <StoreTabs store={store} refreshKey={refreshKey} onSaved={load} onRecalc={() => setDialog({ store, mode: "recalc" })} />
              </Box>
            ))}
            {stores?.length > 0 && !adding && (
              <Button startIcon={<AddIcon />} onClick={() => { setAdding(true); window.scrollTo({ top: 0 }); }} sx={textBtn}>
                Pridėti kitą parduotuvę
              </Button>
            )}
          </>
        )}

        {dialog && <ShopifySyncDialog {...dialog} onClose={() => setDialog(null)} onDone={load} />}
      </Box>
    </Box>
  );
}
