// Jarvis — guides pas à pas des 3 cerveaux (Groq, Gemini, Ollama), communs au premier lancement et aux Réglages.
// cerveau(zone, { cle(id) -> valeur actuelle, change(id, valeur, ok) }) ; renvoie { pret() } : au moins un cerveau prêt.
"use strict";

function cerveau(zone, opts = {}) {
  const etat = { ok: { groq: false, gemini: false, ollama: false }, guides: [], choix: "groq" };
  zone.classList.add("cerveau");
  zone.innerHTML = `
    <div class="cv-choix" role="tablist"></div>
    <div class="cv-guide">
      <p class="cv-why"></p>
      <ol class="cv-pas"></ol>
      <div class="ligne cv-boutons"></div>
      <div class="ligne cv-cle"><div class="mdp"><input class="champ" type="password" autocomplete="off" spellcheck="false"></div>
        <button class="btn" data-x="verifier">Vérifier</button></div>
      <div class="cv-barre cache"><i></i></div>
      <p class="st" role="status"></p>
    </div>`;
  const $z = s => zone.querySelector(s);
  const champ = $z(".cv-cle input"), st = $z(".st"), barre = $z(".cv-barre");

  function statut(texte, ton = "") { st.className = "st " + ton; st.textContent = texte; }

  function onglets() {
    const c = $z(".cv-choix");
    c.innerHTML = "";
    for (const g of etat.guides) {
      const b = document.createElement("button");
      b.type = "button"; b.setAttribute("role", "tab");
      b.className = "chip" + (g.id === etat.choix ? " on" : "");
      b.setAttribute("aria-selected", g.id === etat.choix);
      b.innerHTML = `<b></b> <small></small>`;
      b.querySelector("b").textContent = (etat.ok[g.id] ? "✓ " : "") + g.name;
      b.querySelector("small").textContent = g.badge;
      b.addEventListener("click", () => { etat.choix = g.id; montre(); });
      c.appendChild(b);
    }
  }

  function bouton(texte, cls, fn) {
    const b = document.createElement("button");
    b.type = "button"; b.className = "btn " + cls; b.textContent = texte;
    b.addEventListener("click", fn);
    $z(".cv-boutons").appendChild(b);
    return b;
  }

  function montre() {
    const g = etat.guides.find(x => x.id === etat.choix);
    onglets();
    $z(".cv-why").textContent = g.why;
    const ol = $z(".cv-pas"); ol.innerHTML = "";
    for (const p of g.steps) { const li = document.createElement("li"); li.textContent = p; ol.appendChild(li); }
    $z(".cv-boutons").innerHTML = "";
    barre.classList.add("cache");
    statut(etat.ok[g.id] ? (g.id === "ollama" ? "✓ Ollama est prêt." : "✓ Clé déjà enregistrée.") : "", "ok");
    if (g.id === "ollama") {
      $z(".cv-cle").classList.add("cache");
      bouton("Vérifier", "", verifierOllama);
      bouton("Télécharger Ollama", "o", () => api("reglages/open", { what: "ollama" }));
      etat.btnModele = bouton(`Installer le modèle (${etat.model}, ${etat.size})`, "p", installer);
    } else {
      $z(".cv-cle").classList.remove("cache");
      bouton("Ouvrir le site", "o", () => api("reglages/open", { what: g.id }));
      champ.value = (opts.cle && opts.cle(g.id)) || "";
      champ.placeholder = etat.ok[g.id] && !champ.value ? "Clé déjà enregistrée" : g.prefix + "…";
    }
  }

  async function tache(route, corps, occupe, maj) {
    statut(occupe, "busy");
    zone.querySelectorAll("button").forEach(b => b.disabled = true);
    try {
      const { job } = await api(route, corps);
      return await suivre(job, s => { if (!s.done && s.msg) { st.textContent = s.msg; maj && maj(s.msg); } });
    } catch (e) {
      return { ok: false, msg: String(e.message || e) };
    } finally {
      zone.querySelectorAll("button").forEach(b => b.disabled = false);
    }
  }

  async function verifierCle() {
    const id = etat.choix, cle = champ.value.trim();
    if (!cle && etat.ok[id]) return statut("✓ Clé déjà enregistrée.", "ok");
    const fin = await tache("cerveau/check", { id, key: cle }, "Vérification…");
    const joignable = !fin.data || fin.data.reachable !== false;
    etat.ok[id] = fin.ok || (!joignable && !!cle);
    statut(joignable ? fin.msg : fin.msg + " Vous pouvez continuer, elle sera vérifiée plus tard.",
      fin.ok ? "ok" : (joignable ? "err" : "or"));
    if (!fin.ok && joignable) { champ.classList.add("secoue"); setTimeout(() => champ.classList.remove("secoue"), 500); }
    opts.change && opts.change(id, cle, etat.ok[id]);
    onglets();
  }

  async function verifierOllama() {
    const fin = await tache("cerveau/ollama", { action: "status" }, "Je regarde si Ollama est là…");
    etat.ok.ollama = !!fin.ok;
    statut(fin.msg, fin.ok ? "ok" : (fin.data && fin.data.running ? "or" : "err"));
    opts.change && opts.change("ollama", "", etat.ok.ollama);
    onglets();
  }

  async function installer() {
    barre.classList.remove("cache");
    const i = barre.querySelector("i"); i.style.width = "0%";
    const fin = await tache("cerveau/ollama", { action: "pull", model: etat.model }, "Préparation…", m => {
      const p = /(\d+) %/.exec(m); if (p) i.style.width = p[1] + "%";
    });
    if (fin.ok) i.style.width = "100%"; else barre.classList.add("cache");
    etat.ok.ollama = !!fin.ok;
    statut(fin.msg, fin.ok ? "ok" : "err");
    opts.change && opts.change("ollama", "", etat.ok.ollama);
    onglets();
  }

  $z('[data-x="verifier"]').addEventListener("click", verifierCle);
  champ.addEventListener("input", () => {
    etat.ok[etat.choix] = false; statut("");
    opts.change && opts.change(etat.choix, champ.value.trim(), false);
  });
  champ.addEventListener("keydown", e => { if (e.key === "Enter") { e.preventDefault(); e.stopPropagation(); verifierCle(); } });

  const pret = api("cerveau/guides").then(r => {
    Object.assign(etat, { guides: r.guides, model: r.model, size: r.size });
    for (const k of Object.keys(etat.ok)) etat.ok[k] = !!r.set[k];
    etat.choix = r.set.groq || (!r.set.gemini && !r.set.ollama) ? "groq" : r.set.gemini ? "gemini" : "ollama";
    montre();
  });
  return {
    charge: pret,
    pret: () => Object.values(etat.ok).some(Boolean),
    ok: etat.ok,
    valeur: () => champ.value.trim(),
    choix: () => etat.choix,
    verifier: () => etat.choix === "ollama" ? verifierOllama() : verifierCle(),
  };
}
