---
title: Image Raspberry Pi
description: Écrire une carte avec Meshloom déjà installé, régler le Wi-Fi dans Raspberry Pi Imager, et démarrer.
level: start
order: 2.5
---

L’image publiée est un Raspberry Pi OS Lite 64 bits avec Meshloom déjà installé. Le premier démarrage n’a pas besoin d’Internet.

## Choisir le Pi

| Votre carte | Comment installer |
|---|---|
| Pi 3B / 3B+ / 3A+, Compute Module 3, Zero 2 W, Pi 4, Pi 5 | Cette image. C’est le chemin le plus rapide, et rien d’autre n’est nécessaire. |
| Pi 2, ou un Pi 3 ou plus récent qui tourne déjà sous Raspberry Pi OS 32 bits | Le [one-liner](/docs/install/). Il détecte l’architecture et installe le paquet 32 bits (armhf), qui demande un Raspberry Pi OS basé sur Debian 13 (trixie) ou plus récent. Sur un Raspberry Pi OS 32 bits basé sur Debian 12, écrivez cette image 64 bits sur un Pi 3 ou plus récent ; sinon, passez le système en Debian 13, ou utilisez Docker. |
| Pi 1, Compute Module 1, Zero et Zero W d’origine | Non pris en charge. Ces cartes ont un processeur plus ancien (ARMv6) et aucun paquet n’est construit pour lui. Le one-liner le signale et s’arrête avant de modifier quoi que ce soit. |

Préférez l’image 64 bits sur toute carte qui peut la faire tourner : elle est plus rapide, et le paquet 32 bits est construit sous émulation. Un Pi 2 ne tourne qu’en 32 bits, donc le one-liner est son chemin.

Le paquet 32 bits existe depuis la 4.12.2. Les versions précédentes ne s’installaient pas du tout sur un système 32 bits.

### À quoi s’attendre sur un Pi 2 ou un Pi 3

Personne n’a publié de mesures pour ces cartes : prenez ce qui suit pour ce qu’on sait, pas pour une promesse.

Les deux ont 1 Go de mémoire, et l’essentiel de ce qui paraît lourd dans Meshloom ne l’est pas sur le Pi : la carte, la vue 3D et le flux de paquets sont dessinés par le navigateur dans lequel vous ouvrez l’interface. Le Pi fait seulement tourner le serveur, le lien avec la radio et une base SQLite.

La limite la plus probable est la carte SD. La base est écrite à chaque message et à chaque paquet entendu. Une carte bon marché est lente à cela, et s’use. Si vous comptez laisser un nœud tourner des mois, une bonne carte ou un SSD USB compte plus que la carte Pi.

Le Pi 2 est la carte prise en charge la plus lente, et l’interface s’en ressentira quand l’historique grossira. Si vous l’essayez, dites-nous où cela cesse d’être confortable : personne n’a encore ce chiffre.

## Écrire la carte

Il vous faut un ordinateur avec un lecteur de carte SD et [Raspberry Pi Imager](https://www.raspberrypi.com/software/) **en version 2.0.6 ou plus récente**. Les versions 1.9.x plus anciennes n’appliquent pas les réglages de premier démarrage (cloud-init) de ce système, donc le nom d’hôte, le Wi-Fi et l’SSH seraient ignorés.

1. Allez sur la [page des versions GitHub](https://github.com/TwinRocket/meshloom/releases) et téléchargez `meshloom.rpi-imager-manifest` dans la dernière version. Il est joint un peu après les paquets : patientez si vous ne le voyez pas encore. Inutile de télécharger l’image (`meshloom-rpi-lite-arm64.img.xz`) : le manifeste pointe vers elle, et Imager la télécharge depuis la même version.
2. Ouvrez le manifeste plutôt que l’image : double-cliquez sur `meshloom.rpi-imager-manifest`, ou lancez `rpi-imager --repo chemin/vers/meshloom.rpi-imager-manifest`. Ce fichier indique à Imager comment appliquer vos réglages (`init_format: cloudinit-rpi`). N’utilisez **pas** *Use custom* sur le seul `.img.xz` : Imager 2.x suppose alors qu’il n’y a rien à personnaliser et ignore le Wi-Fi, l’utilisateur et l’SSH.
3. Dans Imager, choisissez votre modèle de Pi, l’entrée Meshloom, puis votre carte.
4. Renseignez le nom d’hôte, l’utilisateur, votre clé SSH si vous en voulez une, et le Wi-Fi. Ces réglages sont écrits sur la carte par Imager. Ils ne sont pas dans le fichier téléchargé.
5. Écrivez la carte, insérez-la dans le Pi et mettez-le sous tension.

Ethernet et Wi-Fi sont tous deux facultatifs au premier démarrage : le Pi démarre même si aucun câble n’est branché ou si le réseau Wi-Fi est indisponible.

## Ouvrir Meshloom

Si un écran est branché sur le Pi, il affiche un message « Meshloom is ready » avec les adresses à utiliser :

```
http://meshloom.local:8000
http://<adresse-ip>:8000
```

Sans écran, utilisez le nom en `.local` depuis un autre appareil du même réseau, ou l’adresse que votre box a donnée au Pi. Le nom en `.local` est le nom d’hôte choisi dans Imager, suivi de `.local` (`meshloom` si vous avez laissé la valeur par défaut). Branchez ensuite la radio et choisissez-la dans **Réglages > Radio** (voir [Premier lancement](/docs/first-run/)).

Sans aucun réseau, ouvrez `http://127.0.0.1:8000` sur le Pi lui-même. La messagerie et la radio fonctionnent hors ligne. Les cartes, Meshloom Community, Web Push et les mises à jour depuis l’application attendent que le Pi puisse joindre Internet.

Les extensions exécutent du code sur la machine : rien ne tourne tant qu’un administrateur n’en ajoute pas, et `MESHCORE_DISABLE_PLUGINS=true` dans `/etc/meshloom/meshloom.env` les verrouille toutes. Voir [Un réseau de confiance](/docs/trust/).

## Image kiosque (écran au mur)

L’image kiosque affiche Meshloom en plein écran sur un écran branché au Pi, avec un compte `kiosk` en lecture seule et sans mot de passe : il lit les messages des canaux, jamais les messages directs, et n’a aucun réglage.

Sur une image kiosque neuve, ou gravée avant la 5.0 une fois mise à jour, l’écran affiche d’abord **Compte administrateur pas encore créé**. Depuis un téléphone ou un ordinateur du même réseau, ouvrez `http://meshloom.local:8000` et créez le compte administrateur. Quelques secondes plus tard, l’écran du mur ouvre Meshloom tout seul, connecté avec le compte kiosque.

L’écran se connecte avec un **jeton d’appareil** que Meshloom écrit sur le Pi, dans `/var/lib/meshloom-kiosk/kiosk.token` : seul l’utilisateur du bureau du Pi peut le lire, le jeton n’apparaît jamais dans une adresse ni dans la liste des programmes en cours, et il ne fonctionne que depuis le Pi lui-même. Aucun réseau de confiance n’est nécessaire. Dans **Réglages → Utilisateurs et accès → Jetons d’API et d’appareil**, un administrateur le voit sous le nom **Kiosk screen** (propriétaire `kiosk`) : **Révoquer** le remplace aussitôt par un nouveau : l’écran est déconnecté, puis se reconnecte avec le nouveau jeton en quelques secondes. Pour garder l’écran déconnecté, désactivez le compte `kiosk` dans **Utilisateurs et accès**. Le jeton n’ouvre que la session de l’écran, sur le Pi lui-même : une copie utilisée depuis une autre machine, ou sur toute autre adresse de l’API, est refusée.

Sur une image kiosque gravée avant la 5.0, redémarrez le Pi une fois après la mise à jour : la session du bureau a alors accès au jeton et l’écran se connecte.

Pour que l’écran du mur s’ouvre sur le Fil (ou sur un autre outil) après un redémarrage, un administrateur règle **Réglages → Navigation → Page de démarrage** : elle s’applique à toutes les sessions, compte kiosque compris, sans SSH. `MESHLOOM_KIOSK_URL` reste une variable d’amorçage du lanceur sur une image montée à la main ; une page de démarrage ne s’applique que si cette adresse n’a pas de partie `#`.

### Mode affichage

Le mode affichage est le Fil conçu pour un écran mural : texte agrandi (25 % de plus que votre propre taille de texte), ni menu ni barre latérale, pas de pastilles de filtre, les derniers messages toujours à l’écran, séparateurs de jours et petite horloge. C’est un **choix d’affichage**, pas un verrou. Trois façons de l’activer :

- le bouton **Mode affichage** dans l’en-tête du Fil, qui demande aussi le plein écran au navigateur quand il l’autorise (un bouton **Quitter** reste en haut à droite) ;
- `#feed?display=1` comme **Page de démarrage** (`feed?display=1`, sans le `#`), la voie qui évite le SSH ;
- `#feed?display=1` à la fin de `MESHLOOM_KIOSK_URL` sur une image montée à la main, par exemple `http://127.0.0.1:8000/#feed?display=1`. Une page de démarrage est ignorée quand l’adresse a une partie `#`.

Ce qui change : les filtres du Fil ne sont pas modifiés et reviennent quand vous quittez le mode. Seuls les canaux sont demandés au serveur (`type=CHAN`), **les messages directs sont masqués** et **les images et GIF ne sont pas chargés**, quoi que dise l’adresse : rien dans le mode ne les réactive. Les lignes ne se cliquent ni ne prennent le focus, et **Quitter** est le seul contrôle restant. Votre choix d’afficher les réactions n’est jamais modifié. Flou et ombres sont désactivés.

**Le mode affichage ne verrouille rien.** Masquer les messages directs décide seulement de ce que cet écran dessine : le navigateur les reçoit toujours, et quiconque peut se connecter peut les lire ailleurs. Ce qui garde les messages directs hors de l’écran, c’est le compte `kiosk` sous lequel tourne l’image, à qui le serveur les refuse ; sous ce compte le Fil n’a pas de puce **Messages directs**, ne demande que les canaux et n’affiche jamais d’erreur à ce sujet (il lit toujours les canaux en sourdine ou en attente, et les paquets de contrôle). Voir [Un réseau de confiance](/docs/trust/).

Dans Home Assistant, le plein écran demande `allowfullscreen` sur le cadre de Home Assistant lui-même : voir [Home Assistant](/docs/deep/home-assistant/).

## Mettre à jour

Quand l’image (ou toute installation par paquet Linux) sait se mettre à jour seule, **Réglages > Mises à jour** propose **Installer maintenant** et une mise à jour automatique facultative. Cela ne met à jour que Meshloom, depuis le dépôt Meshloom signé, jamais tout le système d’exploitation. Les images à partir de la 4.18 sont prêtes pour cela dès la sortie. Sur une image plus ancienne, un seul `sudo apt update && sudo apt install meshloom` l’active.

Si **Réglages > Mises à jour** indique qu’il faut mettre à jour Meshloom à la main, suivez les étapes qu’il montre, ou relancez l’installeur pour qu’il rétablisse l’assistant manquant :

```bash
/bin/bash -c "$(curl -fsSL https://get.meshloom.app)"
```

Les add-ons Home Assistant se mettent à jour dans Home Assistant, pas avec ce bouton.

Meshloom Community est désactivé sur une nouvelle base, comme sur toute autre installation. Vous le rejoignez en saisissant un code d’aéroport dans **Réglages > Meshloom Community** ; rien n’est publié avant.

## Changer de carte

Pour passer Meshloom sur une nouvelle carte ou une autre machine, arrêtez-le (`sudo systemctl stop meshloom`), puis copiez tout le dossier `/var/lib/meshloom` avec `sudo` (seuls le compte `meshloom` et root peuvent le lire), ou au moins `meshcore.db` **et** `secrets.key` : ce fichier déchiffre les secrets de vos canaux de notification et de vos intégrations. Sans lui, ces canaux et intégrations reviennent désactivés jusqu’à ce que vous saisissiez leurs secrets à nouveau (voir [Autres chemins d’installation](/docs/deep/install-paths/#base-de-données-et-mises-à-jour)). L’autre voie est la sauvegarde complète de **Réglages → Base de données** : voir [Sauvegarder la radio](/docs/backup/).
