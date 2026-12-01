// Susitarimai dėl darbo sutarties pakeitimo (DK 45 str.) + pranešimas apie pakeistas sąlygas (DK 44 str. 3 d.).
// Rodoma kortelės „Darbo sąlygos“ bloke: kiekvienai sąlygų versijai po pirmosios, kai sutartis jau pasirašyta.
import { useCallback, useEffect, useState } from "react";
import { Alert, Box, Button, Checkbox, Chip, FormControlLabel, Stack, Typography } from "@mui/material";
import DescriptionOutlinedIcon from "@mui/icons-material/DescriptionOutlined";
import VisibilityOutlinedIcon from "@mui/icons-material/VisibilityOutlined";

import { apiError, payrollApi } from "../../api/payroll";
import DocPreviewDialog from "./DocPreviewDialog";

const today = () => new Date().toISOString().slice(0, 10);
const forDate = (docs, vf) => docs.find((d) => (d.title || "").endsWith(`(nuo ${vf})`));

export default function ContractAmendments({ contract, terms }) {
  const [contractDoc, setContractDoc] = useState(undefined);
  const [docs, setDocs] = useState([]);
  const [busy, setBusy] = useState(null);
  const [error, setError] = useState("");
  const [warnings, setWarnings] = useState([]);
  const [view, setView] = useState(null);           // {doc, html}

  const load = useCallback(() => {
    payrollApi.documents({ contract: contract.id, kind: "contract" }).then((r) => setContractDoc(r?.[0] || null)).catch(() => setContractDoc(null));
    payrollApi.documents({ contract: contract.id, kind: "amendment" }).then((r) => setDocs(r || [])).catch(() => setDocs([]));
  }, [contract.id]);
  const termsKey = terms.map((t) => `${t.id}:${t.valid_from}`).join(",");
  useEffect(() => { load(); }, [load, termsKey]);

  // sąlygų versijos po pirmosios (naujausios viršuje)
  const sorted = [...terms].sort((a, b) => a.valid_from.localeCompare(b.valid_from));
  const versions = sorted.slice(1).reverse();
  const signed = contractDoc?.status === "signed" || !!contract.signed_date;
  if (!versions.length || contractDoc === undefined) return null;

  const generate = async (t) => {
    setBusy(t.id); setError(""); setWarnings([]);
    try {
      const r = await payrollApi.generateAmendment(t.id);
      setWarnings(r.warnings || []);
      load();
      openView(r.document);
    } catch (e) { setError(apiError(e)); } finally { setBusy(null); }
  };
  const openView = (doc) => {
    setView({ doc, html: null });
    payrollApi.documentHtml(doc.id).then((html) => setView({ doc, html })).catch((e) => { setView(null); setError(apiError(e)); });
  };
  const update = async (doc, data) => {
    try { await payrollApi.updateDocument(doc.id, data); load(); } catch (e) { setError(apiError(e)); }
  };

  const rows = versions.map((t) => ({ t, doc: forDate(docs, t.valid_from) })).filter((x) => x.doc || signed);
  if (!rows.length) {
    return contractDoc && !signed ? (
      <Typography sx={{ fontSize: 12.5, color: "#667085" }}>
        Sutartis dar nepasirašyta – susitarimo nereikia: pakeistas sąlygas į sutartį įrašys „Atnaujinti iš kortelės“.
      </Typography>
    ) : null;
  }

  return (
    <Box sx={{ borderTop: "1px solid #F2F4F7", pt: 1.5 }}>
      <Typography sx={{ fontSize: 13.5, fontWeight: 600, mb: 1 }}>Sutarties pakeitimai</Typography>
      <Stack gap={1}>
        {rows.map(({ t, doc }) => {
          const done = doc && doc.employee_signed && doc.employer_signed;
          return (
            <Box key={t.id} sx={{ p: 1.5, borderRadius: 2, border: "1px solid", borderColor: doc ? "#EAECF0" : "#FEDF89",
              bgcolor: doc ? "#FFFFFF" : "#FFFAEB" }}>
              <Stack direction="row" alignItems="center" gap={1} flexWrap="wrap">
                <DescriptionOutlinedIcon sx={{ fontSize: 18, color: doc ? "#475467" : "#B54708" }} />
                <Typography sx={{ fontSize: 13.5, fontWeight: 500, flex: 1, minWidth: 220 }}>
                  {doc ? doc.title : `Sąlygos pakeistos nuo ${t.valid_from} – reikia susitarimo dėl sutarties pakeitimo`}
                </Typography>
                {doc && <Chip size="small" label={done ? "Pasirašyta" : "Paruošta pasirašyti"} color={done ? "success" : "warning"} variant="outlined" />}
              </Stack>
              <Stack direction="row" gap={1.5} alignItems="center" flexWrap="wrap" mt={1}>
                {!doc && (
                  <Button size="small" variant="contained" disableElevation disabled={busy === t.id} onClick={() => generate(t)}
                    sx={{ textTransform: "none", fontWeight: 600 }}>
                    {busy === t.id ? "Ruošiama…" : "Sugeneruoti susitarimą"}
                  </Button>
                )}
                {doc && (
                  <Button size="small" startIcon={<VisibilityOutlinedIcon />} onClick={() => openView(doc)} sx={{ textTransform: "none" }}>
                    Peržiūrėti / spausdinti
                  </Button>
                )}
                {doc && !doc.employee_signed && !doc.employer_signed && (
                  <Button size="small" disabled={busy === t.id} onClick={() => generate(t)} sx={{ textTransform: "none" }}>Atnaujinti</Button>
                )}
                {doc && (
                  <>
                    <FormControlLabel sx={{ ml: { sm: "auto" } }}
                      control={<Checkbox size="small" checked={!!doc.employee_signed}
                        onChange={(e) => update(doc, { employee_signed: e.target.checked, signed_date: doc.signed_date || today() })} />}
                      label={<Typography sx={{ fontSize: 13 }}>Pasirašė darbuotojas</Typography>} />
                    <FormControlLabel
                      control={<Checkbox size="small" checked={!!doc.employer_signed}
                        onChange={(e) => update(doc, { employer_signed: e.target.checked, signed_date: doc.signed_date || today() })} />}
                      label={<Typography sx={{ fontSize: 13 }}>Pasirašė darbdavys</Typography>} />
                  </>
                )}
              </Stack>
              {!doc && (
                <Typography sx={{ fontSize: 12, color: "#667085", mt: .75 }}>
                  Pasirašytą sutartį keisti galima tik raštišku šalių susitarimu (DK 45 str.). Kartu sugeneruojamas pranešimas apie
                  pakeistas darbo sąlygas – jį reikia įteikti iki pakeitimų įsigaliojimo (DK 44 str. 3 d.).
                </Typography>
              )}
            </Box>
          );
        })}
      </Stack>
      {warnings.map((w) => <Alert key={w} severity="warning" sx={{ mt: 1, py: 0 }}>{w}</Alert>)}
      {error && <Alert severity="error" sx={{ mt: 1, py: 0 }}>{error}</Alert>}
      <DocPreviewDialog open={!!view} html={view?.html} onClose={() => setView(null)}
        title={view?.doc?.title || "Susitarimas"} sub={view?.doc?.number ? `Nr. ${view.doc.number}` : ""} />
    </Box>
  );
}
