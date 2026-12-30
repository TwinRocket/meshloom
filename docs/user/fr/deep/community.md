---
title: Meshloom Community
description: Rejoindre en un bouton, publier les paquets entendus, et partager les noms hashtag.
level: deep
order: 17
---

Meshloom Community est un réseau d’observateurs optionnel. Quand il est activé, votre serveur peut :

- publier les **paquets bruts** que votre radio entend vers les serveurs Meshloom Stats officiels ;
- utiliser l’**annuaire communautaire**, qui donne des noms aux sauts, alimente la localisation RF et les compteurs « entendu par », ainsi que la page Live et le test radio ;
- partager et chercher les noms de **salons hashtag** dans une liste globale unique.

Ce n’est pas une intégration à créer dans **Réglages → MQTT et automatisation**. On rejoint et on quitte depuis **Réglages → Meshloom Community**.

## Rejoindre

1. Ouvrez **Réglages → Meshloom Community**.
2. Cliquez sur **Rejoindre Meshloom Community**. Votre région est **automatique** : vous n’avez rien à saisir.

Si votre radio n’a pas encore de position, le formulaire vous en demande une (**Choisir ma position**, sur une carte), ou un code d’aéroport.

### Votre région

Une région est un code public de trois lettres, en général celui d’un aéroport ou d’une ville, par exemple `LYS` ou `PAR`. Community le déduit de la position de votre radio, celle qu’il reçoit quand vous rejoignez : arrondie à 1 km environ, sauf si vos annonces diffusent déjà la position exacte. Le code est connu une fois que Community a répondu ; les réglages l’affichent alors. Si votre radio change ensuite de région, le code suit tout seul.

Vous pouvez aussi choisir la région vous-même : cliquez sur **Choisir un code** et saisissez le **code IATA** d’un aéroport. En cas de doute, cliquez sur **Proposer des codes** (voir [Codes proposés](#codes-proposés) pour ce qui est envoyé) : Meshloom vous propose alors jusqu’à deux codes sous le champ : le code **utilisé par vos voisins Community** (celui que déclarent le plus les membres actifs de Community autour de votre radio) et l’**aéroport le plus proche**, ou un seul code s’ils sont identiques. Cliquez sur l’un d’eux pour remplir le champ, ou saisissez-en un autre. Ces propositions ne sont pas toujours le code que donne la région automatique. **Voir les codes IATA des aéroports** permet d’en chercher un. Un code choisi reste jusqu’à ce que vous le changiez.

Une installation qui a rejoint avec un code le garde. **Passer en automatique**, dans les réglages, laisse Community choisir ; **Choisir un code** vous rend la main. Si Community ne peut pas déduire de région à ce moment-là, Meshloom vous demande de choisir un code.

Rejoindre est le seul moyen d’activer Community depuis les réglages : il n’y a pas d’interrupteur, et **Quitter Meshloom Community** (affiché une fois rejoint) ne fait que le désactiver. Meshloom enregistre d’abord votre région auprès de Community, et alors seulement active Community et commence à publier. Si Community refuse, il reste désactivé, votre région enregistrée ne change pas, et les réglages disent pourquoi.

Ce code est une étiquette grossière de votre région, pas une localisation précise. Meshloom compare un code que vous avez choisi à la position de votre radio et vous dit si les deux concordent. Si vous êtes sûr de votre choix malgré une différence, **Je suis sûr de moi** le confirme ; cette confirmation ne compte pas comme un changement. Community peut limiter la fréquence à laquelle un code choisi peut être modifié. Community efface cette confirmation quand la position de votre radio s’éloigne de plus de 100 km (par défaut : réglage `IATA_GPS_HYSTERESIS_KM` côté Community) de celle qu’il a enregistrée : comme Meshloom renvoie désormais la position de lui-même (voir plus bas), cela peut arriver sans aucune action dans les réglages, et **Je suis sûr de moi** réapparaît si le code et la position ne concordent toujours pas.

Ce code est aussi la région que la page Live affiche par défaut ; on peut y ajouter d’autres régions.

Tant que vous n’avez pas rejoint, une bannière reste affichée. La publication des paquets, la page Live, la publication des noms hashtag et les recherches de canaux attendent votre région. L’annuaire (noms de sauts, localisation RF, « entendu par ») n’en a pas besoin. Tant que Community est désactivé (comme sur une nouvelle installation, ou après l’avoir quitté), vous pouvez masquer la bannière définitivement dans ce navigateur avec **Ne plus afficher**.

## Codes proposés

Rien n’est demandé tant que vous ne cliquez pas sur **Proposer des codes**, à côté du champ du code, dans le formulaire pour rejoindre ou une fois inscrit. Votre serveur envoie alors une fois à Community la position de votre radio, **arrondie à 1 km environ** (deux décimales), même quand vos adverts la diffusent. C’est la seule requête que les réglages peuvent faire quand Community est désactivé ou attend une position, et seulement sur ce clic. Community n’enregistre aucun code et n’associe rien, mais la requête passe par Cloudflare et, comme toute requête, apparaît dans les journaux d’accès de Community avec votre adresse IP et cette position arrondie. Community répond seulement le code que déclarent le plus ses membres actifs autour de cette position (uniquement s’il y a au moins deux membres alentour, pour qu’aucun membre ne le décide seul) et l’aéroport le plus proche. Sans position sur votre radio, rien n’est envoyé et rien n’est proposé. Si Community ne répond pas, l’aéroport le plus proche est tiré d’une liste intégrée à Meshloom, avec la même règle que Community (ni héliports, ni hydrobases, ni codes de ville comme `PAR`).

Meshloom n’appelle plus aucun service extérieur de recherche d’aéroport. La page Live place les régions choisies sur la carte à partir de la même liste intégrée, sans aucune requête.

## En attente de position

Community a besoin de savoir à peu près où se trouve votre radio : il place chaque observateur sur sa carte pour montrer où les paquets sont entendus. Tant que Community est activé mais que votre radio n’a **aucune position** (aucune réglée, ou le `0, 0` « pas de GPS » de MeshCore), Community **attend votre position** :

- une bannière indique « Pour fonctionner, Meshloom Community a besoin de votre position », sur toutes les pages, réglages compris ;
- votre serveur garde sa connexion au broker Community uniquement pour publier son **état**, marqué en attente de position, afin que Community sache que l’observateur est là ;
- **aucun paquet n’est publié**, et la page Live, l’annuaire (noms de sauts, localisation RF, « entendu par »), le test radio, les statistiques, les noms hashtag et les recherches de canaux sont tous coupés, comme si vous l’aviez quitté. La page Live, le détail « entendu par » et le test radio indiquent que Community a besoin de votre position et proposent de la choisir.

Avec un code choisi, vous pouvez rejoindre alors que votre radio n’a pas de position : Community démarre alors dans cet état. Une région automatique demande une position pour rejoindre. Si vous retirez la position plus tard, Community attend aussi : avec une région automatique, il garde la dernière position et la dernière région reçues jusqu’à ce que vous régliez une autre position, choisissiez un code ou quittiez Community. Depuis la bannière :

- **Choisir ma position** ouvre une carte. Le point choisi est enregistré sur votre radio (comme dans **Réglages → Radio**). Si la **Source de position des annonces** de la radio est réglée sur **Inclure la position du nœud**, ses annonces diffuseront aussi cette position par les ondes à tous les nœuds à portée. Dès que la radio la signale, Meshloom l’envoie à Community, avec votre code si vous l’avez choisi (arrondie à environ 1 km sauf si vos annonces la diffusent, voir plus bas). La confirmation indique que la position est en cours d’envoi, et la bannière disparaît quelques secondes plus tard. C’est seulement une fois qu’elle est acceptée par Community que Meshloom publie de nouveau son état et que tout ce qui précède revient, sans redémarrage. Si Community est injoignable, l’attente continue et Meshloom réessaie après 1 minute, 5 minutes et 30 minutes, puis toutes les 30 minutes tant que Community attend la position.
- **En savoir plus** explique pourquoi, et propose le même choix ou **Quitter Community**, qui est la désinscription habituelle (voir [Quitter Community](#quitter-community)).

Meshloom vérifie la position dès qu’il reconnaît la radio, avant d’envoyer quoi que ce soit à Community. Si la radio est déconnectée, ou pas encore reconnue après une reconnexion, Meshloom garde le dernier état connu, y compris après un redémarrage : la bannière ne va et vient pas pendant que la radio se reconnecte, et rien n’est envoyé à Community avant son retour. Retirer la position de la radio (la remettre à `0, 0`) remet aussitôt Community en attente.

## Installations neuves

Une **base de données toute neuve** démarre avec Community désactivé : le rejoindre est votre choix, fait dans **Réglages → Meshloom Community**. Aucune variable d’environnement ne l’active, ne fixe le code ni ne change les serveurs Community, qui sont fixes (`mqtt.meshloom.app` et `api.meshloom.app`).

`MESHLOOM_COMMUNITY`, `MESHLOOM_COMMUNITY_IATA`, `MESHLOOM_COMMUNITY_BROKER_HOST` et `MESHLOOM_COMMUNITY_API_BASE` ne sont plus lues. Sur une installation existante qui définit encore `MESHLOOM_COMMUNITY_IATA`, son code est recopié une seule fois dans les réglages, au premier démarrage après la mise à jour, pour que Community garde la région qu’il connaît ; l’activation de Community reste telle qu’elle était. Meshloom journalise ensuite un avertissement à chaque démarrage tant qu’une de ces variables est définie : supprimez-les.

Voir [Variables et réglages](/docs/deep/environment/).

## Ce qui quitte votre machine

Avec Community activé, votre serveur envoie :

- Les **paquets bruts**, tels qu’ils circulent par les ondes, avec la force du signal, le nom de votre radio et sa clé publique. Les messages des salons privés et les messages directs restent chiffrés. Le texte de vos conversations ne passe jamais par ce chemin.
- La **position de votre radio**, si elle en a une, avec votre code si vous l’avez choisi : quand vous rejoignez ou changez de région, puis d’elle-même quand la radio signale une nouvelle position ou une nouvelle **Source de position des annonces** (ce renvoi ne compte pas comme un changement de code). La radio les signale quand elle se connecte ou se reconnecte, quand Meshloom règle sa position et quand ce réglage change, pas à chaque mouvement du GPS : une radio qui se déplace avec son GPS actif envoie sa nouvelle position à la reconnexion ou au changement de réglage suivant. Quand la radio revient après une coupure, Meshloom renvoie sa position même si elle n’a pas changé, une fois par heure au plus. Avant de l’envoyer de lui-même, Meshloom demande à Community si cette radio est partie, depuis une autre application par exemple : si oui, ou si Community ne répond pas, rien n’est envoyé. Rejoindre ou changer de région dans Meshloom enregistre de nouveau la radio. Elle est **exacte seulement si la radio la diffuse déjà** dans ses annonces (**Inclure la position du nœud**). Sinon elle est **arrondie à environ 1 km** (deux décimales). Community s’en sert pour déduire votre région, ou pour vérifier le code que vous avez choisi, et **l’affiche sur sa carte publique** (Live, annuaire) : la position exacte est celle que vos annonces rendent déjà publique, la position arrondie place votre observateur près de sa commune, pas à son adresse. Une radio sans position n’en envoie aucune, et Community attend alors qu’elle en ait une (voir « En attente de position » plus haut).
- Un **message d’état**, à l’ouverture de la connexion puis toutes les cinq minutes : le nom de votre radio, sa clé publique, son modèle, sa version de firmware et ses paramètres radio (fréquence, largeur de bande, facteur d’étalement, taux de codage), la version de Meshloom, et les compteurs de la radio quand elle les fournit. Quand Community attend une position, il le dit aussi (`state: waiting_for_position`), et il est republié dès que cela change.
- Des **requêtes d’annuaire.** Pour nommer un saut ou dessiner une zone de localisation RF, votre serveur interroge Community sur les nœuds concernés. Le navigateur ne parle jamais à Community lui-même : c’est votre serveur qui relaie. Les sauts d’un seul octet ne sont jamais envoyés.
- La **position de votre radio pour les codes proposés**, arrondie à 1 km environ, quand vous cliquez sur **Proposer des codes**, y compris quand Community est désactivé (elle apparaît dans les journaux d’accès de Community avec votre adresse IP) : voir [Codes proposés](#codes-proposés).
- Les **noms de salons hashtag.** Quand vous créez ou adoptez un salon hashtag, ou quand Meshloom en trouve un, son nom (50 au plus à la fois) est ajouté à la liste globale. Les noms ne sont pas regroupés par aéroport. Les clés ne sont pas partagées. Un salon dont la clé ne découle pas de son nom est privé : son nom n’est jamais partagé, même s’il commence par `#`.
- Des **recherches de canaux.** Pour reconnaître un canal inconnu, Meshloom envoie l’identifiant d’un octet du canal pour demander quels noms peuvent correspondre. Si rien ne correspond, il peut aussi envoyer un paquet chiffré de ce canal (une fois par identifiant tant que Meshloom tourne), pour que la communauté essaie d’en retrouver le nom. Seuls les canaux que vous ne pouvez pas lire sont concernés.

Meshloom n’envoie jamais la clé privée de votre radio à Community. Elle sert uniquement à signer les laissez-passer de courte durée qui prouvent à Community qui l’appelle. Quiconque atteint votre Meshloom peut toutefois relire la clé, par l’API et dans la sauvegarde complète (voir [Sécurité](/docs/deep/security/#la-clé-privée-du-nœud)). La clé publique de votre radio est votre compte : changer la clé de la radio démarre un nouvel historique et fait perdre le code associé.

Le Store d'extensions est indépendant de Community : il a son propre interrupteur, activé par défaut, et parle à d'autres serveurs (GitHub, voir [Ce qui quitte votre instance](/docs/deep/plugins/#ce-qui-quitte-votre-instance)). Activer ou désactiver Community ne change rien pour le Store, et inversement.

## Fonctions qui ont besoin de Community

Ces fonctions passent par les serveurs de TwinRocket : elles ne marchent que tant que Community est activé :

- **Meshloom Remote** (**Réglages → Accès à distance**), le relais sur `meshloom.link` ;
- le **partage de liens et de fichiers** (**Réglages → Partage : liens et fichiers**), le service sur `meshl.ink` ;
- le **réveil des téléphones appairés** (voir [Notifications push](/docs/deep/push/#téléphones-appairés)), le relais sur `wake.meshloom.link` ;
- la carte et le flux **Live**, et tout ce que votre radio remonte comme observateur (ci-dessus).

Tant que Community est désactivé, Meshloom Remote et le partage ne peuvent pas être activés : leurs réglages l’indiquent et proposent un bouton vers les réglages Community. Si vous désactivez Community alors qu’ils sont activés, ils se **mettent en pause** : Meshloom cesse aussitôt de contacter le relais et le service de partage, vos appareils ne peuvent plus ouvrir l’instance de l’extérieur, aucun nouveau lien ni fichier ne peut être partagé, et les liens et photos partagés ne s’affichent plus. Les téléphones appairés ne sont plus réveillés. Rien n’est supprimé : l’adresse Remote, les appareils autorisés, le choix de partage et les conditions acceptées sont conservés, et les deux reprennent dès que vous réactivez Community. La fenêtre qui confirme le départ de Community le rappelle.

Community a lui-même besoin que ce Meshloom **détienne la clé privée de la radio**, pour signer ce qu’il envoie. Sans elle, rejoindre et tout ce qui précède s’arrêtent avec **la clé de cette radio n’est pas disponible ici** : la radio est atteinte par un [proxy radio](/docs/deep/radio/#proxy-radio), ou son firmware ou un proxy intermédiaire ne donne pas la clé. Branchez la radio directement, ou utilisez le Meshloom qui détient la clé.

## Preuve pour Remote et le partage

Le relais et le service de partage n’acceptent une nouvelle inscription, ou un nouveau lien ou fichier, que d’une instance dont Community connaît la radio et qu’**une autre station a entendue récemment**. Votre serveur demande à Community une courte preuve (une *attestation*) pour la clé de Remote et une autre pour la clé de partage, et la présente à ce service. Le navigateur ne le fait jamais. Le relais qui réveille les téléphones appairés fonctionne de même, avec une troisième clé ; là, c’est le téléphone qui présente la preuve.

- Community n’en donne une que si, dans les **14 derniers jours**, une autre station a entendu une annonce de votre radio. Sinon, Meshloom affiche **Aucune autre station n’a entendu cette radio récemment** : envoyez une annonce flood (ou laissez la radio allumée pour qu’elle s’annonce d’elle-même), puis réessayez.
- Une preuve dure 3 jours. Meshloom la garde, même après un redémarrage, la renouvelle la veille de sa fin et en redemande une aussitôt si le service la refuse. Il n’en demande jamais plus de quelques-unes par heure et attend après un refus (15 minutes si la radio n’a pas été entendue, une heure si cette radio a quitté Community ou a été bannie) : réessayer plus tôt n’y change rien.
- La preuve ne nomme que la clé du service : le relais et le service de partage ne savent pas de quelle radio il s’agit. **Community garde un registre confidentiel** de la radio qui a obtenu une preuve pour chaque clé de service, avec ses dates, pendant un an après la fin de la preuve, même si vous partez. Il n’est jamais public et ne sert qu’à répondre à une demande d’une autorité compétente (voir la politique de confidentialité de [meshloom.app](https://meshloom.app)).
- Une instance inscrite à Remote avant le 10 novembre 2026 peut continuer à s’inscrire sans preuve jusqu’au 31 janvier 2027 : si Community ne peut pas en donner une, Remote continue de marcher.

Désactiver Community fait oublier à Meshloom les preuves qu’il détient.

## Quitter Community

**Quitter Meshloom Community** (dans les réglages, ou **Quitter Community** dans l’explication de la bannière d’attente) demande d’abord confirmation, dans une courte fenêtre qui donne l’adresse de confidentialité ci-dessous. Ce que le départ implique :

- les paquets déjà remontés par votre radio restent dans les statistiques de Community, sous le nom de votre radio ;
- la position de votre radio est supprimée de Community ;
- si les annonces de votre radio diffusent sa position, elle reste visible sur la carte comme celle de tout autre nœud entendu sur le mesh ;
- Meshloom Remote et le partage de liens et de fichiers se mettent aussi en pause (voir [Fonctions qui ont besoin de Community](#fonctions-qui-ont-besoin-de-community)) ;
- le registre confidentiel des preuves données pour Remote et le partage est gardé un an après la fin de chaque preuve (voir [Preuve pour Remote et le partage](#preuve-pour-remote-et-le-partage)) ;
- Community garde une archive de ce qu’il a reçu de votre radio (paquets, messages d’état, positions). Elle n’est jamais publique et elle est gardée un an. Le départ arrête la collecte à ce moment-là : ce qui a été reçu avant reste dans l’archive jusqu’à un an après sa réception ;
- pour tout faire supprimer, archive comprise, écrivez à [privacy@meshloom.app](mailto:privacy@meshloom.app).

Vous pouvez aussi indiquer pourquoi vous partez (vie privée, pas utile, problème technique, autre) ; c’est facultatif. Une fois le départ confirmé, Meshloom envoie une dernière requête à Community pour enregistrer la désinscription, avec la raison si vous en avez donné une : Community supprime la position de votre radio, efface son état sur le broker (aussitôt, ou peu après) et refuse cette radio jusqu’à ce qu’elle rejoigne de nouveau. Meshloom coupe ensuite tout, comme décrit ci-dessous.

Si Community ne confirme pas dans les 5 secondes, **vous quittez quand même**, et les réglages affichent **Suppression non confirmée** avec un bouton **Réessayer**. Meshloom ne renvoie jamais la désinscription de lui-même, même après un redémarrage : seul ce bouton le fait, et l’envoyer deux fois est sans conséquence. Il faut la même radio, car la requête est signée avec sa clé ; si Meshloom ne sait pas quelle radio est partie (elle était déconnectée et n’avait jamais publié), le bouton ne peut rien : écrivez à [privacy@meshloom.app](mailto:privacy@meshloom.app). Rejoindre de nouveau rend la chose inutile : Community lève la désinscription quand vous rejoignez de nouveau.

**Désactiver Community coupe toute connexion à Community** (`*.meshloom.app`), immédiatement et sans redémarrage, avec les exceptions décrites au premier point, dans la vérification des versions ci-dessous, dans [Quitter Community](#quitter-community) (le bouton **Réessayer**) et dans [Codes proposés](#codes-proposés) :

- l’état de votre nœud sur le broker passe à `offline` puis est effacé, avant la fermeture de la connexion MQTT, pour qu’il ne reste pas affiché en ligne. Quand Community a confirmé la désinscription, il efface lui-même cet état (aussitôt, ou peu après), et Meshloom ne fait aucune autre tentative ; de même quand la requête de désinscription a expiré, car Community l’a peut-être enregistrée (utilisez **Réessayer**). Sinon, si le broker est injoignable à ce moment-là, rien ne peut être envoyé : le broker marque alors lui-même le nœud `offline` quand il s’aperçoit que la connexion est perdue, et cet `offline` resterait. C’est la **seule connexion que Meshloom fait de lui-même après votre départ**, et seulement quand Community n’a sûrement pas reçu la désinscription : Meshloom se reconnecte au broker, seul, pour effacer cet état restant et rien d’autre (ni paquet, ni état, ni autre requête). Il essaie 6 fois au plus en 13 heures environ (après 1 minute, puis 5 minutes, 15 minutes, 1 heure, 4 heures et 8 heures), tient compte d’un redémarrage entre-temps, et abandonne définitivement au bout de 24 heures. Une fois l’état effacé, ou l’abandon acté, plus rien ne se connecte à Community ;
- le flux Live se ferme, et les requêtes Community encore en cours sont annulées ;
- les compteurs « entendu par » et le test radio indiquent que Community est désactivé au lieu d’afficher un résultat vide.

Changer le code IATA efface de la même façon l’état laissé sous l’ancien code, avec la même reprise unique si le broker est injoignable : l’ancien état est d’abord effacé, puis Community enregistre le nouveau code, et alors seulement Meshloom se reconnecte avec lui. Avec une région automatique, Community répond d’abord le nouveau code ; Meshloom efface ensuite l’ancien état et se reconnecte. Si cette réponse se perd, Meshloom redemande jusqu’à en avoir une. Si Community refuse le nouveau code, votre nœud repasse en ligne sous l’ancien. Arrêter ou redémarrer Meshloom marque le nœud `offline`. Si le code change pendant que Meshloom est arrêté (une base restaurée, par exemple), ou si Community est désactivé entre-temps, l’état laissé sous l’ancien code est effacé au démarrage suivant, avec la même reprise unique. Il en va de même une fois après la mise à jour sur une installation qui utilisait son propre broker par `MESHLOOM_COMMUNITY_BROKER_HOST` : l’état laissé sur ce broker est effacé, puis Meshloom publie sur `mqtt.meshloom.app`. Rejoindre de nouveau avec le même code annule une reprise en attente : l’état redevient le vôtre.

**Community désactivé ne veut pas dire zéro trafic réseau.** Ceci continue :

- chaque Meshloom, membre ou non, demande la dernière version à Community (`GET /v1/meshloom/latest` sur `api.meshloom.app`) une fois toutes les 6 heures. Votre adresse IP parvient à Community et rien d’autre n’est envoyé : ni clé, ni identifiant, ni position. Tant que Community est injoignable, les nouvelles versions ne sont pas découvertes et rien ne s’installe automatiquement ;
- Web Push et les intégrations que vous configurez appellent leurs propres serveurs ;
- un clic sur **Proposer des codes** envoie à Community la position arrondie de votre radio (voir [Codes proposés](#codes-proposés)) ;
- les e-mails d’alerte partent par le serveur de messagerie que vous avez configuré. Le logo de Meshloom est inclus dans l’e-mail : l’ouvrir ne charge rien depuis `meshloom.app` ;
- les fonds de carte sont chargés par votre navigateur chez leurs fournisseurs (OpenStreetMap, CARTO, OpenTopoMap, Esri).

## Si votre radio est partie depuis une autre application

Une autre application qui utilise la même radio peut lui faire quitter Community. Meshloom l’apprend au moment d’enregistrer la radio de lui-même, par exemple quand elle se connecte. **Réglages → Meshloom Community** affiche alors **Cette radio a quitté Community depuis une autre application**. Meshloom ne la réenregistre pas de lui-même : cliquez sur **Rejoindre de nouveau** si vous voulez revenir, avec la même région. Si vous connectez une autre radio, le message disparaît.

## Si votre radio est bannie

L’équipe de Meshloom Community peut bannir une radio qui se comporte mal. Community refuse alors cette radio : elle n’accepte plus ses paquets, son statut, ses changements de code ni ses noms de hashtags, et ne lui ouvre plus le flux Live. Meshloom s’en aperçoit au premier refus (y compris une connexion refusée par le broker : Meshloom demande alors une fois à Community si la radio est bannie) et cesse d’essayer, pour ne pas inonder Community de requêtes vouées à l’échec : plus de nouvelle connexion au broker, plus de flux Live, plus de mise à jour du code ni des hashtags. Tout le reste de Meshloom continue de fonctionner, et vous pouvez toujours quitter Community.

**Réglages → Meshloom Community** affiche alors **Radio bannie de Meshloom Community**, et l’onglet Live le dit dans son bandeau. Si vous pensez qu’il s’agit d’une erreur, écrivez à [ban@meshloom.app](mailto:ban@meshloom.app). Meshloom revérifie de lui-même au bout de 12 heures (et retrouve aussitôt le bannissement s’il est toujours en place), au prochain redémarrage, ou quand vous agissez dans les réglages de Community (rejoindre, changer de code).

## Dans l’interface

**Réglages → Meshloom Community** permet de rejoindre ou de quitter, de garder la région automatique ou de choisir un code, de voir si le service de publication est connecté, et de lire votre contribution (paquets uniques sur 24 heures et 7 jours, et votre rang dans votre région) à côté des totaux de la communauté. Quand Community attend une position, les réglages l’indiquent et n’affichent pas les statistiques.

Le détail « entendu par » et le test radio ne mesurent de distance que vers les observateurs dont la position exacte est connue. Un observateur qui publie une position arrondie apparaît quand même sur leurs cartes, mais sans distance, et il ne bat jamais le record de l’oreille la plus lointaine. Exception : si votre radio a entendu l’annonce de cet observateur avec sa position (même clé publique), Meshloom utilise cette position exacte, et l’observateur compte alors dans les distances. Un observateur qui ne publie aucune position peut être placé sur la carte d’après une annonce locale portant le même nom, mais un nom ne prouve pas l’identité : il n’a pas de distance non plus.

Voir [Variables et réglages](/docs/deep/environment/) et [Sécurité](/docs/deep/security/).
