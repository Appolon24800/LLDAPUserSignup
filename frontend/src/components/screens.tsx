import { Check, Copy, Fingerprint, X } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";

function Spinner({ label }: { label: string }) {
  return (
    <div className="screen fade-in" role="status">
      <div className="spinner" aria-hidden />
      <p>{label}</p>
    </div>
  );
}

/** Full-screen spinner while the invitation code is being checked. */
export function CheckingScreen() {
  const { t } = useTranslation();
  return <Spinner label={t("code.checking")} />;
}

/** Full-screen spinner while the account is being created. */
export function CreatingScreen() {
  const { t } = useTranslation();
  return <Spinner label={t("code.creating")} />;
}

/** Error screen for an invalid/missing/expired invitation code. A used one
 * links to the login page: its owner usually already has an account. */
export function CodeErrorScreen({
  errorCode,
  redirectUrl,
}: {
  errorCode: string;
  redirectUrl?: string;
}) {
  const { t } = useTranslation();
  const known = t(`errors.${errorCode}`, { defaultValue: "" }) !== "";
  const used = errorCode === "code_used";
  return (
    <div className="screen fade-in">
      <div className="screen-icon err">
        {used ? <Check strokeWidth={3} aria-hidden /> : <X strokeWidth={3} aria-hidden />}
      </div>
      <h2>{t(used ? "failure.usedTitle" : "failure.title")}</h2>
      <p>{known ? t(`errors.${errorCode}`) : t("errors.unknown")}</p>
      {redirectUrl && (
        <a className="btn primary" href={redirectUrl}>
          {t("buttons.logIn")}
        </a>
      )}
    </div>
  );
}

/** The username in a box, with a copy button where the browser allows it. */
function UsernameBox({ username }: { username: string }) {
  const { t } = useTranslation();
  const [copied, setCopied] = useState(false);

  async function copy() {
    try {
      await navigator.clipboard.writeText(username);
      setCopied(true);
    } catch {
      setCopied(false); // The name stays selectable by hand.
    }
  }

  return (
    <div className="username-box">
      <span className="username-value">{username}</span>
      <button
        type="button"
        className="btn ghost"
        aria-label={t(copied ? "buttons.copied" : "buttons.copyUsername")}
        onClick={() => void copy()}
      >
        {copied ? <Check aria-hidden /> : <Copy aria-hidden />}
      </button>
    </div>
  );
}

/** Final screen: the username to log in with, then the optional passkey
 * setup, the link to the platform and the login video. */
export function SuccessScreen({
  username,
  platform,
  passkeyUrl,
  redirectUrl,
  loginVideoUrl,
}: {
  username: string;
  platform: string;
  passkeyUrl?: string;
  redirectUrl?: string;
  loginVideoUrl?: string;
}) {
  const { t, i18n } = useTranslation();
  const title = platform ? t("success.titlePlatform", { platform }) : t("success.title");
  const language = i18n.resolvedLanguage ?? "en";
  const [passkeyOpened, setPasskeyOpened] = useState(false);
  const passkeyPending = Boolean(passkeyUrl) && !passkeyOpened;

  return (
    <div className="screen fade-in">
      <div className="screen-icon ok">
        <Check strokeWidth={3} aria-hidden />
      </div>
      <h2>{title}</h2>
      <div className="screen-block">
        <p>{t("success.username")}</p>
        <UsernameBox username={username} />
      </div>
      {passkeyUrl && (
        <div className="screen-block">
          {/* A new tab keeps the username and the next link on screen. */}
          <a
            className={passkeyPending ? "btn primary" : "btn ghost"}
            href={passkeyUrl}
            target="_blank"
            rel="noopener noreferrer"
            onClick={() => setPasskeyOpened(true)}
          >
            <Fingerprint aria-hidden />
            {t("success.passkey")}
          </a>
          <p className="field-hint">{t("success.passkeyHint")}</p>
        </div>
      )}
      {redirectUrl && (
        <a className={passkeyPending ? "btn ghost" : "btn primary"} href={redirectUrl}>
          {t(passkeyPending ? "buttons.later" : "success.continue")}
        </a>
      )}
      {loginVideoUrl && (
        <details className="login-help">
          <summary>{t("success.howToLogIn")}</summary>
          <video
            // The time offset makes Safari show a frame before playback.
            src={`${loginVideoUrl.replace("{lang}", language)}#t=0.1`}
            controls
            muted
            playsInline
            preload="metadata"
          />
        </details>
      )}
    </div>
  );
}

/** Submission failure with a retry action. */
export function FailureScreen({
  errorCode,
  onRetry,
  retryLabel,
}: {
  errorCode: string;
  onRetry: () => void;
  retryLabel: string;
}) {
  const { t } = useTranslation();
  return (
    <div className="screen fade-in">
      <div className="screen-icon err">
        <X strokeWidth={3} aria-hidden />
      </div>
      <h2>{t("failure.title")}</h2>
      <p>{t(`errors.${errorCode}`, { defaultValue: t("errors.unknown") })}</p>
      <button type="button" className="btn primary" onClick={onRetry}>
        {retryLabel}
      </button>
    </div>
  );
}
