---
title: Autres chemins d’installation
description: Docker, systemd, Portainer, et un dépôt cloné pour le développement.
level: deep
order: 12
---

L’installateur en une ligne décrit dans [Installation](/docs/install/) couvre le cas courant. Cette page explique ce qu’il fait, puis traite Docker à la main, Portainer, et l’exécution depuis une copie du code.

## Ce que fait l’installateur

```bash
/bin/bash -c "$(curl -fsSL https://get.meshloom.app)"
```

Utilisez `/bin/bash -c` plutôt qu’un tube vers `bash` : le script pose des questions et a besoin de votre terminal. Il demande une langue (français ou anglais), puis comment Meshloom doit fonctionner :

- **Installer comme service en arrière-plan** (Linux uniquement, recommandé). Il démarre avec la machine.
- **Lancer avec Docker.** Meshloom tourne dans un conteneur.
- **Seulement ouvrir Meshloom dans un navigateur.** Rien n’est installé. À choisir si Meshloom fonctionne déjà sur une autre machine.

Vous ne choisissez jamais la connexion à la radio ici. USB, réseau ou Bluetooth se choisit plus tard dans l’interface web (voir [Transports radio](/docs/deep/transports/)). La seule question sur la radio que l’installateur peut poser concerne Docker et l’USB : s’il trouve un seul port série, il le relie au conteneur ; s’il en trouve plusieurs, il demande lequel.

### En service en arrière-plan

L’installateur choisit la première méthode qui fonctionne sur votre machine :

1. **Un paquet signé du dépôt Meshloom** (`apt` ou `dnf`), s’il en existe un pour votre processeur.
2. **Un paquet téléchargé depuis la page des versions**, installé avec `apt` ou `dnf`.
3. **Une copie du code** : s’il n’y a pas de paquet pour votre système, il copie le code de la dernière version avec `git` dans un dossier (par défaut `~/meshloom`) et lance `install_service.sh` depuis ce dossier.

Une installation par paquet crée :

- un service systemd nommé `meshloom`, exécuté par un utilisateur dédié `meshloom` qui peut utiliser les périphériques série et Bluetooth ;
- le programme dans `/opt/meshloom`, que le service peut lire mais pas modifier ;
- le fichier de réglages `/etc/meshloom/meshloom.env`, où `MESHCORE_DISABLE_PLUGINS=true` (commenté par défaut) verrouille toutes les extensions, conservé tel quel quand vous mettez à jour ou relancez l’installeur ;
- la base de données et vos données dans `/var/lib/meshloom`.

Le paquet recommande aussi bubblewrap, qui enferme les extensions dans un bac à sable (voir [Extensions](/docs/deep/plugins/)), et le service peut lancer au plus 512 processus et fils d’exécution au total, extensions comprises.

Vérifiez avec :

```bash
sudo systemctl status meshloom
```

Meshloom écoute sur le port 8000 de tous les réseaux de la machine.

Une installation par copie du code s’exécute sous votre propre utilisateur depuis ce dossier, et sa base est `data/meshcore.db` dans le dossier. Elle ne se met pas à jour depuis l’interface : mettez-la à jour à la main (voir plus bas).

### Avec Docker

L’installateur demande où ranger le fichier Compose (par défaut `~/meshloom`), puis y écrit :

- `docker-compose.yml`, avec le port 8000, un dossier `./data` pour la base et, s’ils sont trouvés, la radio USB et la connexion système du Bluetooth (D-Bus) ;
- `.env`, qui contient `MESHLOOM_IMAGE`, l’image à lancer.

Sur une nouvelle installation avec une radio USB, Meshloom tourne dans le conteneur sous l’utilisateur 10001 plutôt que root (`MESHLOOM_RUN_AS_USER`, voir plus bas). Retirez cette ligne si vous passez au Bluetooth ou si la radio ne répond plus.

Un `docker-compose.yml` existant est d’abord sauvegardé. Si vous l’aviez modifié, l’installateur propose de conserver vos modifications.

#### Canal de mise à jour

L’assistant de mise à jour suit l’un de ces deux canaux : **stable** (versions finales seulement, par défaut) ou **bêta** (versions candidates, puis la version finale). Changer de canal n’installe rien et ne revient jamais à une version plus ancienne : après un retour sur stable, la machine garde sa version jusqu’à la sortie d’une version stable plus récente. Relancer l’installateur garde le canal et ne fait jamais passer à une version candidate : sur bêta, elles arrivent avec les mises à jour.

Sur l’hôte, changez de canal avec l’une de ces commandes. La seconde affiche le résultat :

```bash
sudo systemctl start meshloom-compose-channel-beta.service     # ou meshloom-compose-channel-stable.service
cat ~/meshloom/update-status/channel.json
```

Pour interdire le canal bêta sur cette machine, quoi que choisisse un administrateur dans Meshloom :

```bash
sudo systemctl mask --now meshloom-compose-channel-beta.path meshloom-compose-channel-beta.service
```

Un assistant installé par Meshloom 5.1.0 ou plus ancien n’a pas de canal : relancez l’installateur pour le mettre à jour.

#### Retirer l’assistant de mise à jour

Avant de supprimer la pile, ou pour la mettre à jour à la main désormais :

```bash
for unit in update channel-stable channel-beta; do sudo systemctl disable --now meshloom-compose-$unit.path; done
sudo rm -rf /etc/systemd/system/meshloom-compose-* /usr/lib/systemd/system/meshloom-compose-* /usr/lib/meshloom/compose-update /etc/meshloom/compose-update.env /var/lib/meshloom-compose-update
sudo systemctl daemon-reload
```

## Lancer `install_service.sh` soi-même

Depuis une copie du code :

```bash
bash scripts/setup/install_service.sh
```

Il faut `uv` et Python 3.13 ou plus récent. Si le Python du système est plus ancien, `uv` en télécharge un adapté de lui-même. Le script demande s’il faut construire l’interface avec Node.js 22.12 et npm 10 ou plus récents, ou en télécharger une toute prête. Il écrit ensuite `/etc/systemd/system/meshloom.service`, le démarre sous votre utilisateur, et donne à cet utilisateur l’accès aux périphériques série et Bluetooth.

On peut le rejouer après une mise à jour du code : il arrête le service, réécrit l’unité, recharge systemd et le redémarre. Il ne configure ni des extensions ni un mot de passe. Pour définir des variables, voir [Variables et réglages](/docs/deep/environment/).

Pour mettre à jour une telle installation, récupérez le nouveau code, puis relancez le script. Il installe les dépendances, reconstruit ou télécharge l’interface, et redémarre le service. Une copie faite par l’installateur est figée sur une version : remplacez `X.Y.Z` par le numéro de la dernière version, affiché sur la [page des versions](https://github.com/TwinRocket/meshloom/releases).

```bash
cd ~/meshloom
git fetch --depth 1 origin tag X.Y.Z
git checkout X.Y.Z
bash scripts/setup/install_service.sh
```

Si vous avez cloné vous-même la branche `main`, `git pull` remplace les deux lignes `git`.

## Docker à la main

L’image est `ghcr.io/twinrocket/meshloom`. Le dépôt contient `docker-compose.example.yml`. Ses éléments principaux :

- `image: ${MESHLOOM_IMAGE:-ghcr.io/twinrocket/meshloom:latest}`. Sans fichier `.env`, elle suit `:latest`. Pour rester sur une version précise, écrivez la ligne `MESHLOOM_IMAGE=ghcr.io/twinrocket/meshloom:X.Y.Z@sha256:...` dans un fichier `.env` à côté. Chaque version publie ses empreintes dans un fichier `OCI-DIGESTS` signé.
- `ports: "8000:8000"`.
- `./data:/app/data`, pour la base de données.
- `devices:`, pour donner une radio USB au conteneur. Le fichier contient un chemin d’exemple qui n’existe pas sur votre machine : remplacez-le par le chemin de votre radio, ou supprimez les deux lignes si votre radio est en réseau ou en Bluetooth, sinon le conteneur ne démarre pas. La radio elle-même se choisit dans l’interface web.
- `MESHCORE_DATABASE_PATH: data/meshcore.db`, et `restart: unless-stopped`.

Le conteneur tourne par défaut sous root. Pour le faire tourner sous l’utilisateur numéro 10001, définissez `MESHLOOM_RUN_AS_USER: "10001"`. Au démarrage, le conteneur confie `./data` à cet utilisateur et lui donne les groupes des périphériques série. Si la radio reste inaccessible ainsi, Meshloom reste sous root et écrit un avertissement dans son journal. Sous l’utilisateur 10001, Meshloom ne garde que les deux droits nécessaires pour exécuter les extensions sous leur propre compte (`CAP_SETUID`, `CAP_SETGID`). Ce mode est celui des nouvelles installations Docker avec une radio USB. Il vous protège contre les erreurs et contre les extensions, qui ne reçoivent jamais ces droits. Il n’arrête pas une vraie attaque contre Meshloom lui-même : quelqu’un qui prend le contrôle du processus Meshloom pourrait s’en servir pour redevenir root dans le conteneur, mais pas sur l’hôte. Aucun réglage ne retire ces droits tout en gardant les extensions sous leur propre compte. Sans la ligne, Meshloom tourne entièrement sous root, ce qui n’est pas plus sûr. Avant d’ouvrir Meshloom sur Internet, lisez [Sécurité](/docs/deep/security/). À ne pas utiliser avec le Bluetooth, qui demande une mise en place manuelle plus poussée, décrite dans [Transports radio](/docs/deep/transports/).

Les extensions tournent dans le conteneur sous les numéros d’utilisateur 40000 à 49999 (voir [Extensions](/docs/deep/plugins/)). Docker ne traduit pas les numéros d’utilisateur sauf si vous activez `userns-remap` : sur l’hôte, ce sont donc les mêmes numéros. Meshloom écarte un numéro qui a un compte dans le conteneur, mais il ne voit pas les comptes de l’hôte : si l’hôte utilise des numéros de cette plage (souvent via un annuaire comme LDAP), les processus d’une extension et les fichiers qu’elle laisse dans des dossiers partagés avec l’hôte appartiennent là-bas à ce compte. Laissez cette plage libre sur l’hôte, ou activez `userns-remap`.

Plusieurs conteneurs Meshloom sur un même hôte partagent aussi ces numéros. Chaque Meshloom note les numéros qu’il utilise dans un dossier `.meshloom-plugin-uids` de ses dossiers temporaires (`/tmp`, `/var/tmp`, `/dev/shm`) et ne prend ni ne nettoie jamais un numéro qu’un autre y a noté : deux copies qui partagent `/tmp` ou l’espace IPC (`--ipc=host`) restent séparées. Des copies qui ne partagent rien commencent quand même à des numéros différents. Si vous supprimez définitivement un Meshloom sans que ses dossiers temporaires soient vidés (pas de redémarrage), ses numéros restent pris jusqu’à ce que vous supprimiez ses notes dans `/tmp/.meshloom-plugin-uids` ; Paramètres → Extensions le signale quand un numéro est bloqué ainsi.

Quelques cas à connaître quand plusieurs Meshloom tournent sur un même hôte :

- **Un dossier de données copié.** Le dossier de données contient un fichier `plugin-install-id` qui distingue ce Meshloom des autres. Une copie brute du dossier (pour lancer un second Meshloom) l’emporte avec elle : supprimez `plugin-install-id` dans la copie avant de la démarrer, elle en recevra un nouveau. Si une extension de la copie est ensuite refusée parce que l’original tient son numéro, Paramètres → Extensions nomme la note : supprimez-la si l’original n’existe plus, ou désinstallez puis réinstallez cette extension sur la copie.
- **Processus partagés, dossiers temporaires séparés.** Avec `--pid=host` mais des `/tmp` séparés, les deux Meshloom ne voient pas les notes l’un de l’autre. Ils choisissent rarement le même numéro, mais si cela arrive, une extension de l’un pourrait arrêter les processus d’une extension de l’autre. Partagez aussi `/tmp`, ou ne partagez pas l’espace des processus.
- **Un Meshloom en root et un autre avec `MESHLOOM_RUN_AS_USER` qui partagent `/tmp`.** Le dossier des notes appartient à celui qui a démarré le premier ; l’autre refuse, par sécurité, de lancer les extensions sous leur propre compte. Donnez-leur des dossiers temporaires séparés.
- **Un dossier temporaire plein.** Si une note ne peut pas être écrite (par exemple parce qu’une extension a rempli `/dev/shm`), l’extension ne démarre pas et le journal de Meshloom en donne la raison ; les autres continuent de tourner.

Un fichier Compose écrit à la main ne peut pas être mis à jour depuis l’interface. Le mode Docker de l’installateur ajoute un petit assistant qui tourne sous root sur l’hôte : il fige l’image par son empreinte signée dans `.env` et installe les mises à jour quand vous le demandez dans **Réglages → Mises à jour**. Il ne modifie jamais `docker-compose.yml`. Docker Desktop et Docker sans root n’ont pas cet assistant : la pile suit `:latest`.

## Portainer

Le fichier [`docker-compose.dev.yaml`](https://github.com/TwinRocket/meshloom/blob/main/docker-compose.dev.yaml) du dépôt est prévu pour une pile qui **suit la version en développement** (`main`), avec l’image publiée à chaque modification (`ghcr.io/twinrocket/meshloom:edge`). Dans Portainer, faites-y pointer la pile et chargez les variables de `.env.example` :

```text
MESHLOOM_HTTP_PORT=8123
MESHLOOM_DATA_PATH=/opt/docker/meshloom/data
MESHCORE_DATABASE_PATH=data/meshcore.db
MESHCORE_DISABLE_PLUGINS=false
```

Le fichier publie aussi le port 5001 (`MESHLOOM_PROXY_PORT`), utilisé par le proxy radio une fois activé. `docker-compose.example.yml` ne le publie pas : ajoutez le port vous-même si vous activez le proxy. Pour rester sur les versions publiées, utilisez plutôt `docker-compose.example.yml`.

Rien n’est construit sur votre serveur. L’image est publiée quelques minutes après chaque modification, mais Portainer met la pile à jour dès qu’il voit la modification : il récupère donc en général l’image précédente, et la garde jusqu’à la modification suivante. Pour avoir la dernière, redéployez la pile à la main quelques minutes plus tard : Meshloom récupère l’image la plus récente à chaque déploiement. Portainer Business Edition peut aussi le faire tout seul avec **Force redeployment**.

Les anciennes versions de ce fichier construisaient l’image sur le serveur. Portainer copie chaque nouvelle version par-dessus les anciens fichiers sans supprimer ceux retirés du dépôt, et un tel reste pouvait faire échouer la construction (`npm run build` qui se termine par `exit code: 2`). Une pile bloquée sur cette erreur reçoit le nouveau fichier à sa prochaine mise à jour. Si elle échoue encore, supprimez la pile et recréez-la avec les mêmes variables et le même dossier de données : votre base n’est pas touchée.

Le contact des notifications push se règle dans **Réglages → Notifications**, l’adresse et le port de la radio dans l’interface web. Un nouveau dossier de données vide démarre avec Community désactivé : rejoignez-le dans les réglages. Voir [Meshloom Community](/docs/deep/community/).

## Depuis une copie du code, pour le développement

```bash
uv sync
uv run uvicorn app.main:app --reload --no-proxy-headers
```

`uv sync` crée le `.venv` propre au projet. N’installez pas ces dépendances avec `apt` ni `dnf`. Si `uv run uvicorn` s’arrête sur `ModuleNotFoundError: No module named 'meshcore'`, commencez ici. Voir [Dépannage](/docs/deep/troubleshooting/).

Pour travailler sur l’interface :

```bash
cd frontend
npm install
npm run dev
```

Le serveur de développement écoute sur `http://localhost:5173` et transmet les appels `/api` au port 8000. Pour la production, construisez l’interface une fois, puis démarrez le serveur :

```bash
cd frontend && npm install && npm run build && cd ..
uv run uvicorn app.main:app --host 0.0.0.0 --port 8000 --no-proxy-headers
```

Le serveur sert `frontend/dist` s’il existe, sinon `frontend/prebuilt` (une interface toute prête que `scripts/setup/fetch_prebuilt_frontend.py` télécharge). Si aucun des deux n’existe, il ne sert que l’API. Lancez les contrôles de qualité du dépôt depuis sa racine :

```bash
./scripts/quality/all_quality.sh
```

### Sous Windows

Pour simplement utiliser Meshloom sous Windows, prenez l’[installeur Windows](/docs/install/#sous-windows). Cette partie sert à travailler sur le code.

Meshloom tourne aussi depuis une copie du code sous Windows, dans PowerShell. Installez d’abord [uv](https://docs.astral.sh/uv/) et Node.js, puis construisez l’interface, une commande à la fois :

```powershell
cd frontend
npm.cmd install
npm.cmd run build
cd ..
```

`npm.cmd` plutôt que `npm`, car PowerShell peut refuser d’exécuter des scripts. Démarrez ensuite le serveur avec une option de plus :

```powershell
uv run uvicorn app.main:app --host 0.0.0.0 --port 8000 --no-proxy-headers --loop asyncio:SelectorEventLoop
```

Sans `--loop asyncio:SelectorEventLoop`, les intégrations MQTT ne fonctionnent pas ; le reste fonctionne. Une copie du code n’a pas de mise à jour depuis l’interface : mettez à jour la copie. Les [extensions](/docs/deep/plugins/) n’y sont pas disponibles.

## Base de données et mises à jour

| Installation | Base de données |
|--------------|-----------------|
| Paquet Linux | `/var/lib/meshloom/meshcore.db` |
| Docker | `./data`, monté sur `/app/data` |
| Installeur Windows | `C:\ProgramData\Meshloom\data\meshcore.db` |
| Copie du code | `data/meshcore.db` dans le dossier |

`MESHCORE_DATABASE_PATH` la déplace. Une mise à jour ne remplace jamais votre base : sa structure est mise à niveau au démarrage, étape par étape.

Avec le paquet Linux, les autres comptes de la machine ne peuvent pas lire `/var/lib/meshloom` : utilisez `sudo` pour le consulter ou le copier. Avec l’installeur Windows, seuls les administrateurs peuvent ouvrir le dossier de données : voir [Vos données sous Windows](/docs/install/#vos-données-sous-windows).

À côté de la base, le fichier `secrets.key` contient la clé qui chiffre dans la base les secrets de vos canaux de notification et de vos intégrations (mots de passe, jetons, adresses webhook et Apprise). Meshloom le crée à son premier démarrage, lisible par son seul utilisateur (mode 0600 ; sous Windows, aussi par SYSTEM et les administrateurs), et ne l’affiche jamais. La base seule ne permet pas de déchiffrer ces secrets.

**Déplacer une installation.** Arrêtez Meshloom, puis copiez `meshcore.db` **et** `secrets.key` (le plus simple : tout le dossier de données) au nouvel endroit. Sans `secrets.key`, Meshloom démarre quand même et tout le reste fonctionne, mais chaque canal de notification et chaque intégration qui a un secret enregistré est désactivé et marqué *ne peut pas être déchiffré* : remettez le fichier à côté de la base et redémarrez, ou saisissez ces secrets à nouveau. Meshloom crée alors un nouveau `secrets.key`. La clé ne peut pas être changée, et la perdre ne fait perdre que ces secrets.

À côté de la base, le dossier `share-cache` garde les images partagées que Meshloom a déjà téléchargées (par exemple `/var/lib/meshloom/share-cache`) : un second affichage n’envoie aucune requête. Il contient environ 200 Mio au plus (les images, leur index et le journal de la base ; la limite est approximative), retire d’abord les images vues le moins récemment et garde chacune 1 heure au plus. Une photo chiffrée n’y est gardée que sous forme d’octets scellés, jamais en clair. Le supprimer est sans danger, et les sauvegardes de Home Assistant l’excluent.

Le dossier `share-tmp`, juste à côté, ne contient une image que le temps de la partager : Meshloom la vérifie là (type, taille, dimensions) avant de l’envoyer, puis la supprime, que l’envoi ait réussi ou non. Seul Meshloom peut le lire, il est vidé à chaque démarrage, et les sauvegardes de Home Assistant l’excluent.

La commande de récupération `meshloom-admin` lit le même fichier ; la façon de la lancer pour chaque installation est dans [Comptes et accès](/docs/deep/access/).

**Réglages → Mises à jour** affiche l’état des mises à jour et peut chercher une nouvelle version (**Vérifier maintenant**). Là où c’est pris en charge, il installe la mise à jour depuis une source signée, soit à la demande (**Installer maintenant**), soit tout seul dans une plage horaire et les jours que vous choisissez. Cela fonctionne pour un paquet Linux, pour une pile Docker gérée par l’assistant et pour l’installeur Windows. Une copie du code se met à jour comme décrit plus haut. Ailleurs, mettez à jour à la main :

```bash
sudo apt-get update && sudo apt-get install --only-upgrade meshloom
sudo dnf upgrade --refresh meshloom
sudo docker compose pull && sudo docker compose up -d
```

La première ligne vaut pour Debian, Ubuntu et Raspberry Pi OS, la deuxième pour Fedora et les systèmes proches, la troisième pour Docker.

Avec `apt`, mettez à jour avec `apt-get install`, `apt upgrade` ou `apt-get full-upgrade`, pas avec `apt-get upgrade` : depuis la 5.0 le paquet recommande `bubblewrap`, et `apt-get upgrade` retient un paquet qui en apporte un nouveau, sans erreur. Dans un script, sans terminal, `sudo apt-get -y -o Dpkg::Options::=--force-confold install --only-upgrade meshloom` garde votre `meshloom.env` sans rien demander. Avec `dnf`, si vous installez `bubblewrap` à la main, redémarrez Meshloom ensuite (`sudo systemctl restart meshloom`) : il ne le cherche qu’au démarrage.

Lancé à la main sans `--host`, Meshloom ne répond que sur la machine elle-même, à `http://127.0.0.1:8000`. La page `/docs` documente l’interface de programmation (API). Ce n’est pas ce site.

### La copie faite avant une mise à niveau

Quand une mise à niveau doit changer la structure de votre base, Meshloom en fait d’abord une copie, dans le même dossier, sous un nom qui dit quelle structure elle contient et quelle version l’a faite : par exemple `meshcore.db.schema95.before-5.0.0.db` depuis la 4.18.3, ou `meshcore.db.schema95.before-5.0.0-rc.1.db` sur une version candidate (schéma 87 pour les 4.18.0 à 4.18.2, schéma 95 pour la 4.18.3, la dernière 4.18). Quand un fichier `secrets.key` existe, il est copié aussi, sous le nom `meshcore.db.schema144.before-5.1.0.secrets.key`. Une nouvelle installation, ou un démarrage sans rien à mettre à niveau, ne fait pas de copie.

- **Taille.** La copie est aussi grande que la base, et prend jusqu’à quelques minutes sur un Raspberry Pi avec une grosse base (le journal montre sa progression). Meshloom demande de la place libre dans ce dossier : la taille de la base plus un quart, 64 Mo au minimum.
- **Si la copie échoue.** Meshloom ne met pas à niveau et ne démarre pas, et le journal dit pourquoi et combien de place il lui faut. Votre base reste telle quelle. Libérez de la place et redémarrez. Une mise à niveau ne s’annule pas : Meshloom préfère un démarrage qui attend à une mise à niveau sans retour.
- **Combien.** Trois au plus : la plus ancienne, votre chemin de retour vers la version de départ, la plus récente et, si vous suivez les versions candidates, celle faite depuis votre dernière version finale, gardée jusqu’au démarrage de la version finale suivante. Une quatrième peut rester jusque-là quand Meshloom ne peut pas dire laquelle c’est. Supprimez-les vous-même quand vous n’avez plus besoin de revenir en arrière.
- **Privée.** Chaque fichier n’est lisible que par l’utilisateur de Meshloom (mode 0600). Une copie contient tout ce que contient la base, secrets compris. La sauvegarde complète ne l’inclut pas, et les sauvegardes de Home Assistant la laissent de côté. Si vous sauvegardez vous-même le dossier de données, laissez de côté `meshcore.db.schema*` pour gagner de la place, ou protégez-la comme la base.

### Revenir à une version plus ancienne

Meshloom 5.0 et les suivantes refusent de démarrer sur une base faite par une version plus récente, et n’y touchent pas. **La 4.18 ne le fait pas** : elle ouvre une base migrée par la 5.0 et tourne dessus sans rien dire, donc la copie doit être remise en place avant de démarrer la 4.18. Pour revenir en arrière, remettez la copie. Tout ce qui a été reçu ou modifié depuis la mise à niveau est perdu.

Revenez à la **4.18.3**, la dernière 4.18. Avant de démarrer la 4.18, désactivez les mises à jour automatiques dans ses **Réglages → Mises à jour**, et bloquez le paquet pour que rien ne vous remette en 5.0 : `sudo apt-mark hold meshloom` (avec `dnf`, `sudo dnf versionlock add meshloom`, qui demande l’extension versionlock). Avec Docker, l’image épinglée ci-dessous suffit. Ne lancez pas ensuite la commande d’installation habituelle : elle installe la 5.0 et migre à nouveau votre base. Avec le paquet bloqué, elle peut aussi échouer sur ce paquet.

1. Arrêtez Meshloom.
2. Dans le dossier de données, mettez la copie à la place de la base et supprimez les fichiers qui accompagnent l’ancienne (si les fichiers ne sont pas à vous, ouvrez d’abord un shell root avec `sudo -s` : avec le paquet Linux, `/var/lib/meshloom` est fermé aux autres comptes, donc un `sudo cp` depuis votre shell ne peut pas développer le `*`) :

   ```bash
   cp -p meshcore.db.schema95.before-*.db meshcore.db &&
     rm -f meshcore.db-wal meshcore.db-shm meshcore.db.migration-in-progress \
       meshcore.db.copy-in-progress.lock
   ```

   Le numéro dans le nom est le schéma de la version à laquelle vous revenez : `schema95` pour la 4.18.3, `schema87` si vous revenez à la 4.18.0, 4.18.1 ou 4.18.2. Si plusieurs copies correspondent, ou aucune, la commande échoue et la base reste telle quelle : listez les copies avec `ls meshcore.db.schema*` et nommez celle que vous voulez.

   Pour revenir à une 5.0 ou plus récente, remettez aussi la clé si la copie en a une : `cp -p meshcore.db.schema144.before-5.1.0.secrets.key secrets.key`.
3. Installez l’ancienne version, puis démarrez-la :
   - Docker : dans `.env`, indiquez `MESHLOOM_IMAGE=ghcr.io/twinrocket/meshloom:4.18.3@<empreinte>`, avec l’empreinte du fichier `OCI-DIGESTS` de cette version (elle commence par `sha256:`), puis `docker compose up -d`. Sans l’empreinte, **Réglages > Mises à jour** ne peut pas mettre à jour cette installation.
   - Paquet Linux : téléchargez le paquet sur la [page des versions](https://github.com/TwinRocket/meshloom/releases), puis `sudo apt install --allow-downgrades ./<fichier>.deb` ou `sudo dnf downgrade ./<fichier>.rpm`.
   - Copie du code : `git checkout 4.18.3`, puis relancez `install_service.sh`.
   - Home Assistant : restaurez l’add-on depuis la sauvegarde que Home Assistant propose de faire avant une mise à jour, sans passer par l’étape 2 : elle contient l’ancienne base. Cette sauvegarde est facultative, et sans elle Home Assistant ne peut pas réinstaller un ancien add-on : laissez l’option cochée quand vous mettez à jour. La restauration remplace tout le dossier de l’add-on et supprime les copies, que les sauvegardes laissent de côté.

**Si cette machine est passée par `get.meshloom.app/next` :** avec un paquet Linux, la machine est encore sur la source de paquets des pré-versions, et une mise à niveau installerait une pré-version et migrerait à nouveau votre base. Une fois la 4.18 relancée avec la copie en place, remettez tout de suite la source sur stable, avant tout `apt upgrade` ou `dnf upgrade` :

```bash
sudo sed -i 's# testing main# stable main#' /etc/apt/sources.list.d/meshloom.list   # apt
sudo sed -i 's#/rpm/testing/#/rpm/#' /etc/yum.repos.d/meshloom.repo                 # dnf
```

N’utilisez pas la commande d’installation habituelle pour cela : elle remet aussi la source sur stable, mais installe la 5.0. Gardez le paquet bloqué. Avec Docker, l’épinglage ci-dessus suffit.

Vos bots reviennent tels qu’ils étaient en 4.18, et le fichier `secrets.key` resté dans le dossier n’est simplement pas utilisé. À la prochaine mise à niveau, Meshloom refait une copie et reconvertit les bots.
