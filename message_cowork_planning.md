# Message pour le Cowork (Planning partagé)

Salut ! J'ai un assistant vocal sur PC (« Jarvis ») qui lit déjà la page publique « Mes devoirs » de Nico.
Je voudrais que Jarvis puisse aussi, **pour Nico uniquement** :

1. **Voir ses créneaux de cours libres** de la semaine (et la suivante).
2. **Réserver un créneau** quand il dit « marque mon cours pour samedi 12h » — et si c'est pris, savoir que c'est pris.
3. **Lire le contenu de ses onglets** (chapitres, notions, fiches) pour l'interroger en révision.

Il faudrait donc, côté Planning partagé :

- **Une clé personnelle pour Nico** (un long texte secret), qui donne SEULEMENT le droit de :
  lire ses créneaux libres, réserver / annuler un de ses créneaux, lire ses onglets.
  Pas d'accès aux autres élèves, ni aux réglages. Révocable (je peux la changer si elle fuit).
  La clé est envoyée dans l'en-tête `Authorization: Bearer <clé>`.
- **3 adresses (API JSON)** :
  - `GET /api/nico/creneaux?du=2026-12-19&au=2026-12-26`
    → `[{"debut": "2026-12-19T12:00:00+01:00", "fin": "2026-12-19T13:00:00+01:00", "libre": true}, …]`
  - `POST /api/nico/reservations` avec `{"debut": "2026-12-19T12:00:00+01:00"}`
    → `201` + la réservation, ou `409` `{"erreur": "pris", "proches": [créneaux libres les plus proches]}`
    (+ `DELETE /api/nico/reservations/<id>` pour annuler, si possible)
  - `GET /api/nico/onglets`
    → `[{"titre": "Chapitre 3 — Fonctions", "contenu": "texte du cours…", "maj": "2026-12-10"}, …]`
- Les heures en heure de Paris avec le fuseau (`+01:00`), et la durée d'un cours si elle est fixe.

Si c'est plus simple, une seule adresse « tout l'onglet de Nico en JSON » + une adresse « réserver » suffit.

Côté Jarvis : la clé sera collée dans ses Réglages, **chiffrée sur son PC** (jamais dans le code ni sur GitHub),
et Jarvis demandera toujours confirmation avant de réserver.

Merci !
