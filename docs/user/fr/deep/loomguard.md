---
title: Répéteurs LoomGuard
description: Les statistiques horaires et les réglages d’un répéteur sous firmware LoomGuard.
level: deep
order: 15.5
---

LoomGuard est un firmware de répéteur construit sur MeshCore. Il garde un répéteur utilisable quand du trafic automatique inonde le mesh, sans limiter le réseau, économise l’énergie et tient des statistiques horaires lisibles à distance. Sa version contient `-lg.`, par exemple `v1.19.0-lg.1`.

Quand la version du firmware lue sur le tableau de bord d’un répéteur (dans **Infos propriétaire** ou **Réglages radio**) contient `-lg.`, un bloc **LoomGuard** apparaît au-dessus de la console. Les répéteurs officiels ne répondent jamais à ses requêtes : le bloc reste donc caché pour eux. Connectez-vous d’abord, comme décrit dans [Se connecter à un répéteur ou à un serveur de salon](/docs/deep/radio/#se-connecter-à-un-répéteur-ou-à-un-serveur-de-salon) ; **Tout charger** lit aussi le bloc LoomGuard une fois la version connue.

## Statistiques horaires

Le répéteur garde un jeu de statistiques par heure de fonctionnement, pour l’heure en cours et les deux précédentes. Les boutons **Heure en cours**, **Dernière heure** et **Heure d’avant** choisissent celle que le bloc lit ; le bouton d’actualisation relit la même heure. Meshloom ne demande que quand vous cliquez : il ne collecte pas ces statistiques de lui-même.

La première partie, le résumé, est toujours lue en premier :

| Ligne | Sens |
|---|---|
| Heure | Début de l’heure, quand l’horloge du répéteur est réglée. |
| Temps d’antenne émis / reçu | Secondes d’émission et de réception pendant l’heure. |
| Limite du rapport cyclique | La part de temps d’antenne que le répéteur s’autorise. |
| Relayés flood / direct | Paquets que le répéteur a retransmis pour les autres. |
| Reçus flood / direct | Paquets qu’il a entendus. |
| Doublons entendus | Copies de paquets flood qu’il avait déjà vus. |
| Retenus par LoomGuard | Paquets flood que LoomGuard a décidé de ne pas relayer du tout : annulés parce qu’une copie relayée par un autre répéteur a été entendue d’abord, refusés par le limiteur de flood (`flood.limit` à `on` ; `strict` jusqu’à `-lg.2`), laissés à un répéteur co-localisé, ou délestés quand le canal était encombré (firmware aux statistiques en version 3). Les paquets seulement retardés, puis envoyés, ne sont pas comptés. |
| Abandonnés | Paquets perdus : expirés, files pleines, échecs d’émission. |
| Bruit min / moy. / max | Bruit de fond mesuré sur le canal radio, en dBm. |
| Batterie | Tension de batterie la plus basse et la plus haute de l’heure, quand la carte la mesure. |
| Modes | Les modes LoomGuard en marche (limiteur, suppression, congestion, délestage). |

**Heure en cours** signifie que l’heure n’est pas finie : son décompte est provisoire. **Pas de statistiques pour cette heure** signifie qu’il a redémarré depuis et l’a perdue. **L’heure a changé pendant la lecture** signifie que l’heure a basculé, ou que le répéteur a redémarré, pendant la lecture des parties : le bloc ne garde que les parties de l’heure par laquelle il a commencé, et le bouton d’actualisation relit l’heure.

Sous le résumé, chaque partie détaillée s’ouvre d’un clic : par portée et par sauts, annonces et requêtes, par type de paquet et par canal, répéteurs d’entrée, limiteur de flood, redondance et doublons, congestion, plus gros émetteurs, voisins. Elles affichent les noms de champs de la spécification des statistiques LoomGuard, avec leurs unités : un nom finissant par `_ds` est en dixièmes de seconde, `_ms` en millisecondes, `_permille` en millièmes (affichés en secondes et en pourcentage) ; les hashs d’un octet des répéteurs et des canaux sont affichés en hexadécimal. Une partie que le firmware ne construit pas n’est pas affichée, et Meshloom ne la redemande pas avant un redémarrage du répéteur. Dans une partie, les compteurs d’une fonction que le firmware ne construit pas encore sont omis plutôt qu’affichés à zéro.

### Administrateur et invité

- **Connexion administrateur** : l’actualisation lit toutes les parties de l’heure, l’une après l’autre, à environ une seconde d’intervalle.
- **Connexion invité** (ou lecture seule, lecture-écriture) : l’actualisation ne lit que le résumé. Ouvrez une partie et cliquez sur **Charger** pour la lire. **Annonces et requêtes** et **Plus gros émetteurs** nomment des émetteurs : le répéteur les réserve aux administrateurs et le bloc ne les montre pas à un invité.
- Sans route directe vers le répéteur (la route est en flood), un invité n’obtient que le résumé : le répéteur ne répond rien d’autre.

Le répéteur limite les lectures invitées : quelques réponses toutes les dix minutes, partagées par tous les invités. Quand il refuse, le bloc indique jusqu’à quand, et toute actualisation LoomGuard de ce répéteur reste coupée jusque-là, pour que Meshloom n’épuise pas ce budget pour rien. Cette attente dure jusqu’à l’heure affichée ou jusqu’au redémarrage du serveur Meshloom.

### Plus gros émetteurs

Pour un administrateur, **Plus gros émetteurs** liste les émetteurs qui ont occupé le plus de temps d’antenne pendant l’heure : type de paquet, préfixe de clé gardé par le répéteur, paquets et temps d’antenne. Un point après le type signifie que LoomGuard a limité cet émetteur. La colonne **Peut-être** liste les contacts, répéteurs et canaux connus de Meshloom dont la clé commence par ce préfixe : vers, de, via le premier répéteur, ou le canal. Un préfixe d’un octet correspond en général à plusieurs nœuds : ce sont des candidats, pas une certitude. Un canal n’est nommé que s’il figure dans votre liste de canaux.

### Voisins

**Voisins** liste les répéteurs que celui-ci a entendus relayer des paquets flood pendant l’heure, par le premier octet de leur hash : `copies` entendues de chacun, `via_us` les copies de paquets que ce répéteur lui avait relayés, et le signal de ces copies (`snr_*` en dB, `rssi_*` en dBm : minimum, moyenne, maximum). `colocated_peer` marque un répéteur déclaré co-localisé (`flood.colocated`). `bridge` marque un voisin qui relaie surtout ce qu’il a reçu de ce répéteur (au moins 10 copies, dont 80 % via ce répéteur) : ce répéteur est probablement son lien avec le reste du mesh. Les répéteurs dont le hash commence par le même octet sont comptés ensemble. Le répéteur ne remplit cette partie que si son réglage `flood.suppress` vaut `observe` ; sinon elle est vide. Depuis le firmware `-lg.3-rc.4`, cette partie et **redondance et doublons** n’existent plus : elles ne sont donc pas affichées. Un invité peut la lire avec une route directe.

## Réglages

Avec une connexion administrateur, un panneau **Réglages LoomGuard** affiche les réglages que ce firmware connaît, groupés en limiteur de flood, redondance, congestion, doublons, statistiques et énergie. Un réglage que le firmware n’a pas (une version plus ancienne, ou une fonction que la carte ne peut pas faire tourner) n’est pas affiché.

Depuis le firmware `-lg.3-rc.4`, `flood.suppress`, `flood.colocated`, `flood.colocated.mode`, `flood.shed`, `txq.expiry` et `flood.congestion.reserve` n’existent plus (la réserve est toujours de 8 paquets) : ils ne sont affichés que pour un firmware plus ancien.

Le limiteur de flood (`flood.limit`) a deux modes depuis le firmware `-lg.3` : `off` (aucune limite) et `on` (le défaut : un flux qui dépasse son quota de temps d’antenne est refusé pour les types refusables : annonces, données et messages directs ; les messages de canal, les accusés de réception, la gestion des répéteurs (connexions, requêtes, réponses, chemins) et les autres types sont seulement comptés et toujours relayés ; les deux premières préversions `-lg.3` refusaient aussi les paquets de gestion). `observe`, `soft` et `strict`, ainsi que le réglage `flood.limit.wait`, sont ceux des firmwares jusqu’à `-lg.2` : ils ne sont proposés que si le répéteur répond comme un tel firmware, et le répéteur les refuse lui-même dès `-lg.3` (une valeur qu’il avait enregistrée est relue comme `on`). Dans les statistiques, le mode `soft` du limiteur d’un firmware `-lg.3` ou plus récent est affiché `on`.

Chaque champ vérifie la valeur avant qu’elle parte : une liste de choix, ou un nombre avec ses limites et sa valeur par défaut. **Enregistrer** envoie le changement, qui s’applique tout de suite sur le répéteur, puis relit le réglage et affiche la réponse du répéteur. Les valeurs marquées `*`, et les réglages de répéteurs co-localisés (`flood.colocated`, `flood.colocated.mode`), sont réservés à l’opérateur du répéteur : ne les changez qu’en connaissance de cause. `flood.dedup` est en lecture seule. **powersaving** active ou coupe l’économie d’énergie de la carte ; `gps.sched` est relu après ce changement, car sa valeur `auto` en dépend. Depuis le firmware `-lg.3-rc.4`, `gps.sched` vaut `on` par défaut (le GPS s’allume brièvement pour mettre l’heure après une coupure, puis une fois par jour ; `auto` avant), et **powersaving** vaut `on` par défaut sur les cartes nRF52 ; un `on` ou un `off` déjà enregistré est gardé, et un `auto` devient `on`. Ce firmware ne garde que quatre réglages LoomGuard (`flood.limit`, `flood.congestion`, `lgstats`, `gps.sched`) : les autres champs n’apparaissent qu’avec un firmware plus ancien.

La référence de chaque réglage est la documentation des réglages LoomGuard publiée avec le firmware.
