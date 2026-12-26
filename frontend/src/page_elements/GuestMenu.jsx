// Neprisijungusių lankytojų meniu: mažas langelis kompiuteryje ir per visą ekraną telefone.
// Kompiuteryje rodomos tik GROUPS[0] funkcijos, telefone - visi GROUPS ir INFO_LINKS.
import { useState } from "react";
import { Link as RouterLink, useLocation } from "react-router-dom";
import { Box, Button, Collapse, IconButton } from "@mui/material";
import KeyboardArrowDownIcon from "@mui/icons-material/KeyboardArrowDown";
import CloseIcon from "@mui/icons-material/Close";
import DocumentScannerOutlinedIcon from "@mui/icons-material/DocumentScannerOutlined";
import ReceiptLongOutlinedIcon from "@mui/icons-material/ReceiptLongOutlined";
import PaymentsOutlinedIcon from "@mui/icons-material/PaymentsOutlined";
import DescriptionOutlinedIcon from "@mui/icons-material/DescriptionOutlined";
import CalculateOutlinedIcon from "@mui/icons-material/CalculateOutlined";
import CalendarMonthOutlinedIcon from "@mui/icons-material/CalendarMonthOutlined";
import PersonOutlineIcon from "@mui/icons-material/PersonOutline";
import GroupsOutlinedIcon from "@mui/icons-material/GroupsOutlined";
import AccountBalanceOutlinedIcon from "@mui/icons-material/AccountBalanceOutlined";
import PercentIcon from "@mui/icons-material/Percent";
import TextFieldsIcon from "@mui/icons-material/TextFields";
import HeaderDropdown from "./HeaderDropdown";

const FONT = "Inter, Arial, sans-serif";
const INK = "#1B1C1E";
const MUTED = "#5B6066";
const LINE = "#E4E4E4";
const SOFT = "#F4F4F4";

const GROUPS = [
  {
    title: "Funkcijos",
    items: [
      {
        text: "Sąskaitų skaitmenizavimas",
        note: "Nuskaito sąskaitas ir perkelia į apskaitos programą",
        path: "/saskaitu-skaitmenizavimas-dokskenas",
        icon: DocumentScannerOutlinedIcon,
      },
      {
        text: "Sąskaitų išrašymas",
        note: "Sąskaitos klientams, siuntimas ir mokėjimai",
        path: "/saskaitu-israsymas",
        icon: ReceiptLongOutlinedIcon,
      },
      {
        text: "Darbo užmokesčio apskaita",
        note: "Grafikai, tabeliai, atlyginimai ir deklaracijos",
        path: "/darbo-uzmokescio-apskaita",
        icon: PaymentsOutlinedIcon,
      },
    ],
  },
  {
    title: "Nemokami įrankiai",
    items: [
      { text: "DAS generatorius", path: "/tinklarastis/darbo-apmokeimo-sistemos-das-dokumento-generatorius", icon: DescriptionOutlinedIcon },
      { text: "Atlyginimo skaičiuoklė", path: "/", icon: CalculateOutlinedIcon },
      { text: "Darbo laiko žiniaraštis", path: "/darbo-laiko-apskaitos-ziniarastis", icon: CalendarMonthOutlinedIcon },
      { text: "IV skaičiuoklė", path: "/individualios-veiklos-skaiciuokle", icon: PersonOutlineIcon },
      { text: "MB skaičiuoklė", path: "/mazosios-bendrijos-skaiciuokle", icon: GroupsOutlinedIcon },
      { text: "GPM skaičiuoklė", path: "/gpm-skaiciuokle", icon: AccountBalanceOutlinedIcon },
      { text: "PVM skaičiuoklė", path: "/pvm-skaiciuokle", icon: PercentIcon },
      { text: "Suma žodžiais", path: "/suma-zodziais", icon: TextFieldsIcon },
    ],
  },
  {
    title: "Integracijos",
    items: [
      { text: "Rivilė", path: "/rivile" },
      { text: "Finvalda", path: "/finvalda" },
      { text: "Site.pro", path: "/site-pro" },
      { text: "Centas", path: "/centas" },
      { text: "Agnum", path: "/agnum" },
      { text: "Debetas", path: "/debetas" },
      { text: "Pragma", path: "/pragma" },
      { text: "Apskaita5", path: "/apskaita5" },
      { text: "APSA", path: "/apsa" },
    ],
  },
];

const INFO_LINKS = [
  { text: "Naudojimo gidas", path: "/naudojimo-gidas" },
  { text: "Tinklaraštis", path: "/tinklarastis" },
  { text: "Apie mus", path: "/apie-mus" },
  { text: "Susisiekti", path: "/susisiekti" },
];

const linkSx = {
  color: INK,
  fontFamily: FONT,
  textDecoration: "none",
  "&:hover": { color: INK },
  "&:focus-visible": { outline: "2px solid #1B1C1E", outlineOffset: "2px" },
};

const pillSx = {
  minHeight: 48,
  px: 2.75,
  borderRadius: "99px",
  fontFamily: FONT,
  fontSize: 16,
  fontWeight: 600,
  letterSpacing: "normal",
  textTransform: "none",
  whiteSpace: "nowrap",
};
const darkPillSx = { ...pillSx, color: "white", background: INK, "&:hover": { color: "white", background: "#3A3D41" } };
const lightPillSx = { ...pillSx, color: INK, background: "white", border: "1px solid #C6C8CA", "&:hover": { background: SOFT } };

const MenuLink = ({ item, onClick }) => {
  const { pathname } = useLocation();
  const { text, note, path, icon: Icon } = item;
  const active = pathname === path;
  return (
    <Box
      component={RouterLink}
      to={path}
      onClick={onClick}
      aria-current={active ? "page" : undefined}
      sx={{
        ...linkSx,
        display: "flex",
        alignItems: note ? "flex-start" : "center",
        gap: 1.5,
        minHeight: 44,
        mx: -1,
        px: 1,
        py: note ? 1 : 0.5,
        borderRadius: 2,
        background: active ? SOFT : "none",
        "&:hover": { color: INK, background: SOFT },
      }}
    >
      {Icon && <Icon aria-hidden="true" sx={{ flexShrink: 0, fontSize: 22, color: MUTED }} />}
      <Box sx={{ minWidth: 0, textAlign: "left" }}>
        <Box sx={{ fontSize: 16, fontWeight: 500, lineHeight: 1.4 }}>{text}</Box>
        {note && <Box sx={{ mt: 0.25, fontSize: 14, color: MUTED, lineHeight: 1.45 }}>{note}</Box>}
      </Box>
    </Box>
  );
};

// ─── Kompiuteris ─────────────────────────────────────────────────
export const GuestMegaMenu = () => (
  <HeaderDropdown id="guest-menu" label="DokSkeno galimybės" items={GROUPS[0].items} />
);

// ─── Telefonas ir planšetė (Drawer turinys) ──────────────────────
export const GuestMobileMenu = ({ logoSrc, logoAlt, onClose, onStartTrial }) => {
  const [openGroup, setOpenGroup] = useState("Funkcijos");
  const groups = [...GROUPS, { title: "Informacija", items: INFO_LINKS }];

  return (
    <Box sx={{ display: "flex", flexDirection: "column", height: "100%", color: INK, fontFamily: FONT }}>
      <Box
        sx={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          flexShrink: 0,
          height: 64,
          pl: 2,
          pr: 1,
          background: "white",
          borderBottom: `1px solid ${LINE}`,
        }}
      >
        <RouterLink to="/" onClick={onClose} style={{ display: "flex" }}>
          <img src={logoSrc} alt={logoAlt} style={{ height: 40, filter: "brightness(1.03)" }} />
        </RouterLink>
        <IconButton onClick={onClose} aria-label="Uždaryti meniu" sx={{ width: 48, height: 48, color: INK }}>
          <CloseIcon sx={{ fontSize: 28 }} />
        </IconButton>
      </Box>

      <Box component="nav" aria-label="Meniu" sx={{ flex: 1, minHeight: 0, overflowY: "auto", px: 2.5 }}>
        {groups.map(({ title, items }) => {
          const open = openGroup === title;
          return (
            <Box key={title} sx={{ borderBottom: `1px solid ${LINE}` }}>
              <Button
                fullWidth
                disableRipple
                aria-expanded={open}
                onClick={() => setOpenGroup(open ? "" : title)}
                endIcon={
                  <KeyboardArrowDownIcon sx={{ transition: "transform 0.2s", transform: open ? "rotate(180deg)" : "none" }} />
                }
                sx={{
                  justifyContent: "space-between",
                  minHeight: 64,
                  px: 0,
                  color: INK,
                  fontFamily: FONT,
                  fontSize: 20,
                  fontWeight: 600,
                  letterSpacing: "-.02em",
                  textTransform: "none",
                  "&:hover": { background: "none" },
                  "& .MuiButton-endIcon svg": { fontSize: 26 },
                }}
              >
                {title}
              </Button>
              <Collapse in={open} timeout={200} unmountOnExit>
                <Box
                  sx={{
                    display: "grid",
                    gridTemplateColumns: title === "Integracijos" ? "repeat(2, minmax(0, 1fr))" : "minmax(0, 1fr)",
                    columnGap: 2,
                    pb: 2,
                  }}
                >
                  {items.map((item) => <MenuLink key={item.path} item={item} onClick={onClose} />)}
                </Box>
              </Collapse>
            </Box>
          );
        })}
      </Box>

      <Box sx={{ display: "grid", flexShrink: 0, gap: 1, p: 2.5, borderTop: `1px solid ${LINE}` }}>
        <Button fullWidth onClick={() => { onClose(); onStartTrial(); }} sx={{ ...darkPillSx, minHeight: 52 }}>
          Išbandyti nemokamai
        </Button>
        <Button fullWidth component={RouterLink} to="/prisijungti" onClick={onClose} sx={{ ...lightPillSx, minHeight: 52 }}>
          Prisijungti
        </Button>
      </Box>
    </Box>
  );
};
