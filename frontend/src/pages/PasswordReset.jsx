// src/pages/PasswordReset.jsx

import { useState, useMemo, useEffect, useCallback, useRef } from "react";
import { Turnstile } from "@marsidev/react-turnstile";
import { useNavigate, Link } from "react-router-dom";
import { Helmet } from "react-helmet";
import {
  AuthPage,
  AuthAlert,
  AuthField,
  AuthButton,
  PasswordRules,
} from "../page_elements/AuthForm";

import {
  requestPasswordReset,
  verifyResetCode,
  confirmPasswordReset,
} from "../api/endpoints";

// ═══════════════════════════════════════════════════════════════════════════════
// Validators (tokie patys kaip Register.jsx)
// ═══════════════════════════════════════════════════════════════════════════════
const emailRegex = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

function validateEmail(value) {
  if (!value) return "Įveskite el. paštą";
  if (!emailRegex.test(value)) return "Neteisingas el. pašto formatas";
  return "";
}

const hasLower = /[a-z]/;
const hasUpper = /[A-Z]/;
const hasDigit = /\d/;
const hasSpace = /\s/;

function validatePassword(password) {
  const errors = [];
  if (password.length < 8) errors.push("Minimum 8 simboliai");
  if (!hasLower.test(password)) errors.push("Bent viena mažoji raidė");
  if (!hasUpper.test(password)) errors.push("Bent viena didžioji raidė");
  if (!hasDigit.test(password)) errors.push("Bent vienas skaičius");
  if (hasSpace.test(password)) errors.push("Be tarpų");
  return errors;
}

// ═══════════════════════════════════════════════════════════════════════════════
// Steps
// ═══════════════════════════════════════════════════════════════════════════════
const steps = ["Pamiršote slaptažodį?", "Įveskite kodą", "Naujas slaptažodis"];

export default function PasswordReset() {
  const nav = useNavigate();

  // Aktyvus žingsnis (0 = email, 1 = code, 2 = new password)
  const [activeStep, setActiveStep] = useState(0);

  // Form state
  const [email, setEmail] = useState("");
  const [code, setCode] = useState("");
  const [password, setPassword] = useState("");
  const [passwordConfirm, setPasswordConfirm] = useState("");

  // Touched state
  const [touched, setTouched] = useState({
    email: false,
    code: false,
    password: false,
    passwordConfirm: false,
  });

  // UI state
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const [cfToken, setCfToken] = useState("");
  const turnstileRef = useRef(null);

  const resetTurnstile = () => {
    setCfToken("");
    turnstileRef.current?.reset();
  };

  // Cooldown laikmatis (naujo kodo užklausai)
  const [cooldownSeconds, setCooldownSeconds] = useState(0);

  // Likę bandymai
  const [attemptsRemaining, setAttemptsRemaining] = useState(3);

  // ═══════════════════════════════════════════════════════════════════════════════
  // Cooldown Timer
  // ═══════════════════════════════════════════════════════════════════════════════
  useEffect(() => {
    if (cooldownSeconds <= 0) return;

    const timer = setInterval(() => {
      setCooldownSeconds((prev) => Math.max(0, prev - 1));
    }, 1000);

    return () => clearInterval(timer);
  }, [cooldownSeconds]);

  const formatCooldown = useCallback((seconds) => {
    const mins = Math.floor(seconds / 60);
    const secs = seconds % 60;
    return `${mins}:${secs.toString().padStart(2, "0")}`;
  }, []);

  // ═══════════════════════════════════════════════════════════════════════════════
  // Validation
  // ═══════════════════════════════════════════════════════════════════════════════
  const emailError = useMemo(() => {
    if (!touched.email) return "";
    return validateEmail(email);
  }, [email, touched.email]);

  const codeError = useMemo(() => {
    if (!touched.code) return "";
    if (!code) return "Įveskite kodą";
    if (!/^\d{7}$/.test(code)) return "Kodas turi būti 7 skaitmenų";
    return "";
  }, [code, touched.code]);

  const passwordErrors = useMemo(() => {
    return touched.password ? validatePassword(password) : [];
  }, [password, touched.password]);

  const passwordConfirmError = useMemo(() => {
    if (!touched.passwordConfirm) return "";
    if (!passwordConfirm) return "Pakartokite slaptažodį";
    if (password !== passwordConfirm) return "Slaptažodžiai nesutampa";
    return "";
  }, [passwordConfirm, password, touched.passwordConfirm]);

  // ═══════════════════════════════════════════════════════════════════════════════
  // Step 1: Request Code
  // ═══════════════════════════════════════════════════════════════════════════════
  const handleRequestCode = async (e) => {
    e.preventDefault();
    setError("");
    setSuccess("");
    setTouched((t) => ({ ...t, email: true }));

    const emailErr = validateEmail(email);
    if (emailErr) return;

    if (!cfToken) {
      setError("Patvirtinkite, kad nesate robotas");
      return;
    }

    try {
      setLoading(true);
      const data = await requestPasswordReset(email, cfToken).finally(resetTurnstile);

      setSuccess(data.message || "Kodas išsiųstas į jūsų el. paštą.");
      setCooldownSeconds((data.cooldown_minutes || 3) * 60);
      setActiveStep(1);
      setAttemptsRemaining(3);
    } catch (err) {
      const errData = err.response?.data;

      if (err.response?.status === 429 && errData?.retry_after_seconds) {
        setCooldownSeconds(errData.retry_after_seconds);
        setError(errData.error || "Palaukite prieš užklausiant naują kodą.");
      } else {
        setError(
          errData?.error ||
            errData?.message ||
            "Įvyko klaida. Bandykite dar kartą."
        );
      }
    } finally {
      setLoading(false);
    }
  };

  // ═══════════════════════════════════════════════════════════════════════════════
  // Step 2: Verify Code
  // ═══════════════════════════════════════════════════════════════════════════════
  const handleVerifyCode = async (e) => {
    e.preventDefault();
    setError("");
    setSuccess("");
    setTouched((t) => ({ ...t, code: true }));

    if (!/^\d{7}$/.test(code)) return;

    try {
      setLoading(true);
      const data = await verifyResetCode(email, code);

      if (data.verified) {
        setSuccess("Kodas patvirtintas!");
        setActiveStep(2);
      }
    } catch (err) {
      const errData = err.response?.data;

      if (errData?.blocked) {
        setError("Paskyra užblokuota. Susisiekite su mumis.");
        return;
      }

      if (errData?.expired) {
        setError(errData?.error || "Kodo galiojimo laikas baigėsi. Užklauskite naują kodą.");
        setActiveStep(0);
        setCooldownSeconds(0);
        return;
      }

      if (errData?.attempts_remaining !== undefined) {
        setAttemptsRemaining(errData.attempts_remaining);
      }

      setError(errData?.error || "Neteisingas kodas.");
    } finally {
      setLoading(false);
    }
  };

  // ═══════════════════════════════════════════════════════════════════════════════
  // Step 3: Set New Password
  // ═══════════════════════════════════════════════════════════════════════════════
  const handleSetPassword = async (e) => {
    e.preventDefault();
    setError("");
    setSuccess("");
    setTouched((t) => ({ ...t, password: true, passwordConfirm: true }));

    const passErrs = validatePassword(password);
    const confirmErr =
      !passwordConfirm
        ? "Pakartokite slaptažodį"
        : password !== passwordConfirm
        ? "Slaptažodžiai nesutampa"
        : "";

    if (passErrs.length > 0 || confirmErr) return;

    try {
      setLoading(true);
      const data = await confirmPasswordReset(
        email,
        code,
        password,
        passwordConfirm
      );

      if (data.success) {
        setSuccess("Slaptažodis sėkmingai pakeistas! Nukreipiame...");
        setTimeout(() => nav("/prisijungti"), 2000);
      }
    } catch (err) {
      const errData = err.response?.data;

      if (errData?.blocked) {
        setError("Paskyra užblokuota. Susisiekite su mumis.");
        return;
      }

      if (errData?.expired) {
        setError("Kodo galiojimo laikas baigėsi. Pradėkite iš naujo.");
        setActiveStep(0);
        setCooldownSeconds(0);
        return;
      }

      setError(
        errData?.error ||
          errData?.password?.[0] ||
          "Įvyko klaida. Bandykite dar kartą."
      );
    } finally {
      setLoading(false);
    }
  };

  // ═══════════════════════════════════════════════════════════════════════════════
  // Resend Code (iš step 1)
  // ═══════════════════════════════════════════════════════════════════════════════
  const handleResendCode = async () => {
    if (cooldownSeconds > 0) return;

    if (!cfToken) {
      setError("Patvirtinkite, kad nesate robotas");
      return;
    }

    setError("");
    setSuccess("");

    try {
      setLoading(true);
      const data = await requestPasswordReset(email, cfToken).finally(resetTurnstile);
      setSuccess("Naujas kodas išsiųstas!");
      setCooldownSeconds((data.cooldown_minutes || 3) * 60);
      setAttemptsRemaining(3);
    } catch (err) {
      const errData = err.response?.data;
      if (err.response?.status === 429 && errData?.retry_after_seconds) {
        setCooldownSeconds(errData.retry_after_seconds);
      }
      setError(errData?.error || "Nepavyko išsiųsti naujo kodo.");
    } finally {
      setLoading(false);
    }
  };

  // ═══════════════════════════════════════════════════════════════════════════════
  // Render
  // ═══════════════════════════════════════════════════════════════════════════════
  return (
    <AuthPage title={steps[activeStep]}>
      <Helmet>
        <title>Priminti slaptažodį – DokSkenas</title>
        <meta
          name="description"
          content="Atkurkite savo DokSkenas paskyros slaptažodį."
        />
      </Helmet>

      <div className="auth-steps">
        {steps.map((label, i) => (
          <span key={label} className={i <= activeStep ? "is-done" : undefined} />
        ))}
        <p>{activeStep + 1} žingsnis iš {steps.length}</p>
      </div>

      {error && <AuthAlert>{error}</AuthAlert>}
      {success && <AuthAlert type="success">{success}</AuthAlert>}

      {/* STEP 0: Email Input */}
      {activeStep === 0 && (
        <form noValidate onSubmit={handleRequestCode}>
          <p className="auth-text">
            Įveskite el. paštą, kurį naudojote registruodamiesi. Išsiųsime jums patvirtinimo kodą.
          </p>
          <AuthField
            label="El. paštas"
            type="email"
            name="email"
            autoComplete="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            onBlur={() => setTouched((t) => ({ ...t, email: true }))}
            error={emailError}
          />
          <AuthButton loading={loading}>Siųsti kodą</AuthButton>
        </form>
      )}

      {/* STEP 1: Code Verification */}
      {activeStep === 1 && (
        <>
          <form noValidate onSubmit={handleVerifyCode}>
            <p className="auth-text">
              Išsiuntėme 7 skaitmenų kodą į <strong>{email}</strong>.
            </p>
            <AuthField
              label="Kodas iš el. laiško"
              className="is-code"
              name="code"
              inputMode="numeric"
              autoComplete="one-time-code"
              maxLength={7}
              value={code}
              onChange={(e) => {
                const val = e.target.value.replace(/\D/g, "").slice(0, 7);
                setCode(val);
              }}
              onBlur={() => setTouched((t) => ({ ...t, code: true }))}
              error={codeError}
            />

            {/* Remaining attempts warning */}
            {attemptsRemaining < 3 && (
              <AuthAlert type="warning">Liko bandymų: <strong>{attemptsRemaining}</strong></AuthAlert>
            )}

            <AuthButton loading={loading}>Patvirtinti kodą</AuthButton>
          </form>

          {/* Resend code link */}
          <p className="auth-text is-center">
            {cooldownSeconds > 0 ? (
              <>Naują kodą galėsite gauti po <strong>{formatCooldown(cooldownSeconds)}</strong></>
            ) : (
              <button type="button" className="auth-link" onClick={handleResendCode} disabled={loading}>
                Siųsti naują kodą
              </button>
            )}
          </p>

          {/* Back button */}
          <p className="auth-text is-center">
            <button
              type="button"
              className="auth-link"
              onClick={() => {
                setActiveStep(0);
                setCode("");
                setError("");
                setSuccess("");
              }}
            >
              Pakeisti el. paštą
            </button>
          </p>
        </>
      )}

      {/* STEP 2: New Password */}
      {activeStep === 2 && (
        <form noValidate onSubmit={handleSetPassword}>
          <AuthField
            label="Naujas slaptažodis"
            type="password"
            name="new-password"
            autoComplete="new-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            onBlur={() => setTouched((t) => ({ ...t, password: true }))}
            error={passwordErrors.length > 0}
          >
            <PasswordRules value={password} touched={touched.password} />
          </AuthField>
          <AuthField
            label="Pakartokite slaptažodį"
            type="password"
            name="new-password-confirm"
            autoComplete="new-password"
            value={passwordConfirm}
            onChange={(e) => setPasswordConfirm(e.target.value)}
            onBlur={() => setTouched((t) => ({ ...t, passwordConfirm: true }))}
            error={passwordConfirmError}
          />
          <AuthButton loading={loading}>Išsaugoti slaptažodį</AuthButton>
        </form>
      )}

      <div>
        {(activeStep === 0 || (activeStep === 1 && cooldownSeconds === 0)) && (
          <Turnstile
            ref={turnstileRef}
            siteKey={import.meta.env.VITE_TURNSTILE_SITE_KEY}
            options={{ appearance: "interaction-only" }}
            onSuccess={setCfToken}
            onExpire={() => setCfToken("")}
            onError={() => setCfToken("")}
          />
        )}
        <p className="auth-text is-center">
          <Link to="/prisijungti">Grįžti į prisijungimą</Link>
        </p>
      </div>
    </AuthPage>
  );
}
