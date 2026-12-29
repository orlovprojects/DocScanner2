import { useCallback, useEffect, useState } from "react";
import { Navigate, Link as RouterLink } from "react-router-dom";
import {
  Alert, Box, Button, Chip, CircularProgress, FormControlLabel, Grid2, MenuItem,
  Stack, Switch, TextField, ToggleButton, ToggleButtonGroup, Typography,
} from "@mui/material";
import AddIcon from "@mui/icons-material/Add";
import SyncIcon from "@mui/icons-material/Sync";
import { FaShopify } from "react-icons/fa";
import HelpButton from "../components/HelpButton";
import LtDatePicker from "../components/LtDatePicker";
import ShopifySyncDialog from "../components/ShopifySyncDialog";
import ShopifySyncHistory from "../components/ShopifySyncHistory";
import {
  C, card, dangerBtn, darkSwitch, heading, hint, inputs, lineBtn, mainBtn, segment, textBtn,
} from "../components/shopifyStyles";
import { SHOPIFY_APP_URL, shopifyApi, shopifyError } from "../api/shopify";
import { useAuth } from "../contexts/useAuth";
import { useCompanyProfiles } from "../contexts/useCompanyProfiles";

const SELECT_PROPS = { MenuProps: { disableScrollLock: true } };
const pad = (n) => String(n).padStart(2, "0");
const monthStart = () => {
  const d = new Date();
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-01`;
};
const dateTime = (v) => new Date(v).toLocaleString("lt-LT", { dateStyle: "short", timeStyle: "short" });

export const Loader = () => (
  <Box sx={{ display: "flex", justifyContent: "center", py: 6 }}><CircularProgress size={28} /></Box>
);

// ──── Prijungimas ────
function Step({ number, title, text, children }) {
  return (
    <Box sx={{ display: "flex", gap: 2, px: { xs: 2, sm: 3 }, py: 3, borderTop: `1px solid ${C.line}` }}>
      <Box
        aria-hidden
        sx={{
          width: 28, height: 28, borderRadius: "50%", bgcolor: C.head, color: C.text, flexShrink: 0,
          display: "grid", placeItems: "center", fontSize: 14, fontWeight: 700,
        }}
      >
        {number}
      </Box>
      <Box sx={{ flex: 1, minWidth: 0 }}>
        <Typography component="h3" sx={{ fontSize: 15, fontWeight: 600, color: C.text, lineHeight: "28px" }}>{title}</Typography>
        <Typography sx={{ ...hint, maxWidth: 620 }}>{text}</Typography>
        {children}
      </Box>
    </Box>
  );
}

function ConnectStore({ profiles, activeId, onLinked, onCancel }) {
  const [code, setCode] = useState("");
  const [companyId, setCompanyId] = useState(activeId || profiles[0]?.id || "");
  const [importFrom, setImportFrom] = useState(monthStart());
  const [saving, setSaving] = useState(false);
  const [codeError, setCodeError] = useState("");
  const [error, setError] = useState("");

  const save = async (e) => {
    e.preventDefault();
    if (code.replace(/[\s-]/g, "").length !== 8) {
      setCodeError("Kodą sudaro 8 simboliai");
      return;
    }
    setSaving(true);
    setError("");
    try {
      await shopifyApi.link({ code, company_profile_id: companyId, import_from: importFrom || null });
      await onLinked(companyId);
    } catch (err) {
      const message = err?.response?.data?.code?.[0];
      if (message) setCodeError(message);
      else setError(shopifyError(err, "Nepavyko prijungti parduotuvės"));
      setSaving(false);
    }
  };

  return (
    <Box component="form" noValidate onSubmit={save} sx={{ ...card, ...inputs, mb: 3 }}>
      <Box sx={{ px: { xs: 2, sm: 3 }, py: 2.5 }}>
        <Typography component="h2" sx={heading}>Prijunkite Shopify parduotuvę</Typography>
      </Box>
      <Step
        number={1}
        title="Įdiekite DokSkeno programėlę"
        text="Ją gali įdiegti parduotuvės savininkas arba darbuotojas, turintis teisę diegti programėles"
      >
        {SHOPIFY_APP_URL && (
          <Button href={SHOPIFY_APP_URL} target="_blank" rel="noopener" startIcon={<FaShopify color={C.shopify} />} sx={{ ...lineBtn, mt: 2 }}>
            Atidaryti Shopify App Store
          </Button>
        )}
      </Step>
      <Step
        number={2}
        title="Įveskite susiejimo kodą"
        text="Kodą rasite atidarę programėlę Shopify paskyroje. Jis galioja 15 minučių"
      >
        <Grid2 container spacing={2} sx={{ mt: 2 }}>
          <Grid2 size={{ xs: 12, sm: 4 }}>
            <TextField
              fullWidth size="small" label="Kodas" placeholder="XXXX-XXXX" value={code}
              onChange={(e) => {
                setCode(e.target.value.toUpperCase());
                setCodeError("");
              }}
              error={Boolean(codeError)}
              helperText={codeError}
              slotProps={{ htmlInput: { autoComplete: "off", autoCapitalize: "characters", spellCheck: false, maxLength: 12 } }}
            />
          </Grid2>
          <Grid2 size={{ xs: 12, sm: 4 }}>
            <TextField
              select fullWidth size="small" label="Įmonė" value={companyId}
              onChange={(e) => setCompanyId(e.target.value)}
              slotProps={{ select: SELECT_PROPS }}
            >
              {profiles.map((p) => <MenuItem key={p.id} value={p.id}>{p.name}</MenuItem>)}
            </TextField>
          </Grid2>
          <Grid2 size={{ xs: 12, sm: 4 }}>
            <LtDatePicker label="Importuoti užsakymus nuo" value={importFrom} onChange={(v) => setImportFrom(v || "")} />
          </Grid2>
        </Grid2>
        {error && <Alert severity="error" sx={{ mt: 2 }}>{error}</Alert>}
        <Stack direction="row" spacing={1} sx={{ mt: 2.5 }}>
          <Button type="submit" variant="contained" disabled={saving || !companyId} sx={mainBtn}>
            {saving ? "Prijungiama..." : "Prijungti"}
          </Button>
          {onCancel && <Button onClick={onCancel} disabled={saving} sx={textBtn}>Atšaukti</Button>}
        </Stack>
      </Step>
    </Box>
  );
}

// ──── Ką reikia patikrinti ────
const REVIEW_SHOWN = 5;

export function ReviewList({ store, refreshKey }) {
  const [all, setAll] = useState(false);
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
    <Box sx={{ ...card, mb: 3 }}>
      <Box sx={{ px: { xs: 2, sm: 3 }, py: 2 }}>
        <Typography component="h2" sx={heading}>Reikia patikrinti</Typography>
        <Typography sx={{ ...hint, mt: 0.5, maxWidth: 720 }}>
          Šiems užsakymams sąskaitos nesukurtos. Pataisykite priežastį ir {store.platform === "etsy" ? "sukurkite sąskaitas" : "sinchronizuokite"} dar kartą, arba išrašykite sąskaitą patys ir užsakymą praleiskite
        </Typography>
        {error && <Alert severity="error" sx={{ mt: 1.5 }}>{error}</Alert>}
      </Box>
      {(all ? docs : docs.slice(0, REVIEW_SHOWN)).map((doc) => (
        <Box
          key={doc.id}
          sx={{ display: "flex", alignItems: "center", gap: 2, px: { xs: 2, sm: 3 }, py: 1, borderTop: `1px solid ${C.line}` }}
        >
          <Box sx={{ flex: 1, minWidth: 0 }}>
            <Typography sx={{ fontSize: 14, fontWeight: 600, color: C.text }}>
              {doc.order_name} {doc.kind === "refund" && "(grąžinimas)"}{doc.kind === "edit" && "(papildymas)"}
            </Typography>
            <Typography sx={{ ...hint, overflowWrap: "anywhere" }}>{doc.reason}</Typography>
          </Box>
          <Button onClick={() => skip(doc)} disabled={busy === doc.id} sx={textBtn}>Praleisti</Button>
        </Box>
      ))}
      {docs.length > REVIEW_SHOWN && (
        <Box sx={{ p: 1, textAlign: "center", borderTop: `1px solid ${C.line}` }}>
          <Button onClick={() => setAll(!all)} sx={textBtn}>
            {all ? "Rodyti mažiau" : `Rodyti visus (${store.review_count > docs.length ? store.review_count : docs.length})`}
          </Button>
        </Box>
      )}
    </Box>
  );
}

// ──── Nustatymai ────
const FIELDS = [
  "import_from", "sf_series", "credit_series", "invoice_language", "vat_payer_mode", "vat_payer_until",
  "former_vat_code", "vat_country_source", "use_shop_vat", "oss_enabled",
];
const toForm = (store) => ({
  ...Object.fromEntries(FIELDS.map((k) => [k, store[k] ?? ""])),
  former_vat_code: store.former_vat_code || store.company_vat_code || "",
  invoice_language: store.invoice_language || "lt",
});
const LANGUAGES = [["lt", "Lietuvių"], ["en", "Anglų"], ["pl", "Lenkų"], ["de", "Vokiečių"]];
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
  no: "Sąskaitos išrašomos be PVM, net jei parduotuvė jį skaičiuoja",
  former: "Iki nurodytos datos sąskaitos su PVM, vėliau - be PVM",
};
const OSS_HINT = {
  no: "PVM taikomas tik pardavimams kitų ES šalių gyventojams, visos kitos sąskaitos be PVM",
  former: "Po išregistravimo PVM taikomas tik pardavimams kitų ES šalių gyventojams",
};
const SHOP_VAT_HELP = (source) => [
  ["Įjungta", `PVM % imame iš ${source} užsakymo. Jei jo nėra, parenkame patys. Jei jis netinka, taip pat parenkame patys ir istorijoje parašome įspėjimą`],
  ["Išjungta", `Į ${source} PVM nežiūrime ir jį visada parenkame patys. Rinkitės, jei parduotuvėje PVM nustatytas neteisingai`],
  ["Kaip parenkame patys", "Pagal prekės kodą DokSkeno kataloge, o jei ten jos nėra - pagal numatytąjį tarifą. ES gyventojams su OSS - standartinis jų šalies tarifas, ES įmonėms su galiojančiu PVM kodu - 0 %"],
  ["Suma nesikeičia", "Ji visada tokia, kokią sumokėjo pirkėjas. Keičiasi tik tai, kiek joje PVM"],
];
const SERIES_TYPES = { yes: ["pvm_saskaita"], no: ["saskaita"], former: ["pvm_saskaita", "saskaita"] };

function Section({ title, text, children }) {
  return (
    <Box
      component="section"
      sx={{
        display: "grid", gridTemplateColumns: { xs: "minmax(0, 1fr)", md: "260px minmax(0, 1fr)" },
        columnGap: 5, rowGap: 2, px: { xs: 2, sm: 3 }, py: 3, borderBottom: `1px solid ${C.line}`,
      }}
    >
      <Box>
        <Typography component="h2" sx={heading}>{title}</Typography>
        {text && <Typography sx={{ ...hint, mt: 0.5 }}>{text}</Typography>}
      </Box>
      <Box sx={{ minWidth: 0 }}>{children}</Box>
    </Box>
  );
}

function StoreSettings({ store, onSaved, onRecalc }) {
  const etsy = store.platform === "etsy";
  const compact = store.platform !== "shopify";
  const source = compact ? "WooCommerce" : "Shopify";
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
  const seriesTypes = payer === "no" && form.oss_enabled ? SERIES_TYPES.former : SERIES_TYPES[payer];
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
    const oss = Boolean(form.oss_enabled);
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
        sf_series: !chosen || seriesTypes.includes(chosen.invoice_type) ? form.sf_series : "",
        vat_payer_mode: vat ? "payer" : "non_payer",
        vat_payer_until: payer === "former" ? form.vat_payer_until : null,
        former_vat_code: vat || oss ? form.former_vat_code : "",
        oss_enabled: oss,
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

  const usesVat = payer !== "no" || Boolean(form.oss_enabled);

  const vatCode = (helper) => (
    <Grid2 size={{ xs: 12, sm: 6 }}>
      <TextField
        label="PVM kodas" placeholder="LT..." {...field("former_vat_code")}
        helperText={errors.former_vat_code?.[0] || helper}
      />
    </Grid2>
  );

  return (
    <Box sx={{ ...card, ...inputs, mb: 3 }}>
      <Section title="Sąskaitos" text={compact ? "" : "Kokia serija numeruoti, kokia kalba išrašyti ir nuo kurios dienos imti užsakymus"}>
        <Grid2 container spacing={2}>
          <Grid2 size={{ xs: 12, sm: 6 }}>{seriesField("sf_series", "Sąskaitų serija", seriesTypes)}</Grid2>
          <Grid2 size={{ xs: 12, sm: 6 }}>{seriesField("credit_series", "Kreditinių serija", ["kreditine"])}</Grid2>
          {!etsy && (
            <Grid2 size={{ xs: 12, sm: 6 }}>
              <LtDatePicker
                label="Importuoti užsakymus nuo"
                value={form.import_from}
                onChange={(v) => set("import_from")(v || "")}
                error={Boolean(errors.import_from)}
                helperText={errors.import_from?.[0]}
              />
            </Grid2>
          )}
          <Grid2 size={{ xs: 12, sm: 6 }}>
            <TextField select label="Sąskaitų kalba" slotProps={{ select: SELECT_PROPS }} {...field("invoice_language")}>
              {LANGUAGES.map(([code, name]) => <MenuItem key={code} value={code}>{name}</MenuItem>)}
            </TextField>
          </Grid2>
        </Grid2>
      </Section>

      <Section title="Ar įmonė PVM mokėtoja?" text={compact && payer === "yes" ? "" : PAYER_HINT[payer]}>
        <ToggleButtonGroup
          exclusive
          value={payer}
          onChange={(_, v) => {
            if (!v) return;
            setPayer(v);
            setErrors({});
            setMessage(null);
          }}
          sx={segment}
        >
          <ToggleButton value="yes">Taip</ToggleButton>
          <ToggleButton value="no">Ne</ToggleButton>
          <ToggleButton value="former">Buvo, bet išsiregistravo</ToggleButton>
        </ToggleButtonGroup>
        {payer !== "no" && (
          <Grid2 container spacing={2} sx={{ mt: 2.5 }}>
            {vatCode()}
            {payer === "former" && (
              <Grid2 size={{ xs: 12, sm: 6 }}>
                <LtDatePicker
                  label="PVM mokėtoja iki (imtinai)"
                  value={form.vat_payer_until}
                  onChange={(v) => set("vat_payer_until")(v || "")}
                  error={Boolean(errors.vat_payer_until)}
                  helperText={errors.vat_payer_until?.[0]}
                />
              </Grid2>
            )}
          </Grid2>
        )}
      </Section>

      <Section title="OSS" text="Pardavimai kitų ES šalių gyventojams jų šalies PVM tarifu">
        <FormControlLabel
          sx={{ "& .MuiFormControlLabel-label": { fontSize: 15, color: C.text } }}
          control={<Switch checked={Boolean(form.oss_enabled)} onChange={(e) => set("oss_enabled")(e.target.checked)} sx={darkSwitch} />}
          label="Taikau OSS"
        />
        {form.oss_enabled && OSS_HINT[payer] && <Typography sx={{ ...hint, mt: 0.5 }}>{OSS_HINT[payer]}</Typography>}
        {form.oss_enabled && payer === "no" && (
          <Grid2 container spacing={2} sx={{ mt: 2.5 }}>{vatCode("Neprivaloma. Rodomas tik sąskaitose su PVM")}</Grid2>
        )}
      </Section>

      {usesVat && !etsy && (
        <Section title="PVM tarifas" text={compact ? "" : "Įmonių PVM kodus užsakymuose randame ir VIES sistemoje patikriname automatiškai"}>
          <Box sx={{ display: "flex", alignItems: "center", gap: 0.5, mb: 2 }}>
            <FormControlLabel
              sx={{ mr: 0, "& .MuiFormControlLabel-label": { fontSize: 15, color: C.text } }}
              control={<Switch checked={Boolean(form.use_shop_vat)} onChange={(e) => set("use_shop_vat")(e.target.checked)} sx={darkSwitch} />}
              label={`Naudoti PVM tarifus iš ${source}`}
            />
            <HelpButton label="Kaip parenkamas PVM tarifas" items={SHOP_VAT_HELP(source)} />
          </Box>
          <Grid2 container spacing={2}>
            <Grid2 size={{ xs: 12, sm: 6 }}>
              <TextField select label="PVM tarifas pagal" slotProps={{ select: SELECT_PROPS }} {...field("vat_country_source")}>
                <MenuItem value="shipping">Pristatymo šalį</MenuItem>
                <MenuItem value="billing">Mokėtojo šalį</MenuItem>
              </TextField>
            </Grid2>
          </Grid2>
        </Section>
      )}

      <Box
        sx={{
          display: "flex", flexDirection: { xs: "column", sm: "row" }, alignItems: { xs: "stretch", sm: "center" },
          justifyContent: "flex-end", gap: 2, px: { xs: 2, sm: 3 }, py: 2,
        }}
      >
        {message && (
          <Alert
            severity={message.severity}
            sx={{ flex: 1, borderRadius: "9px" }}
            action={message.recalc && (
              <Button color="inherit" size="small" onClick={onRecalc} sx={{ textTransform: "none", fontWeight: 600 }}>Perskaičiuoti</Button>
            )}
          >
            {message.text}
          </Alert>
        )}
        <Button variant="contained" onClick={save} disabled={saving} sx={{ ...mainBtn, px: 3 }}>
          {saving ? "Saugoma..." : "Išsaugoti"}
        </Button>
      </Box>
    </Box>
  );
}

// ──── Parduotuvė ────
function StoreCard({ store, onSync, onRecalc, onUnlinked }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const unlink = async () => {
    if (!window.confirm("Panaikinti parduotuvės susiejimą? Jau sukurtos sąskaitos liks.")) return;
    setBusy(true);
    setError("");
    try {
      await shopifyApi.unlink(store.id);
      onUnlinked();
    } catch (e) {
      setError(shopifyError(e, "Nepavyko panaikinti susiejimo"));
      setBusy(false);
    }
  };

  return (
    <Box sx={{ ...card, px: { xs: 2, sm: 3 }, py: 2.5, mb: 3 }}>
      <Box sx={{ display: "flex", alignItems: "center", gap: 2, flexWrap: "wrap" }}>
        <Box sx={{ flex: "1 1 260px", minWidth: 0 }}>
          <Box sx={{ display: "flex", alignItems: "center", gap: 1, flexWrap: "wrap" }}>
            <Typography component="h2" sx={{ ...heading, overflowWrap: "anywhere" }}>{store.shop_domain}</Typography>
            {!store.is_installed && <Chip size="small" color="error" variant="outlined" label="Programėlė pašalinta" />}
          </Box>
          <Typography sx={{ ...hint, mt: 0.25 }}>
            {store.company_name}
            <br />
            {store.last_sync_at ? `Sinchronizuota ${dateTime(store.last_sync_at)}` : "Dar nesinchronizuota"}
          </Typography>
        </Box>
        <Box
          sx={{
            display: { xs: "grid", sm: "flex" }, gridTemplateColumns: "auto 1fr", gap: 1, width: { xs: "100%", sm: "auto" },
            "& > :last-child": { gridColumn: "1 / -1", gridRow: 1 },
          }}
        >
          <Button onClick={unlink} disabled={busy} sx={dangerBtn}>Panaikinti susiejimą</Button>
          {store.created_count > 0 && (
            <Button onClick={onRecalc} disabled={!store.is_installed || busy} sx={lineBtn}>Perskaičiuoti</Button>
          )}
          <Button variant="contained" startIcon={<SyncIcon />} onClick={onSync} disabled={!store.is_installed || busy} sx={mainBtn}>
            Sinchronizuoti
          </Button>
        </Box>
      </Box>
      {!store.is_installed && (
        <Alert severity="warning" sx={{ mt: 2 }}>
          DokSkeno programėlė pašalinta iš Shopify. Įdiekite ją iš naujo, kad galėtumėte sinchronizuoti užsakymus
        </Alert>
      )}
      {error && <Alert severity="error" sx={{ mt: 2 }}>{error}</Alert>}
    </Box>
  );
}

// ──── Nustatymai ir istorija ────
export function StoreTabs({ store, refreshKey, onSaved, onRecalc }) {
  const [tab, setTab] = useState("settings");
  return (
    <>
      <ToggleButtonGroup
        exclusive value={tab} onChange={(_, v) => v && setTab(v)}
        sx={{ ...segment, display: { xs: "flex", sm: "inline-flex" }, mb: 2, "& > button": { flex: { xs: 1, sm: "none" } } }}
      >
        <ToggleButton value="settings">Nustatymai</ToggleButton>
        <ToggleButton value="history">{store.platform === "shopify" ? "Sinchronizavimo istorija" : "Istorija"}</ToggleButton>
      </ToggleButtonGroup>
      {/* Paslepiam, o ne pašalinam, kad nedingtų neišsaugoti pakeitimai */}
      <Box hidden={tab !== "settings"}>
        <StoreSettings store={store} onSaved={onSaved} onRecalc={onRecalc} />
      </Box>
      {tab === "history" && <ShopifySyncHistory store={store} refreshKey={refreshKey} />}
    </>
  );
}

export default function ShopifyPage() {
  const { isAuthenticated, loading: authLoading } = useAuth();
  const { profiles, activeId, initialized, switchCompany } = useCompanyProfiles();
  const [connecting, setConnecting] = useState(false);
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
    setConnecting(false);
    load();
  }, [isAuthenticated, initialized, activeId, load]);

  if (authLoading) return <Loader />;
  if (!isAuthenticated) return <Navigate to="/prisijungti" replace />;
  if (!initialized) return <Loader />;

  const companies = profiles.filter((p) => !p.archived_at);

  return (
    <Box sx={{ bgcolor: "#F7F8FA", minHeight: "100vh" }}>
    <Box sx={{ maxWidth: 1080, mx: "auto", px: { xs: 1.5, sm: 3 }, pt: { xs: 3, md: 5 }, pb: 8 }}>
      <Box sx={{ display: "flex", alignItems: "center", gap: 1.25 }}>
        <Box component={FaShopify} aria-hidden sx={{ color: C.shopify, fontSize: { xs: 32, md: 40 }, flexShrink: 0 }} />
        <Typography component="h1" sx={{ fontSize: { xs: 26, md: 34 }, fontWeight: 800, color: C.text, letterSpacing: "-.02em", lineHeight: 1.2 }}>
          Shopify
        </Typography>
      </Box>
      <Typography sx={{ color: C.sub, mt: 1, mb: 3.5, fontSize: { xs: 15, md: 16 } }}>
        Iš apmokėtų užsakymų sukuriamos sąskaitos, iš grąžinimų - kreditinės
      </Typography>

      {companies.length === 0 ? (
        <Box sx={{ ...card, p: 3 }}>
          <Typography sx={{ mb: 2, color: C.text }}>Pirmiausia pridėkite įmonę, kurios vardu bus išrašomos sąskaitos</Typography>
          <Button component={RouterLink} to="/profiliai" variant="contained" sx={mainBtn}>Pridėti įmonę</Button>
        </Box>
      ) : (
        <>
          {(connecting || (stores?.length === 0 && !error)) && (
            <ConnectStore
              profiles={companies}
              activeId={activeId}
              onCancel={connecting ? () => setConnecting(false) : null}
              onLinked={async (companyId) => {
                if (companyId !== activeId) await switchCompany(companyId);
                else {
                  await load();
                  setConnecting(false);
                }
              }}
            />
          )}
          {error && <Alert severity="error" sx={{ mb: 3 }}>{error}</Alert>}
          {!stores && <Loader />}
          {stores?.map((store) => (
            <Box key={store.id}>
              <StoreCard store={store} onSync={() => setDialog({ store, mode: "import" })} onRecalc={() => setDialog({ store, mode: "recalc" })} onUnlinked={load} />
              <ReviewList store={store} refreshKey={refreshKey} />
              <StoreTabs store={store} refreshKey={refreshKey} onSaved={load} onRecalc={() => setDialog({ store, mode: "recalc" })} />
            </Box>
          ))}
          {stores?.length > 0 && !connecting && (
            <Button startIcon={<AddIcon />} onClick={() => { setConnecting(true); window.scrollTo({ top: 0 }); }} sx={textBtn}>
              Prijungti kitą parduotuvę
            </Button>
          )}
        </>
      )}

      {dialog && <ShopifySyncDialog {...dialog} onClose={() => setDialog(null)} onDone={load} />}
    </Box>
    </Box>
  );
}
