---
title: Radio, contacts et salons
description: Ce que Meshloom charge sur la radio, la portée de flood, et la largeur des sauts.
level: deep
order: 15
---

Meshloom gère les contacts et les salons stockés sur votre radio. Le serveur retient beaucoup plus de choses que la radio ne peut en contenir, et charge sur la radio l’ensemble de travail dont il a besoin.

La base de données est liée à la clé publique de votre radio. Si vous branchez une autre radio, une fenêtre s’ouvre : **Cette radio ne correspond pas à l’identité enregistrée**. **Effacer et continuer** adopte la nouvelle radio et efface les contacts et messages mesh locaux ; les salons et les réglages du serveur restent. **Annuler** laisse vos données intactes et met la connexion à cette radio en pause. Une base créée avant ce lien pose la question une fois, même pour sa radio habituelle : **Cette radio n’est pas liée à cette instance**. Choisissez **Lier sans effacer** s’il s’agit de la même radio, ou **Nouvelle radio** pour repartir de zéro. Les deux fenêtres proposent aussi **Restaurer depuis une sauvegarde**, qui rend à une radio reflashée son ancienne identité à partir d’une sauvegarde complète (voir [Sauvegarder la radio](/docs/backup/)). Voir [Premier lancement](/docs/first-run/).

## Pourquoi charger des contacts sur la radio

Une radio peut accuser réception toute seule des messages directs entrants, mais seulement si l’expéditeur est dans sa table de contacts. Meshloom lit donc cette table, charge vos favoris en premier, puis la remplit jusqu’à environ 80 % de **Contacts max sur la radio**. Quand la table atteint environ 95 % de remplissage, Meshloom la vide et la recharge entièrement.

Contacts max sur la radio se règle dans **Réglages → Radio → Messagerie**. Le baisser fait charger moins de contacts à Meshloom.

### Ce qui quitte la radio

**À la connexion, Meshloom retire de la radio tous les contacts qu’il n’y charge pas, dont tous les répéteurs qui ne sont pas en favori.** Ils restent dans Meshloom, avec les autres contacts, mais la radio utilisée seule ne les a plus.

Pour garder un répéteur sur la radio, mettez-le en favori. Meshloom reprend les favoris déjà réglés sur la radio : réglez-les avec une autre application MeshCore avant de la connecter. Un favori ajouté plus tard dans Meshloom est rechargé sur la radio.

Avec l’[éviction automatique](#éviction-automatique), Meshloom ne retire rien à la connexion, mais la radio supprime ses plus anciens contacts non favoris quand sa table est pleine.

## Quand la table de contacts est pleine

La table peut se remplir à cause des annonces, ou parce qu’une autre application utilise la même radio. En Bluetooth, la lecture d’une grande table peut aussi expirer. Dans les deux cas, Meshloom vous avertit que l’accusé de réception automatique peut ne pas fonctionner pour tous les contacts. Vous pouvez :

- vider la table avec une autre application MeshCore, puis redémarrer Meshloom ;
- baisser le nombre de **Contacts max sur la radio** ;
- activer l’éviction automatique (ci-dessous) ;
- ignorer l’avertissement. **L’envoi et la réception des messages ne sont jamais affectés.**

### Éviction automatique

**Laisser la radio supprimer ses plus anciens contacts**, dans **Réglages → Radio → Avancé**, fait supprimer à la radio son plus ancien contact non favori quand la table est pleine. L’option s’applique à la prochaine connexion. La désactiver ensuite n’efface pas ce réglage dans la radio : effacez-le avec une autre application MeshCore. Ajouter des contacts n’échoue alors jamais, Meshloom peut charger des contacts même s’il n’a pas réussi à lire la table, et il n’a plus besoin d’en retirer d’abord.

Le prix à payer : les contacts chargés par Meshloom ne sont pas marqués comme favoris sur la radio, ils peuvent donc être supprimés quand une nouvelle annonce arrive. Si vous débranchez la radio de Meshloom pour l’utiliser seule, ils ne sont plus protégés.

## Salons et emplacements

La radio a un nombre limité d’emplacements de salon. Meshloom lit ce nombre sur la radio et n’en suppose aucun.

Au démarrage, il vide les emplacements de salon de la radio. Ensuite, un envoi vers un salon réutilise l’emplacement déjà chargé ; un nouveau salon prend un emplacement libre, puis remplace le moins récemment utilisé quand il n’y en a plus.

Deux exceptions à cette réutilisation :

- Avec une **radio réseau (TCP)**, chaque envoi vers un salon réécrit le salon dans la radio, car un autre programme peut utiliser la même radio.
- **Réécrire le canal avant chaque envoi**, dans **Réglages → Radio → Avancé**, fait de même sur tous les types de connexion. À utiliser si les emplacements semblent instables ou si une autre application les modifie. Chaque envoi vers un salon prend alors un peu plus de temps.

Supprimer un salon dans Meshloom vide aussi son emplacement sur la radio, tout de suite ou à la prochaine connexion si la radio est absente. Sinon, cette connexion ferait revenir le salon.

### Garder les salons sur la radio

**Garder les canaux sur la radio**, dans **Réglages → Radio → Messagerie**, est désactivé par défaut. Activez-le si vous utilisez aussi la radio sans Meshloom (l’application MeshCore officielle, un autre client) ou si vous voulez que les salons d’une restauration restent sur la radio. Le réglage s’applique à la prochaine connexion :

- Meshloom copie toujours chaque salon de la radio à la connexion, mais ne vide plus les emplacements.
- Un envoi vers un salon déjà présent sur la radio utilise son emplacement tel quel.
- Meshloom garde un emplacement pour lui, le dernier, pour envoyer vers les salons absents de la radio. Il n’écrase jamais les autres. Une radio à 8 emplacements garde 7 salons ; la page des réglages affiche le nombre pour votre radio.
- Avec une radio réseau (TCP), ou avec **Réécrire le canal avant chaque envoi**, chaque envoi vers un salon passe par ce dernier emplacement.
- Le **Test radio** (dans la barre latérale) emprunte lui aussi le dernier emplacement.

Le choix des salons gardés vous revient : ajoutez-les ou retirez-les sur la radio avec une autre application MeshCore, ou restaurez une sauvegarde (voir [Sauvegarder votre radio](/docs/backup/)).

## L’audit horaire

Meshloom s’appuie sur les événements de la radio pour recevoir les messages, et fait en plus une vérification lente, une fois par heure. Elle cherche les messages restés sur la radio, et les emplacements de salon qui ne correspondent plus à ce que Meshloom attend.

S’il trouve un écart, il affiche une erreur et oublie ce qu’il croyait savoir des emplacements. Si vous voyez cette erreur, ou si des messages présents sur la radio n’arrivent jamais dans Meshloom, **Vérifier les messages toutes les 10 secondes**, dans **Réglages → Radio → Avancé**, fait tourner la vérification toutes les 10 secondes.

## Largeur des sauts : `path_hash_mode`

Chaque répéteur d’une route est identifié par quelques octets. Un identifiant plus long limite les confusions entre répéteurs, mais moins de répéteurs tiennent dans un paquet. Le réglage s’appelle **Mode de hachage de chemin**, dans l’onglet **Configuration** de **Réglages → Radio** :

| Valeur | Largeur par saut | Route la plus longue |
|--------|------------------|----------------------|
| `0` | 1 octet | 63 sauts |
| `1` | 2 octets (recommandé) | 32 sauts |
| `2` | 3 octets | 21 sauts |

À la connexion, Meshloom fait passer de 1 à 2 octets une radio qui utilise 1 octet, sauf si vous avez choisi de rester à 1 octet. Il faut pour cela que la radio indique son mode pendant la connexion. Sinon (firmware trop ancien pour le gérer, ou radio qui n’a pas répondu), un message remplace le réglage et la radio garde sa largeur actuelle : reconnectez la radio, et si le message reste, mettez à jour son firmware.

`path_len`, dans l’interface comme dans l’API, est **toujours un nombre de sauts**, jamais un nombre d’octets. Un salon peut avoir sa propre largeur (**Définir le forçage de largeur de saut** dans son en-tête), appliquée à cet envoi seulement.

## Portée de flood régionale

Un message envoyé en flood traverse tous les répéteurs à portée. Une **région** le limite : les répéteurs configurés pour cette région le relaient, et ceux configurés pour refuser les autres régions peuvent l’abandonner.

- **Réglages → Radio → Messagerie → Portée flood / région** est la région utilisée pour tous vos envois. Vide, il n’y a pas de région (flood simple).
- Un salon peut utiliser une autre région, ou aucune, avec le bouton en forme de globe dans son en-tête. Le changement s’applique aux envois vers ce salon, puis le réglage habituel est rétabli. Forcer « aucune région » quand la radio a une région par défaut demande un firmware en version 12 ou plus récente.

Pour les messages reçus, la région n’est pas écrite en clair dans le paquet : c’est un code calculé avec la clé de la région. Meshloom essaie chaque nom de **Régions connues (pour le décodage)** pour trouver celui qui correspond. Une région absente de la liste laisse un message marqué comme régional mais sans nom. Quand vous modifiez la liste, Meshloom ré-étiquette les messages dont le paquet est encore stocké.

**Découvrir les régions** demande aux répéteurs proches quelles régions ils relaient, et propose de les ajouter à la liste. Seuls les répéteurs à portée directe répondent, et seules les régions qu’ils autorisent sont signalées.

## Routage des messages directs

Meshloom choisit la route dans cet ordre :

1. une route que vous avez fixée à la main pour ce contact ;
2. la route apprise par la radio ;
3. le flood.

Les routes apprises viennent de la liste de contacts de la radio et de la découverte de chemin. Le chemin d’une annonce est affiché à titre d’information, et n’est pas utilisé pour envoyer. Un accusé de réception dit qu’un message est arrivé, pas par où.

Un message direct part tout de suite. Si un accusé est attendu et ne vient pas, Meshloom réessaie jusqu’à deux fois, en attendant le délai que suggère la radio. Avant le dernier essai, il oublie la route enregistrée : le dernier essai part donc en flood, même si vous aviez fixé une route à la main.

## Renvoyer les messages de salon

**Renvoyer automatiquement les messages de canal non entendus**, dans **Réglages → Radio → Messagerie**, renvoie un message de salon une fois si aucun répéteur ne l’a répété dans les 2 secondes. La copie est identique : les répéteurs qui ont déjà entendu le premier l’ignorent, et aucun doublon n’apparaît.

## Annonces et position

Une annonce dit aux autres que vous existez. L’onglet **Annonces** de **Réglages → Radio** propose :

- **Intervalle d’annonce périodique**, en heures. `0` la désactive. Le minimum est d’une heure (24 ou plus est recommandé), et une valeur plus courte est relevée à une heure.
- **Envoyer une annonce flood**, qui passe par les répéteurs, et **Envoyer une annonce zéro saut**, qui reste locale et consomme moins de temps d’antenne.

La position dans les annonces se règle avec **Source de position des annonces**, dans l’onglet **Configuration**. Elle n’a que deux choix : **Désactivée**, ou **Inclure la position du nœud**. Le firmware compagnon ne distingue pas une position enregistrée d’un relevé GPS en direct. Quand la radio n’indique pas ce réglage, Meshloom affiche **Désactivée**.

Avec [Meshloom Community](/docs/deep/community/) activé, ce choix fixe aussi la position que reçoit Community : exacte avec **Inclure la position du nœud**, arrondie à environ 1 km avec **Désactivée**. Le changer, ou changer la position de la radio, envoie d’elle-même la nouvelle position à Community. Une radio sans position met Community en attente jusqu’à ce qu’elle en ait une (voir [Meshloom Community](/docs/deep/community/)).

## GPS et réglages du firmware

L’onglet **Avancé** de **Réglages → Radio** commence par les **Réglages du firmware** : ceux que le firmware de la radio signale. Ils sont enregistrés sur la radio et s’appliquent tout de suite.

Sur une radio équipée d’un module GPS, la liste contient une case **GPS**. Activée, la radio utilise le GPS pour sa position et règle son horloge dessus. Le firmware ne cherche le GPS qu’au démarrage de la radio : un GPS absent de la liste n’était pas branché à ce moment-là. Éteignez la radio, branchez le GPS, puis rallumez-la. Avec **Inclure la position du nœud** (voir plus haut), les annonces portent alors la position du GPS.

Si la liste est vide, la radio ne signale aucun réglage. Un firmware très ancien n’en signale aucun, et Meshloom le précise.

Le groupe **Contournements** du même onglet rassemble les correctifs cités sur cette page et **Corriger une horloge radio bloquée dans le futur**, le seul activé par défaut (voir [Dépannage](/docs/deep/troubleshooting/#lhorloge-de-la-radio-est-bloquée-dans-le-futur)).

## Redémarrage quotidien

**Redémarrage quotidien**, dans l’onglet **Avancé** de **Réglages → Radio**, redémarre la radio une fois par jour à l’heure choisie (04:00 par défaut). Il est désactivé par défaut. Il peut aider une radio, souvent en Wi-Fi, qui ne répond plus après quelques jours de fonctionnement.

L’heure est l’heure locale de la machine qui fait tourner Meshloom, changement d’heure compris. Meshloom n’envoie le redémarrage que s’il est connecté à la radio, puis se reconnecte tout seul : aucune notification « radio hors ligne » n’est envoyée pour lui si la radio revient en moins d’une minute et demie environ. Une heure manquée parce que la radio était absente, occupée ou que Meshloom était arrêté est sautée jusqu’au lendemain, de même qu’une heure qui vient de passer quand vous activez l’option ou changez l’heure.

Le redémarrage quotidien prévient, il ne guérit pas. Une radio déjà sortie du réseau ne peut pas le recevoir : éteignez-la puis rallumez-la. En Wi-Fi, réservez l’adresse de la radio dans votre routeur (réservation DHCP) pour qu’elle garde la même adresse après un redémarrage, et évitez une heure juste après la maintenance nocturne du routeur.

## Capteurs de la radio

Sous les réglages du firmware, **Capteurs de la radio** montre ce que la radio signale d’elle-même : la tension de sa batterie, la température du microcontrôleur si la carte a un capteur, et la position GPS quand le GPS est activé. Le stockage utilisé sur la radio s’affiche aussi, en Ko utilisés / total avec un pourcentage, quand la radio le signale. Les valeurs sont lues à l’ouverture de l’onglet ; **Actualiser** les relit.

## Télémétrie des répéteurs et des contacts

Chaque fois que Meshloom récupère la télémétrie d’un répéteur ou des capteurs d’un contact (depuis son volet, par l’API ou par le relevé automatique), il garde les lectures 30 jours, et au plus 1 000 échantillons par nœud. Le relevé automatique se règle dans **Réglages → Gestion radio-application** : l’intervalle, et les répéteurs et contacts relevés, 8 de chaque au plus pour ne pas encombrer le mesh.

## Se connecter à un répéteur ou à un serveur de salon

Le tableau de bord d’un répéteur, et les outils d’un serveur de salon, s’ouvrent après une connexion. **Connexion avec mot de passe** envoie le mot de passe saisi. **Connexion invité / ACL** envoie un mot de passe vide : le serveur accorde alors l’accès que son ACL prévoit pour votre radio, ou l’accès invité.

Une fois connecté, une ligne au-dessus des volets indique l’accès accordé : administrateur, lecture-écriture, lecture seule ou invité. Seul un administrateur peut utiliser la console et les actions, et lire les volets qui passent par elle : informations du nœud, réglages radio, intervalles d’annonce et ACL (sur un serveur de salon, la console et l’ACL). Avec tout autre accès, le firmware ignore ces demandes sans répondre ; Meshloom ne les envoie donc pas : ces volets indiquent qu’ils demandent une connexion administrateur, et la console n’envoie rien. La télémétrie, les voisins, les capteurs, les informations du propriétaire et les régions autorisées par le répéteur restent accessibles en invité. **Se reconnecter** ramène au formulaire de connexion, pour utiliser un autre mot de passe. Si le firmware n’indique pas l’accès, cette ligne le dit, et tout est envoyé comme avant.

L’accès est gardé avec la session dans ce navigateur : il s’affiche encore après un rechargement. Le serveur Meshloom retient aussi, jusqu’à son redémarrage, l’accès de la dernière connexion confirmée à chaque répéteur ou serveur de salon : pour un non-administrateur, il saute la partie console des informations du propriétaire (le mot de passe invité) et des régions.

Rouvrir le tableau de bord n’envoie aucune connexion. Si le répéteur laisse alors une demande de console sans réponse, Meshloom se reconnecte avec un mot de passe vide, envoyé à tout le mesh, et répète la demande. Il le fait au plus une fois toutes les 10 minutes par répéteur, quel que soit le nombre de volets et d’utilisateurs ; vous connecter vous-même reste toujours possible. Cela ne change jamais l’accès que votre radio possède déjà, et rétablit la route de retour. Si le répéteur accorde en fait moins que l’accès administrateur, la ligne au-dessus des volets l’indique. S’il ne répond toujours pas, le volet le dit et garde ses dernières valeurs : réessayez, ou reconnectez-vous avec le mot de passe administrateur. Quand une partie seulement des valeurs est revenue, les autres restent avec l’heure de leur **dernière lecture**. Une **route forcée** qui ne fonctionne plus n’est pas réparée : ces volets échouent tant que vous ne l’avez pas changée ou effacée.

Les informations du propriétaire et les régions ne signalent pas ce silence : elles montrent ce qu’un invité peut lire, sans le mot de passe invité ni le détail des régions.

La palette de recherche (Ctrl/Cmd+K) propose, pour chaque répéteur, une action qui se connecte et charge tous les volets : avec le mot de passe mémorisé s’il y en a un, sinon en invité / ACL.

**Mémoriser le mot de passe** l’enregistre en clair dans le stockage de ce navigateur. Préférez une entrée ACL une fois la première connexion réussie.

Un répéteur sous firmware LoomGuard (version contenant `-lg.`) affiche un bloc **LoomGuard** au-dessus de la console, avec ses statistiques horaires et, pour un administrateur, ses réglages : voir [Répéteurs LoomGuard](/docs/deep/loomguard/).

## Wi-Fi

Les radios dotées du firmware compagnon 1.18 ou plus récent, compilé avec le Wi-Fi, ont une interface Wi-Fi que Meshloom lit et règle par la ligne de commande compagnon de la radio. Cela couvre les versions officielles Bluetooth + Wi-Fi et les versions Wi-Fi produites par le flasheur Meshloom. **Réglages → Radio → Connexion** montre alors un groupe **Wi-Fi** : le nom du réseau (SSID), si le Wi-Fi est activé, si la radio est connectée et son adresse, et **Identifiants enregistrés dans la radio** (oui ou non). Le nom affiché est celui enregistré, ou celui intégré au firmware quand rien n’est enregistré : la radio ne sait pas dire lequel. Le groupe est masqué quand le firmware n’a pas de ligne de commande (antérieur à 1.18, ou radio jointe par le proxy radio d’un autre Meshloom) ou pas de Wi-Fi.

### La question posée une fois

Après chaque connexion, Meshloom vérifie si la radio contient des identifiants Wi-Fi enregistrés. Une radio Wi-Fi produite par le flasheur rejoint le réseau avec des identifiants compilés dans son firmware et n’a rien d’enregistré. La « mise à jour sans effacement » du flasheur peut produire un firmware sans identifiants et compter sur ceux enregistrés : sans rien d’enregistré, la radio ne démarrerait plus jamais le Wi-Fi.

Quand le Wi-Fi est activé et que rien n’est enregistré, Meshloom demande donc une fois le mot de passe, avec le nom du réseau prérempli (modifiable) et une option **Réseau ouvert**, et dit pourquoi : cela permet au flasheur de mettre à jour cette radio sans retaper les identifiants Wi-Fi.

- **Enregistrer dans la radio** envoie le nom du réseau, puis le mot de passe, les relit et les vérifie. S’ils ne correspondent pas, les valeurs précédentes sont rétablies.
- **Ne plus demander pour cette radio** est mémorisé pour cette radio (par sa clé publique) : Meshloom ne la redemande plus jamais. **Enregistrer les identifiants**, dans le groupe Wi-Fi, reste disponible.

La question n’a pas de bouton de fermeture et attend l’une de ces deux réponses. Elle attend pendant la [restauration d’une sauvegarde complète](/docs/backup/), qui peut elle-même enregistrer les identifiants, et ne revient à la fin de la restauration que s’ils manquent encore. Un mauvais mot de passe, ou **Réseau ouvert** coché pour un réseau protégé, empêche la radio de rejoindre le Wi-Fi après son prochain redémarrage. Les identifiants que vous saisissez dans Meshloom pour toute autre raison sont enregistrés dans la radio de la même façon.

### Changer de réseau, activer ou désactiver le Wi-Fi

**Changer de réseau Wi-Fi** demande le nom du réseau et deux fois le mot de passe, ou **Réseau ouvert**. **Désactiver le Wi-Fi** et **Activer le Wi-Fi** changent le réglage de la radio. Chaque changement s’applique au redémarrage de la radio. Quand un changement demande un redémarrage, Meshloom demande avant de redémarrer la radio ; **Plus tard** garde le changement, avec **Changement en attente d’un redémarrage** et un bouton **Redémarrer maintenant**. Enregistrer les identifiants du réseau que la radio utilise déjà avec ses identifiants intégrés ne demande pas de redémarrage.

Quand la radio n’a aucun nom de réseau, **Configurer le Wi-Fi** remplace **Activer le Wi-Fi** : la radio ne démarre le Wi-Fi qu’une fois un nom enregistré. Si le Wi-Fi est désactivé, **Configurer le Wi-Fi** l’active aussi, pour qu’un seul redémarrage applique les deux.

Quand Meshloom joint la radio en TCP (donc par son Wi-Fi), les fenêtres préviennent que changer de réseau ou désactiver le Wi-Fi peut rendre la radio injoignable. Reconnectez-la alors en USB ou en Bluetooth. Une fois la radio sur le Wi-Fi, Meshloom propose de l’utiliser en TCP (voir [Transports](/docs/deep/transports/#du-bluetooth-au-wi-fi)).

### Limites

- Un réseau nommé littéralement `(not set)` ne peut pas être utilisé : la radio affiche ce texte quand aucun nom n’est défini.
- Le nom du réseau fait de 1 à 32 octets, le mot de passe jusqu’à 63. Aucun des deux n’est rogné : les espaces comptent. Sous 8 caractères, Meshloom prévient (le WPA en demande 8, les clés WEP en ont 5 ou 13) et enregistre le mot de passe tel quel.
- Sur la radio, un réseau ouvert se lit comme « rien d’enregistré ». Meshloom retient que vous en avez enregistré un pour ce réseau, et une [sauvegarde complète](/docs/backup/) le contient.
- Si l’enregistrement est interrompu (le lien a coupé entre les deux commandes), la radio peut contenir le nouveau nom de réseau avec l’ancien mot de passe ou aucun. Meshloom affiche alors un avertissement, même après une reconnexion, et ne propose aucun redémarrage (pas même avec **Activer le Wi-Fi** ou **Désactiver le Wi-Fi**) : enregistrez de nouveau les identifiants, ou vérifiez-les en USB ou en Bluetooth avant de redémarrer la radio.
- Si la vérification après la connexion échoue (la radio n’a pas répondu à temps), Meshloom réessaie après 30 secondes, puis après 2 minutes. **Réessayer**, dans le groupe Wi-Fi, vérifie de nouveau. Si Meshloom ne peut pas lire du tout l’état du Wi-Fi, le groupe l’indique, avec **Réessayer**.

### Ce que Meshloom garde

Meshloom n’enregistre jamais le mot de passe Wi-Fi, ni dans sa base de données ni dans ses journaux. Pour savoir s’il y en a un d’enregistré, il le relit dans la radio après chaque connexion (et à chaque nouvelle tentative de cette vérification) et quand il enregistre des identifiants, puis l’oublie. En TCP, il traverse alors votre réseau local en clair à chaque fois. Voir [Sécurité](/docs/deep/security/#mot-de-passe-wi-fi).

## Remise à zéro usine

Tout en bas de l’onglet **Avancé**, **Remise à zéro usine** efface la radio. Le bouton demande que la radio soit connectée. Une fenêtre résume ce qui est effacé et ce qui est gardé (le détail est ci-dessous), et vous devez saisir exactement le nom de la radio pour activer le bouton de confirmation.

**Effacé de la radio :**

- Son identité. Une nouvelle paire de clés est générée : les autres nœuds voient donc un nouveau nœud.
- Ses contacts et ses canaux.
- Ses réglages radio (fréquence, bande passante, SF, CR, puissance d’émission). Ils reviennent aux valeurs par défaut du firmware : saisissez-les de nouveau dans l’onglet **Radio**.
- Les identifiants Wi-Fi qui y sont enregistrés (voir [Wi-Fi](#wi-fi)). Une radio jointe par le Wi-Fi peut devenir injoignable : reconnectez-la en USB ou en Bluetooth. La fenêtre le signale quand des identifiants sont enregistrés.

**Conservé :**

- La base de données de Meshloom : vos messages et vos contacts.
- Les identifiants Wi-Fi intégrés au firmware, s’il y en a.

La radio redémarre et Meshloom se reconnecte tout seul. Il vous demande ensuite s’il faut adopter la nouvelle identité, avec l’invite d’identité habituelle. Cette action est irréversible.

## Autres réglages de la radio

- **Transmission ACK directe supplémentaire** fait envoyer à la radio un accusé de réception de plus, avant l’accusé normal, pour chaque message direct reçu. C’est un comportement du firmware, pas une relance de Meshloom.
- **Partage de télémétrie** décide de ce que répond la radio quand un autre nœud demande sa télémétrie : **Refuser** rejette toutes les demandes, **Par contact** suit l’autorisation réglée pour chaque contact sur la radio, **Autoriser tous** répond à tout le monde.
- L’export enregistre la configuration actuelle du serveur dans un fichier JSON ; l’import applique un tel fichier et redémarre la radio. Un fichier qui contient une clé privée donne cette identité à la radio : les autres nœuds voient alors un autre appareil, et seule la clé d’origine permet de revenir à l’ancienne.

## Suivi de télémétrie et blocage

**Réglages → Gestion radio-application** collecte la télémétrie des nœuds que vous choisissez, selon un planning :

- **Télémétrie des répéteurs suivis** : jusqu’à 8 répéteurs. Pour limiter le trafic sur le mesh, tous les nœuds suivis se partagent au plus 24 interrogations par jour : plus vous en suivez, plus l’intervalle s’allonge. Quand vous en suivez trop pour l’intervalle choisi, Meshloom en prend un plus long et l’indique ; votre choix revient dès que vous en suivez moins.
- **Télémétrie des contacts suivis** : jusqu’à 8 autres contacts (compagnons, salons, capteurs), pour leur télémétrie LPP (batterie, capteurs, GPS). Ils se partagent le même plafond quotidien.
- **Interroger les répéteurs à chemin direct/routé toutes les heures** interroge toutes les heures les répéteurs suivis qui ont un chemin direct ou routé ; ceux joignables seulement en flood gardent le planning.

**Bloquer** un contact le masque seulement, lui et ses messages, dans l’interface. Ses messages restent stockés et reviennent quand vous le débloquez, et le relais MQTT et les extensions les reçoivent toujours. **Bloquer la découverte de nouveaux types de nœuds** empêche Meshloom d’ajouter de nouveaux contacts des types cochés quand il entend leurs annonces ; les contacts existants de ces types restent mis à jour, et ceux ajoutés à la main ou par un message direct ne sont pas concernés.

## Proxy radio

**Réglages → Proxy** peut faire passer Meshloom pour une radio MeshCore sur votre réseau, afin qu’une application mobile ou un autre Meshloom se connecte à travers lui. Il est désactivé par défaut. Une fois activé, il écoute sur le port 5001, sur toutes les adresses réseau, pour 8 clients au plus à la fois. Vous pouvez changer l’adresse, le port et le nombre de clients.

Le protocole MeshCore n’a pas de mot de passe : n’activez le proxy que sur un réseau de confiance. Une connexion qui ne commence pas comme celle d’un client MeshCore, par exemple une page web ou un scan de ports, est fermée. Un second Meshloom doit utiliser une nouvelle base de données (ou adopter explicitement cette identité), et Meshloom refuse de brancher sa propre connexion radio sur son propre proxy. Quand c’est l’hôte qui fixe le port publié (l’add-on Home Assistant, par exemple), changez-le dans les réglages réseau de l’hôte.

Quand une application retente un message à travers le proxy, le destinataire et Meshloom ne voient qu’un message, pas deux. Si la radio est déconnectée, le contact inconnu ou le texte trop long, l’application est prévenue que rien n’est parti. Quand une application réinitialise le chemin vers un contact, ou l’enregistre sans route, seuls ses propres messages sont diffusés à tout le réseau, jusqu’à ce qu’une nouvelle route soit trouvée : la route utilisée par Meshloom et par les autres applications reste la même.

Le proxy ne donne jamais la clé privée de la radio, et c’est voulu. Un Meshloom connecté à travers lui ne détient donc pas cette clé, et ce qui en a besoin reste éteint chez lui : **Meshloom Community**, et avec lui Meshloom Remote, le partage de liens et de fichiers et Live ; le déchiffrement des messages directs par le serveur ; le laissez-passer LetsMesh et l’envoi vers la carte ; l’identité dans la sauvegarde complète. Meshloom l’indique quand vous essayez : **la clé de cette radio n’est pas disponible ici**. Pour utiliser ces fonctions, branchez la radio directement sur ce Meshloom, ou utilisez-les sur le Meshloom qui détient la clé, celui sur lequel la radio est branchée. Lire et envoyer à travers le proxy ne change pas.

## La clé privée

À la connexion, Meshloom demande à la radio sa clé privée et la garde **en mémoire uniquement**. Elle n’est jamais écrite dans sa base. Grâce à elle, Meshloom peut déchiffrer lui-même les messages directs, même quand le contact n’est pas chargé sur la radio, et lire d’anciens messages dès qu’une clé devient connue.

Quiconque atteint l’interface peut relire la clé, par `GET /api/radio/private-key` et dans la sauvegarde complète de **Réglages → Base de données** : c’est ainsi que l’on garde l’identité de la radio d’un flashage à l’autre (voir [Sauvegarder la radio](/docs/backup/)). Un firmware compilé sans export de clé n’en donne aucune, un [proxy radio](#proxy-radio) non plus, et les sauvegardes faites ainsi ne contiennent pas d’identité. Voir [Sécurité](/docs/deep/security/#la-clé-privée-du-nœud).
