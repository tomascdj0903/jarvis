// Jarvis — fenêtre Réglages en verre. Toute la logique (tests, enregistrement) tourne dans Jarvis ; ici, l'affichage.
"use strict";
let ETAT = null;
let enCours = false;
// mode cadeau (Réglages › PC › « Préparer un cadeau ») : même page, mais tout va dans le brouillon du cadeau
const CADEAU = new URLSearchParams(location.search).get("cadeau") === "1";
let INITIAL = "";

const SENS = ["", "très peu sensible", "peu sensible", "peu sensible", "un peu moins", "normale", "normale",
  "un peu plus", "sensible", "très sensible", "au maximum"];

function valeurs() {
  const v = {};
  $$("[data-k]").forEach(el => {
    const k = el.dataset.k;
    if (el.classList.contains("tg")) v[k] = el.getAttribute("aria-pressed") === "true";
    else if (el.type === "range") v[k] = +el.value;
    else v[k] = el.value;
  });
  v.input_device = $("#f-micro").value === "" ? null : +$("#f-micro").value;
  v.message = $("#f-souci").value;
  return v;
}

function remplirListe(sel, paires, val) {
  sel.innerHTML = "";
  for (const [code, nom] of paires) {
    const o = document.createElement("option");
    o.value = code; o.textContent = nom;
    if (String(code) === String(val)) o.selected = true;
    sel.appendChild(o);
  }
}

function puces() {
  const zone = $("#puces"), champ = $("#f-reveil");
  zone.innerHTML = "";
  for (const nom of ETAT.wakes) {
    const b = document.createElement("button");
    b.className = "chip"; b.type = "button"; b.textContent = nom;
    b.addEventListener("click", () => { champ.value = nom; marquePuces(); etatOrbe(); });
    zone.appendChild(b);
  }
  marquePuces();
}
function marquePuces() {
  const v = $("#f-reveil").value.trim().toLowerCase();
  $$(".chip", $("#puces")).forEach(b => b.classList.toggle("on", b.textContent.toLowerCase() === v));
}

function curseurSens() {
  const r = $("#f-sens");
  r.style.setProperty("--p", ((r.value - 1) / 9 * 100) + "%");
  $("#sens-txt").textContent = SENS[r.value] || "";
}

function etatOrbe(texte) {
  const nom = ($("#f-reveil").value.trim() || "Hey Jarvis");
  $("#etat1").textContent = texte || "Dis « " + nom + " »";
}

// ---- onglets avec curseur qui glisse ----
function onglet(p, focus) {
  $$(".onglet").forEach(o => o.setAttribute("aria-selected", o.dataset.p === p ? "true" : "false"));
  $$(".page").forEach(s => s.classList.toggle("vue", s.id === "p-" + p));
  const o = $(`.onglet[data-p="${p}"]`), c = $("#curseur");
  c.style.left = o.offsetLeft + "px"; c.style.width = o.offsetWidth + "px";
  $("#defile").scrollTop = 0;
  if (focus) o.focus();
  if (p === "pc" && !$("#diag").dataset.fait) verifier();
}

// ---- boutons « Tester », « Apprendre ma voix »… ----
async function action(btn) {
  const nom = btn.dataset.act, st = $("#st-" + btn.dataset.st);
  btn.disabled = true;
  st.className = "st busy"; st.textContent = btn.dataset.busy || "En cours…";
  if (nom === "learn_voice" || nom === "test_mic") $("#orbe").classList.add("ecoute");
  try {
    const { job, error } = await api("reglages/action", { name: nom, values: valeurs() });
    if (error) throw new Error(error);
    const fin = await suivre(job, s => { if (!s.done && s.msg) st.textContent = s.msg; });
    st.className = "st " + (fin.ok ? "ok" : "err");
    st.textContent = fin.msg;
    if (fin.data && fin.data.code) { $("#code").textContent = fin.data.code; st.className = "st or"; attendreDiscord(); }
    if (nom === "unlink_discord") $("#code").textContent = "";
    if (nom === "send_journal" && fin.ok) $("#f-souci").value = "";
  } catch (e) {
    st.className = "st err"; st.textContent = String(e.message || e);
  } finally {
    btn.disabled = false;
    $("#orbe").classList.remove("ecoute");
  }
}

let _discordT = 0;
function attendreDiscord(n = 0) {
  clearTimeout(_discordT);
  _discordT = setTimeout(async () => {
    try {
      const d = await api("reglages/discord", { token: $('[data-k="discord_token"]').value });
      if (d.paired) {
        $("#code").textContent = "";
        const st = $("#st-discord"); st.className = "st ok"; st.textContent = d.msg;
        toast("Téléphone relié ✓");
        return;
      }
    } catch (e) { /* Jarvis occupé : on réessaie */ }
    if (n < 600) attendreDiscord(n + 1);
  }, 1000);
}

async function verifier() {
  const d = $("#diag");
  d.dataset.fait = "1";
  d.innerHTML = '<p class="st busy">Vérification en cours…</p>';
  try {
    const { job } = await api("reglages/action", { name: "checks", values: {} });
    const fin = await suivre(job, () => {});
    d.innerHTML = "";
    ((fin.data && fin.data.items) || []).forEach((it, i) => {
      const el = document.createElement("div");
      el.className = "el"; el.style.animationDelay = (i * 60) + "ms";
      el.innerHTML = `<span class="ic ${it.ok ? "ok" : "non"}">${it.ok ? "✓" : "!"}</span><span></span>`;
      el.children[1].textContent = it.text;
      if (it.action) {
        const b = document.createElement("button");
        b.className = "btn"; b.textContent = it.action;
        b.addEventListener("click", () => api("reglages/open", { what: "check:" + it.i }));
        el.appendChild(b);
      }
      d.appendChild(el);
    });
  } catch (e) {
    d.innerHTML = ""; const p = document.createElement("p"); p.className = "st err"; p.textContent = String(e.message || e); d.appendChild(p);
  }
}

// ---- niveau du micro : barres + orbe ----
const NB = 22;
let lisse = 0;
async function niveau() {
  try {
    const { level } = await api("reglages/level");
    const bad = level < 0;
    lisse = bad ? 0 : lisse * .6 + level * .4;
    const lv = Math.min(1, lisse * 2.4);
    $("#orbe").style.setProperty("--lv", lv.toFixed(3));
    $$("#niveau i").forEach((b, i) => {
      const f = Math.abs(Math.sin(i * 1.7 + performance.now() / 260)) * .6 + .4;
      b.style.transform = `scaleY(${Math.max(.12, Math.min(1, lv * f * 1.4))})`;
    });
    $("#etat2").textContent = bad ? "Micro inutilisable : choisissez-en un autre." :
      (lv > .12 ? "Ça capte bien." : "Parle : l'orbe réagit à ton micro.");
  } catch (e) { /* fenêtre en train de se fermer */ }
  setTimeout(niveau, 90);
}

// seulement ce qui a changé ICI : un réglage modifié entre-temps par Jarvis (entraînement à la voix, « annonce mes
// notifications »…) n'est pas remis à son ancienne valeur par la page ouverte avant
function changes() {
  const v = valeurs(), avant = INITIAL ? JSON.parse(INITIAL) : {};
  for (const k of Object.keys(v)) if (k in avant && JSON.stringify(v[k]) === JSON.stringify(avant[k])) delete v[k];
  return v;
}

async function enregistrer() {
  if (enCours) return;
  if (CADEAU) return brouillon();
  const b = $("#enregistrer"), st = $("#st-save");
  enCours = true; b.disabled = true; st.className = "st busy"; st.textContent = "Enregistrement…";
  try {
    const r = await api("reglages/save", { values: changes() });
    if (!r.ok) {
      st.className = "st err"; st.textContent = r.msg;
      onglet("ia"); $("#f-groq").focus();
      b.classList.add("secoue"); setTimeout(() => b.classList.remove("secoue"), 450);
      enCours = false; b.disabled = false;
      return;
    }
    st.textContent = ""; st.className = "st";
    b.classList.remove("p"); b.classList.add("ok"); b.textContent = "Enregistré ✓";
  } catch (e) {
    st.className = "st err"; st.textContent = String(e.message || e); enCours = false; b.disabled = false;
  }
}

async function demarrer() {
  ETAT = await api(CADEAU ? "cadeau/state" : "reglages/state");
  if (ETAT.error) { toast("Réglages déjà fermés.", true); return; }
  const v = ETAT.values;
  $("#version").textContent = "v" + ETAT.version;
  if (ETAT.first_run) { $("#titre").textContent = "Bienvenue"; $("#enregistrer").textContent = "Terminer"; document.title = "J.A.R.V.I.S. — Bienvenue"; }
  $$("select[data-list]").forEach(s => remplirListe(s, ETAT.lists[s.dataset.list], v[s.dataset.k]));
  remplirListe($("#f-micro"), [["", "Micro par défaut de Windows"], ...ETAT.mics], v.input_device == null ? "" : v.input_device);
  $$("[data-k]").forEach(el => {
    const k = el.dataset.k;
    if (el.tagName === "SELECT" || !(k in v)) return;
    if (el.classList.contains("tg")) el.setAttribute("aria-pressed", v[k] ? "true" : "false");
    else el.value = v[k] == null ? "" : v[k];
  });
  calme(v.calm_ui);
  bulles(ETAT.aide);
  puces(); curseurSens(); etatOrbe();
  $("#st-vid").textContent = ETAT.voice_learned ? "✓ Voix apprise : Jarvis n'obéit qu'à vous." :
    "Pas encore apprise : tout le monde peut commander Jarvis. Ou dites « Hey Jarvis, apprends ma voix ».";
  $("#st-vid").className = "st " + (ETAT.voice_learned ? "ok" : "");
  if (ETAT.stt_ready) { $("#st-stt").textContent = "Modèle local installé."; $("#st-stt").className = "st ok"; }
  $("#st-discord").textContent = ETAT.discord.msg;
  $("#st-discord").className = "st " + (ETAT.discord.tone === "ok" ? "ok" : ETAT.discord.tone === "err" ? "err" : "");
  const voulu = new URLSearchParams(location.search).get("onglet");
  if (CADEAU) { modeCadeau(); INITIAL = JSON.stringify(donneesCadeau()); return; }
  essentiel();
  const cerveauOk = v.groq_api_key || v.gemini_api_key || v.openrouter_api_key || ETAT.ollama_ready;
  onglet(voulu && $(`.onglet[data-p="${voulu}"]`) ? voulu : (cerveauOk ? "essentiel" : "ia"));
  niveau();
  INITIAL = JSON.stringify(valeurs());
  $("#c-ouvrir").disabled = !!ETAT.first_run;
  api("cadeau/resume").then(r => { if (r.msg) $("#st-cadeau-pc").textContent = r.msg; }).catch(() => {});
}

// ---- branchements ----
const nb = $("#niveau"); for (let i = 0; i < NB; i++) nb.appendChild(document.createElement("i"));
$$(".onglet").forEach(o => o.addEventListener("click", () => onglet(o.dataset.p)));
$("#onglets").addEventListener("keydown", e => {
  const l = $$(".onglet").filter(o => o.offsetParent !== null), i = l.findIndex(o => o.getAttribute("aria-selected") === "true");
  if (e.key === "ArrowRight") onglet(l[(i + 1) % l.length].dataset.p, true);
  if (e.key === "ArrowLeft") onglet(l[(i - 1 + l.length) % l.length].dataset.p, true);
});
$$(".tg").forEach(t => t.addEventListener("click", e => {
  e.stopPropagation();
  const on = t.getAttribute("aria-pressed") !== "true";
  t.setAttribute("aria-pressed", on ? "true" : "false");
  if (t.dataset.k === "calm_ui") calme(on);
}));
$$(".inter").forEach(r => r.addEventListener("click", () => { const t = $(".tg", r); if (t) t.click(); }));
$$("[data-act]").forEach(b => b.addEventListener("click", () => action(b)));
$$("[data-outil]").forEach(b => b.addEventListener("click", async () => {
  if (b.dataset.outil === "update") toast("Recherche d'une mise à jour…");  // la réponse arrive ici même
  try {
    const r = await api("reglages/outil", { what: b.dataset.outil });
    if (r.msg) toast(r.msg, !!r.error);
  } catch (e) { toast(String(e.message || e), true); }
}));
$$("[data-open]").forEach(b => b.addEventListener("click", e => { e.preventDefault(); api("reglages/open", { what: b.dataset.open }); }));
$$(".mdp").forEach(m => {
  const i = $("input", m), o = document.createElement("button");
  o.type = "button"; o.className = "oeil"; o.setAttribute("aria-label", "Afficher ou masquer");
  o.innerHTML = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/></svg>';
  o.addEventListener("click", () => { i.type = i.type === "password" ? "text" : "password"; });
  m.appendChild(o);
});
$("#f-reveil").addEventListener("input", () => { marquePuces(); etatOrbe(); });
$("#f-sens").addEventListener("input", curseurSens);
$("#f-micro").addEventListener("change", () => api("reglages/mic", { input_device: $("#f-micro").value === "" ? null : +$("#f-micro").value }));
$("#enregistrer").addEventListener("click", enregistrer);
$("#annuler").addEventListener("click", async () => {
  if (!CADEAU) return api("reglages/cancel");
  clearTimeout(_autoT);
  if (JSON.stringify(donneesCadeau()) !== INITIAL) await api("cadeau/sauver", donneesCadeau());  // rien n'est perdu
  await api("cadeau/quitter");
  allerA(false);
});
$("#reverif").addEventListener("click", verifier);
// ---- mode cadeau : les Réglages servent à préparer le Jarvis d'un proche, sans toucher à ceux de ce PC ----
function allerA(cadeau) {
  const u = new URL(location.href);
  u.searchParams.delete("onglet");
  if (cadeau) u.searchParams.set("cadeau", "1"); else u.searchParams.delete("cadeau");
  location.href = u.toString();
}
$("#c-ouvrir").addEventListener("click", () => {
  if (JSON.stringify(valeurs()) !== INITIAL) {  // ne jamais perdre ce que l'on vient de changer chez soi
    toast("Enregistre d'abord tes changements (ou « Annuler »), puis rouvre les Réglages pour préparer le cadeau.", true, 6000);
    return;
  }
  allerA(true);
});
function modeCadeau() {
  document.body.classList.add("cadeau");
  $("#bandeau-cadeau").hidden = false;
  $("#titre").textContent = "Mode cadeau";
  document.title = "J.A.R.V.I.S. — Mode cadeau";
  $("#enregistrer").textContent = "Enregistrer le brouillon";
  $("#annuler").textContent = "Quitter le mode cadeau";
  $("#etat1").textContent = "Mode cadeau";
  $("#etat2").textContent = "Rien ici ne change ton Jarvis.";
  $("#c-msg").value = ETAT.gift.message || "";
  $("#c-de").value = ETAT.gift.de || "";
  const nom = () => { $("#bc-nom").textContent = $("#f-nom").value.trim() || "ton proche"; };
  $("#f-nom").placeholder = "Son prénom (obligatoire)";
  $("#f-nom").addEventListener("input", nom); nom();
  $("#st-cadeau").textContent = ETAT.gift.saved ? "Brouillon repris." : "Réglages conseillés : seuls les importants sont activés.";
  onglet("general");
}
function donneesCadeau() {
  return { values: valeurs(), message: $("#c-msg").value, de: $("#c-de").value };
}
async function brouillon() {
  const b = $("#enregistrer"), st = $("#st-save");
  enCours = true; b.disabled = true;
  try {
    const r = await api("cadeau/sauver", donneesCadeau());
    st.className = "st " + (r.ok ? "ok" : "err"); st.textContent = r.msg;
    if (r.ok) INITIAL = JSON.stringify(donneesCadeau());
  } catch (e) { st.className = "st err"; st.textContent = String(e.message || e); }
  finally { enCours = false; b.disabled = false; }
}
async function creerCadeau() {
  const b = $("#c-creer"), st = $("#st-cadeau");
  b.disabled = true; st.className = "st busy"; st.textContent = "Préparation…";
  try {
    const r = await api("cadeau/preparer", { ...donneesCadeau(), code: $("#c-code").getAttribute("aria-pressed") === "true" });
    if (!r.job) {
      st.className = "st err"; st.textContent = r.msg;
      if (/prénom/.test(r.msg)) { onglet("general"); $("#f-nom").focus(); }
      else if (/clé/i.test(r.msg)) { onglet("ia"); $("#f-groq").focus(); }
      return;
    }
    INITIAL = JSON.stringify(donneesCadeau());
    const fin = await suivre(r.job, s => { if (!s.done && s.msg) st.textContent = s.msg; });
    st.className = "st " + (fin.ok ? "ok" : "err"); st.textContent = fin.msg;
    if (fin.ok) toast("Cadeau prêt !");
  } catch (e) { st.className = "st err"; st.textContent = String(e.message || e); }
  finally { b.disabled = false; }
}
$("#c-creer").addEventListener("click", creerCadeau);
// enregistré tout seul à chaque changement (la croix de la fenêtre ne fait rien perdre)
let _autoT = 0;
function autoBrouillon(e) {
  if (!CADEAU || !ETAT || e.target.closest("#c-effacer, #c-creer, #annuler, #enregistrer")) return;
  clearTimeout(_autoT);
  _autoT = setTimeout(() => api("cadeau/sauver", donneesCadeau()).catch(() => {}), 1000);
}
["input", "change", "click"].forEach(t => document.addEventListener(t, autoBrouillon, true));  // capture : les interrupteurs arrêtent le clic
let _effacerT = 0;
$("#c-effacer").addEventListener("click", async () => {
  const b = $("#c-effacer");
  if (!b.dataset.sur) {  // 2 clics : le brouillon contient ses clés
    b.dataset.sur = "1"; b.textContent = "Sûr ? Clique encore";
    clearTimeout(_effacerT);
    _effacerT = setTimeout(() => { delete b.dataset.sur; b.textContent = "Effacer le brouillon"; }, 4000);
    return;
  }
  clearTimeout(_autoT);
  await api("cadeau/effacer");
  location.reload();
});
document.addEventListener("keydown", e => {
  if (e.key === "Enter" && e.ctrlKey) enregistrer();
});
addEventListener("resize", () => {
  const o = $('.onglet[aria-selected="true"]'), c = $("#curseur");
  if (o) { c.style.left = o.offsetLeft + "px"; c.style.width = o.offsetWidth + "px"; }
});
demarrer().catch(e => toast(String(e.message || e), true, 8000));


// guide pas à pas des 3 cerveaux (même composant que le premier lancement) : les clés vérifiées vont dans les champs
let _guideIA = null;
$("#guide-ia").addEventListener("click", () => {
  const zone = $("#cerveau-reglages");
  zone.hidden = !zone.hidden;
  if (_guideIA) return;
  const champs = { groq: "#f-groq", gemini: "#f-gemini" };
  _guideIA = cerveau(zone, {
    cle: id => champs[id] ? $(champs[id]).value : "",
    change: (id, val, ok) => {
      if (!champs[id] || !val) return;
      const f = $(champs[id]);
      f.value = val;
      f.dispatchEvent(new Event("input", { bubbles: true }));
      if (ok) toast("Clé " + (id === "groq" ? "Groq" : "Gemini") + " vérifiée : pensez à « Enregistrer ».");
    },
  });
});


// ---- onglet « Essentiel » : l'état de chaque chose importante + un bouton vers le bon onglet ----
function essentiel() {
  const v = ETAT.values, nomVoix = (ETAT.lists.voice.find(x => x[0] === v.voice) || [0, v.voice])[1];
  const cerveaux = [v.groq_api_key && "Groq", v.gemini_api_key && "Gemini", v.openrouter_api_key && "OpenRouter",
    ETAT.ollama_ready && "Ollama (sur ce PC)"].filter(Boolean);
  const micro = (ETAT.mics.find(m => String(m[0]) === String(v.input_device)) || [0, "Micro par défaut de Windows"])[1];
  const lignes = [
    [cerveaux.length > 0, "Cerveau", cerveaux.join(" + ") || "Aucun : suivez le guide pas à pas", "ia", "Régler"],
    [true, "Mot de réveil", "« " + (v.wake_word || "Hey Jarvis") + " »", "voix", "Changer"],
    [true, "Micro", micro, "voix", "Tester"],
    [true, "Voix de Jarvis", nomVoix, "voix", "Écouter"],
    [ETAT.voice_learned, "N'obéir qu'à moi", ETAT.voice_learned ? "Voix apprise" : "Pas encore apprise (facultatif)", "voix", "Apprendre"],
    [ETAT.discord.tone === "ok", "Téléphone (Discord)", ETAT.discord.msg, "telephone", "Relier"],
    [!!(v.mail_address || v.agenda_url), "Mails et agenda", v.mail_address || v.agenda_url ? "Reliés" : "Pas encore reliés (facultatif)", "services", "Relier"],
  ];
  const z = $("#essentiel"); z.innerHTML = "";
  for (const [ok, titre, detail, page, bouton] of lignes) {
    const d = document.createElement("div"); d.className = "es" + (ok ? " ok" : "");
    const s = document.createElement("span"); s.textContent = ok ? "✓" : "!";
    const t = document.createElement("div"), b = document.createElement("b"), sm = document.createElement("small");
    b.textContent = titre; sm.textContent = detail; t.append(b, sm);
    const btn = document.createElement("button"); btn.type = "button"; btn.className = "btn"; btn.textContent = bouton;
    btn.addEventListener("click", () => onglet(page));
    d.append(s, t, btn); z.appendChild(d);
  }
}
