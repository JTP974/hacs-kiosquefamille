## Kiosque Famille

Lit en lecture seule les réservations d'un compte du portail « Kiosque Famille » et les affiche dans Home Assistant :

- un calendrier « Centre de loisirs » par enfant (un événement par jour réservé) ;
- des capteurs : jours de centre ce mois-ci, prochain jour de centre, centre aujourd'hui, jours de cantine ;
- un capteur de connexion au portail.

Interrogation une fois par nuit. Les dernières valeurs sont conservées si le portail est injoignable.

L'intégration est testée avec la ville de Pierrelaye. Il est possible que les valeurs soient uniquement valables pour cette collectivité. 