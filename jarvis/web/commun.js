// Jarvis — outils communs des fenêtres en verre : appel au serveur local, bulles « ? », petit message.
"use strict";
const JETON = document.querySelector('meta[name="jeton"]').content;
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];

async function api(nom, corps = {}) {
  const r = await fetch("/api/" + nom, {
    method: "POST", headers: { "Content-Type": "application/json", "X-Jarvis": JETON }, body: JSON.stringify(corps),
  });
  if (!r.ok) throw new Error("Jarvis ne répond pas (" + r.status + ")");
  return r.json();
}

// suit une tâche longue : appelle maj(état) à chaque étape, renvoie l'état final
async function suivre(id, maj) {
  for (;;) {
    const s = await api("job", { id });
    maj(s);
    if (s.done) return s;
    await new Promise(r => setTimeout(r, 350));
  }
}

let _toastT = 0;
function toast(texte, err = false, ms = 3800) {
  const t = $("#toast");
  if (!t) return;
  t.textContent = texte;
  t.classList.toggle("err", !!err);
  t.classList.add("vue");
  clearTimeout(_toastT);
  _toastT = setTimeout(() => t.classList.remove("vue"), ms);
}

// bulles d'aide : « ? » au survol, au clic ou au clavier
function aideDe(titre, aide) {
  const t = titre.toUpperCase();
  for (const k of Object.keys(aide)) if (t.startsWith(k)) return aide[k];
  return null;
}

function bulles(aide) {
  const b = $("#bulle");
  $$("[data-label]").forEach(el => {
    const titre = el.dataset.label;
    el.textContent = titre;
    const tip = aideDe(titre, aide);
    if (!tip) return;
    const q = document.createElement("button");
    q.className = "q"; q.type = "button"; q.textContent = "?"; q.setAttribute("aria-label", "Aide : " + tip);
    const montre = () => {
      b.textContent = tip;
      const r = q.getBoundingClientRect();
      b.style.left = Math.min(r.left, innerWidth - 360) + "px";
      b.classList.add("vue");
      const h = b.offsetHeight;
      b.style.top = (r.bottom + h + 16 > innerHeight ? r.top - h - 10 : r.bottom + 8) + "px";
    };
    const cache = () => b.classList.remove("vue");
    q.addEventListener("mouseenter", montre); q.addEventListener("focus", montre);
    q.addEventListener("mouseleave", cache); q.addEventListener("blur", cache);
    q.addEventListener("click", e => { e.preventDefault(); b.classList.contains("vue") ? cache() : montre(); });
    el.appendChild(q);
  });
}

function calme(on) { document.body.classList.toggle("calme", !!on); }
