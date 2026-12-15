import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { ALL_ROLES, DEV_MODE, useAuth, userManager } from "../store/auth";
import type { Role } from "../lib/types";
import { Logo, IISAttribution } from "../components/Logo";

// S1 — sign in. DEV_MODE shows a role picker (maps to X-Amboy-Roles); with OIDC
// configured this would redirect to Keycloak.
export function SignIn() {
  const { signIn, denied } = useAuth();
  const nav = useNavigate();
  const [roles, setRoles] = useState<Role[]>(["npi-analyst", "npi-user"]);
  const [err, setErr] = useState("");

  function toggle(r: Role) {
    setRoles((cur) => cur.includes(r) ? cur.filter((x) => x !== r) : [...cur, r]);
  }

  return (
    <div className="min-h-full grid place-items-center bg-paper p-4">
      <div className="w-full max-w-md bg-surface rounded-card shadow-card border border-line">
        <div className="bg-navy text-white px-5 py-5 rounded-t-card">
          <Logo variant="dark" size={36} />
          <div className="text-[12px] text-white/70 mt-2">NPI-Safe Report Comparison &amp; Chat</div>
          {/* Demo objective — what this app proves */}
          <p className="text-[12px] leading-relaxed text-white/85 mt-3 border-t border-white/15 pt-3">
            Upload two financial reports and let AI compare, analyze, and answer
            questions about them — while every piece of customer NPI is
            de-identified <span className="font-bold text-gold">before</span> it
            reaches the LLM, the vector store, or the logs. Reversible tokens,
            role-gated re-identification, an append-only audit trail, and an AI
            that narrates only verified numbers.
          </p>
        </div>
        <div className="p-5 space-y-4">
          {DEV_MODE ? (
            <>
              <p className="text-[13px] text-slate">
                Choose the roles to try. In a deployment with enterprise sign-in, your
                role comes from your company account instead.
              </p>
              <div className="grid grid-cols-2 gap-2">
                {ALL_ROLES.map((r) => (
                  <label key={r} className="flex items-center gap-2 text-[13px] font-mono">
                    <input type="checkbox" checked={roles.includes(r)} onChange={() => toggle(r)} />
                    {r}
                  </label>
                ))}
              </div>
            </>
          ) : (
            <>
              <p className="text-[13px] text-slate">
                Sign in with your IIS account. Your role decides what you can do in this app.
              </p>
              {denied && (
                <p className="text-[13px] rounded border border-line bg-paper px-3 py-2 text-navy" role="alert">
                  {denied} Sign out and use another account.
                </p>
              )}
            </>
          )}
          {err && <p className="text-[13px] rounded border border-line bg-paper px-3 py-2 text-navy" role="alert">{err}</p>}
          <button
            onClick={() => {
              if (userManager) {
                setErr("");
                userManager.signinRedirect().catch((e: unknown) => setErr(
                  "Could not reach the sign-in server (" + (e instanceof Error ? e.message : String(e)) + "). "
                  + "If your browser warned about the certificate, open the Keycloak address once in this browser, accept it, then try again."));
                return;
              }
              signIn(roles); nav("/");
            }}
            disabled={DEV_MODE && !roles.length}
            className="w-full rounded-full bg-gold text-navy font-bold py-2 disabled:opacity-50">
            {DEV_MODE ? "Sign in" : denied ? "Sign in as someone else" : "Sign in with Keycloak"}
          </button>
          <div className="pt-1 text-center"><IISAttribution /></div>
        </div>
      </div>
    </div>
  );
}
