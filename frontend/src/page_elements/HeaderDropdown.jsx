// Antraštės meniu mygtukas su mažu langeliu po juo (svečio „DokSkeno galimybės“ ir „Admin“).
import { useEffect, useRef, useState } from "react";
import { Link as RouterLink, useLocation } from "react-router-dom";
import { Box, Button, ClickAwayListener } from "@mui/material";
import KeyboardArrowDownIcon from "@mui/icons-material/KeyboardArrowDown";

export const headerButtonSx = {
  minHeight: 44,
  px: 2,
  borderRadius: "99px",
  color: "#1B1C1E",
  fontFamily: "Inter, Arial, sans-serif",
  fontSize: 16,
  fontWeight: 600,
  letterSpacing: "normal",
  textTransform: "none",
  whiteSpace: "nowrap",
  "&:hover": { color: "#1B1C1E", background: "#F1F1F1" },
};

// items: [{ text, path, icon? }]
export default function HeaderDropdown({ id, label, items }) {
  const [open, setOpen] = useState(false);
  const buttonRef = useRef(null);
  const timeoutRef = useRef(null);
  const hoverRef = useRef(false);
  const { pathname } = useLocation();

  useEffect(() => () => clearTimeout(timeoutRef.current), []);

  const close = () => setOpen(false);

  const handleEnter = (e) => {
    if (e.pointerType !== "mouse") return;
    clearTimeout(timeoutRef.current);
    hoverRef.current = true;
    setOpen(true);
  };

  const handleLeave = (e) => {
    if (e.pointerType !== "mouse") return;
    hoverRef.current = false;
    timeoutRef.current = setTimeout(close, 200);
  };

  return (
    <ClickAwayListener onClickAway={close}>
      <Box
        onPointerEnter={handleEnter}
        onPointerLeave={handleLeave}
        onKeyDown={(e) => {
          if (e.key !== "Escape") return;
          close();
          buttonRef.current?.focus();
        }}
        onBlur={(e) => {
          if (e.relatedTarget && !e.currentTarget.contains(e.relatedTarget)) close();
        }}
        sx={{ position: "relative" }}
      >
        <Button
          ref={buttonRef}
          disableRipple
          aria-expanded={open}
          aria-controls={id}
          onClick={() => setOpen((prev) => hoverRef.current || !prev)}
          sx={{ ...headerButtonSx, background: open ? "#F1F1F1" : "none" }}
          endIcon={
            <KeyboardArrowDownIcon sx={{ transition: "transform 0.2s", transform: open ? "rotate(180deg)" : "none" }} />
          }
        >
          {label}
        </Button>

        {open && (
          <Box
            id={id}
            sx={{
              position: "absolute",
              top: "calc(100% + 6px)",
              left: "50%",
              transform: "translateX(-50%)",
              zIndex: 1300,
              minWidth: 260,
              p: 1,
              borderRadius: 4,
              background: "white",
              boxShadow: "0 20px 50px rgba(30, 30, 34, 0.18), 0 0 0 1px rgba(30, 30, 34, 0.06)",
              animation: "header-dropdown-in 0.16s ease-out",
              "@keyframes header-dropdown-in": { from: { opacity: 0, translate: "0 -6px" } },
              "@media (prefers-reduced-motion: reduce)": { animation: "none" },
            }}
          >
            {items.map(({ text, path, icon: Icon }) => (
              <Box
                key={path}
                component={RouterLink}
                to={path}
                onClick={close}
                aria-current={pathname === path ? "page" : undefined}
                sx={{
                  display: "flex",
                  alignItems: "center",
                  gap: 1.5,
                  minHeight: 44,
                  px: 1.75,
                  borderRadius: 2.5,
                  color: "#1B1C1E",
                  fontFamily: "Inter, Arial, sans-serif",
                  fontSize: 15,
                  fontWeight: 500,
                  textDecoration: "none",
                  whiteSpace: "nowrap",
                  "&:hover": { color: "#1B1C1E", background: "#F4F4F4" },
                  "&:focus-visible": { outline: "2px solid #1B1C1E", outlineOffset: "-2px" },
                }}
              >
                {Icon && <Icon aria-hidden="true" sx={{ fontSize: 20, color: "#5B6066" }} />}
                {text}
              </Box>
            ))}
          </Box>
        )}
      </Box>
    </ClickAwayListener>
  );
}
