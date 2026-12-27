// Bendras „Shopify“ puslapio stilius (kaip darbo laiko žiniaraštyje)
export const C = {
  text: "#101828", sub: "#475467", mute: "#667085", line: "#E4E7EC", head: "#F2F4F7",
  dark: "#23272B", shopify: "#5E8E3E",
};

export const card = { bgcolor: "#fff", border: `1px solid ${C.line}`, borderRadius: "12px", overflow: "hidden" };

const btn = {
  textTransform: "none", fontSize: 14, fontWeight: 500, lineHeight: 1.3, minHeight: 42,
  borderRadius: "9px", px: 2, whiteSpace: "nowrap", boxShadow: "none",
};
export const mainBtn = {
  ...btn, bgcolor: C.dark, color: "#fff", "&:hover": { bgcolor: "#393F44", boxShadow: "none" },
};
export const lineBtn = {
  ...btn, bgcolor: "#fff", color: C.text, border: "1px solid #CCD1D5", "&:hover": { bgcolor: "#F9FAFB" },
};
export const textBtn = { ...btn, color: C.sub, "&:hover": { bgcolor: C.head } };
export const dangerBtn = { ...btn, color: "#6A4545", "&:hover": { color: "#B42318", bgcolor: "#FFF2F1" } };

export const heading = { fontSize: 17, fontWeight: 700, color: C.text, lineHeight: 1.35 };
export const hint = { fontSize: 13.5, color: C.sub, lineHeight: 1.5 };

export const inputs = { "& .MuiOutlinedInput-root": { bgcolor: "#fff", borderRadius: "8px" } };

export const segment = {
  bgcolor: "#EEF1F5", p: "3px", borderRadius: "10px", gap: "3px",
  "& .MuiToggleButton-root": {
    border: 0, borderRadius: "8px !important", m: "0 !important", px: 2, minHeight: 36,
    textTransform: "none", fontSize: 14, fontWeight: 500, lineHeight: 1.25, color: C.sub,
    "&:hover": { bgcolor: "rgba(255,255,255,.55)" },
    "&.Mui-selected, &.Mui-selected:hover": {
      bgcolor: "#fff", color: C.text, boxShadow: "0 1px 3px rgba(16,24,40,.12)",
    },
  },
};

export const darkSwitch = {
  "& .Mui-checked": { color: `${C.dark} !important` },
  "& .Mui-checked + .MuiSwitch-track": { bgcolor: `${C.dark} !important` },
};
