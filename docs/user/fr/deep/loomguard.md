---
title: Répéteurs LoomGuard
description: Les statistiques horaires et les réglages d’un répéteur sous firmware LoomGuard.
level: deep
order: 15.5
---

LoomGuard est un firmware de répéteur construit sur MeshCore. Il garde un répéteur utilisable quand du trafic automatique inonde le mesh, sans limiter le réseau, économise l’énergie et tient des statistiques horaires lisibles à distance. Sa version contient `-lg.`, par exemple `v1.19.0-lg.1`.

Quand la version du firmware lue sur le tableau de bord d’un répéteur (dans **Infos propriétaire** ou **Réglages radio**) contient `-lg.`, un bloc **LoomGuard** apparaît au-dessus de la console. Les répéteurs officiels ne répondent jamais à ses requêtes : le bloc reste donc caché pour eux. Connectez-vous d’abord, comme décrit dans [Se connecter à un répéteur ou à un serveur de salon](/docs/deep/radio/#se-connecter-à-un-répéteur-ou-à-un-serveur-de-salon) ; **Tout charger** lit aussi le bloc LoomGuard une fois la version connue.

## Statistiques horaires

Le répéteur garde un jeu de statistiques par heure, pour l’heure en cours et les deux précédentes. Ses heures comptent depuis son démarrage et commencent donc rarement à l’heure pile : chaque bouton affiche les vrais horaires, par exemple 18:25 – 19:25, à votre heure locale. Quand ni l’horloge du répéteur ni sa durée de fonctionnement ne sont connues, les boutons indiquent **En cours**, **Il y a 1 h** et **Il y a 2 h**.

Meshloom garde chaque heure qu’il a lue, et le bouton dit quand. Revenir sur une de ces heures l’affiche tout de suite, sans rien envoyer par radio. Seule une heure jamais lue, ou le bouton d’actualisation, interroge le répéteur : Meshloom ne collecte pas ces statistiques de lui-même. L’heure en cours continue de se remplir : actualisez pour mettre ses chiffres à jour. Si elle s’est terminée depuis votre lecture, le bloc le signale.

### Le résumé

La première ligne dit comment l’heure s’est passée. Elle ne vous invite à regarder de plus près que si au moins 5 % des paquets que le répéteur devait émettre ne sont pas partis. En dessous :

| Ligne | Sens |
|---|---|
| Canal occupé | Part de l’heure que ce répéteur a passée à émettre ou à recevoir. Les émissions qu’il n’a pas pu décoder ne sont pas comptées. |
| Relayés | Paquets retransmis pour les autres. |
| Refusés | Paquets que LoomGuard a choisi de ne pas relayer, le plus souvent parce que leur émetteur a dépassé sa part de temps d’antenne. C’est le rôle du firmware, pas une panne. |
| Perdus | Paquets que le répéteur voulait émettre mais a dû abandonner, le plus souvent parce que sa file d’attente était pleine. Les raisons sont données juste en dessous. |
| Échecs d’émission | Émissions que la radio n’a pas pu terminer. |
| Batterie | Tension la plus basse et la plus haute de l’heure, quand la carte la mesure. |
| Économie d’énergie, GPS allumé seulement au besoin | Si chacun est activé. |

**Pas de statistiques pour cette heure** signifie que le répéteur ne tournait pas encore, ou qu’il a redémarré depuis. Si l’heure change pendant la lecture, certaines parties le signalent : actualisez pour relire l’heure.

### Les détails

Chaque section s’ouvre d’un clic :

- **Ce qui occupe le temps d’antenne** : le temps d’antenne demandé par chaque type de paquet, puis par canal. « Non émis » compte les paquets refusés, perdus ou en échec.
- **Qui émet le plus** : les émetteurs et les canaux qui ont occupé le plus de temps d’antenne, les nœuds qui se sont annoncés et qui a envoyé des requêtes à qui. Pour les administrateurs uniquement.
- **Ce qui a été refusé, et pourquoi** : ce que fait le limiteur, le quota, et combien de paquets étaient dans ce quota, au-delà mais relayés quand même, ou refusés.
- **D’où viennent les paquets** : la distance parcourue, leur région et les répéteurs qui les ont fait entrer.
- **Comment il a géré l’affluence** : ce qui s’est passé quand la file s’est remplie ou que le temps d’antenne a manqué.
- **Les répéteurs autour** : combien de fois d’autres répéteurs ont relayé les mêmes paquets, et comment ils sont reçus. Seulement jusqu’au firmware `-lg.3-rc.3`.
- **Détails radio** : temps d’antenne, paquets reçus, bruit de fond et réglages radio.

Les lignes qui n’ont rien à signaler ne sont pas affichées, ni ce que le firmware ne mesure pas. Une partie qui n’est pas arrivée dit pourquoi, et n’est jamais affichée comme un zéro.

### Les noms

Le répéteur ne garde que les premiers octets d’une clé, souvent un seul. Meshloom affiche les contacts, les répéteurs et les canaux qu’il connaît et qui correspondent : un nom est donc probable, pas certain, et « ou 2 autres » signifie que plusieurs nœuds conviennent. Un nœud ou un canal inconnu affiche ces premiers octets à la place. Un canal n’est nommé que s’il figure dans votre liste de canaux.

### Administrateur et invité

- **Connexion administrateur** : l’actualisation lit toutes les parties de l’heure, à environ une seconde d’intervalle.
- **Connexion invité** (ou lecture seule, lecture-écriture) : l’actualisation ne lit que le résumé. Ouvrez une section et cliquez sur **Charger** pour la lire. **Qui émet le plus** nomme des émetteurs : le répéteur la réserve aux administrateurs.
- Sans route connue vers le répéteur, un invité n’obtient que le résumé.
- Une partie lue après le résumé indique l’heure de sa lecture.

Le répéteur limite les réponses qu’il donne aux invités, tous ensemble. Quand il refuse, le bloc indique quand réessayer, et l’actualisation reste coupée jusque-là, ou jusqu’au redémarrage du serveur Meshloom. Les heures déjà lues restent accessibles.

## Réglages

Avec une connexion administrateur, le panneau **Réglages LoomGuard** affiche les réglages de ce firmware. **Enregistrer** applique tout de suite le changement sur le répéteur, puis relit le réglage. Le nom de chaque réglage sur la console du répéteur est écrit en dessous.

| Réglage | Sur la console | Ce qu’il fait |
|---|---|---|
| Limiteur de temps d’antenne | `flood.limit` | Donne à chaque émetteur une part du temps d’antenne et refuse ce qui la dépasse. Activé par défaut. |
| Limiter aussi les messages directs | `flood.limit.dm` | Activé par défaut. Désactivé, les messages directs ne sont jamais refusés. Depuis le firmware `-lg.3-rc.5`. |
| Protection en cas d’affluence | `flood.congestion` | Quand la file se remplit, les paquets proches et les messages passent d’abord. |
| Qui peut lire les statistiques | `lgstats` | Tout le monde, les administrateurs seulement, ou personne. Les listes des émetteurs restent réservées aux administrateurs. |
| Économie d’énergie | `powersaving` | La carte se met en veille entre deux paquets. |
| GPS allumé seulement au besoin | `gps.sched` | Le GPS s’allume brièvement pour régler l’horloge après une coupure, puis une fois par jour. |

Le limiteur ne peut refuser que les annonces, les données de canal et les messages directs. Les messages de canal, les accusés de réception et l’administration des répéteurs (connexions, requêtes, réponses, routes) sont toujours relayés ; les deux premières préversions `-lg.3` refusaient aussi l’administration.

Un firmware plus ancien a davantage de réglages, et d’autres choix pour le limiteur : ils apparaissent quand le répéteur les a. Ceux qui sont signalés comme réservés à l’opérateur du répéteur ne se changent qu’en connaissance de cause.

La référence de chaque réglage est la documentation des réglages LoomGuard publiée avec le firmware.
