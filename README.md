# Kiosque Famille pour Home Assistant

Intégration non officielle pour le portail « Kiosque Famille » (Technocarte) des écoles et services périscolaires. Elle lit les réservations d'un compte famille et les affiche dans Home Assistant.

Elle est **en lecture seule** : elle ne modifie jamais une réservation.

## Ce qu'elle expose

Pour chaque enfant choisi lors de la configuration :

- **Un calendrier « Centre de loisirs »** : un événement journée entière par jour réservé (mercredis, vacances d'hiver, vacances de Noël).
- **Des capteurs** :
  - jours de centre ce mois-ci ;
  - prochain jour de centre ;
  - centre aujourd'hui (oui / non) ;
  - jours de cantine ce mois-ci.
- **Un capteur de connexion** au portail (`ok` ou `erreur`, avec le motif de la dernière erreur).

## Installation

### Via HACS

1. Dans HACS, ouvrir **Intégrations** → menu ⋮ → **Dépôts personnalisés**.
2. Ajouter l'adresse du dépôt, catégorie **Intégration**.
3. Installer **Kiosque Famille**, puis redémarrer Home Assistant.
4. **Paramètres → Appareils et services → Ajouter une intégration → Kiosque Famille.**

### Manuellement

Copier le dossier `custom_components/kiosque_famille/` dans le dossier `custom_components/` de Home Assistant, puis redémarrer.

## Configuration

1. Adresse du portail (par défaut : `https://pierrelaye.kiosquefamille.fr/kiosque`).
2. Identifiant de connexion et mot de passe du portail.
3. Choix des enfants dans la liste proposée par le portail.

Les identifiants sont stockés dans la configuration de Home Assistant. Ils ne sont pas écrits dans les journaux ni dans les données exposées.

## Fonctionnement

- Interrogation **une fois par nuit** (3 h 15, heure locale). Il n'y a pas d'interrogation en continu.
- Chaque passage ouvre une session, lit le mois courant et le mois suivant, puis ferme la session. Le portail n'accepte qu'**une session par compte** : si tu te connectes au site pendant la lecture, la lecture échoue et sera réessayée la nuit suivante.
- Si le portail est injoignable, les **dernières valeurs connues** restent affichées et conservées au redémarrage de Home Assistant.
- Les jours passés ne sont jamais supprimés du calendrier : ils servent d'historique.
- Un jour futur annulé n'est retiré que si la lecture a réussi.

## Limites connues

- Les prestations des vacances de Noël (7103 / 7105) ne sont pas encore nommées : elles apparaissent sous la forme « prestation 7103 ».
- Les jours de cantine alimentent les capteurs, pas encore un calendrier.
- Le portail peut changer sa structure à tout moment. Si l'intégration ne lit plus rien, le capteur de connexion le signale.
- Les périodes de réservation sont lues telles que le portail les affiche ; un jour non affiché n'est pas forcément annulé.

## Avertissement

Ce projet n'est pas affilié à Technocarte ni à la commune. Il utilise le portail tel qu'il est proposé aux familles. Vérifie que son utilisation est conforme aux conditions d'usage du portail de ton établissement.

## Licence

MIT, voir [LICENSE](LICENSE).

## Exemple de configuration

```json
{"activites": [{"motif": "ALSH PRINTEMPS", "type": "hiver", "titre": "ALSH printemps"}, {"motif": "PERISCOLAIRE", "type": "ignorer"}], "prestations": {"7103": "journée", "7105": "demi-journée"}}



Les parents sont identifiés comme des enfants, pour les exclure : 
{
  "exclure": ["NOM DU PARENT"],
  "enfants": [],
  "activites": [],
  "prestations": {}
}
```
