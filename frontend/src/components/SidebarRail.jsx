import { useNavigate, useLocation } from "react-router-dom";
import React, { useEffect, useLayoutEffect, useState, useRef } from "react";
import { Popover, Tooltip, useMediaQuery } from "@mui/material";
import { ACCOUNTING_PROGRAMS } from "../page_elements/AccountingPrograms";
import { getViewAs, stopViewAs, useAdminWhoami } from "../admin/viewAs";

const RAIL_WIDTH = 56,
  PINNED_WIDTH = 268,
  HEADER_FALLBACK_HEIGHT = 64;
const STORAGE_KEY = "dokskenas.sidebar.pinned";
const icons = {
  ScanText: (
    <>
      <path d="M3 7V5a2 2 0 0 1 2-2h2" />
      <path d="M17 3h2a2 2 0 0 1 2 2v2" />
      <path d="M21 17v2a2 2 0 0 1-2 2h-2" />
      <path d="M7 21H5a2 2 0 0 1-2-2v-2" />
      <path d="M7 8h8" />
      <path d="M7 12h10" />
      <path d="M7 16h6" />
    </>
  ),
  FileText: (
    <>
      <path d="M6 22a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h8a2.4 2.4 0 0 1 1.704.706l3.588 3.588A2.4 2.4 0 0 1 20 8v12a2 2 0 0 1-2 2z" />
      <path d="M14 2v5a1 1 0 0 0 1 1h5" />
      <path d="M10 9H8" />
      <path d="M16 13H8" />
      <path d="M16 17H8" />
    </>
  ),
  Landmark: (
    <>
      <path d="M10 18v-7" />
      <path d="M11.12 2.198a2 2 0 0 1 1.76.006l7.866 3.847c.476.233.31.949-.22.949H3.474c-.53 0-.695-.716-.22-.949z" />
      <path d="M14 18v-7" />
      <path d="M18 18v-7" />
      <path d="M3 22h18" />
      <path d="M6 18v-7" />
    </>
  ),
  Gem: (
    <>
      <path d="M10.5 3 8 9l4 13 4-13-2.5-6" />
      <path d="M17 3a2 2 0 0 1 1.6.8l3 4a2 2 0 0 1 .013 2.382l-7.99 10.986a2 2 0 0 1-3.247 0l-7.99-10.986A2 2 0 0 1 2.4 7.8l2.998-3.997A2 2 0 0 1 7 3z" />
      <path d="M2 9h20" />
    </>
  ),
  CircleHelp: (
    <>
      <circle cx="12" cy="12" r="10" />
      <path d="M9.09 9a3 3 0 0 1 5.83 1c0 2-3 3-3 3" />
      <path d="M12 17h.01" />
    </>
  ),
  ListFilter: (
    <>
      <path d="M2 5h20" />
      <path d="M6 12h12" />
      <path d="M9 19h6" />
    </>
  ),
  Truck: (
    <>
      <path d="M14 18V6a2 2 0 0 0-2-2H4a2 2 0 0 0-2 2v11a1 1 0 0 0 1 1h2" />
      <path d="M15 18H9" />
      <path d="M19 18h2a1 1 0 0 0 1-1v-3.65a1 1 0 0 0-.22-.624l-3.48-4.35A1 1 0 0 0 17.52 8H14" />
      <circle cx="17" cy="18" r="2" />
      <circle cx="7" cy="18" r="2" />
    </>
  ),
  Users: (
    <>
      <path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2" />
      <path d="M16 3.128a4 4 0 0 1 0 7.744" />
      <path d="M22 21v-2a4 4 0 0 0-3-3.87" />
      <circle cx="9" cy="7" r="4" />
    </>
  ),
  Settings: (
    <>
      <path d="M9.671 4.136a2.34 2.34 0 0 1 4.659 0 2.34 2.34 0 0 0 3.319 1.915 2.34 2.34 0 0 1 2.33 4.033 2.34 2.34 0 0 0 0 3.831 2.34 2.34 0 0 1-2.33 4.033 2.34 2.34 0 0 0-3.319 1.915 2.34 2.34 0 0 1-4.659 0 2.34 2.34 0 0 0-3.32-1.915 2.34 2.34 0 0 1-2.33-4.033 2.34 2.34 0 0 0 0-3.831A2.34 2.34 0 0 1 6.35 6.051a2.34 2.34 0 0 0 3.319-1.915" />
      <circle cx="12" cy="12" r="3" />
    </>
  ),
  Package: (
    <>
      <path d="M11 21.73a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73z" />
      <path d="M12 22V12" />
      <polyline points="3.29 7 12 12 20.71 7" />
      <path d="m7.5 4.27 9 5.15" />
    </>
  ),
  Ruler: (
    <>
      <path d="M21.3 15.3a2.4 2.4 0 0 1 0 3.4l-2.6 2.6a2.4 2.4 0 0 1-3.4 0L2.7 8.7a2.41 2.41 0 0 1 0-3.4l2.6-2.6a2.41 2.41 0 0 1 3.4 0Z" />
      <path d="m14.5 12.5 2-2" />
      <path d="m11.5 9.5 2-2" />
      <path d="m8.5 6.5 2-2" />
      <path d="m17.5 15.5 2-2" />
    </>
  ),
  ListOrdered: (
    <>
      <path d="M11 5h10" />
      <path d="M11 12h10" />
      <path d="M11 19h10" />
      <path d="M4 4h1v5" />
      <path d="M4 9h2" />
      <path d="M6.5 20H3.4c0-1 2.6-1.925 2.6-3.5a1.5 1.5 0 0 0-2.6-1.02" />
    </>
  ),
  Inbox: (
    <>
      <polyline points="22 12 16 12 14 15 10 15 8 12 2 12" />
      <path d="M5.45 5.11 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.45-6.89A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11z" />
    </>
  ),
  Blocks: (
    <>
      <path d="M10 22V7a1 1 0 0 0-1-1H4a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-5a1 1 0 0 0-1-1H2" />
      <rect x="14" y="2" width="8" height="8" rx="1" />
    </>
  ),
  Store: (
    <>
      <path d="M15 21v-5a1 1 0 0 0-1-1h-4a1 1 0 0 0-1 1v5" />
      <path d="M17.774 10.31a1.12 1.12 0 0 0-1.549 0 2.5 2.5 0 0 1-3.451 0 1.12 1.12 0 0 0-1.548 0 2.5 2.5 0 0 1-3.452 0 1.12 1.12 0 0 0-1.549 0 2.5 2.5 0 0 1-3.77-3.248l2.889-4.184A2 2 0 0 1 7 2h10a2 2 0 0 1 1.653.873l2.895 4.192a2.5 2.5 0 0 1-3.774 3.244" />
      <path d="M4 10.95V19a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-8.05" />
    </>
  ),
  UsersRound: (
    <>
      <path d="M18 21a8 8 0 0 0-16 0" />
      <circle cx="10" cy="8" r="5" />
      <path d="M22 20c0-3.37-2-6.5-4-8a5 5 0 0 0-.45-8.3" />
    </>
  ),
  ClipboardCheck: (
    <>
      <rect width="8" height="4" x="8" y="2" rx="1" ry="1" />
      <path d="M16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2" />
      <path d="m9 14 2 2 4-4" />
    </>
  ),
  Wallet: (
    <>
      <path d="M19 7V4a1 1 0 0 0-1-1H5a2 2 0 0 0 0 4h15a1 1 0 0 1 1 1v4h-3a2 2 0 0 0 0 4h3a1 1 0 0 0 1-1v-2a1 1 0 0 0-1-1" />
      <path d="M3 5v14a2 2 0 0 0 2 2h15a1 1 0 0 0 1-1v-4" />
    </>
  ),
  CalendarDays: (
    <>
      <path d="M8 2v4" />
      <path d="M16 2v4" />
      <rect width="18" height="18" x="3" y="4" rx="2" />
      <path d="M3 10h18" />
      <path d="M8 14h.01" />
      <path d="M12 14h.01" />
      <path d="M16 14h.01" />
      <path d="M8 18h.01" />
      <path d="M12 18h.01" />
      <path d="M16 18h.01" />
    </>
  ),
  ShieldCheck: (
    <>
      <path d="M20 13c0 5-3.5 7.5-7.66 8.95a1 1 0 0 1-.67-.01C7.5 20.5 4 18 4 13V6a1 1 0 0 1 1-1c2 0 4.5-1.2 6.24-2.72a1.17 1.17 0 0 1 1.52 0C14.51 3.81 17 5 19 5a1 1 0 0 1 1 1z" />
      <path d="m9 12 2 2 4-4" />
    </>
  ),
  ShoppingCart: (
    <>
      <circle cx="8" cy="21" r="1" />
      <circle cx="19" cy="21" r="1" />
      <path d="M2.05 2.05h2l2.66 12.42a2 2 0 0 0 2 1.58h9.78a2 2 0 0 0 1.95-1.57l1.65-7.43H5.12" />
    </>
  ),
  PanelLeftOpen: (
    <>
      <rect width="18" height="18" x="3" y="3" rx="2" />
      <path d="M9 3v18" />
      <path d="m14 9 3 3-3 3" />
    </>
  ),
  PanelLeftClose: (
    <>
      <rect width="18" height="18" x="3" y="3" rx="2" />
      <path d="M9 3v18" />
      <path d="m16 15-3-3 3-3" />
    </>
  ),
  ChevronsUpDown: (
    <>
      <path d="m7 15 5 5 5-5" />
      <path d="m7 9 5-5 5 5" />
    </>
  ),
  ChevronRight: (
    <>
      <path d="m9 18 6-6-6-6" />
    </>
  ),
  ChevronDown: (
    <>
      <path d="m6 9 6 6 6-6" />
    </>
  ),
  Plus: (
    <>
      <path d="M5 12h14" />
      <path d="M12 5v14" />
    </>
  ),
  Trash2: (
    <>
      <path d="M10 11v6" />
      <path d="M14 11v6" />
      <path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6" />
      <path d="M3 6h18" />
      <path d="M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2" />
    </>
  ),
  Pin: (
    <>
      <path d="M12 17v5" />
      <path d="M9 10.76a2 2 0 0 1-1.11 1.79l-1.78.9A2 2 0 0 0 5 15.24V16a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1v-.76a2 2 0 0 0-1.11-1.79l-1.78-.9A2 2 0 0 1 15 10.76V7a1 1 0 0 1 1-1 2 2 0 0 0 0-4H8a2 2 0 0 0 0 4 1 1 0 0 1 1 1z" />
    </>
  ),
  X: (
    <>
      <path d="M18 6 6 18" />
      <path d="m6 6 12 12" />
    </>
  ),
  Check: (
    <>
      <path d="M20 6 9 17l-5-5" />
    </>
  ),
  BookOpen: (
    <>
      <path d="M12 7v14" />
      <path d="M3 18a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h5a4 4 0 0 1 4 4 4 4 0 0 1 4-4h5a1 1 0 0 1 1 1v13a1 1 0 0 1-1 1h-6a3 3 0 0 0-3 3 3 3 0 0 0-3-3z" />
    </>
  ),
};
function Icon({ name, size = 19 }) {
  return (
    <svg
      aria-hidden="true"
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.75"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      {icons[name]}
    </svg>
  );
}
const programLabel = (value) =>
  ACCOUNTING_PROGRAMS.find((p) => p.value === value)?.label || value;

function compactCompanyName(name = "") {
  const full = (name || "").trim();
  return full.replace(/^(UAB|MB|IĮ|VšĮ|AB)\s+/i, "").replace(/["„“”]/g, "").trim() || full;
}

function getInitials(name) {
  if (!name) return "?";
  const clean = name
    .replace(/["""„()]/g, "")
    .replace(/^(UAB|MB|IĮ|VšĮ|AB)\s+/i, "")
    .trim();
  if (!clean) return "?";
  const words = clean.split(/\s+/);
  if (words.length === 1) return words[0].substring(0, 2).toUpperCase();
  return (words[0][0] + words[words.length - 1][0]).toUpperCase();
}

const SECTIONS = [
  {
    id: "skaitmenizavimas",
    label: "Skaitm.",
    fullLabel: "Skaitmenizavimas",
    icon: "ScanText",
    pathPrefix: ["/suvestine", "/nustatymai", "/is-klientu", "/vaztarasciai"],
    items: (ctx) => [
      { icon: "ListFilter", text: "Suvestinė", path: "/suvestine" },
      ...(ctx.hasWaybillAccess
        ? [{ icon: "Truck", text: "Važtaraščiai", path: "/vaztarasciai" }]
        : []),
      { icon: "Inbox", text: "Iš klientų", path: "/is-klientu" },
      { icon: "Settings", text: "Nustatymai", path: "/nustatymai" },
    ],
  },
  // {
  //   id: "pirkimai",
  //   label: "Pirkim.",
  //   fullLabel: "Pirkimai",
  //   icon: "ShoppingCart",
  //   pathPrefix: ["/pirkimai"],
  //   items: () => [
  //     { icon: "FileText", text: "Sąskaitos", path: "/pirkimai" },
  //   ],
  // },
  {
    id: "pardavimai",
    label: "Pardav.",
    fullLabel: "Pardavimai",
    icon: "FileText",
    pathPrefix: ["/israsymas", "/integracijos"],
    items: () => [
      { icon: "ListFilter", text: "Sąskaitos", path: "/israsymas" },
      { icon: "Users", text: "Klientai", path: "/israsymas/klientai" },
      {
        icon: "Package",
        text: "Prekės / paslaugos",
        path: "/israsymas/prekes-paslaugos",
      },
      {
        icon: "ListOrdered",
        text: "Serijos",
        path: "/israsymas/serijos-numeracijos",
      },
      {
        icon: "Ruler",
        text: "Mat. vienetai",
        path: "/israsymas/matavimo-vienetai",
      },
      {
        icon: "Blocks",
        text: "Integracijos",
        children: [
          {
            icon: "Store",
            text: "WooCommerce",
            path: "/integracijos/woocommerce",
          },
          { icon: "Store", text: "Etsy", path: "/integracijos/etsy" },
        ],
      },
      { icon: "Settings", text: "Nustatymai", path: "/israsymas/nustatymai" },
    ],
  },
  // {
  //   id: "pinigai",
  //   label: "Pinigai",
  //   fullLabel: "Pinigai",
  //   icon: "Landmark",
  //   pathPrefix: ["/bankas"],
  //   items: () => [
  //     { icon: "ListFilter", text: "Banko operacijos", path: "/bankas" },
  //   ],
  // },
  {
    id: "apskaita",
    label: "Apsk.",
    fullLabel: "Apskaita",
    icon: "Landmark",
    pathPrefix: [
      "/apskaitos-centras",
      "/veiklos-zurnalas",
      "/oss-zurnalas",
      "/svs-deklaravimas",
      "/epris",
    ],
    items: () => [
      // { icon: "ListFilter", text: "Apskaitos centras", path: "/apskaitos-centras" },
      { icon: "BookOpen", text: "IV žurnalas", path: "/veiklos-zurnalas" },
      { icon: "ListFilter", text: "OSS žurnalas", path: "/oss-zurnalas" },
      { icon: "ListFilter", text: "SVS žurnalas", path: "/svs-deklaravimas" },
      { icon: "ListFilter", text: "PVM grąžinimas (EPRIS)", path: "/epris" },
    ],
  },
  {
    id: "personalas",
    erpOnly: true,
    label: "DU",
    fullLabel: "Personalas",
    icon: "UsersRound",
    pathPrefix: ["/darbo-uzmokestis", "/grafikai-ir-tabeliai"],
    items: () => [
      { icon: "Wallet", text: "Personalas ir DU", path: "/darbo-uzmokestis" },
      {
        icon: "CalendarDays",
        text: "Grafikai ir tabelis",
        path: "/grafikai-ir-tabeliai",
      },
    ],
  },
  {
    id: "deklaravimas",
    erpOnly: true,
    label: "Deklar.",
    fullLabel: "Deklaravimas",
    icon: "ClipboardCheck",
    pathPrefix: ["/deklaravimas"],
    items: () => [
      { icon: "ListFilter", text: "Deklaracijos", path: "/deklaravimas" },
    ],
  },
];

const BOTTOM_ITEMS = [
  {
    id: "gidas",
    label: "Gidas",
    icon: "CircleHelp",
    path: "/naudojimo-gidas",
  },
  {
    id: "papildyti",
    label: "Planai / kreditai",
    icon: "Gem",
    path: "/papildyti",
  },
];

export default function SidebarRail({
  hasWaybillAccess = false,
  companyProfiles = [],
  activeCompanyProfileId = null,
  onSwitchCompany,
  onAddCompany,
  onDeleteCompany,
}) {
  const nav = useNavigate();
  const location = useLocation();
  const whoami = useAdminWhoami();
  const bottomItems = whoami?.is_superuser
    ? [
        { id: "admin", label: "Admin", icon: "ShieldCheck", path: "/admin/du" },
        ...BOTTOM_ITEMS,
      ]
    : BOTTOM_ITEMS;

  const railRef = useRef(null);
  const flyoutRef = useRef(null);

  const [openGroups, setOpenGroups] = useState({});
  const [switcherAnchor, setSwitcherAnchor] = useState(null);
  const [layout, setLayout] = useState({
    top: HEADER_FALLBACK_HEIGHT,
    height:
      typeof window !== "undefined"
        ? window.innerHeight - HEADER_FALLBACK_HEIGHT
        : 800,
  });

  const activeProfile = companyProfiles.find(
    (p) => p.id === activeCompanyProfileId,
  );
  const switcherOpen = Boolean(switcherAnchor);
  const isErp = activeProfile?.accounting_program === "dokskenas_erp";
  const visibleSections = SECTIONS.filter(
    (section) => !section.erpOnly || isErp,
  );

  const canPin = useMediaQuery("(min-width: 900px)", { noSsr: true });
  const [preference, setPreference] = useState(() => {
    try {
      return window.localStorage.getItem(STORAGE_KEY) === "1";
    } catch {
      return false;
    }
  });
  const pinned = canPin && preference;
  const width = pinned ? PINNED_WIDTH : RAIL_WIDTH;
  const path = location.pathname.replace(/\/+$/, "");
  const activeId = visibleSections.find((s) =>
    s.pathPrefix.some((p) => path === p || path.startsWith(p + "/")),
  )?.id;
  const [openSection, setOpenSection] = useState(pinned ? activeId : null);
  const current = visibleSections.find((s) => s.id === openSection);
  const pinTarget = useRef(null);
  useEffect(() => {
    setOpenSection(pinned ? pinTarget.current || activeId : null);
    pinTarget.current = null;
    setOpenGroups({});
    setSwitcherAnchor(null);
  }, [path, activeId, pinned, activeCompanyProfileId]);
  const togglePin = () => {
    pinTarget.current = pinned ? null : openSection;
    setPreference(!pinned);
    try {
      window.localStorage.setItem(STORAGE_KEY, pinned ? "0" : "1");
    } catch {
      /* Storage may be disabled. */
    }
  };
  useLayoutEffect(() => {
    const updateLayout = () => {
      const header =
        document.querySelector("[data-app-header]") ||
        document.querySelector(".MuiAppBar-root") ||
        document.querySelector("header");

      const footer =
        document.querySelector("[data-app-footer]") ||
        document.querySelector("footer");

      const viewportHeight = window.innerHeight;

      const headerRect = header?.getBoundingClientRect();
      const headerBottom = headerRect
        ? Math.max(0, Math.round(headerRect.bottom))
        : 0;

      const footerRect = footer?.getBoundingClientRect();
      const footerOverlap =
        footerRect && footerRect.top < viewportHeight
          ? Math.max(0, Math.round(viewportHeight - footerRect.top))
          : 0;

      const height = Math.max(0, viewportHeight - headerBottom - footerOverlap);
      setLayout((old) =>
        old.top === headerBottom && old.height === height
          ? old
          : { top: headerBottom, height },
      );
    };
    updateLayout();

    window.addEventListener("resize", updateLayout);
    window.addEventListener("scroll", updateLayout, { passive: true });

    return () => {
      window.removeEventListener("resize", updateLayout);
      window.removeEventListener("scroll", updateLayout);
    };
  }, []);

  // Keep the utility buttons above the footer. Only show complete rows
  // in the remaining space, without changing their scroll positions.
  useLayoutEffect(() => {
    const rail = railRef.current;
    const modules = rail?.querySelector(".modules");
    if (!modules) return;

    const updateRows = () => {
      const bounds = rail.getBoundingClientRect();
      const list = modules.getBoundingClientRect();
      const rows = Array.from(rail.querySelectorAll("button"), (button) => {
        const rect = button.getBoundingClientRect();
        const inside = !rail.classList.contains("tiny") && modules.contains(button);
        const top = inside ? Math.max(bounds.top, list.top) : bounds.top;
        const bottom = inside ? Math.min(bounds.bottom, list.bottom) : bounds.bottom;
        return [button, rect.top < top - 0.5 || rect.bottom > bottom + 0.5];
      });
      for (const [button, clipped] of rows) {
        button.toggleAttribute("data-clipped", clipped);
      }
    };
    const revealFocused = (event) => {
      if (event.target.hasAttribute("data-clipped")) {
        event.target.scrollIntoView({ block: "nearest", inline: "nearest" });
        updateRows();
      }
    };
    updateRows();
    rail.addEventListener("scroll", updateRows, true);
    rail.addEventListener("focusin", revealFocused);
    const observer = new ResizeObserver(updateRows);
    observer.observe(modules);
    observer.observe(rail);
    return () => {
      rail.removeEventListener("scroll", updateRows, true);
      rail.removeEventListener("focusin", revealFocused);
      observer.disconnect();
    };
  }, [pinned, openSection, openGroups, isErp, hasWaybillAccess, canPin, bottomItems.length, path]);

  useEffect(() => {
    if (pinned || !openSection || switcherOpen) return;

    const handleKeyDown = (event) => {
      if (event.key === "Escape") {
        setOpenSection(null);
      }
    };

    const handleOutsideClick = (event) => {
      const target = event.target;

      if (railRef.current?.contains(target)) return;
      if (flyoutRef.current?.contains(target)) return;

      setOpenSection(null);
    };

    window.addEventListener("keydown", handleKeyDown);
    document.addEventListener("mousedown", handleOutsideClick);
    document.addEventListener("touchstart", handleOutsideClick);

    return () => {
      window.removeEventListener("keydown", handleKeyDown);
      document.removeEventListener("mousedown", handleOutsideClick);
      document.removeEventListener("touchstart", handleOutsideClick);
    };
  }, [openSection, pinned, switcherOpen]);

  const handleBottomClick = (item) => {
    setOpenSection(null);
    if (item.id === "admin" && getViewAs()) {
      stopViewAs(item.path); // iš „Žiūrėti kaip“ - atgal į savo paskyrą
      return;
    }
    nav(item.path);
  };

  const handleSwitcherClick = (e) => {
    if (!pinned) setOpenSection(null);
    setSwitcherAnchor(e.currentTarget);
  };

  const handleSwitchTo = (profileId) => {
    setSwitcherAnchor(null);
    if (profileId !== activeCompanyProfileId) {
      onSwitchCompany?.(profileId);
    }
  };

  const handleAdd = () => {
    setSwitcherAnchor(null);
    onAddCompany?.();
  };

  const handleDelete = (profileId) => {
    setSwitcherAnchor(null);
    onDeleteCompany?.(profileId);
  };

  function renderItems(items) {
    return items.map((item) => {
      const children = item.children;
      const selected = item.path === path;
      const inside = children?.some((child) => child.path === path);
      const expanded = children
        ? (openGroups[item.text] ?? !!inside)
        : undefined;
      return (
        <React.Fragment key={item.path || item.text}>
          <button
            type="button"
            className={selected || (inside && !expanded) ? "chosen" : ""}
            aria-current={selected ? "page" : undefined}
            aria-expanded={expanded}
            onClick={() => {
              if (children) {
                setOpenGroups((prev) => ({ ...prev, [item.text]: !expanded }));
                return;
              }
              if (!pinned) setOpenSection(null);
              nav(item.path);
            }}
          >
            <Icon name={item.icon} />
            {item.text}
            {children && (
              <span className="end">
                <Icon
                  size={16}
                  name={expanded ? "ChevronDown" : "ChevronRight"}
                />
              </span>
            )}
          </button>
          {expanded && <div className="kids">{renderItems(children)}</div>}
        </React.Fragment>
      );
    });
  }
  function action(name, title, onClick) {
    return (
      <Tooltip title={title}>
        <button
          type="button"
          className="action"
          aria-label={title}
          onClick={onClick}
        >
          <Icon name={name} size={17} />
        </button>
      </Tooltip>
    );
  }
  return (
    <>
      <style>{styles}</style>
      <div
        aria-hidden="true"
        style={{ width, minWidth: width, flexShrink: 0 }}
      />
      <nav
        aria-label="Pagrindinis meniu"
        ref={railRef}
        className={"dsrail rail " + (pinned ? "wide" : "compact") +
          (layout.height < (pinned ? 384 : 311) ? " tight" : "") +
          (layout.height < (pinned ? 302 : 277) ? " tiny" : "")}
        style={{
          ...layout,
          width,
          "--space": Math.max(0, Math.min(1, pinned
            ? (layout.height - 302) / 82
            : (layout.height - 277) / 34)),
        }}
      >
        {activeProfile ? (
          <Tooltip title={activeProfile.name} placement="right" arrow>
            <button
              type="button"
              className="company"
              aria-label={"Įmonės profiliai · " + activeProfile.name}
              aria-expanded={switcherOpen}
              onClick={handleSwitcherClick}
            >
              <span className="avatar">
                {getInitials(activeProfile.name)}
              </span>
              {pinned && (
                <span className="details">
                  <b>{activeProfile.name}</b>
                  <small>
                    {programLabel(activeProfile.accounting_program)}
                  </small>
                </span>
              )}
              <Icon name="ChevronsUpDown" size={15} />
              {!pinned && (
                <span className="company-name">
                  {compactCompanyName(activeProfile.name)}
                </span>
              )}
            </button>
          </Tooltip>
        ) : (
          <button
            type="button"
            className="company"
            disabled
            aria-hidden="true"
            style={{ visibility: "hidden" }}
          />
        )}
        <hr />
        <div className="modules">
          {visibleSections.map((section) => {
            const open = current === section;
            return (
              <React.Fragment key={section.id}>
                <Tooltip
                  title={pinned || open ? "" : section.fullLabel}
                  placement="right"
                  arrow
                >
                  <button
                    type="button"
                    className={
                      "module " +
                      (activeId === section.id ? "active" : open ? "opened" : "")
                    }
                    aria-label={section.fullLabel}
                    aria-expanded={open}
                    onClick={() => setOpenSection(open ? null : section.id)}
                  >
                    <Icon name={section.icon} size={pinned ? 20 : 19} />
                    {pinned ? section.fullLabel : section.label}
                    {pinned && (
                      <span className="end">
                        <Icon
                          name={open ? "ChevronDown" : "ChevronRight"}
                          size={16}
                        />
                      </span>
                    )}
                  </button>
                </Tooltip>
                {pinned && open && (
                  <div className="kids">
                    {renderItems(section.items({ hasWaybillAccess }))}
                  </div>
                )}
              </React.Fragment>
            );
          })}
        </div>
        {bottomItems.map((item) => (
          <Tooltip
            title={pinned ? "" : item.label}
            placement="right"
            key={item.id}
            arrow
          >
            <button
              type="button"
              className={"module " + (path === item.path ? "active" : "")}
              aria-label={item.label}
              onClick={() => handleBottomClick(item)}
            >
              <Icon name={item.icon} size={pinned ? 20 : 19} />
              {!pinned && item.id === "papildyti" ? "Kreditai" : item.label}
            </button>
          </Tooltip>
        ))}
        {canPin && (
          <>
            <hr />
            <Tooltip
              title={pinned ? "Suskleisti meniu" : "Išskleisti meniu"}
              placement="right"
            >
              <button
                type="button"
                className="toggle"
                aria-label={pinned ? "Suskleisti meniu" : "Išskleisti meniu"}
                onClick={togglePin}
              >
                <Icon name={pinned ? "PanelLeftClose" : "PanelLeftOpen"} />
                {pinned && "Suskleisti meniu"}
              </button>
            </Tooltip>
          </>
        )}
      </nav>
      {!pinned && current && (
        <nav
          ref={flyoutRef}
          className="dsrail fly"
          aria-label={current.fullLabel}
          style={{
            ...layout,
            left: width,
            width: "min(257px, calc(100vw - " + width + "px))",
          }}
        >
          <div className="heading">
            <strong>{current.fullLabel}</strong>
            {canPin && action("Pin", "Prisegti meniu", togglePin)}
            {action("X", "Uždaryti", () => setOpenSection(null))}
          </div>
          {renderItems(current.items({ hasWaybillAccess }))}
        </nav>
      )}
      <Popover
        open={switcherOpen}
        anchorEl={switcherAnchor}
        onClose={() => setSwitcherAnchor(null)}
        disableScrollLock
        anchorOrigin={{ vertical: "top", horizontal: "right" }}
        transformOrigin={{ vertical: "top", horizontal: "left" }}
        slotProps={{
          paper: {
            sx: {
              borderRadius: "12px",
              boxShadow: "0 8px 32px #21222420",
              width: 300,
            },
          },
        }}
      >
        <div className="dsrail profiles">
          <div className="heading">
            <strong>Įmonės profiliai</strong>
            {action("Settings", "Įmonių nustatymai", () => {
              setSwitcherAnchor(null);
              nav("/nustatymai");
            })}
          </div>
          {companyProfiles.map((p) => {
            const selected = p.id === activeCompanyProfileId;
            const info = [
              p.entity_type === "iv"
                ? p.iv_certificate_nr || "IV"
                : p.company_code,
              programLabel(p.accounting_program),
            ]
              .filter(Boolean)
              .join(" · ");
            return (
              <div
                className={"profile " + (selected ? "opened" : "")}
                key={p.id}
              >
                <button
                  type="button"
                  title={p.name + " " + info}
                  onClick={() => handleSwitchTo(p.id)}
                >
                  <span className="avatar">{getInitials(p.name)}</span>
                  <span className="details">
                    <b>{p.name}</b>
                    <small>{info}</small>
                  </span>
                  {selected && <Icon name="Check" size={16} />}
                </button>
                {!selected &&
                  companyProfiles.length > 1 &&
                  action("Trash2", "Archyvuoti arba ištrinti", () =>
                    handleDelete(p.id),
                  )}
              </div>
            );
          })}
          <hr />
          <button type="button" onClick={handleAdd}>
            <Icon name="Plus" />
            Pridėti įmonę
          </button>
        </div>
      </Popover>
    </>
  );
}

const styles = `.dsrail,.dsrail *{box-sizing:border-box}
.dsrail{display:flex;flex-direction:column;gap:4px;padding:12px;color:#212224;font:14px/1.3 Helvetica,"Helvetica Neue",Arial,sans-serif;background:white}
.dsrail.rail button:not(.active):not(.chosen):hover,.dsrail.rail .opened:not(.active){background:#e5dddd}
.dsrail.rail hr{border-color:#d9d2d2}
.dsrail.rail,.dsrail.fly{position:fixed;left:0;z-index:1200;overflow:auto;scrollbar-width:thin;border-right:1px solid #dededb;box-shadow:4px 0 16px #21222408}
.dsrail.rail{background:linear-gradient(transparent 88%,#24262a0d),#eeeaea;border-right-color:#d9d2d2;box-shadow:3px 0 10px #2122240d}
.dsrail.fly{z-index:1199;gap:3px;box-shadow:8px 0 26px #21222412}
.dsrail .modules{display:flex;flex-direction:column;gap:inherit;flex:1 0 46px;min-height:0;overflow-y:auto;overflow-x:hidden;scrollbar-width:thin}
.dsrail.compact .modules{gap:6px;scrollbar-width:none;scroll-snap-type:y mandatory}
.dsrail.compact .modules::-webkit-scrollbar{display:none}
.dsrail.compact .modules button{scroll-snap-align:start}
.dsrail.compact > .module + .module{margin-top:calc(3px * var(--space, 1))}
.dsrail.rail button[data-clipped]{opacity:0;pointer-events:none}
.dsrail.compact{padding:8px 4.5px;gap:3px;scrollbar-width:none}
.dsrail.compact::-webkit-scrollbar{display:none}
.dsrail button{display:flex;align-items:center;gap:11px;width:100%;padding:5px 11px;min-height:41px;border:none;border-radius:9px;cursor:pointer;background:none;color:#45474a;font:inherit;font-weight:500;-webkit-text-stroke:0.22px currentColor;letter-spacing:-.14px;text-align:left;transition:background-color .14s,color .14s}
.dsrail button,.dsrail svg,.dsrail .kids,.dsrail hr,.dsrail .heading{flex-shrink:0}
.dsrail button:hover,.dsrail .opened{background:#dcdfde;color:#111214}
.dsrail button:focus-visible{outline:2px solid #cf3439;outline-offset:-2px}
.dsrail button.active{background:#252629;color:white;font-weight:700;-webkit-text-stroke:0}
.dsrail button.chosen{color:#ba3035;background:#fceceb;font-weight:700;-webkit-text-stroke:0}
.dsrail .chosen svg{color:#d83d40}
.dsrail .end{margin-left:auto;display:flex}
.dsrail hr{width:94%;border:0;border-bottom:1px solid #cfd2d1;margin:8px auto}
.dsrail.compact hr{width:30px;margin:4px auto}
.dsrail.compact .module{min-height:46px;flex-direction:column;justify-content:center;gap:3px;padding:3px 0;font-size:10px;line-height:1;letter-spacing:-.2px}
.dsrail.wide .module{min-height:44px}
.dsrail .avatar{background:#fff;border:1px solid #d9dad7;font-size:12px;font-weight:bold;display:grid;place-items:center;flex:none;width:34px;height:34px;border-radius:10px;color:#24262a}
.dsrail .details b,.dsrail .avatar{-webkit-text-stroke:0}
.dsrail .details{flex:1;min-width:0;font-size:13px}
.dsrail .details>*{display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.dsrail small{color:#747578;font-size:12px;margin-top:3px}
.dsrail.compact .company .avatar{width:22px;height:22px;font-size:10px;border-radius:7px}
.dsrail.compact .company svg{width:13px;height:13px}
.dsrail.compact .company{display:grid;grid-template-columns:22px 13px;grid-template-rows:22px 11px;gap:2px;align-content:center;justify-content:center;height:36px;min-height:36px;padding:0}
.dsrail.compact .company-name{grid-column:1/-1;justify-self:center;width:45px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;text-align:center;font-size:10px;line-height:11px;letter-spacing:-.2px}
.dsrail.wide .company{min-height:54px;background:white;border:1px solid #e1e1de;gap:10px}
.dsrail.wide .company:hover{border-color:#b8bab9}
.dsrail.wide .avatar{background:#f3f3f1;border:0}
.dsrail .toggle{min-height:40px;font-size:13px;color:#636563}
.dsrail.compact .toggle{justify-content:center;min-height:34px}
.dsrail.compact .toggle svg{width:17px;height:17px}
.dsrail.compact button:not(.active){color:#292a2d;font-weight:600;-webkit-text-stroke:0}
.dsrail.compact button svg{stroke-width:2}
.dsrail .kids{border-left:1px solid #d9dad7;margin:1px 0 5px 20px;padding-left:9px}
.dsrail .kids .kids{margin-left:16px}
.dsrail .kids button{min-height:38px;font-size:13px}
.dsrail .kids svg{width:17px;height:17px}
.dsrail.rail.tight{padding-block:calc(4px + 4px * var(--space));gap:calc(1px + 2px * var(--space))}
.dsrail.rail.tight hr{margin-block:calc(2px + 2px * var(--space))}
.dsrail.rail.tight.wide{padding-block:calc(4px + 8px * var(--space));gap:calc(1px + 3px * var(--space))}
.dsrail.rail.tight.wide hr{margin-block:calc(2px + 6px * var(--space))}
.dsrail.rail.tight.wide .module{min-height:calc(40px + 4px * var(--space))}
.dsrail.rail.tight .toggle{min-height:calc(30px + 4px * var(--space))}
.dsrail.rail.tight.wide .toggle{min-height:calc(30px + 10px * var(--space))}
.dsrail.rail.tiny .modules{flex:none;overflow:visible}
.dsrail .heading,.dsrail .profile{display:flex;align-items:center;gap:3px;border-radius:9px}
.dsrail .heading{font-size:18px;letter-spacing:-.55px;margin:0 0 10px 10px;min-height:46px}
.dsrail .heading strong{margin-right:auto;overflow-wrap:anywhere}
.dsrail .action{width:30px;min-height:30px;padding:0;justify-content:center}
.dsrail.profiles{padding:8px}
.dsrail.profiles .heading{font-size:15px;margin-bottom:0}
.dsrail .profile>button:first-child{min-width:0;flex:1;min-height:54px}
.dsrail .profile .action:hover{color:#cf3439;background:#fceceb}
`;
/*
ISC License

Copyright (c) 2026 Lucide Icons and Contributors

Permission to use, copy, modify, and/or distribute this software for any
purpose with or without fee is hereby granted, provided that the above
copyright notice and this permission notice appear in all copies.

THE SOFTWARE IS PROVIDED "AS IS" AND THE AUTHOR DISCLAIMS ALL WARRANTIES
WITH REGARD TO THIS SOFTWARE INCLUDING ALL IMPLIED WARRANTIES OF
MERCHANTABILITY AND FITNESS. IN NO EVENT SHALL THE AUTHOR BE LIABLE FOR
ANY SPECIAL, DIRECT, INDIRECT, OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES
WHATSOEVER RESULTING FROM LOSS OF USE, DATA OR PROFITS, WHETHER IN AN
ACTION OF CONTRACT, NEGLIGENCE OR OTHER TORTIOUS ACTION, ARISING OUT OF
OR IN CONNECTION WITH THE USE OR PERFORMANCE OF THIS SOFTWARE.

---

The following Lucide icons are derived from the Feather project:

airplay, alert-circle, alert-octagon, alert-triangle, aperture, arrow-down-circle, arrow-down-left, arrow-down-right, arrow-down, arrow-left-circle, arrow-left, arrow-right-circle, arrow-right, arrow-up-circle, arrow-up-left, arrow-up-right, arrow-up, at-sign, calendar, cast, check, chevron-down, chevron-left, chevron-right, chevron-up, chevrons-down, chevrons-left, chevrons-right, chevrons-up, circle, clipboard, clock, code, columns, command, compass, corner-down-left, corner-down-right, corner-left-down, corner-left-up, corner-right-down, corner-right-up, corner-up-left, corner-up-right, crosshair, database, divide-circle, divide-square, dollar-sign, download, external-link, feather, frown, hash, headphones, help-circle, info, italic, key, layout, life-buoy, link-2, link, loader, lock, log-in, log-out, maximize, meh, minimize, minimize-2, minus-circle, minus-square, minus, monitor, moon, more-horizontal, more-vertical, move, music, navigation-2, navigation, octagon, pause-circle, percent, plus-circle, plus-square, plus, power, radio, rss, search, server, share, shopping-bag, sidebar, smartphone, smile, square, table-2, tablet, target, terminal, trash-2, trash, triangle, tv, type, upload, x-circle, x-octagon, x-square, x, zoom-in, zoom-out

The MIT License (MIT) (for the icons listed above)

Copyright (c) 2013-present Cole Bemis

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
*/
