// Jarvis — premier lancement guidé (5 étapes + récapitulatif).
"use strict";
let etat = null, n = 0, cleOk = false, horsLigne = false, enCours = false;
const fait = { name: false, mic: false, wake: false, voiceid: false };
const DERNIERE = 5;

function valeurs() {
  return {
    user_name: $("#nom").value.trim(), groq_api_key: $("#cle").value.trim(),
    input_device: $("#micro").value === "" ? null : Number($("#micro").value),
    wake_word: $("#mot").value.trim() || "Hey Jarvis", voice: $("#voix").value,
  };
}

function statut(el, texte, ton = "") { el.className = "st " + ton; el.textContent = texte; }

function points() {
  const p = $("#points");
  p.innerHTML = "";
  for (let i = 0; i <= DERNIERE; i++) {
    const d = document.createElement("i");
    if (i < n) d.className = "fait"; else if (i === n) d.className = "on";
    p.appendChild(d);
  }
}

function montre(nouveau) {
  const avant = n;
  n = nouveau;
  $$(".etape").forEach(s => {
    const k = Number(s.dataset.n);
    s.classList.toggle("vue", k === n);
    s.classList.toggle("avant", k < n);
  });
  points();
  $("#retour").disabled = n === 0;
  $("#passer").classList.toggle("cache", ![2, 3, 4].includes(n));
  $("#suivant").textContent = n === DERNIERE ? "Terminer" : "Suivant";
  if (n === DERNIERE) bilan();
  const champ = { 0: "#nom", 1: "#cle", 3: "#mot" }[n];
  if (champ && avant !== n) setTimeout(() => $(champ).focus(), 380);
}

async function verifierCle(puisSuivant) {
  const st = $("#cle_st"), cle = $("#cle").value;
  if (!cle.trim() && etat.values.key_set) { cleOk = true; if (puisSuivant) montre(n + 1); return; }
  statut(st, "Vérification…", "busy");
  $("#verifier").disabled = true;
  try {
    const { job } = await api("bienvenue/key", { key: cle });
    const fin = await suivre(job, () => {});
    const joignable = !fin.data || fin.data.reachable !== false;
    cleOk = fin.ok;
    if (!joignable && cle.trim()) horsLigne = true;
    statut(st, joignable ? fin.msg : fin.msg + " Vous pouvez continuer, elle sera vérifiée plus tard.",
      fin.ok ? "ok" : (joignable ? "err" : "or"));
    if (!fin.ok && joignable) $("#cle").classList.add("secoue"), setTimeout(() => $("#cle").classList.remove("secoue"), 500);
    if (puisSuivant && (cleOk || horsLigne) && n === 1) montre(2);
  } catch (e) {
    statut(st, String(e.message || e), "err");
  } finally {
    $("#verifier").disabled = false;
  }
}

async function suivant() {
  if (enCours) return;
  if (n === 0) fait.name = !!$("#nom").value.trim();
  if (n === 1 && !cleOk && !horsLigne) return verifierCle(true);
  if (n === DERNIERE) return terminer();
  montre(n + 1);
}

async function terminer() {
  $("#suivant").disabled = true;
  try {
    const r = await api("bienvenue/finish", { values: valeurs(), done: fait });
    if (!r.ok) { toast(r.msg || "Impossible d'enregistrer.", true); montre(1); $("#suivant").disabled = false; return; }
    $("#suivant").textContent = "À tout de suite ✓";
    $("#suivant").classList.add("ok");
  } catch (e) {
    toast(String(e.message || e), true);
    $("#suivant").disabled = false;
  }
}

// ---- micro : barres qui suivent la voix ----
const NB = 26;
let lisse = 0, pic = 0;
async function niveau() {
  try {
    const { level } = await api("reglages/level");
    const mauvais = level < 0;
    lisse = mauvais ? 0 : lisse * .6 + level * .4;
    const lv = Math.min(1, lisse * 2.4);
    $("#orbe").style.setProperty("--lv", lv.toFixed(3));
    if (n === 2) {
      pic = Math.max(pic, level);
      $$("#niveau i").forEach((b, i) => {
        const f = Math.abs(Math.sin(i * 1.7 + performance.now() / 260)) * .6 + .4;
        b.style.transform = `scaleY(${Math.max(.1, Math.min(1, lv * f * 1.4))})`;
      });
      const bien = pic > .08;
      $("#niveau").classList.toggle("ok", bien);
      if (mauvais) statut($("#micro_st"), "✗ Ce micro ne marche pas : choisissez-en un autre dans la liste.", "err");
      else if (bien) { fait.mic = true; statut($("#micro_st"), "✓ Je vous entends bien.", "ok"); }
    }
  } catch (e) { /* fenêtre en train de se fermer */ }
  setTimeout(niveau, 90);
}

// ---- boutons qui lancent une tâche ----
async function tache(btn, st, route, corps, occupe) {
  if (enCours) return null;
  enCours = true;
  btn.disabled = true;
  statut(st, occupe, "busy");
  try {
    const { job, error } = await api(route, corps);
    if (error) throw new Error(error);
    const fin = await suivre(job, s => { if (!s.done && s.msg) st.textContent = s.msg; });
    statut(st, fin.msg, fin.ok ? "ok" : (route === "bienvenue/wake" && !fin.msg.startsWith("✗") ? "or" : "err"));
    return fin;
  } catch (e) {
    statut(st, String(e.message || e), "err");
    return null;
  } finally {
    btn.disabled = false;
    enCours = false;
  }
}

function bilan() {
  const v = valeurs(), mot = v.wake_word;
  $("#pret").textContent = `C'est prêt, ${v.user_name || "Monsieur"} !`;
  const lignes = [
    [cleOk || horsLigne || etat.values.key_set, "Clé gratuite enregistrée"],
    [fait.mic, "Micro vérifié"],
    [fait.wake, `Mot de réveil : « ${mot} »` + (fait.wake ? "" : " (pas essayé)")],
    [fait.voiceid, fait.voiceid ? "Voix apprise" : "Voix pas apprise (facultatif)"],
  ];
  $("#bilan").innerHTML = "";
  for (const [ok, t] of lignes) {
    const d = document.createElement("div");
    if (ok) d.className = "ok";
    const s = document.createElement("span"); s.textContent = ok ? "✓" : "○";
    const p = document.createElement("p"); p.textContent = t;
    d.append(s, p);
    $("#bilan").appendChild(d);
  }
  $("#exemples").innerHTML = "";
  for (const e of etat.exemples) {
    const p = document.createElement("p"); p.textContent = e.replace("Hey Jarvis", mot);
    $("#exemples").appendChild(p);
  }
}

function puces() {
  const zone = $("#mots");
  zone.innerHTML = "";
  for (const m of etat.wakes) {
    const c = document.createElement("button");
    c.type = "button"; c.className = "chip" + ($("#mot").value === m ? " on" : ""); c.textContent = m;
    c.addEventListener("click", () => { $("#mot").value = m; puces(); });
    zone.appendChild(c);
  }
}

(async () => {
  etat = await api("bienvenue/state");
  if (etat.error) throw new Error(etat.error);
  const v = etat.values;
  $("#nom").value = v.user_name || "";
  cleOk = !!v.key_set;
  if (v.key_set) { $("#cle").placeholder = "Clé déjà enregistrée"; statut($("#cle_st"), "✓ Clé déjà enregistrée.", "ok"); }
  const mic = $("#micro");
  mic.appendChild(new Option("Micro par défaut de Windows", ""));
  for (const m of etat.mics) mic.appendChild(new Option(m.n, String(m.i)));
  mic.value = v.input_device == null ? "" : String(v.input_device);
  for (const x of etat.voices) $("#voix").appendChild(new Option(x.n, x.v));
  $("#voix").value = v.voice;
  $("#mot").value = v.wake_word;
  puces();
  const nb = $("#niveau"); for (let i = 0; i < NB; i++) nb.appendChild(document.createElement("i"));
  montre(0);
  niveau();
})().catch(e => toast(String(e.message || e), true));

$("#suivant").addEventListener("click", suivant);
$("#retour").addEventListener("click", () => n > 0 && montre(n - 1));
$("#passer").addEventListener("click", () => montre(n + 1));
$("#obtenir").addEventListener("click", () => api("reglages/open", { what: "groq" }));
$("#verifier").addEventListener("click", () => verifierCle(false));
$("#cle").addEventListener("input", () => { cleOk = false; horsLigne = false; statut($("#cle_st"), ""); });
$("#mot").addEventListener("input", puces);
$("#micro").addEventListener("change", () => { pic = 0; fait.mic = false; api("reglages/mic", { input_device: valeurs().input_device }); });
$("#essayer").addEventListener("click", async () => {
  const fin = await tache($("#essayer"), $("#mot_st"), "bienvenue/wake", valeurs(), "Préparation…");
  if (fin && fin.ok) fait.wake = true;
});
$("#ecouter").addEventListener("click", () =>
  tache($("#ecouter"), $("#voix_st"), "reglages/action", { name: "test_voice", values: valeurs() }, "Lecture…"));
$("#apprendre").addEventListener("click", async () => {
  const fin = await tache($("#apprendre"), $("#voix_st"), "reglages/action", { name: "learn_voice", values: valeurs() }, "Préparation…");
  if (fin && fin.ok) fait.voiceid = true;
});
document.addEventListener("keydown", e => {
  if (e.key === "Enter" && e.target.tagName !== "BUTTON" && e.target.tagName !== "SELECT") { e.preventDefault(); suivant(); }
});
