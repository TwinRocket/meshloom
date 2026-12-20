---
title: Essayer la pré-version
description: Installer une version candidate de Meshloom ou y passer en une commande, et comment revenir en arrière.
level: start
order: 2.9
---

Une pré-version (une version candidate, `5.0.0-rc.1` par exemple) est la prochaine version avant qu’elle soit finale. Elle peut avoir des bugs qu’une version stable n’aurait pas. Une machine n’en reçoit que si vous lancez la commande ci-dessous ou l’installeur d’une pré-version sous Windows, si vous [changez sa source de paquets](#changer-la-source-de-paquets) ou si vous choisissez la [bêta](#choisir-la-bêta-dans-meshloom).

La période de pré-version de la 5.0 est terminée : la 5.0.0 est sortie. Si votre machine fait encore tourner une version candidate de la 5.0.0, voir [Après la version finale](#après-la-version-finale).

## Avant de commencer

Copiez d’abord vos données, ou essayez la pré-version sur une nouvelle instance. Si vous venez de la 4.18, lisez [Passer de la 4.18 à la 5.0](/docs/upgrade-4-18/). Ce qui change et les limites connues sont dans les [notes de version](https://github.com/TwinRocket/meshloom/releases).

## Installer la pré-version ou y passer

Collez ceci dans un terminal :

```bash
/bin/bash -c "$(curl -fsSL https://get.meshloom.app/next)"
```

C’est l’installateur habituel, avec les mêmes questions. Quand aucune pré-version n’est ouverte, il le dit et ne change rien.

Il fonctionne avec les paquets `apt` et `dnf` sur les machines 64 bits, et avec Docker. Les machines 32 bits n’ont pas de paquet : Docker y couvre l’ARMv7. L’ARMv6 et le x86 32 bits n’ont pas d’image.

Sous Windows, téléchargez **Meshloom-Setup.exe** de la pré-version sur la [page des versions](https://github.com/TwinRocket/meshloom/releases) : voir [Sous Windows](/docs/install/#sous-windows).

## Choisir la bêta dans Meshloom

Avec un paquet Linux, une installation Docker faite par l’installateur ou l’installeur Windows, ouvrez **Réglages > Mises à jour** et choisissez **Bêta** : la page propose alors les pré-versions, puis la version finale dès sa sortie. Faites d’abord une [sauvegarde complète](/docs/backup/). Ce changement n’installe rien par lui-même, sauf si les mises à jour automatiques sont activées.

Choisissez **Stable** pour revenir. Meshloom n’installe jamais une version plus ancienne : la machine garde sa pré-version jusqu’à la sortie de la version finale.

Avec les **mises à jour automatiques**, les pré-versions s’installent aussi, tout de suite si vous choisissez la bêta pendant les heures choisies. Si la machine était déjà sur la bêta, par la commande ci-dessus par exemple, les mises à jour automatiques attendent que vous confirmiez la bêta sur cette page. Installer à la main reste possible.

S’il n’y a pas de choix, la page dit pourquoi : l’add-on Home Assistant, un conteneur que vous gérez vous-même, une copie du code et les paquets 32 bits n’ont pas de bêta. Une installation Docker plus ancienne demande seulement de relancer l’installateur une fois.

## Passer à une pré-version plus récente

Sur la bêta, **Réglages > Mises à jour** la propose. Vous pouvez aussi relancer la même commande. Sur stable, la page n’annonce pas les pré-versions. Elle ne propose jamais de revenir à la 4.18.

Avec Docker, la commande met aussi l’assistant de mise à jour sur le [canal bêta](/docs/deep/install-paths/#canal-de-mise-à-jour), sauf si vous aviez déjà choisi un canal ou verrouillé le canal bêta : la mise à jour suivante installe la pré-version la plus récente, ou la version finale une fois sortie.

## Après la version finale

**Réglages > Mises à jour** propose la version finale, et la machine reste sur la pré-version tant que vous n’acceptez pas.

- **Docker :** la mise à jour épingle cette version finale. La machine reste sur le canal bêta si elle y était : une mise à jour ultérieure peut installer la pré-version suivante.
- **Paquet `apt` ou `dnf` :** la machine reste sur la source de paquets des pré-versions. Cette source sert la version finale jusqu’à la sortie de la pré-version suivante. Dès lors, une mise à jour, depuis **Réglages > Mises à jour** ou avec `apt upgrade` ou `dnf upgrade`, installe cette pré-version.

Pour suivre de nouveau les versions stables, choisissez **Stable** dans **Réglages > Mises à jour**. Si la page ne propose pas de choix, ou pour le faire depuis la machine :

1. **Docker seulement :** revenez d’abord sur le canal stable. Si la commande répond `Unit meshloom-compose-channel-stable.service not found`, votre assistant de mise à jour n’a pas de canaux : sautez cette étape.

   ```bash
   sudo systemctl start meshloom-compose-channel-stable.service
   ```

2. Lancez la commande d’installation habituelle, une fois la version finale sortie :

   ```bash
   /bin/bash -c "$(curl -fsSL https://get.meshloom.app)"
   ```

La commande d’installation remet la source de paquets sur la source stable, et installe la version finale si la machine est encore sur une pré-version, avec `apt` comme avec `dnf` (elle met à jour un paquet `rpm` installé et installe `bubblewrap` s’il manque, pour que les extensions gardent leur isolation). Avec Docker, elle épingle la version finale et garde le canal choisi.

Pour ne remettre que la source de paquets, voir [Changer la source de paquets](#changer-la-source-de-paquets).

## Changer la source de paquets

Pour un paquet `apt` ou `dnf`, à partir de Meshloom 5.1.1. Cela change les versions que la machine suit et n’installe rien ; mettez ensuite à jour comme d’habitude :

```bash
sudo /usr/lib/meshloom/set-channel stable   # versions stables
sudo /usr/lib/meshloom/set-channel beta     # pré-versions, puis la version finale
```

De retour sur les versions stables, la machine garde sa pré-version jusqu’à la sortie d’une version stable plus récente : rien n’est rétrogradé par une mise à jour depuis Meshloom, `apt upgrade` ou `dnf upgrade`. `dnf distro-sync` fait exception : il revient à la version de la source, ne le lancez donc pas à ce moment-là. La commande ne modifie que la source écrite par l’installeur, et ne touche ni à un miroir ni à une source que vous avez modifiée. La bêta n’est pas disponible sur les machines 32 bits.

Pour interdire la bêta sur une machine :

```bash
sudo systemctl mask --now meshloom-channel-beta.path meshloom-channel-beta.service
```

Sur une version plus ancienne, modifiez la source vous-même :

```bash
sudo sed -i 's# testing main# stable main#' /etc/apt/sources.list.d/meshloom.list   # apt
sudo sed -i 's#/rpm/testing/#/rpm/#' /etc/yum.repos.d/meshloom.repo                 # dnf
```

## Revenir en arrière

Deux possibilités :

- Utilisez une nouvelle instance, et gardez celle-ci telle quelle.
- Restaurez votre propre copie des données sur une installation neuve de la version stable d’où vous venez. Depuis la 4.18, les étapes sont dans [Revenir à la 4.18](/docs/upgrade-4-18/#revenir-à-la-418).

Ne lancez jamais un script d’installation de la 4.18 (une copie de son `install.sh` que vous auriez gardée) sur une machine en pré-version ou en 5.0. Il ne les connaît pas, et peut démarrer la 4.18 sur la base migrée, sans demander le compte de la 5.0. Avec un paquet, lancé depuis un compte `sudo`, il peut aussi réécrire `/etc/meshloom/meshloom.env` et perdre les lignes que vous y avez ajoutées. Relancer `get.meshloom.app/next` remet la pré-version. L’installateur servi depuis la 5.0.0 refuse de descendre sous une pré-version ou une 5.0 installée, et ne change rien.
