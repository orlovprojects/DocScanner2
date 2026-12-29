import React, { useEffect, useState } from "react";
import {
  Alert,
  CircularProgress,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  TextField,
} from "@mui/material";
import { api } from "../api/endpoints";

const shapes = {
  company: (
    <>
      <rect x="5" y="3" width="14" height="18" rx="2" />
      <path d="M9 7h1m4 0h1M9 11h1m4 0h1M9 15h1m4 0h1M11 21v-2h2v2" />
    </>
  ),
  archive: (
    <>
      <rect x="2.5" y="4" width="19" height="4.5" rx="1" />
      <path d="M4.5 9v10q0 1 1 1h13q1 0 1-1V9M10 13h4" />
    </>
  ),
  trash: (
    <path d="M3 6h18M9 6V3h6v3M5.5 6l1 14q0 1 1 1h9q1 0 1-1l1-14M10 10v7m4-7v7" />
  ),
  lock: (
    <>
      <rect x="5" y="10" width="14" height="11" rx="2" />
      <path d="M8 10V7a4 4 0 0 1 8 0v3M12 14v3" />
    </>
  ),
  close: <path d="M6 6l12 12M6 18 18 6" />,
  back: <path d="M9 5l-7 7 7 7M2 12h12a6 6 0 0 1 6 6" />,
  check: <path d="M4 12l5 5L20 6" />,
};
function Icon({ name, size = 18 }) {
  return (
    <svg
      aria-hidden="true"
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.7"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      {shapes[name]}
    </svg>
  );
}
const restore =
  "Skaitmenizavimas → Nustatymai → Įmonės profilis → Archyvuotos įmonės";
const errText = (e) =>
  e?.response?.data?.detail || e?.response?.data?.[0] || e?.message || "Klaida";

export default function CompanyManageDialog({
  profile,
  open,
  onClose,
  onDone,
}) {
  const [busy, setBusy] = useState(false);
  return (
    <Dialog
      open={open}
      onClose={busy ? undefined : onClose}
      disableScrollLock
      maxWidth={false}
      aria-labelledby="ds-company-name"
      sx={{
        "& .MuiBackdrop-root": {
          backgroundColor: "rgba(23,25,29,.37)",
          backdropFilter: "blur(3px)",
        },
        "& .MuiDialog-paper": {
          width: 552,
          m: "12px",
          maxWidth: "calc(100% - 24px)",
          maxHeight: "calc(100% - 24px)",
          borderRadius: "19px",
          boxShadow: "0 20px 70px #17191d2b",
          color: "#222326",
          background: "#fff",
          font: '14px/1.48 Helvetica, "Helvetica Neue", Arial, sans-serif',
          overflowWrap: "anywhere",
          ...styles,
        },
      }}
    >
      {profile && (
        <CompanyActions
          key={profile.id}
          {...{ profile, open, onClose, onDone, busy, setBusy }}
        />
      )}
    </Dialog>
  );
}
function CompanyActions({ profile, open, onClose, onDone, busy, setBusy }) {
  const [check, setCheck] = useState(null);
  const [mode, setMode] = useState("choose");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState("");
  const [notes, setNotes] = useState(null);
  const [retry, setRetry] = useState(0);
  const base = `/company-profiles/${profile.id}/`;
  useEffect(() => {
    if (!open) return;
    let live = true;
    setCheck(null);
    setMode("choose");
    setConfirm("");
    setError("");
    setNotes(null);
    api
      .get(base + "delete-check/")
      .then((r) => {
        if (live) setCheck(r.data);
      })
      .catch((e) => {
        if (live) setError(errText(e));
      });
    return () => {
      live = false;
    };
  }, [open, base, retry]);
  const nameOk =
    !!confirm.trim() &&
    confirm.trim().toLowerCase() === (profile.name || "").trim().toLowerCase();
  async function archive() {
    if (busy || !check) return;
    setBusy(true);
    setError("");
    try {
      const { data } = await api.post(base + "archive/");
      setNotes(data?.notes || []);
      await onDone?.();
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  }
  async function remove() {
    if (busy || !nameOk || !check?.can_delete) return;
    setBusy(true);
    setError("");
    try {
      await api.delete(base, { params: { confirm } });
      await onDone?.();
      onClose();
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  }
  const deleting = mode === "delete";
  return (
    <>
      <DialogTitle
        id="ds-company-name"
        sx={{
          display: "flex",
          alignItems: "center",
          gap: "12px",
          p: { xs: "18px 16px", sm: "22px 24px" },
          font: "inherit",
          borderBottom: "1px solid #e8e9e8",
        }}
      >
        <span className="badge">
          <Icon name="company" size={23} />
        </span>
        <span style={{ flex: 1, minWidth: 0 }}>
          <span className="eyebrow">Įmonės profilis</span>
          <strong
            style={{
              display: "block",
              fontSize: 21,
              lineHeight: 1.24,
              letterSpacing: "-.55px",
            }}
          >
            {profile.name}
          </strong>
        </span>
        <button
          type="button"
          className="cmd close"
          aria-label="Uždaryti"
          onClick={onClose}
          disabled={busy}
        >
          <Icon name="close" size={20} />
        </button>
      </DialogTitle>
      <DialogContent
        sx={{
          "&.MuiDialogContent-root": {
            p: { xs: "18px 16px", sm: "22px 24px" },
          },
        }}
        aria-busy={busy}
      >
        {error && (
          <Alert
            severity="error"
            sx={{ borderRadius: "10px", mb: check ? 2 : 0 }}
          >
            {error}
          </Alert>
        )}
        {notes ? (
          <div role="status">
            <h3>
              <Icon name="check" />
              Įmonė archyvuota
            </h3>
            <p>Įmonę galite bet kada atkurti.</p>
            <div className="path">{restore}</div>
            {notes.map((n, i) => (
              <p key={i}>{n}</p>
            ))}
          </div>
        ) : !check ? (
          !error && (
            <div style={{ textAlign: "center", padding: 24 }}>
              <CircularProgress
                size={24}
                sx={{ color: "#343638" }}
                aria-label="Tikrinama"
              />
            </div>
          )
        ) : deleting ? (
          <>
            <h3 className="danger">
              <Icon name="trash" />
              Ištrinti visam laikui
            </h3>
            <p>
              Visi įmonės duomenys bus ištrinti. Šio veiksmo atšaukti
              negalėsite.
            </p>
            <p style={{ margin: "18px 0 8px" }}>
              Norėdami patvirtinti, įveskite <b>{profile.name}</b>
            </p>
            <TextField
              fullWidth
              size="small"
              autoFocus
              label="Įmonės pavadinimas"
              value={confirm}
              disabled={busy}
              onChange={(e) => setConfirm(e.target.value)}
              sx={{
                mt: 1,
                "& .MuiOutlinedInput-root": {
                  borderRadius: "10px",
                  font: "inherit",
                },
                "& .Mui-focused fieldset": {
                  borderColor: "#414345 !important",
                },
                "& label.Mui-focused": { color: "#414345" },
              }}
            />
          </>
        ) : (
          <>
            <h3>
              <Icon name="archive" size={20} />
              Archyvuoti įmonę
            </h3>
            <p>
              Įmonė nebebus rodoma sąraše. Visi duomenys išliks, o įmonę
              galėsite bet kada atkurti.
            </p>
            <p>
              Mokami planai baigs galioti apmokėto laikotarpio pabaigoje.
              Periodinių sąskaitų išrašymas bus sustabdytas.
            </p>
            <details>
              <summary>
                <Icon name="back" size={16} />
                Kaip atkurti įmonę?
              </summary>
              <div className="path">{restore}</div>
            </details>
            <div className={"panel" + (check.can_delete ? " allowed" : "")}>
              <h3>
                <Icon name="trash" />
                Ištrinti visam laikui
                {!check.can_delete && (
                  <span className="locked">
                    <Icon name="lock" size={14} />
                    Negalima
                  </span>
                )}
              </h3>
              {check.can_delete ? (
                <>
                  <p>Įmonė ir visi jos duomenys bus ištrinti negrįžtamai.</p>
                  <button
                    type="button"
                    className="cmd danger"
                    disabled={busy}
                    onClick={() => {
                      setError("");
                      setMode("delete");
                    }}
                  >
                    Ištrinti įmonę…
                  </button>
                </>
              ) : (
                <>
                  <p>
                    Įmonėje yra apskaitos duomenų, kuriuos privaloma saugoti.
                  </p>
                  <ul>
                    {check.blockers?.map((b, i) => (
                      <li key={i}>{b}</li>
                    ))}
                  </ul>
                </>
              )}
            </div>
          </>
        )}
      </DialogContent>
      <DialogActions
        disableSpacing
        sx={{
          p: { xs: "14px 16px", sm: "16px 24px" },
          gap: "8px",
          flexWrap: "wrap",
          borderTop: "1px solid #e8e9e8",
        }}
      >
        {notes ? (
          <button type="button" className="cmd primary" onClick={onClose}>
            Gerai
          </button>
        ) : deleting ? (
          <>
            <button
              type="button"
              className="cmd secondary"
              disabled={busy}
              onClick={() => {
                setConfirm("");
                setMode("choose");
                setError("");
              }}
            >
              Atgal
            </button>
            <button
              type="button"
              className="cmd remove"
              disabled={busy || !nameOk}
              onClick={remove}
            >
              {busy ? "Trinama…" : "Ištrinti visam laikui"}
            </button>
          </>
        ) : (
          <>
            <button
              type="button"
              className="cmd secondary"
              disabled={busy}
              onClick={onClose}
            >
              Atšaukti
            </button>
            {!check && error ? (
              <button
                type="button"
                className="cmd primary"
                onClick={() => setRetry((n) => n + 1)}
              >
                Bandyti dar kartą
              </button>
            ) : (
              <button
                type="button"
                className="cmd primary"
                onClick={archive}
                disabled={!check || busy}
              >
                <Icon name="archive" size={17} />
                {busy ? "Archyvuojama…" : "Archyvuoti"}
              </button>
            )}
          </>
        )}
      </DialogActions>
    </>
  );
}
const styles = {
  "& .badge": {
    background: "#eaeceb",
    width: 44,
    height: 44,
    borderRadius: "12px",
    display: "grid",
    placeItems: "center",
  },
  "& .eyebrow": {
    display: "block",
    fontSize: 12,
    color: "#63666a",
    marginBottom: "2px",
  },
  "& h3": {
    font: "700 16px/1.3 Helvetica,Arial,sans-serif",
    letterSpacing: "-.3px",
    m: 0,
    display: "flex",
    gap: "9px",
    alignItems: "center",
    flexWrap: "wrap",
  },
  "& p": { m: "8px 0 0", color: "#484b4f" },
  "& summary": {
    cursor: "pointer",
    display: "inline-flex",
    alignItems: "center",
    gap: "7px",
    fontWeight: 600,
    fontSize: 13,
    mt: "13px",
    listStyle: "none",
    "&::-webkit-details-marker": { display: "none" },
    "&:hover": { textDecoration: "underline" },
  },
  "& summary::after": {
    content: '""',
    width: 6,
    height: 6,
    borderRight: "1.5px solid",
    borderBottom: "1.5px solid",
    transform: "rotate(45deg)",
    margin: "-3px 4px 0",
  },
  "& details[open] summary::after": { transform: "rotate(225deg)", mt: "4px" },
  "& .path": {
    fontSize: 13,
    mt: "9px",
    color: "#484b4f",
    borderLeft: "2px solid #ced1cf",
    pl: "12px",
  },
  "& .panel": {
    mt: "20px",
    borderRadius: "13px",
    background: "#f3f4f3",
    p: "16px",
    fontSize: 13.5,
    "& h3": { fontSize: 15 },
  },
  "& .locked": {
    display: "inline-flex",
    alignItems: "center",
    gap: "4px",
    ml: "auto",
    fontSize: 12,
    fontWeight: 500,
    letterSpacing: 0,
    color: "#525559",
    background: "white",
    border: "1px solid #dcdfdd",
    p: "4px 8px",
    borderRadius: "20px",
  },
  "& ul": {
    pl: "19px",
    m: "7px 0 0",
    lineHeight: 1.65,
    "& li::marker": { color: "#7d8184" },
  },
  "& .cmd": {
    border: 0,
    cursor: "pointer",
    display: "inline-flex",
    alignItems: "center",
    justifyContent: "center",
    gap: "8px",
    font: "600 14px Helvetica,Arial,sans-serif",
    borderRadius: "10px",
    padding: "0 16px",
    minHeight: 40,
    background: "transparent",
    color: "#303235",
    "&:hover": { background: "#eaeceb" },
    "&:disabled": { opacity: 0.5, cursor: "default" },
  },
  "& .cmd.close": { minHeight: 32, width: 32, p: 0, color: "#616468" },
  "& .cmd.secondary": { border: "1px solid #d9dbda" },
  "& .cmd.primary": {
    color: "white",
    background: "#252629",
    "&:hover": { background: "#111214" },
  },
  "& .danger": { color: "#b52f35" },
  "& .cmd.danger": {
    mt: "10px",
    fontSize: 13,
    minHeight: 34,
    border: "1px solid #ebc7c7",
    background: "white",
    "&:hover": { background: "#ffebeb" },
  },
  "& .cmd.remove": {
    color: "white",
    background: "#bd3036",
    "&:hover": { background: "#a32a30" },
  },
};
