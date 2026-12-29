import { useState } from "react";
import { IconButton, Popover, Typography } from "@mui/material";
import HelpOutlineIcon from "@mui/icons-material/HelpOutline";
import { C, hint } from "./shopifyStyles";

/** Klaustukas su paaiškinimu. Atidaromas paspaudus, todėl veikia ir telefone. */
export default function HelpButton({ label, items }) {
  const [anchor, setAnchor] = useState(null);
  return (
    <>
      <IconButton size="small" aria-label={label} onClick={(e) => setAnchor(e.currentTarget)} sx={{ color: C.mute }}>
        <HelpOutlineIcon sx={{ fontSize: 20 }} />
      </IconButton>
      <Popover
        open={Boolean(anchor)}
        anchorEl={anchor}
        onClose={() => setAnchor(null)}
        disableScrollLock
        anchorOrigin={{ vertical: "bottom", horizontal: "center" }}
        transformOrigin={{ vertical: "top", horizontal: "center" }}
        slotProps={{ paper: { sx: { borderRadius: "10px", p: 2, width: 360, maxWidth: "calc(100vw - 32px)" } } }}
      >
        {items.map(([title, text]) => (
          <Typography key={title} sx={{ ...hint, "& + &": { mt: 1.25 } }}>
            <b style={{ color: C.text }}>{title}</b>
            <br />
            {text}
          </Typography>
        ))}
      </Popover>
    </>
  );
}
