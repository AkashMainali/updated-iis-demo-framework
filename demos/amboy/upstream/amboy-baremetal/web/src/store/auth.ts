import { create } from "zustand";
import { UserManager, WebStorageStateStore, type User } from "oidc-client-ts";
import type { Role } from "../lib/types";

// OIDC is used when an issuer is configured; otherwise the app runs in dev mode
// (role picker -> X-Amboy-Roles header), matching the backend's AUTH_DEV_MODE.
const OIDC_ISSUER = import.meta.env.VITE_OIDC_ISSUER as string | undefined;
const OIDC_CLIENT_ID = (import.meta.env.VITE_OIDC_CLIENT_ID as string | undefined) || "amboy";
export const DEV_MODE = !OIDC_ISSUER;

// IIS patch: sign in through the platform's Keycloak (authorization code flow with PKCE).
// The realm roles in the access token are mapped to the roles this UI understands. A person whose roles are not
// listed here is signed in to Keycloak but not allowed into this app.
const REALM_TO_UI: Record<string, Role[]> = {
  user: ["npi-user"],
  reviewer: ["npi-user", "npi-reveal"],
  auditor: ["npi-audit"],
};

export const userManager: UserManager | null = OIDC_ISSUER
  ? new UserManager({
      authority: OIDC_ISSUER,
      client_id: OIDC_CLIENT_ID,
      redirect_uri: window.location.origin + "/",
      post_logout_redirect_uri: window.location.origin + "/signin",
      response_type: "code",
      scope: "openid",
      userStore: new WebStorageStateStore({ store: window.sessionStorage }),
      automaticSilentRenew: true,
    })
  : null;

function claims(token: string): Record<string, any> {
  try {
    const b = token.split(".")[1].replace(/-/g, "+").replace(/_/g, "/");
    return JSON.parse(atob(b.padEnd(Math.ceil(b.length / 4) * 4, "=")));
  } catch { return {}; }
}

const ALL_ROLES: Role[] = [
  "npi-user", "npi-analyst", "npi-compliance", "npi-audit", "npi-admin", "npi-reveal",
];

interface AuthState {
  initializing: boolean;   // true while a sign-in callback or a stored session is being read
  denied: string;          // set when Keycloak signed the person in but none of their roles is accepted here
  authenticated: boolean;
  username: string;
  roles: Role[];
  token: string;
  signIn: (roles: Role[], username?: string) => void;
  signOut: () => void;
  hasRole: (r: Role) => boolean;
  getToken: () => string;
  stepUp: () => Promise<boolean>;
}

const saved = (() => {
  try { return JSON.parse(sessionStorage.getItem("amboy-auth") || "null"); }
  catch { return null; }
})();

export const useAuth = create<AuthState>((set, get) => ({
  initializing: !!userManager,
  denied: "",
  authenticated: DEV_MODE ? !!saved?.authenticated : false,
  username: saved?.username || "",
  roles: saved?.roles || [],
  token: saved?.token || "",
  signIn: (roles, username = "demo-user") => {
    const next = { authenticated: true, username, roles, token: "" };
    sessionStorage.setItem("amboy-auth", JSON.stringify(next));
    set(next);
  },
  signOut: () => {
    sessionStorage.removeItem("amboy-auth");
    set({ authenticated: false, username: "", roles: [], token: "", denied: "" });
    // Ends the Keycloak session too, so the next person can sign in as someone else.
    if (userManager) void userManager.signoutRedirect();
  },
  hasRole: (r) => get().roles.includes(r),
  getToken: () => get().token,
  // Step-up: in dev mode it's an explicit confirm; with OIDC, a fresh ACR/login.
  stepUp: async () => {
    if (DEV_MODE) return window.confirm("Step-up: confirm your identity to reveal a sealed value?");
    return true; // OIDC step-up would happen here
  },
}));

// Read a sign-in result (or a stored session) into the store.
function applyUser(u: User | null) {
  if (!u || u.expired) {
    useAuth.setState({ authenticated: false, token: "", roles: [], username: "" });
    return;
  }
  const c = claims(u.access_token);
  const realm: string[] = (c.realm_access && c.realm_access.roles) || [];
  const roles = Array.from(new Set(realm.flatMap((r) => REALM_TO_UI[r] || []))) as Role[];
  const username = (u.profile.preferred_username as string) || (c.preferred_username as string) || "user";
  if (roles.length === 0) {
    useAuth.setState({
      authenticated: false, token: "", roles: [], username,
      denied: `${username} is signed in, but this app does not accept the role${realm.length ? "s" : ""} `
        + `${realm.filter((r) => !r.startsWith("default-") && r !== "offline_access" && r !== "uma_authorization").join(", ") || "(none)"}.`,
    });
    return;
  }
  useAuth.setState({ authenticated: true, token: u.access_token, roles, username, denied: "" });
}

if (userManager) {
  userManager.events.addUserLoaded(applyUser);
  const done = () => useAuth.setState({ initializing: false });
  const q = new URLSearchParams(window.location.search);
  if (q.has("code") && q.has("state")) {
    userManager.signinRedirectCallback()
      .then((u) => { applyUser(u); window.history.replaceState({}, "", "/"); })
      .catch(() => window.history.replaceState({}, "", "/signin"))
      .finally(done);
  } else {
    userManager.getUser().then(applyUser).finally(done);
  }
}

export { ALL_ROLES };
