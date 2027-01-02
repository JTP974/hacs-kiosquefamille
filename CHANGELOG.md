# Changelog

## 0.2.5

- Règle « exclure » dans les correspondances : les personnes dont le libellé correspond (parents) n'apparaissent plus dans la liste des enfants ni dans les alertes.

## 0.2.4

- Le mot de passe du portail est saisi masqué dans le formulaire de configuration.

## 0.2.3

- Les options proposent un menu : « Correspondances » et « Enfants suivis ». La liste des enfants se modifie sans supprimer l'intégration : elle est relue sur le portail, et les enfants décochés ne sont plus lus.

## 0.2.2

- Section « enfants » dans les correspondances : un motif tiré du libellé du portail et un nom d'affichage. Le nom s'applique au calendrier cantine, par exemple « Cantine – ENFANT1 ».

## 0.2.1

- Nouveau calendrier « Cantine » commun à tous les enfants : un événement par enfant et par jour réservé, titré « Cantine – nom de l'enfant ».

## 0.2.0

- Correspondances éditables dans les options : renommer une activité, en rattacher une nouvelle à un type, ignorer une activité ou une prestation.
- Alertes de changement de structure : activité ou prestation non reconnue, page sans jour lu, enfant absent ou non configuré. Affichées dans le capteur de connexion (« à vérifier ») et dans une notification persistante.
- Suppressions suspendues tant qu'une anomalie de lecture persiste pour un mois donné.
- Les titres sont recalculés à chaque passage : un renommage s'applique aux événements déjà présents.

## 0.1.0

- Première version : lecture en lecture seule du portail, un calendrier « Centre de loisirs » par enfant, capteurs de jours et de cantine, capteur de connexion.
- Interrogation nocturne, conservation des dernières valeurs en cas d'échec, historique conservé.
