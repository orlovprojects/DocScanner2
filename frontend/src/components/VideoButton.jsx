import { useState } from "react";
import { Box, ButtonBase, Dialog, IconButton, Typography } from "@mui/material";
import CloseIcon from "@mui/icons-material/Close";
import PlayCircleIcon from "@mui/icons-material/PlayCircle";

// Tinka bet kokia YouTube nuoroda: watch?v=, youtu.be, shorts, live, embed arba tik video ID
const videoId = (url) => {
  const v = (url || "").trim();
  if (/^[\w-]{11}$/.test(v)) return v;
  return v.match(/(?:[?&]v=|youtu\.be\/|\/(?:embed|shorts|live)\/)([\w-]{11})/)?.[1] || "";
};

/** Raudona „play“ ikona, kuri atidaro dialogą su YouTube video. Be nuorodos nerodoma. */
export default function VideoButton({ url, title = "Video instrukcija" }) {
  const [open, setOpen] = useState(false);
  const id = videoId(url);
  if (!id) return null;

  return (
    <>
      <ButtonBase
        onClick={() => setOpen(true)}
        sx={{
          gap: 0.75, minHeight: 40, px: 1, borderRadius: "8px", color: "text.secondary",
          "&:hover .label": { textDecoration: "underline" },
          "&.Mui-focusVisible": { outline: "2px solid #23272B", outlineOffset: 2 },
        }}
      >
        <PlayCircleIcon sx={{ fontSize: 24, color: "error.main" }} />
        <Typography className="label" component="span" sx={{ fontSize: 14, fontWeight: 600 }}>{title}</Typography>
      </ButtonBase>
      <Dialog
        open={open}
        onClose={() => setOpen(false)}
        maxWidth="md"
        fullWidth
        disableScrollLock
        aria-label={title}
        slotProps={{ paper: { sx: { borderRadius: "12px", m: { xs: 1.5, sm: 4 }, width: { xs: "calc(100% - 24px)", sm: "calc(100% - 64px)" } } } }}
      >
        <Box sx={{ display: "flex", alignItems: "center", justifyContent: "space-between", pl: 2.5, pr: 1, py: 1 }}>
          <Typography component="h2" sx={{ fontSize: 16, fontWeight: 700, color: "#101828" }}>{title}</Typography>
          <IconButton onClick={() => setOpen(false)} aria-label="Uždaryti"><CloseIcon /></IconButton>
        </Box>
        <Box
          component="iframe"
          src={`https://www.youtube-nocookie.com/embed/${id}?autoplay=1&rel=0`}
          title={title}
          allow="autoplay; encrypted-media; picture-in-picture; fullscreen"
          allowFullScreen
          referrerPolicy="strict-origin-when-cross-origin"
          sx={{ display: "block", width: "100%", aspectRatio: "16 / 9", border: 0, bgcolor: "#000" }}
        />
      </Dialog>
    </>
  );
}
