// Bendri prisijungimo, registracijos ir slaptažodžio atkūrimo elementai.
import { useId, useState } from "react";
import CheckIcon from "@mui/icons-material/Check";
import CloseIcon from "@mui/icons-material/Close";
import VisibilityOutlinedIcon from "@mui/icons-material/VisibilityOutlined";
import VisibilityOffOutlinedIcon from "@mui/icons-material/VisibilityOffOutlined";
import "../styles/Auth.css";

export const AuthPage = ({ title, children }) => (
  <div className="auth">
    <div className="auth-card">
      <h1>{title}</h1>
      {children}
    </div>
  </div>
);

export const AuthAlert = ({ type = "error", children }) => (
  <div className={`auth-alert is-${type}`} role={type === "error" ? "alert" : "status"}>
    {children}
  </div>
);

// children - turinys po lauku
export const AuthField = ({ label, type = "text", error, className = "", children, ...inputProps }) => {
  const id = useId();
  const [visible, setVisible] = useState(false);
  const isPassword = type === "password";

  return (
    <div className="auth-field">
      <label htmlFor={id}>{label}</label>
      <div className="auth-control">
        <input
          id={id}
          type={isPassword && visible ? "text" : type}
          className={`${className} ${isPassword ? "has-toggle" : ""}`.trim() || undefined}
          aria-invalid={error ? true : undefined}
          aria-describedby={typeof error === "string" && error ? `${id}-error` : undefined}
          {...inputProps}
        />
        {isPassword && (
          <button
            type="button"
            className="auth-eye"
            aria-label={visible ? "Slėpti slaptažodį" : "Rodyti slaptažodį"}
            onClick={() => setVisible((prev) => !prev)}
          >
            {visible ? <VisibilityOffOutlinedIcon /> : <VisibilityOutlinedIcon />}
          </button>
        )}
      </div>
      {typeof error === "string" && error && (
        <p className="auth-error" id={`${id}-error`}>{error}</p>
      )}
      {children}
    </div>
  );
};

export const AuthButton = ({ loading, loadingText = "Palaukite...", children }) => (
  <button type="submit" className="auth-submit" disabled={loading}>
    {loading ? loadingText : children}
  </button>
);

// Pilki, kol nepradėta rašyti; žali, kai tinka; raudoni, kai laukas paliktas neteisingas
export const PasswordRules = ({ value, touched }) => {
  const rules = [
    ["Bent 8 simboliai", value.length >= 8],
    ["Mažoji raidė", /[a-z]/.test(value)],
    ["Didžioji raidė", /[A-Z]/.test(value)],
    ["Skaičius", /\d/.test(value)],
    ["Be tarpų", value !== "" && !/\s/.test(value)],
  ];

  return (
    <ul className="auth-rules">
      {rules.map(([text, ok]) => (
        <li key={text} className={ok ? "is-ok" : touched ? "is-bad" : undefined}>
          {ok && <CheckIcon aria-hidden="true" />}
          {!ok && touched && <CloseIcon aria-hidden="true" />}
          {!ok && !touched && <i aria-hidden="true" />}
          {text}
        </li>
      ))}
    </ul>
  );
};
