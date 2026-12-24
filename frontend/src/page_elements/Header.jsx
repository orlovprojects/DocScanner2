import { useState, useEffect, useRef } from "react";
import { useAuth } from "../contexts/useAuth";
import { useNavigate, useLocation, Link as RouterLink } from "react-router-dom";
import {
  AppBar,
  Toolbar,
  Button,
  Box,
  IconButton,
  Drawer,
  List,
  ListItem,
  ListItemText,
  ListItemIcon,
  useMediaQuery,
  Menu,
  MenuItem,
  Tooltip,
  Divider,
  Paper,
  Popper,
  Grow,
  ClickAwayListener,
  MenuList,
  Collapse,
} from "@mui/material";
import MenuIcon from "@mui/icons-material/Menu";
import CloseIcon from "@mui/icons-material/Close";
import LoginIcon from "@mui/icons-material/Login";
import LogoutIcon from "@mui/icons-material/Logout";
import AccountCircleIcon from "@mui/icons-material/AccountCircle";
import KeyboardArrowDownIcon from "@mui/icons-material/KeyboardArrowDown";
import ExpandLess from "@mui/icons-material/ExpandLess";
import ExpandMore from "@mui/icons-material/ExpandMore";
import AdminPanelSettingsIcon from "@mui/icons-material/AdminPanelSettings";
import DocumentScannerOutlinedIcon from "@mui/icons-material/DocumentScannerOutlined";
import ReceiptLongOutlinedIcon from "@mui/icons-material/ReceiptLongOutlined";
import PaymentsOutlinedIcon from "@mui/icons-material/PaymentsOutlined";

import { api } from "../api/endpoints";
import HeaderChristmas from "./HeaderChristmas"; // KALĖDOS - po švenčių ištrinti

// ─── Mega-menu config ────────────────────────────────────────────
const MEGA_MENUS = {
  admin: {
    label: "Admin",
    icon: AdminPanelSettingsIcon,
    items: [
      { text: "Analytics", path: "/admin-dashboard" },
      { text: "Klaidų suvestinė", path: "/admin-suvestine" },
      { text: "Visi failai", path: "/admin-visi-failai" },
      { text: "Visi važtaraščiai", path: "/admin-vaztarasciai" },
      { text: "Klientai", path: "/admin-klientai" },
      { text: "Išrašymas visos sąskaitos", path: "/admin-israsytos-saskaitos" },
      { text: "Newsletter", path: "/admin-newsletter" },
    ],
  },
  skaitmenizavimas: {
    label: "Skaitmenizavimas",
    items: [
      { text: "Suvestinė", path: "/suvestine" },
      { text: "Iš klientų", path: "/is-klientu" },
      { text: "Nustatymai", path: "/nustatymai" },
    ],
  },
  israsymas: {
    label: "Išrašymas",
    tag: "Nauja",
    items: [
      { text: "Sąskaitos", path: "/israsymas" },
      // { text: "Banko išrašai", path: "/israsymas/banko-israsai" },
      { text: "Klientai", path: "/israsymas/klientai" },
      { text: "Prekės / paslaugos", path: "/israsymas/prekes-paslaugos" },
      { text: "Serijos ir numeracijos", path: "/israsymas/serijos-numeracijos" },
      { text: "Matavimo vienetai", path: "/israsymas/matavimo-vienetai" },
      { text: "Nustatymai", path: "/israsymas/nustatymai" },
    ],
  },
};

// ─── Neprisijungusiems: DokSkeno galimybės ───────────────────────
const GUEST_FEATURES = {
  label: "DokSkeno galimybės",
  items: [
    {
      text: "Sąskaitų skaitmenizavimas",
      note: "Nuskaito sąskaitas ir perkelia į apskaitos programą",
      path: "/saskaitu-skaitmenizavimas-dokskenas",
      icon: DocumentScannerOutlinedIcon,
      color: "#C4252B",
      bg: "#FBE4E2",
    },
    {
      text: "Sąskaitų išrašymas",
      note: "Sąskaitos klientams, siuntimas ir mokėjimai",
      path: "/saskaitu-israsymas",
      icon: ReceiptLongOutlinedIcon,
      color: "#1F5C94",
      bg: "#E0ECF7",
    },
    {
      text: "Darbo užmokesčio apskaita",
      note: "Grafikai, tabeliai, atlyginimai ir deklaracijos",
      path: "/darbo-uzmokescio-apskaita",
      icon: PaymentsOutlinedIcon,
      color: "#0F6B54",
      bg: "#DFF3EC",
    },
  ],
};

const GuestMegaMenu = () => {
  const [open, setOpen] = useState(false);
  const anchorRef = useRef(null);
  const timeoutRef = useRef(null);
  const hoverRef = useRef(false);
  const { pathname } = useLocation();

  useEffect(() => () => clearTimeout(timeoutRef.current), []);

  const handleEnter = (e) => {
    if (e.pointerType !== "mouse") return;
    clearTimeout(timeoutRef.current);
    hoverRef.current = true;
    setOpen(true);
  };

  const handleLeave = (e) => {
    if (e.pointerType !== "mouse") return;
    hoverRef.current = false;
    timeoutRef.current = setTimeout(() => setOpen(false), 150);
  };

  return (
    <ClickAwayListener onClickAway={() => setOpen(false)}>
      <Box
        onPointerEnter={handleEnter}
        onPointerLeave={handleLeave}
        onKeyDown={(e) => {
          if (e.key !== "Escape") return;
          setOpen(false);
          anchorRef.current?.focus();
        }}
        onBlur={(e) => {
          if (e.relatedTarget && !e.currentTarget.contains(e.relatedTarget)) setOpen(false);
        }}
        sx={{ position: "relative", display: "inline-flex" }}
      >
        <Button
          ref={anchorRef}
          disableRipple
          aria-expanded={open}
          aria-controls="guest-features"
          onClick={() => setOpen((prev) => hoverRef.current || !prev)}
          sx={{
            color: "black",
            fontWeight: 700,
            fontFamily: "Arial",
            textTransform: "none",
            fontSize: 16,
            whiteSpace: "nowrap",
            px: 1.5,
            minHeight: 44,
            "&:hover": { background: "#F5F5F5" },
          }}
          endIcon={
            <KeyboardArrowDownIcon
              sx={{
                transition: "transform 0.2s",
                transform: open ? "rotate(180deg)" : "rotate(0deg)",
              }}
            />
          }
        >
          {GUEST_FEATURES.label}
        </Button>

        <Popper
          id="guest-features"
          open={open}
          anchorEl={anchorRef.current}
          placement="bottom"
          transition
          disablePortal
          sx={{ zIndex: 1300 }}
        >
          {({ TransitionProps }) => (
            <Grow {...TransitionProps} style={{ transformOrigin: "center top" }}>
              <Paper
                elevation={0}
                sx={{
                  mt: 0.5,
                  p: 1,
                  width: 400,
                  maxWidth: "calc(100vw - 32px)",
                  borderRadius: 3,
                  border: "1px solid #E6E6E6",
                  boxShadow: "0 16px 40px rgba(30, 30, 34, 0.14)",
                }}
              >
                {GUEST_FEATURES.items.map(({ text, note, path, icon: Icon, color, bg }) => (
                  <Box
                    key={path}
                    component={RouterLink}
                    to={path}
                    aria-current={pathname === path ? "page" : undefined}
                    onClick={() => setOpen(false)}
                    sx={{
                      display: "flex",
                      alignItems: "center",
                      gap: 1.75,
                      p: 1.25,
                      borderRadius: 2,
                      color: "black",
                      fontFamily: "Arial",
                      textDecoration: "none",
                      background: pathname === path ? "#F5F5F5" : "none",
                      "&:hover, &:focus-visible": { background: "#F5F5F5", color: "black" },
                    }}
                  >
                    <Box
                      sx={{
                        display: "grid",
                        placeItems: "center",
                        flexShrink: 0,
                        width: 44,
                        height: 44,
                        borderRadius: 2,
                        background: bg,
                      }}
                    >
                      <Icon sx={{ fontSize: 24, color }} />
                    </Box>
                    <Box sx={{ minWidth: 0, textAlign: "left" }}>
                      <Box sx={{ fontSize: 16, fontWeight: 700, lineHeight: 1.3 }}>{text}</Box>
                      <Box sx={{ mt: 0.25, fontSize: 14, color: "#555A5F", lineHeight: 1.35 }}>{note}</Box>
                    </Box>
                  </Box>
                ))}
              </Paper>
            </Grow>
          )}
        </Popper>
      </Box>
    </ClickAwayListener>
  );
};

// ─── Desktop hover-dropdown ──────────────────────────────────────
const NavDropdown = ({ menu, nav }) => {
  const [open, setOpen] = useState(false);
  const anchorRef = useRef(null);
  const timeoutRef = useRef(null);

  const handleEnter = () => {
    clearTimeout(timeoutRef.current);
    setOpen(true);
  };

  const handleLeave = () => {
    timeoutRef.current = setTimeout(() => setOpen(false), 150);
  };

  useEffect(() => () => clearTimeout(timeoutRef.current), []);

  const IconComponent = menu.icon;

  return (
    <Box
      onMouseEnter={handleEnter}
      onMouseLeave={handleLeave}
      sx={{ position: "relative", display: "inline-flex" }}
    >
      <Button
        ref={anchorRef}
        disableRipple
        sx={{
          mx: 2,
          color: "black",
          fontWeight: 600,
          fontFamily: "Arial",
          background: "none",
          textTransform: "none",
          fontSize: 16,
          cursor: "default",
          px: 1.5,
          py: 1,
          minHeight: 52,
          "&:hover": { background: "#F5F5F5" },
        }}
        startIcon={IconComponent ? <IconComponent sx={{ fontSize: 20 }} /> : null}
        endIcon={
          <KeyboardArrowDownIcon
            sx={{
              transition: "transform 0.2s",
              transform: open ? "rotate(180deg)" : "rotate(0deg)",
            }}
          />
        }
      >
        <Box
          sx={{
            position: "relative",
            display: "inline-flex",
            alignItems: "flex-end",
            minHeight: 30,
            pr: menu.tag ? 4.5 : 0,
            pt: 1.2,
            lineHeight: 1,
          }}
        >
          {menu.tag && (
            <Box
              component="span"
              sx={{
                position: "absolute",
                top: 0,
                right: 0,
                px: 0.9,
                py: "2px",
                borderRadius: "999px",
                backgroundColor: "#6B57E5",
                color: "white",
                fontSize: 10,
                fontWeight: 500,
                lineHeight: 1.2,
                textTransform: "none",
                whiteSpace: "nowrap",
              }}
            >
              {menu.tag}
            </Box>
          )}

          <Box
            component="span"
            sx={{
              fontWeight: 600,
            }}
          >
            {menu.label}
          </Box>
        </Box>
      </Button>

      <Popper
        open={open}
        anchorEl={anchorRef.current}
        placement="bottom-start"
        transition
        disablePortal
        sx={{ zIndex: 1300 }}
      >
        {({ TransitionProps }) => (
          <Grow {...TransitionProps} style={{ transformOrigin: "left top" }}>
            <Paper
              elevation={4}
              sx={{
                mt: 0.5,
                borderRadius: 2,
                minWidth: 220,
                py: 0.5,
              }}
            >
              <ClickAwayListener onClickAway={() => setOpen(false)}>
                <MenuList autoFocusItem={false}>
                  {menu.items.map((item) => (
                    <MenuItem
                      key={item.path}
                      onClick={() => {
                        setOpen(false);
                        nav(item.path);
                      }}
                      sx={{
                        fontFamily: "Arial",
                        fontSize: 15,
                        fontWeight: 500,
                        py: 1,
                        "&:hover": { background: "#F5F5F5" },
                      }}
                    >
                      {item.text}
                    </MenuItem>
                  ))}
                </MenuList>
              </ClickAwayListener>
            </Paper>
          </Grow>
        )}
      </Popper>
    </Box>
  );
};

// ─── Mobile collapsible section ──────────────────────────────────
const MobileDropdownSection = ({ menu, nav, closeDrawer }) => {
  const [open, setOpen] = useState(false);

  const IconComponent = menu.icon;

  return (
    <>
      <ListItem
        button
        onClick={() => setOpen((prev) => !prev)}
        sx={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
        }}
      >
        <Box sx={{ display: "flex", alignItems: "center", gap: 1 }}>
          {IconComponent && (
            <ListItemIcon sx={{ minWidth: "auto" }}>
              <IconComponent sx={{ fontSize: 22 }} />
            </ListItemIcon>
          )}
          <ListItemText
            primary={menu.label}
            primaryTypographyProps={{
              fontFamily: "Arial",
              fontWeight: 500,
              fontSize: 16,
            }}
          />
        </Box>

        <Box
          sx={{
            display: "flex",
            alignItems: "center",
            gap: 1,
            ml: 1,
          }}
        >
          {menu.tag && (
            <Box
              component="span"
              sx={{
                px: 1,
                py: "2px",
                borderRadius: "999px",
                backgroundColor: "#6B57E5",
                color: "white",
                fontSize: 10,
                fontWeight: 500,
                lineHeight: 1.2,
                textTransform: "none",
                whiteSpace: "nowrap",
              }}
            >
              {menu.tag}
            </Box>
          )}

          {open ? <ExpandLess /> : <ExpandMore />}
        </Box>
      </ListItem>

      <Collapse in={open} timeout="auto" unmountOnExit>
        <List disablePadding>
          {menu.items.map((item) => (
            <ListItem
              button
              key={item.path}
              sx={{ pl: 4 }}
              onClick={() => {
                closeDrawer();
                nav(item.path);
              }}
            >
              <ListItemText
                primary={item.text}
                primaryTypographyProps={{
                  fontFamily: "Arial",
                  fontSize: 15,
                }}
              />
            </ListItem>
          ))}
        </List>
      </Collapse>
    </>
  );
};

// ═════════════════════════════════════════════════════════════════
// HEADER
// ═════════════════════════════════════════════════════════════════
const Header = () => {
  const { isAuthenticated, logout_user } = useAuth();
  const nav = useNavigate();
  const location = useLocation();
  const [isDrawerOpen, setIsDrawerOpen] = useState(false);
  const [anchorEl, setAnchorEl] = useState(null);
  const isMobile = useMediaQuery("(max-width:600px)");
  const open = Boolean(anchorEl);
  // svečio meniu platesnis, todėl planšetėje rodomas burgeris
  const navFrom = isAuthenticated ? "sm" : "md";

  // Профиль для проверки is_superuser
  const [profile, setProfile] = useState(null);
  const [profileLoaded, setProfileLoaded] = useState(false);

  useEffect(() => {
    let cancelled = false;
    async function loadProfile() {
      setProfileLoaded(false);
      try {
        if (!isAuthenticated) {
          setProfile(null);
          return;
        }
        const { data } = await api.get("/profile/", { withCredentials: true });
        if (!cancelled) setProfile(data);
      } catch {
        if (!cancelled) setProfile(null);
      } finally {
        if (!cancelled) setProfileLoaded(true);
      }
    }
    loadProfile();
    return () => {
      cancelled = true;
    };
  }, [isAuthenticated]);

  const isSuper = !!profile?.is_superuser;
  const hasWaybillAccess = !!profile?.has_waybill_access;

  // Динамическое меню Skaitmenizavimas с опциональным Važtaraščiai
  const skaitmenizavimasMenu = {
    ...MEGA_MENUS.skaitmenizavimas,
    items: [
      { text: "Suvestinė", path: "/suvestine" },
      ...(hasWaybillAccess ? [{ text: "Važtaraščiai", path: "/vaztarasciai" }] : []),
      { text: "Iš klientų", path: "/is-klientu" },
      { text: "Nustatymai", path: "/nustatymai" },
    ],
  };

  const logoSrc = "/DokSkenas_logo.jpg";
  const logoAlt = "DokSkenas Logo";

  // ─── handlers ────────────────────────────────────────────────
  const handleLogout = async () => {
    await logout_user();
    setAnchorEl(null);
  };

  const handleClose = () => setAnchorEl(null);
  const handleMenuClick = (event) => setAnchorEl(event.currentTarget);
  const handleStartTrial = () => {
      const src = location.pathname.includes("israsymas") ? "israsymas" : "skaitmenizavimas";
      nav(`/registruotis?src=${src}`);
  };

  // ─── Простые (не-dropdown) desktop-пункты (без админ-пунктов) ────────────────────
  const plainDesktopItems = [
    { text: "Kaip naudotis?", onClick: () => nav("/naudojimo-gidas") },
    { text: "Papildyti", onClick: () => nav("/papildyti") },
  ];

  useEffect(() => {
    console.log("Header detected authentication state change:", isAuthenticated);
  }, [isAuthenticated]);

  return (
    <Box>
      <AppBar
        position="static"
        elevation={0}
        sx={{
          bgcolor: "#FAFAFA",
          color: "black",
          fontFamily: "Arial",
          borderBottom: "1px solid #ECECEC",
        }}
      >
        <Toolbar sx={{ minHeight: 64, px: { xs: 2, sm: 4 } }}>
          {/* Логотип */}
          <Box
            sx={{
              display: "flex",
              alignItems: "center",
              flex: "1 1 0",
              cursor: "pointer",
            }}
            onClick={() => nav("/")}
          >
            <img
              src={logoSrc}
              alt={logoAlt}
              style={{ height: "40px", marginRight: 10 }}
            />
            <HeaderChristmas /> {/* KALĖDOS - po švenčių ištrinti */}
          </Box>

          {/* ── Центр-меню (desktop) ─────────────────────────── */}
          <Box
            sx={{
              display: { xs: "none", [navFrom]: "flex" },
              alignItems: "center",
              justifyContent: "center",
              flex: "1 1 0",
            }}
          >
            {isAuthenticated ? (
              <>
                {/* Mega-dropdown: Admin (только для superuser, слева) */}
                {isSuper && (
                  <NavDropdown menu={MEGA_MENUS.admin} nav={nav} />
                )}

                {/* Mega-dropdown: Skaitmenizavimas */}
                <NavDropdown menu={skaitmenizavimasMenu} nav={nav} />

                {/* Mega-dropdown: Išrašymas */}
                <NavDropdown menu={MEGA_MENUS.israsymas} nav={nav} />

                {/* Обычные пункты */}
                {plainDesktopItems.map((item, index) => (
                  <Button
                    key={index}
                    onClick={item.onClick}
                    sx={{
                      mx: 2,
                      color: "black",
                      fontWeight: 700,
                      fontFamily: "Arial",
                      background: "none",
                      textTransform: "none",
                      fontSize: 16,
                      "&:hover": { background: "#F5F5F5" },
                    }}
                  >
                    {item.text}
                  </Button>
                ))}
              </>
            ) : (
              <GuestMegaMenu />
            )}
          </Box>

          {/* ── Правая часть (desktop) ───────────────────────── */}
          <Box
            sx={{
              display: { xs: "none", [navFrom]: "flex" },
              alignItems: "center",
              justifyContent: "flex-end",
              flex: "1 1 0",
            }}
          >
            {!isAuthenticated && (
              <Button
                color="inherit"
                sx={{
                  mr: 2,
                  px: 2.75,
                  minHeight: 44,
                  borderRadius: "99px",
                  color: "white",
                  background: "#1B1C1E",
                  fontWeight: 600,
                  fontFamily: "Inter, Arial, sans-serif",
                  fontSize: 15,
                  letterSpacing: "normal",
                  textTransform: "none",
                  whiteSpace: "nowrap",
                  "&:hover": { background: "#3A3D41" },
                }}
                onClick={handleStartTrial}
              >
                Išbandyti nemokamai
              </Button>
            )}
            {isAuthenticated ? (
              <Tooltip title="Paskyra">
                <IconButton
                  onClick={handleMenuClick}
                  size="small"
                  sx={{ ml: 2, color: "black" }}
                  aria-controls={open ? "account-menu" : undefined}
                  aria-haspopup="true"
                  aria-expanded={open ? "true" : undefined}
                >
                  <AccountCircleIcon sx={{ fontSize: 28, color: "black" }} />
                </IconButton>
              </Tooltip>
            ) : (
              <Button
                color="inherit"
                startIcon={<LoginIcon />}
                onClick={() => nav("/prisijungti")}
                sx={{
                  fontFamily: "Arial",
                  textTransform: "none",
                  fontWeight: 700,
                }}
              >
                Prisijungti
              </Button>
            )}
          </Box>

          {/* ── Бургер (mobile) ──────────────────────────────── */}
          <Box
            sx={{
              display: { xs: "flex", [navFrom]: "none" },
              alignItems: "center",
              ml: 1,
            }}
          >
            <IconButton
              color="inherit"
              edge="end"
              onClick={() => setIsDrawerOpen(true)}
            >
              <MenuIcon />
            </IconButton>
          </Box>
        </Toolbar>
      </AppBar>

      {/* ── Account dropdown ─────────────────────────────────── */}
      <Menu
        anchorEl={anchorEl}
        id="account-menu"
        open={open}
        onClose={handleClose}
        transformOrigin={{ horizontal: "right", vertical: "top" }}
        anchorOrigin={{ horizontal: "right", vertical: "bottom" }}
        disableScrollLock
      >
        <MenuItem
          onClick={() => {
            handleClose();
            nav("/nustatymai");
          }}
        >
          Nustatymai
        </MenuItem>
        <MenuItem
          onClick={() => {
            handleClose();
            nav("/veiklos-zurnalas");
          }}
        >
          Ind. veiklos žurnalas
        </MenuItem>
        <MenuItem
          onClick={() => {
            handleClose();
            nav("/oss-zurnalas");
          }}
        >
          OSS žurnalas
        </MenuItem>
        <MenuItem
          onClick={() => {
            handleClose();
            nav("/svs-deklaravimas");
          }}
        >
          SVS žurnalas
        </MenuItem>
        <Divider />
        <MenuItem
          onClick={() => {
            handleClose();
            nav("/mokejimu-istorija");
          }}
        >
          Mokėjimų istorija
        </MenuItem>
        <Divider />
        <MenuItem onClick={handleLogout}>
          <ListItemIcon>
            <LogoutIcon fontSize="small" />
          </ListItemIcon>
          Atsijungti
        </MenuItem>
      </Menu>

      {/* ── Mobile Drawer ────────────────────────────────────── */}
      <Drawer
        anchor="right"
        open={isDrawerOpen}
        onClose={() => setIsDrawerOpen(false)}
      >
        <Box sx={{ width: 290, fontFamily: "Arial" }}>
          <Box sx={{ display: "flex", justifyContent: "flex-end", p: 1 }}>
            <IconButton onClick={() => setIsDrawerOpen(false)}>
              <CloseIcon />
            </IconButton>
          </Box>
          <List>
            {/* ── Гость ─────────────────────────────────────── */}
            {!isAuthenticated && (
              <>
                <Box sx={{ px: 2, pb: 0.5, fontSize: 14, color: "#555A5F" }}>{GUEST_FEATURES.label}</Box>
                {GUEST_FEATURES.items.map(({ text, path, icon: Icon, color }) => (
                  <ListItem
                    button
                    key={path}
                    onClick={() => {
                      setIsDrawerOpen(false);
                      nav(path);
                    }}
                  >
                    <ListItemIcon sx={{ minWidth: 40 }}>
                      <Icon sx={{ color }} />
                    </ListItemIcon>
                    <ListItemText primary={text} />
                  </ListItem>
                ))}
                <Divider sx={{ my: 1 }} />
                <ListItem
                  button
                  onClick={() => {
                    setIsDrawerOpen(false);
                    nav("/prisijungti");
                  }}
                >
                  <ListItemIcon>
                    <LoginIcon />
                  </ListItemIcon>
                  <ListItemText primary="Prisijungti" />
                </ListItem>
                <ListItem
                  button
                  onClick={() => {
                    setIsDrawerOpen(false);
                    const src = location.pathname.includes("israsymas") ? "israsymas" : "skaitmenizavimas";
                    nav(`/registruotis?src=${src}`);
                  }}
                >
                  <ListItemText primary="Registruotis" />
                </ListItem>
              </>
            )}

            {/* ── Авторизован ────────────────────────────────── */}
            {isAuthenticated && (
              <>
                {/* Collapsible: Admin (только для superuser, первым) */}
                {isSuper && (
                  <MobileDropdownSection
                    menu={MEGA_MENUS.admin}
                    nav={nav}
                    closeDrawer={() => setIsDrawerOpen(false)}
                  />
                )}

                {/* Collapsible: Skaitmenizavimas */}
                <MobileDropdownSection
                  menu={skaitmenizavimasMenu}
                  nav={nav}
                  closeDrawer={() => setIsDrawerOpen(false)}
                />

                {/* Collapsible: Išrašymas */}
                <MobileDropdownSection
                  menu={MEGA_MENUS.israsymas}
                  nav={nav}
                  closeDrawer={() => setIsDrawerOpen(false)}
                />

                <ListItem
                  button
                  onClick={() => {
                    setIsDrawerOpen(false);
                    nav("/naudojimo-gidas");
                  }}
                >
                  <ListItemText primary="Kaip naudotis?" />
                </ListItem>
                <ListItem
                  button
                  onClick={() => {
                    setIsDrawerOpen(false);
                    nav("/papildyti");
                  }}
                >
                  <ListItemText primary="Papildyti" />
                </ListItem>

                <Divider />
                <ListItem
                  button
                  onClick={() => {
                    setIsDrawerOpen(false);
                    nav("/nustatymai");
                  }}
                >
                  <ListItemText primary="Nustatymai" />
                </ListItem>
                <ListItem
                  button
                  onClick={() => {
                    setIsDrawerOpen(false);
                    nav("/veiklos-zurnalas");
                  }}
                >
                  <ListItemText primary="Ind. veiklos žurnalas" />
                </ListItem>
                <ListItem
                  button
                  onClick={() => {
                    setIsDrawerOpen(false);
                    nav("/oss-zurnalas");
                  }}
                >
                  <ListItemText primary="OSS žurnalas" />
                </ListItem>
                <ListItem
                  button
                  onClick={() => {
                    setIsDrawerOpen(false);
                    nav("/svs-deklaravimas");
                  }}
                >
                  <ListItemText primary="SVS žurnalas" />
                </ListItem>
                <Divider />
                <ListItem
                  button
                  onClick={() => {
                    setIsDrawerOpen(false);
                    nav("/mokejimu-istorija");
                  }}
                >
                  <ListItemText primary="Mokėjimų istorija" />
                </ListItem>
                <ListItem
                  button
                  onClick={() => {
                    setIsDrawerOpen(false);
                    handleLogout();
                  }}
                >
                  <ListItemIcon>
                    <LogoutIcon />
                  </ListItemIcon>
                  <ListItemText primary="Atsijungti" />
                </ListItem>
              </>
            )}
          </List>
        </Box>
      </Drawer>
    </Box>
  );
};

export default Header;








// import { useState, useEffect } from "react";
// import { useAuth } from "../contexts/useAuth";
// import { useNavigate, useLocation } from "react-router-dom";
// import {
//   AppBar,
//   Toolbar,
//   Button,
//   Box,
//   IconButton,
//   Drawer,
//   List,
//   ListItem,
//   ListItemText,
//   ListItemIcon,
//   useMediaQuery,
//   Menu,
//   MenuItem,
//   Tooltip,
//   Divider,
// } from "@mui/material";
// import MenuIcon from "@mui/icons-material/Menu";
// import CloseIcon from "@mui/icons-material/Close";
// import LoginIcon from "@mui/icons-material/Login";
// import LogoutIcon from "@mui/icons-material/Logout";
// import AccountCircleIcon from "@mui/icons-material/AccountCircle";

// // NEW:
// import { api } from "../api/endpoints";

// const Header = () => {
//   const { isAuthenticated, logout_user } = useAuth();
//   const nav = useNavigate();
//   const location = useLocation();
//   const [isDrawerOpen, setIsDrawerOpen] = useState(false);
//   const [anchorEl, setAnchorEl] = useState(null);
//   const isMobile = useMediaQuery("(max-width:600px)");
//   const open = Boolean(anchorEl);

//   // NEW: профиль для проверки is_superuser
//   const [profile, setProfile] = useState(null);
//   const [profileLoaded, setProfileLoaded] = useState(false);

//   useEffect(() => {
//     let cancelled = false;
//     async function loadProfile() {
//       setProfileLoaded(false);
//       try {
//         if (!isAuthenticated) {
//           setProfile(null);
//           return;
//         }
//         const { data } = await api.get("/profile/", { withCredentials: true });
//         if (!cancelled) setProfile(data);
//       } catch {
//         if (!cancelled) setProfile(null);
//       } finally {
//         if (!cancelled) setProfileLoaded(true);
//       }
//     }
//     loadProfile();
//     return () => { cancelled = true; };
//   }, [isAuthenticated]);

//   const isSuper = !!profile?.is_superuser; // удобный флаг

//   // --- ДЛЯ ЛОГО ---
//   const logoSrc = "/DokSkenas_logo.jpg";
//   const logoAlt = "DokSkenas Logo";
//   // const isDokskenasLogo = [
//   //   "/suvestine",
//   //   "/prisijungti",
//   //   "/registruotis",
//   //   "/papildyti",
//   //   "/nustatymai"
//   // ].includes(location.pathname);

//   // const logoSrc = isDokskenasLogo
//   //   ? "/DokSkenas_logo.jpg"
//   //   : "/atlyginimo_skaiciuokle_logo.jpg";

//   // const logoAlt = isDokskenasLogo
//   //   ? "DokSkenas Logo"
//   //   : "Atlyginimo Skaiciuokle Logo";

//   // --- REST HANDLERS ---
//   const handleLogout = async () => {
//     await logout_user();
//     setAnchorEl(null);
//   };

//   const handleClose = () => {
//     setAnchorEl(null);
//   };

//   const handleMenuClick = (event) => {
//     setAnchorEl(event.currentTarget);
//   };

//   const handleStartTrial = () => {
//     nav("/registruotis");
//   };

//   // Центр-меню (desktop). Добавим админ-пункты, если суперюзер.
//   const menuItemsCenter = isAuthenticated
//     ? [
//         { text: "Suvestinė", onClick: () => nav("/suvestine") },
//         { text: "Iš klientų", onClick: () => nav("/is-klientu") },
//         { text: "Išrašymas", onClick: () => nav("/israsymas") },
//         { text: "Kaip naudotis?", onClick: () => nav("/naudojimo-gidas") },
//         { text: "Papildyti", onClick: () => nav("/papildyti") },
//         // NEW: админ-пункты (показываем только если суперюзер)
//         ...(isSuper ? [
//           { text: "Klaidų suvestinė", onClick: () => nav("/admin-suvestine") },
//           { text: "Visi failai", onClick: () => nav("/admin-visi-failai") },
//           { text: "Klientai", onClick: () => nav("/admin-klientai") },
//           { text: "Analytics", onClick: () => nav("/admin-dashboard") },
//         ] : []),
//       ]
//     : [
//         { text: "DokSkenas", onClick: () => nav("/saskaitu-skaitmenizavimas-dokskenas") },
//       ];

//   useEffect(() => {
//     console.log("Header detected authentication state change:", isAuthenticated);
//   }, [isAuthenticated]);

//   return (
//     <Box>
//       <AppBar
//         position="static"
//         elevation={0}
//         sx={{
//           bgcolor: "#FAFAFA",
//           color: "black",
//           fontFamily: "Arial",
//           borderBottom: "1px solid #ECECEC",
//         }}
//       >
//         <Toolbar sx={{ minHeight: 64, px: { xs: 2, sm: 4 } }}>
//           {/* Логотип */}
//           <Box
//             sx={{ display: "flex", alignItems: "center", flex: "1 1 0", cursor: "pointer" }}
//             onClick={() => nav("/")}
//           >
//             <img
//               src={logoSrc}
//               alt={logoAlt}
//               style={{ height: "40px", marginRight: 10 }}
//             />
//           </Box>

//           {/* Центр-меню: только на sm и выше */}
//           <Box
//             sx={{
//               display: { xs: "none", sm: "flex" },
//               alignItems: "center",
//               justifyContent: "center",
//               flex: "1 1 0",
//             }}
//           >
//             {menuItemsCenter.map((item, index) => (
//               <Button
//                 key={index}
//                 onClick={item.onClick}
//                 sx={{
//                   mx: 2,
//                   color: "black",
//                   fontWeight: 700,
//                   fontFamily: "Arial",
//                   background: "none",
//                   textTransform: "none",
//                   fontSize: 16,
//                   '&:hover': { background: "#F5F5F5" },
//                 }}
//               >
//                 {item.text}
//               </Button>
//             ))}
//           </Box>

//           {/* Экшены справа: только на sm и выше */}
//           <Box
//             sx={{
//               display: { xs: "none", sm: "flex" }, // <<< Важно!
//               alignItems: "center",
//               justifyContent: "flex-end",
//               flex: "1 1 0",
//             }}
//           >
//             {!isAuthenticated && (
//               <Button
//                 color="inherit"
//                 sx={{
//                   mr: 2,
//                   borderColor: "#F5BE0D",
//                   color: "white",
//                   background: "linear-gradient(90deg,rgb(162, 0, 255) 0%,rgb(90, 51, 189) 100%)",
//                   fontWeight: 600,
//                   fontFamily: "Arial",
//                   textTransform: "none",
//                   paddingLeft: 2,
//                   paddingRight: 2,
//                   '&:hover': { background: "linear-gradient(90deg,rgb(90, 51, 189) 0%, rgb(162, 0, 255) 100%)" },
//                 }}
//                 onClick={handleStartTrial}
//               >
//                 Išbandyti nemokamai
//               </Button>
//             )}
//             {isAuthenticated ? (
//               <Tooltip title="Paskyra">
//                 <IconButton
//                   onClick={handleMenuClick}
//                   size="small"
//                   sx={{ ml: 2, color: 'black' }}
//                   aria-controls={open ? "account-menu" : undefined}
//                   aria-haspopup="true"
//                   aria-expanded={open ? "true" : undefined}
//                 >
//                   <AccountCircleIcon sx={{ fontSize: 28, color: 'black' }} />
//                 </IconButton>
//               </Tooltip>
//             ) : (
//               <Button
//                 color="inherit"
//                 startIcon={<LoginIcon />}
//                 onClick={() => nav("/prisijungti")}
//                 sx={{
//                   fontFamily: "Arial",
//                   textTransform: "none",
//                   fontWeight: 700,
//                 }}
//               >
//                 Prisijungti
//               </Button>
//             )}
//           </Box>

//           {/* Бургер-меню только на мобиле! */}
//           <Box sx={{ display: { xs: "flex", sm: "none" }, alignItems: "center", ml: 1 }}>
//             <IconButton
//               color="inherit"
//               edge="end"
//               onClick={() => setIsDrawerOpen(true)}
//             >
//               <MenuIcon />
//             </IconButton>
//           </Box>
//         </Toolbar>
//       </AppBar>

//       {/* Dropdown Menu */}
//       <Menu
//         anchorEl={anchorEl}
//         id="account-menu"
//         open={open}
//         onClose={handleClose}
//         transformOrigin={{ horizontal: "right", vertical: "top" }}
//         anchorOrigin={{ horizontal: "right", vertical: "bottom" }}
//       >
//         {/* NEW: админ-ссылки и тут, для удобства */}
//         {isAuthenticated && isSuper && (
//           <>
//             <MenuItem onClick={() => { handleClose(); nav("/admin-suvestine"); }}>
//               Klaidų suvestinė
//             </MenuItem>
//             <MenuItem onClick={() => { handleClose(); nav("/admin-visi-failai"); }}>
//               Visi failai
//             </MenuItem>
//             <MenuItem onClick={() => { handleClose(); nav("/admin-klientai"); }}>
//               Klientai
//             </MenuItem>
//             <MenuItem onClick={() => { handleClose(); nav("/admin-dashboard"); }}>
//               Analytics
//             </MenuItem>
//             <Divider />
//           </>
//         )}
//         <MenuItem onClick={() => { handleClose(); nav("/nustatymai"); }}>
//           Nustatymai
//         </MenuItem>
//         <Divider />
//         <MenuItem onClick={() => { handleClose(); nav("/mokejimu-istorija"); }}>
//           Mokėjimų istorija
//         </MenuItem>
//         <Divider />
//         <MenuItem onClick={handleLogout}>
//           <ListItemIcon>
//             <LogoutIcon fontSize="small" />
//           </ListItemIcon>
//           Atsijungti
//         </MenuItem>
//       </Menu>

//       {/* Drawer for mobile menu */}
//       <Drawer anchor="right" open={isDrawerOpen} onClose={() => setIsDrawerOpen(false)}>
//         <Box sx={{ width: 250, fontFamily: "Arial" }}>
//           <Box sx={{ display: "flex", justifyContent: "flex-end", p: 1 }}>
//             <IconButton onClick={() => setIsDrawerOpen(false)}>
//               <CloseIcon />
//             </IconButton>
//           </Box>
//           <List>
//             {/* Гость/Неавторизован */}
//             {!isAuthenticated && (
//               <>
//                 <ListItem
//                   button
//                   onClick={() => {
//                     setIsDrawerOpen(false);
//                     nav("/saskaitu-skaitmenizavimas-dokskenas");
//                   }}
//                 >
//                   <ListItemText primary="DokSkenas" />
//                 </ListItem>
//                 <ListItem
//                   button
//                   onClick={() => {
//                     setIsDrawerOpen(false);
//                     nav("/prisijungti");
//                   }}
//                 >
//                   <ListItemIcon>
//                     <LoginIcon />
//                   </ListItemIcon>
//                   <ListItemText primary="Prisijungti" />
//                 </ListItem>
//                 <ListItem
//                   button
//                   onClick={() => {
//                     setIsDrawerOpen(false);
//                     nav("/registruotis");
//                   }}
//                 >
//                   <ListItemText primary="Registruotis" />
//                 </ListItem>
//               </>
//             )}

//             {/* Авторизован */}
//             {isAuthenticated && (
//               <>
//                 <ListItem
//                   button
//                   onClick={() => {
//                     setIsDrawerOpen(false);
//                     nav("/suvestine");
//                   }}
//                 >
//                   <ListItemText primary="Suvestinė" />
//                 </ListItem>
//                 <ListItem
//                   button
//                   onClick={() => {
//                     setIsDrawerOpen(false);
//                     nav("/is-klientu");
//                   }}
//                 >
//                   <ListItemText primary="Iš klientų" />
//                 </ListItem>
//                 <ListItem
//                   button
//                   onClick={() => {
//                     setIsDrawerOpen(false);
//                     nav("/israsymas");
//                   }}
//                 >
//                   <ListItemText primary="Išrašymas" />
//                 </ListItem>
//                 <ListItem
//                   button
//                   onClick={() => {
//                     setIsDrawerOpen(false);
//                     nav("/naudojimo-gidas");
//                   }}
//                 >
//                   <ListItemText primary="Kaip naudotis?" />
//                 </ListItem>
//                 <ListItem
//                   button
//                   onClick={() => {
//                     setIsDrawerOpen(false);
//                     nav("/papildyti");
//                   }}
//                 >
//                   <ListItemText primary="Papildyti" />
//                 </ListItem>

//                 {/* NEW: админ-пункты только для суперюзера */}
//                 {isSuper && (
//                   <>
//                     <Divider />
//                     <ListItem
//                       button
//                       onClick={() => {
//                         setIsDrawerOpen(false);
//                         nav("/admin-suvestine");
//                       }}
//                     >
//                       <ListItemText primary="Klaidų suvestinė" />
//                     </ListItem>
//                     <ListItem
//                       button
//                       onClick={() => {
//                         setIsDrawerOpen(false);
//                         nav("/admin-visi-failai");
//                       }}
//                     >
//                       <ListItemText primary="Visi failai" />
//                     </ListItem>
//                     <ListItem
//                       button
//                       onClick={() => {
//                         setIsDrawerOpen(false);
//                         nav("/admin-klientai");
//                       }}
//                     >
//                       <ListItemText primary="Klientai" />
//                     </ListItem>
//                     <ListItem
//                       button
//                       onClick={() => {
//                         setIsDrawerOpen(false);
//                         nav("/admin-dashboard");
//                       }}
//                     >
//                       <ListItemText primary="Analytics" />
//                     </ListItem>
//                   </>
//                 )}

//                 <Divider />
//                 <ListItem
//                   button
//                   onClick={() => {
//                     setIsDrawerOpen(false);
//                     nav("/nustatymai");
//                   }}
//                 >
//                   <ListItemText primary="Nustatymai" />
//                 </ListItem>
//                 <Divider />
//                 <ListItem
//                   button
//                   onClick={() => {
//                     setIsDrawerOpen(false);
//                     nav("/mokejimu-istorija");
//                   }}
//                 >
//                   <ListItemText primary="Mokėjimų istorija" />
//                 </ListItem>
//                 <ListItem
//                   button
//                   onClick={() => {
//                     setIsDrawerOpen(false);
//                     handleLogout();
//                   }}
//                 >
//                   <ListItemIcon>
//                     <LogoutIcon />
//                   </ListItemIcon>
//                   <ListItemText primary="Atsijungti" />
//                 </ListItem>
//               </>
//             )}
//           </List>
//         </Box>
//       </Drawer>
//     </Box>
//   );
// };

// export default Header;
