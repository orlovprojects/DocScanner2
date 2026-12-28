import { useEffect, useState } from "react";
import {
  Alert, Box, Button, CircularProgress, Table, TableBody, TableCell, TableContainer,
  TableHead, TableRow, Typography, useMediaQuery,
} from "@mui/material";
import { useTheme } from "@mui/material/styles";
import { C, card, textBtn } from "./shopifyStyles";
import { shopifyApi, shopifyError } from "../api/shopify";

const pad = (n) => String(n).padStart(2, "0");
const day = (v) => {
  const d = new Date(v);
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
};
const time = (v) => new Date(v).toLocaleTimeString("lt-LT", { hour: "2-digit", minute: "2-digit" });
const credits = (v) => Number(v || 0).toLocaleString("lt-LT", { maximumFractionDigits: 2 });
const num = (v) => v ?? "–";

const STATUS = {
  queued: { text: "Vykdoma", color: "info.main" },
  processing: { text: "Vykdoma", color: "info.main" },
  no_credits: { text: "Pritrūko kreditų", color: "warning.dark" },
  failed: { text: "Nutrūko", color: "error.main" },
};

const period = (s) => {
  const from = s.date_from || s.since;
  if (s.mode === "recalc" && !from && !s.date_to) return "Visos sąskaitos";
  const to = s.date_to || day(s.created_at);
  return from ? `${from} – ${to}` : `Iki ${to}`;
};

const toRow = (s) => {
  const recalc = s.mode === "recalc";
  return {
    id: s.id,
    recalc,
    status: STATUS[s.status],
    error: s.status === "failed" ? s.error : "",
    date: `${day(s.created_at)} ${time(s.created_at)}`,
    period: period(s),
    changed: s.created_count,
    details: s.details || [],
    values: [
      { label: "Sąskaitos", value: recalc ? "–" : s.created_count - (s.credit_count || 0) },
      { label: "Kreditinės", value: recalc ? "–" : num(s.credit_count) },
      { label: "Praleista, jau sukurta", value: recalc ? "–" : num(s.existing_count) },
      { label: "Reikia patikrinti", value: recalc ? "–" : s.review_count, warn: !recalc && s.review_count > 0 },
      { label: "Kreditai", value: credits(s.credits_used) },
    ],
  };
};

const HEAD = ["Sąskaitos", "Kreditinės", "Praleista, jau sukurta", "Reikia patikrinti", "Kreditai"];

const DETAILS_SHOWN = 3;

function Notes({ row }) {
  const [all, setAll] = useState(false);
  const details = all ? row.details : row.details.slice(0, DETAILS_SHOWN);
  return (
    <>
      {row.recalc && (
        <Typography variant="body2" color="text.secondary">Perskaičiavimas, pakeista: {row.changed}</Typography>
      )}
      {row.status && (
        <Typography variant="body2" sx={{ color: row.status.color, fontWeight: 600 }}>{row.status.text}</Typography>
      )}
      {row.error && (
        <Typography variant="body2" color="text.secondary" sx={{ overflowWrap: "anywhere" }}>{row.error}</Typography>
      )}
      {details.map((d) => (
        <Typography key={`${d.order_name}${d.reason}`} variant="body2" color="text.secondary" sx={{ mt: 0.5, overflowWrap: "anywhere" }}>
          {d.order_name && <b>{d.order_name} </b>}{d.reason}
        </Typography>
      ))}
      {row.details.length > DETAILS_SHOWN && (
        <Button size="small" onClick={() => setAll(!all)} sx={{ ...textBtn, minHeight: 30, px: 1, ml: -1 }}>
          {all ? "Rodyti mažiau" : `Rodyti visus (${row.details.length})`}
        </Button>
      )}
    </>
  );
}

export default function ShopifySyncHistory({ store, refreshKey }) {
  const isMobile = useMediaQuery(useTheme().breakpoints.down("md"));
  const [items, setItems] = useState(null);
  const [hasMore, setHasMore] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    let alive = true;
    shopifyApi.syncs(store.id, 0)
      .then((r) => {
        if (!alive) return;
        setItems(r.results);
        setHasMore(r.has_more);
        setError("");
      })
      .catch((e) => alive && setError(shopifyError(e, "Nepavyko gauti istorijos")));
    return () => { alive = false; };
  }, [store.id, refreshKey]);

  const more = async () => {
    setLoadingMore(true);
    try {
      const r = await shopifyApi.syncs(store.id, items.length);
      setItems((prev) => [...prev, ...r.results.filter((s) => !prev.some((p) => p.id === s.id))]);
      setHasMore(r.has_more);
      setError("");
    } catch (e) {
      setError(shopifyError(e, "Nepavyko gauti istorijos"));
    } finally {
      setLoadingMore(false);
    }
  };

  const rows = (items || []).map(toRow);

  return (
    <Box sx={{ ...card, mb: 3 }}>
      {error && <Alert severity="error" sx={{ m: 2 }}>{error}</Alert>}
      {!items && !error && (
        <Box sx={{ display: "flex", justifyContent: "center", py: 6 }}><CircularProgress size={28} /></Box>
      )}
      {items?.length === 0 && (
        <Typography color="text.secondary" sx={{ p: 3 }}>{store.platform === "etsy" ? "Sąskaitų dar nekūrėte" : "Sinchronizavimų dar nebuvo"}</Typography>
      )}

      {rows.length > 0 && !isMobile && (
        <TableContainer>
          <Table
            size="small"
            sx={{
              "& td, & th": { px: 1.5, py: 1.5, borderColor: C.line, "&:first-of-type": { pl: 3 }, "&:last-of-type": { pr: 3 } },
              "& th": { bgcolor: C.head, color: C.sub, fontSize: 12.5, fontWeight: 700, py: 1.25 },
              "& td": { verticalAlign: "top", fontVariantNumeric: "tabular-nums" },
            }}
          >
            <TableHead>
              <TableRow>
                <TableCell>Data</TableCell>
                <TableCell>Laikotarpis</TableCell>
                {HEAD.map((h) => <TableCell key={h} align="right" sx={{ lineHeight: 1.3 }}>{h}</TableCell>)}
              </TableRow>
            </TableHead>
            <TableBody>
              {rows.map((row) => (
                <TableRow key={row.id} sx={{ "&:last-child td": { borderBottom: 0 } }}>
                  <TableCell sx={{ whiteSpace: "nowrap" }}>{row.date}</TableCell>
                  <TableCell>
                    <Box sx={{ whiteSpace: "nowrap" }}>{row.period}</Box>
                    <Notes row={row} />
                  </TableCell>
                  {row.values.map((v) => (
                    <TableCell key={v.label} align="right" sx={v.warn ? { color: "warning.dark", fontWeight: 600 } : undefined}>
                      {v.value}
                    </TableCell>
                  ))}
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </TableContainer>
      )}

      {rows.length > 0 && isMobile && rows.map((row, i) => (
        <Box key={row.id} sx={{ p: 2, borderTop: i ? "1px solid" : 0, borderColor: "divider" }}>
          <Typography variant="body2" sx={{ fontWeight: 600 }}>{row.date}</Typography>
          <Typography variant="body2" color="text.secondary">{row.period}</Typography>
          <Notes row={row} />
          {row.values.filter((v) => v.value !== "–").map((v) => (
            <Box key={v.label} sx={{ display: "flex", justifyContent: "space-between", gap: 2, mt: 0.75 }}>
              <Typography variant="body2" color="text.secondary">{v.label}</Typography>
              <Typography variant="body2" sx={{ fontWeight: 600, fontVariantNumeric: "tabular-nums", color: v.warn ? "warning.dark" : undefined }}>
                {v.value}
              </Typography>
            </Box>
          ))}
        </Box>
      ))}

      {hasMore && (
        <Box sx={{ p: 1.5, textAlign: "center", borderTop: "1px solid", borderColor: "divider" }}>
          <Button onClick={more} disabled={loadingMore} sx={textBtn}>
            {loadingMore ? "Kraunama..." : "Rodyti daugiau"}
          </Button>
        </Box>
      )}
    </Box>
  );
}
