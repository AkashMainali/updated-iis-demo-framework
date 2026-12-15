"use strict";
// What both evidence screens share: sign in with Keycloak (authorization code with PKCE), the API call, the page frame.
const IIS = (() => {
  let cfg = null, token = "", me = "";
  const $ = (s) => document.querySelector(s);
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"]/g, (c) => ({ "&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;" }[c]));
  const b64 = (buf) => btoa(String.fromCharCode(...new Uint8Array(buf))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  const claims = (t) => { try { return JSON.parse(atob(t.split(".")[1].replace(/-/g, "+").replace(/_/g, "/"))); } catch { return {}; } };
  const num = (n) => Number(n || 0).toLocaleString();
  const secs = (ms) => !ms ? "–" : ms < 1000 ? ms + " ms" : (ms / 1000).toFixed(1) + " s";

  function toast(msg) { const t = $("#toast"); t.innerHTML = '<div class="toast">' + esc(msg) + "</div>"; clearTimeout(toast.h); toast.h = setTimeout(() => t.innerHTML = "", 6000); }

  async function login() {
    const verifier = b64(crypto.getRandomValues(new Uint8Array(32))), state = b64(crypto.getRandomValues(new Uint8Array(12)));
    sessionStorage.setItem("pkce", JSON.stringify({ verifier, state }));
    const q = new URLSearchParams({ client_id: cfg.client_id, response_type: "code", scope: "openid", redirect_uri: location.origin + "/", state,
      code_challenge: b64(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(verifier))), code_challenge_method: "S256" });
    location.href = cfg.issuer + "/protocol/openid-connect/auth?" + q;
  }

  async function finishLogin(code, state) {
    const saved = JSON.parse(sessionStorage.getItem("pkce") || "{}");
    if (!saved.verifier || saved.state !== state) throw new Error("sign-in state did not match");
    const r = await fetch(cfg.issuer + "/protocol/openid-connect/token", { method: "POST", headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body: new URLSearchParams({ grant_type: "authorization_code", client_id: cfg.client_id, code, redirect_uri: location.origin + "/", code_verifier: saved.verifier }) });
    if (!r.ok) throw new Error("the identity provider refused the sign-in (" + r.status + ")");
    sessionStorage.setItem("tok", (await r.json()).access_token); sessionStorage.removeItem("pkce"); history.replaceState({}, "", "/");
  }

  async function api(path) {
    const r = await fetch(path, { headers: { Authorization: "Bearer " + token } });
    const body = await r.json().catch(() => ({}));
    if (r.status === 401) { sessionStorage.removeItem("tok"); location.reload(); }
    if (!r.ok) { const e = new Error(body.detail || ("error " + r.status)); e.status = r.status; throw e; }
    return body;
  }

  function signedOut(o, problem) {
    $("#app").innerHTML = '<div class="signin"><div class="topc"><h1>' + esc(o.title) + "</h1><p>" + esc(o.tagline) + '</p></div><div class="body">' +
      (problem ? '<div class="problem">' + esc(problem) + "</div>" : "") +
      "<p>Sign in with your IIS account. Your role decides what you can see.</p><button id=\"in\">" + (problem ? "Try again" : "Sign in") + "</button></div></div>";
    $("#in").onclick = problem ? () => { location.href = "/"; } : login;
  }

  // o: {title, tagline, who (who the screen is for, e.g. "auditors"), render: async (main) => void}
  async function boot(o) {
    cfg = await (await fetch("/config.json")).json();
    const q = new URLSearchParams(location.search);
    try { if (q.get("code")) await finishLogin(q.get("code"), q.get("state")); } catch (e) { signedOut(o, e.message); return; }
    token = sessionStorage.getItem("tok") || "";
    if (!token) { signedOut(o); return; }
    me = claims(token).preferred_username || "user";
    $("#who").textContent = me; $("#me").hidden = false;
    $("#out").onclick = () => { sessionStorage.clear(); location.href = cfg.issuer + "/protocol/openid-connect/logout?client_id=" + cfg.client_id + "&post_logout_redirect_uri=" + encodeURIComponent(location.origin + "/"); };
    $("#app").style.display = "contents";
    $("#app").innerHTML = "<main id=\"main\"></main>";
    try { await o.render($("#main")); $("#me .role").hidden = false; }  // the role label shows only once the screen has opened for this person
    catch (e) {
      $("#main").innerHTML = e.status === 403
        ? '<div class="panel"><div class="empty"><h3>This screen is for ' + esc(o.who) + "</h3><p>You are signed in as " + esc(me) + ", and your role can't open it. Sign out and sign in with an account that can.</p></div></div>"
        : '<div class="panel"><div class="empty"><h3>Could not load the data</h3><p>' + esc(e.message) + "</p></div></div>";
    }
  }
  // Stacked bars, one per day: rows = [{day, <key>: n, ...}], keys = [[key, colour, label], ...]
  function chart(rows, keys) {
    if (!rows.length) return '<div class="empty"><p>Nothing recorded in this period.</p></div>';
    const W = 760, H = 190, L = 34, B = 24, T = 8, n = rows.length, bw = Math.min(48, (W - L) / n * 0.62);
    const tot = (r) => keys.reduce((a, k) => a + (r[k[0]] || 0), 0), max = Math.max(...rows.map(tot), 1);
    const nice = Math.pow(10, Math.floor(Math.log10(max))), top = Math.ceil(max / nice) * nice, y = (v) => T + (H - T - B) * (1 - v / top);
    let g = "";
    [0, 0.5, 1].forEach((f) => { const v = Math.round(top * f); g += '<line x1="' + L + '" x2="' + W + '" y1="' + y(v) + '" y2="' + y(v) + '" stroke="#E2E8F0"/><text x="' + (L - 6) + '" y="' + (y(v) + 4) + '" text-anchor="end" font-size="11" fill="#5A6B86">' + v + "</text>"; });
    rows.forEach((r, i) => {
      const x = L + (W - L) / n * (i + 0.5) - bw / 2; let acc = 0;
      keys.forEach(([k, col, label]) => { const v = r[k] || 0; if (!v) return; const h = y(acc) - y(acc + v);
        g += '<rect x="' + x + '" y="' + y(acc + v) + '" width="' + bw + '" height="' + h + '" fill="' + col + '" rx="2"><title>' + esc(r.day + ": " + v + " " + label) + "</title></rect>"; acc += v; });
      if (n <= 14 || i % Math.ceil(n / 12) === 0) g += '<text x="' + (x + bw / 2) + '" y="' + (H - 6) + '" text-anchor="middle" font-size="11" fill="#5A6B86">' + esc(r.day.slice(5)) + "</text>";
    });
    return '<svg viewBox="0 0 ' + W + " " + H + '" width="100%" role="img" aria-label="Bars by day">' + g + "</svg>" +
      '<div class="legend">' + keys.map(([, c, l]) => '<span><i style="background:' + c + '"></i>' + esc(l) + "</span>").join("") + "</div>";
  }
  return { $, esc, api, boot, num, secs, toast, chart };
})();
