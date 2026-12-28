import { useEffect } from "react";
import { Helmet } from "react-helmet";
import { Link as RouterLink } from "react-router-dom";
import { Box, Typography } from "@mui/material";

const SITE = "https://atlyginimoskaiciuokle.com";
const C = { text: "#101828", sub: "#344054", mute: "#667085", line: "#E4E7EC", head: "#F7F8FA", link: "#4B3F9E" };

const linkSx = { color: C.link, textDecoration: "underline", textUnderlineOffset: "3px", overflowWrap: "anywhere" };

export const P = ({ children }) => (
  <Typography component="p" sx={{ fontSize: 16, lineHeight: 1.7, color: C.sub, mb: 1.75 }}>{children}</Typography>
);

export const H3 = ({ children }) => (
  <Typography component="h3" sx={{ fontSize: 17, fontWeight: 600, lineHeight: 1.4, color: C.text, mt: 3, mb: 1 }}>
    {children}
  </Typography>
);

export const List = ({ items }) => (
  <Box component="ul" sx={{ pl: 2.75, mt: 0, mb: 2, color: C.sub, "& li": { fontSize: 16, lineHeight: 1.65, mb: 0.75, pl: 0.5 } }}>
    {items.map((x, i) => <li key={i}>{x}</li>)}
  </Box>
);

export const A = ({ to, href, children }) => (to
  ? <Box component={RouterLink} to={to} sx={linkSx}>{children}</Box>
  : <Box component="a" href={href} {...(href.startsWith("http") ? { target: "_blank", rel: "noopener noreferrer" } : {})} sx={linkSx}>{children}</Box>);

// Telefone kiekviena eilutė tampa atskiru bloku su stulpelių pavadinimais
export const Table = ({ head, rows, label }) => (
  <Box
    component="table"
    aria-label={label}
    sx={{
      width: "100%", borderCollapse: "collapse", mb: 2.5, mt: 1, fontSize: 15, lineHeight: 1.55, color: C.sub,
      "& th, & td": { textAlign: "left", verticalAlign: "top", p: "12px 14px", borderBottom: `1px solid ${C.line}` },
      "& thead th": { bgcolor: C.head, fontWeight: 600, color: C.text, fontSize: 14 },
      "& tbody th": { fontWeight: 600, color: C.text },
      "@media (max-width: 699px)": {
        "&, & tbody, & tr, & th, & td": { display: "block" },
        "& thead": { display: "none" },
        "& tr": { border: `1px solid ${C.line}`, borderRadius: "10px", mb: 1.5, p: "12px 14px" },
        "& th, & td": { border: 0, p: 0 },
        "& td": { mt: 1 },
        "& td::before": { content: "attr(data-label)", display: "block", fontSize: 13, color: C.mute },
      },
    }}
  >
    <thead><tr>{head.map((h) => <th key={h} scope="col">{h}</th>)}</tr></thead>
    <tbody>
      {rows.map((r, i) => (
        <tr key={i}>
          <th scope="row">{r[0]}</th>
          {r.slice(1).map((c, j) => <td key={j} data-label={head[j + 1]}>{c}</td>)}
        </tr>
      ))}
    </tbody>
  </Box>
);

export default function LegalPage({ title, metaTitle, description, path, updated, updatedIso, intro, sections }) {
  const goTo = (id) => (e) => {
    e.preventDefault();
    document.getElementById(id)?.scrollIntoView({ behavior: "smooth" });
    window.history.replaceState(window.history.state, "", `#${id}`);
  };

  useEffect(() => {
    const id = window.location.hash.slice(1);
    if (!id) return undefined;
    const t = setTimeout(() => document.getElementById(id)?.scrollIntoView(), 80);
    return () => clearTimeout(t);
  }, []);

  const toc = (
    <Box component="ol" sx={{ m: 0, p: 0, listStyle: "none" }}>
      {sections.map((s, i) => (
        <li key={s.id}>
          <Box
            component="a" href={`#${s.id}`} onClick={goTo(s.id)}
            sx={{
              display: "flex", gap: 1, py: 0.75, fontSize: 14, lineHeight: 1.4, color: C.mute, textDecoration: "none",
              "&:hover": { color: C.text },
            }}
          >
            <Box component="span" sx={{ minWidth: 20 }}>{i + 1}.</Box>{s.title}
          </Box>
        </li>
      ))}
    </Box>
  );

  return (
    <Box sx={{ bgcolor: "#fff", "&, & .MuiTypography-root": { fontFamily: "Inter, Helvetica, Arial, sans-serif" } }}>
      <Helmet>
        <title>{metaTitle}</title>
        <meta name="description" content={description} />
        <link rel="canonical" href={`${SITE}${path}`} />
      </Helmet>

      <Box sx={{ maxWidth: 1120, mx: "auto", px: { xs: 2, sm: 3 }, py: { xs: 4, md: 7 } }}>
        <Box component="header" sx={{ maxWidth: 760, mb: { xs: 3, md: 6 } }}>
          <Typography component="h1" sx={{ fontSize: { xs: 30, md: 40 }, fontWeight: 700, lineHeight: 1.15, letterSpacing: "-0.02em", color: C.text, mb: 1.5 }}>
            {title}
          </Typography>
          <Typography component="p" sx={{ fontSize: 14, color: C.mute, mb: 2.5 }}>
            Atnaujinta <time dateTime={updatedIso}>{updated}</time>
          </Typography>
          {intro}
        </Box>

        <Box component="details" sx={{ display: { md: "none" }, border: `1px solid ${C.line}`, borderRadius: "10px", px: 2, py: 1.5, mb: 4, "& summary": { cursor: "pointer", fontWeight: 600, fontSize: 15, color: C.text } }}>
          <summary>Turinys</summary>
          <Box sx={{ pt: 1 }}>{toc}</Box>
        </Box>

        <Box sx={{ display: { md: "grid" }, gridTemplateColumns: "250px minmax(0, 760px)", gap: 8 }}>
          <Box component="nav" aria-label="Turinys" sx={{ display: { xs: "none", md: "block" }, position: "sticky", top: 96, alignSelf: "start", maxHeight: "calc(100vh - 120px)", overflowY: "auto" }}>
            {toc}
          </Box>
          <Box component="main">
            {sections.map((s, i) => (
              <Box component="section" key={s.id} id={s.id} lang={s.lang} sx={{ scrollMarginTop: 96, mb: { xs: 4.5, md: 6 } }}>
                <Typography component="h2" sx={{ fontSize: { xs: 21, md: 24 }, fontWeight: 700, lineHeight: 1.3, letterSpacing: "-0.01em", color: C.text, mb: 1.5 }}>
                  {i + 1}. {s.title}
                </Typography>
                {s.body}
              </Box>
            ))}
          </Box>
        </Box>
      </Box>
    </Box>
  );
}
