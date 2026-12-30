## [Unreleased]

### Added

- **A paired phone app can use Meshloom Remote.** An app paired by QR code can now ask for its own remote access, with nothing more to scan. Revoking its token cuts it everywhere; **Revoke every device** and **Replace the key** also cut every paired app's remote access and cancel the pairing codes still waiting. The app has to support it.
- **Meshloom can wake a paired phone.** When a message arrives and the phone app is closed, Meshloom can tell it to come and read, without sending any content. It needs Meshloom Community and an app that supports it, and an administrator can turn it off under **Settings → Notifications → Channels**, on the Web Push card.
- **Paired phone apps get a safer link.** The pairing window also shows the code in text, for an app that cannot scan. An app that supports it can check on your local network that it talks to your Meshloom before sending its token, follow your address changes, revoke itself, and repeat a send whose answer was lost without the message going out twice. It can also mark a conversation read only up to the last message it showed, learn at once that a conversation was read elsewhere, and know which radio Meshloom uses.

### Changed

- **Joining Meshloom Community takes one button.** Your region is worked out from your radio's position, and follows it. You can still choose an airport code. If you already joined, your code stays, and the settings offer to switch to automatic.

### Fixed

- **A radio that comes back is registered again on Meshloom Community.** After it had been used by a phone app that contributes, it stayed without a position or a regional rank until Meshloom restarted.
- **Leaving Meshloom Community from another app is respected.** After a restart or an update, Meshloom could register the radio again on its own. It now asks Community first, and does nothing if this radio has left. The settings then say so, with a **Join again** button.
- **Push notifications: a browser that unsubscribed is removed at once.** Meshloom kept trying it until 15 pushes in a row had failed.
- **Push notifications: a refusal (`401` or `403`) no longer removes your devices.** It comes from the contact address, the server's clock or a firewall, not from the device. Devices stay registered and receive again once the cause is fixed.
- **Unread badges follow your other devices.** A conversation read on another device loses its badge at once in an open Meshloom tab.
- **A cleared unread badge stays cleared.** A slow answer of the server could bring it back.
- **A direct message the radio refused says so.** When it is certain that nothing was sent, Meshloom says it, instead of leaving a doubt.
- **Radio proxy: one message, one row.** An app that tries a direct message again through the radio proxy no longer sends the recipient a second one, and Meshloom keeps one row. Direct messages of 26 bytes or more now go through: the proxy refused them. When nothing was sent (radio disconnected, unknown contact, text too long), the app is told so.
- **Radio proxy: a channel message sent again is shown as sent.** It could stay shown as received. **Resend** also works when the app's clock is wrong.
- **Radio proxy: "Reset path" works.** The app's next messages to that contact go through the whole mesh until a new route is found. The route Meshloom uses does not change. Same for a contact saved without a route.
- **New routes are kept when the radio does not give its private key.** The next direct message went back to the old one. A disconnection during a send no longer loses the route either.
- **A command sent to a room stays out of its conversation.** Repeated by a repeater, it could be stored as a message you sent, password included. If you see one, delete it and change that password.
- **Passwords of repeaters and rooms stay out of the logs.** Setting or reading one from the console, or signing in at `DEBUG` level, wrote it in the logs and in the debug support snapshot. If you shared a log or a snapshot, change those passwords.
- **Accepting another radio no longer hangs.** When the radio changed identity during a short connection loss, Meshloom stayed on "initializing" and had to be killed.
- **A radio that does not answer a send says so clearly.** Meshloom shows that the message may or may not have left, instead of a technical error.

### Français

#### Ajouts

- **Une application mobile appairée peut utiliser Meshloom Remote.** Une application appairée par QR code peut maintenant demander son propre accès à distance, sans rien scanner de plus. Révoquer son jeton la coupe partout ; **Révoquer tous les appareils** et **Remplacer la clé** coupent aussi l’accès à distance de chaque application appairée et annulent les codes d’appairage encore en attente. L’application doit le prendre en charge.
- **Meshloom peut réveiller un téléphone appairé.** Quand un message arrive et que l’application mobile est fermée, Meshloom peut lui dire de venir lire, sans envoyer aucun contenu. Il faut Meshloom Community et une application qui le prend en charge ; un administrateur peut le désactiver dans **Réglages → Notifications → Canaux**, sur la carte Web Push.
- **Un lien plus sûr avec les applications mobiles appairées.** La fenêtre d’appairage montre aussi le code en texte, pour une application qui ne peut pas scanner. Une application qui le prend en charge peut vérifier sur votre réseau local qu’elle parle à votre Meshloom avant d’envoyer son jeton, suivre vos changements d’adresse, se révoquer elle-même et répéter un envoi dont la réponse s’est perdue sans que le message parte deux fois. Elle peut aussi marquer une conversation comme lue seulement jusqu’au dernier message affiché, savoir aussitôt qu’une conversation a été lue ailleurs, et savoir quelle radio Meshloom utilise.

#### Modifications

- **Rejoindre Meshloom Community tient en un bouton.** Votre région est déduite de la position de votre radio, et la suit. Vous pouvez toujours choisir un code d’aéroport. Si vous avez déjà rejoint, votre code reste, et les réglages proposent de passer en automatique.

#### Corrections

- **Une radio qui revient est de nouveau enregistrée sur Meshloom Community.** Après avoir servi à une application mobile qui contribue, elle restait sans position ni rang régional jusqu’au redémarrage de Meshloom.
- **Quitter Meshloom Community depuis une autre application est respecté.** Après un redémarrage ou une mise à jour, Meshloom pouvait réenregistrer la radio de lui-même. Il interroge maintenant Community d’abord, et ne fait rien si cette radio est partie. Les réglages le disent alors, avec un bouton **Rejoindre de nouveau**.
- **Notifications push : un navigateur désabonné est retiré aussitôt.** Meshloom continuait d’essayer jusqu’à 15 échecs de suite.
- **Notifications push : un refus (`401` ou `403`) ne retire plus vos appareils.** Il vient de l’adresse de contact, de l’horloge du serveur ou d’un pare-feu, pas de l’appareil. Les appareils restent enregistrés et reçoivent de nouveau une fois la cause corrigée.
- **Les pastilles de non-lus suivent vos autres appareils.** Une conversation lue sur un autre appareil perd aussitôt sa pastille dans un onglet Meshloom ouvert.
- **Une pastille de non-lus effacée le reste.** Une réponse lente du serveur pouvait la faire revenir.
- **Un message direct refusé par la radio est annoncé comme tel.** Quand il est certain que rien n’est parti, Meshloom le dit, au lieu de laisser un doute.
- **Proxy radio : un message, une seule ligne.** Une application qui retente un message direct à travers le proxy radio n’en envoie plus un second au destinataire, et Meshloom ne garde qu’une ligne. Les messages directs de 26 octets ou plus passent maintenant : le proxy les refusait. Quand rien n’est parti (radio déconnectée, contact inconnu, texte trop long), l’application en est prévenue.
- **Proxy radio : un message de canal renvoyé s’affiche comme envoyé.** Il pouvait rester affiché comme reçu. **Renvoyer** marche aussi quand l’horloge de l’application est fausse.
- **Proxy radio : « Réinitialiser le chemin » fonctionne.** Les messages suivants de l’application vers ce contact passent par tout le réseau jusqu’à ce qu’une nouvelle route soit trouvée. La route utilisée par Meshloom ne change pas. De même pour un contact enregistré sans route.
- **Les nouvelles routes sont gardées quand la radio ne donne pas sa clé privée.** Le message direct suivant revenait à l’ancienne. Une déconnexion pendant un envoi ne fait plus perdre la route non plus.
- **Une commande envoyée à un salon n’entre plus dans sa conversation.** Répétée par un répéteur, elle pouvait être enregistrée comme un message envoyé par vous, mot de passe compris. Si vous en voyez une, supprimez-la et changez ce mot de passe.
- **Les mots de passe des répéteurs et des salons restent hors des logs.** En définir ou en lire un depuis la console, ou s’y connecter au niveau `DEBUG`, l’écrivait dans les logs et dans l’instantané de support. Si vous avez partagé un log ou un instantané, changez ces mots de passe.
- **Accepter une autre radio ne bloque plus.** Quand la radio changeait d’identité pendant une courte coupure, Meshloom restait sur « initialisation » et il fallait le tuer.
- **Une radio qui ne répond pas à un envoi est annoncée clairement.** Meshloom indique que le message est peut-être parti, ou non, au lieu d’une erreur technique.

---

## [5.2.2] - 2026-12-29

One addition to the radio test, and a clearer page for login-free access. The database does not change.

### Added

- **The radio test can use any region, or none.** Before each test, choose a known region, type the name of another one, or send without a region. The choice applies to that test only, and the region used is shown with the results. Sending without a region is refused when the radio would add one anyway.

### Fixed

- **Login-free on the local network: the page now says why there is no account to choose.** A trusted network signs in neither an administrator nor a disabled account, so with only those the list was empty without a word. The page now says which account to create or enable, and links to the user list.
- **The region field no longer suggests "Esperance".** That Australian town was only an example, but nothing said so. It now reads "e.g. fr".

### Français

Un ajout au test radio, et une page plus claire pour l’accès sans connexion. La base de données ne change pas.

#### Ajouts

- **Le test radio accepte n’importe quelle région, ou aucune.** Avant chaque test, choisissez une région connue, saisissez le nom d’une autre, ou envoyez sans région. Ce choix ne vaut que pour ce test, et la région utilisée s’affiche avec les résultats. L’envoi sans région est refusé quand la radio en ajouterait une quand même.

#### Corrections

- **Accès sans connexion sur le réseau local : la page dit maintenant pourquoi il n’y a aucun compte à choisir.** Un réseau de confiance ne connecte ni un administrateur, ni un compte désactivé : avec seulement ceux-là, la liste restait vide sans un mot. La page dit maintenant quel compte créer ou réactiver, et renvoie vers la liste des utilisateurs.
- **Le champ de région ne propose plus « Esperance ».** Cette ville d’Australie n’était qu’un exemple, mais rien ne le disait. On y lit maintenant « ex. : fr ».

---

## [5.2.1] - 2026-12-22

Corrections after 5.2.0. The database does not change.

### Good to know

- **The new update checks start with the update after this one.** The version you leave runs the update, so going from 5.2.0 to 5.2.1 still works the old way.
- **If you tested a release candidate,** install this version from **Settings → Updates**. Your machine then stays on the beta until you choose **Stable** there.

### Changed

- The update and channel helpers of the Linux packages are now one small program, shared with the Windows updater. Nothing changes for you.

### Fixed

- **A password that is too short is now said in red, with a gauge.** The pages that create the administrator, change a password or create a user only said it in small gray text, and the administrator page’s button did nothing. The button now names what is missing, and screen readers hear which field is wrong.
- **Docker: an update says when the disk is full.** Meshloom looks at the space left before it downloads anything, and says how much to free. The old message was "docker compose pull failed".
- **A slow update is no longer called a failure after 20 minutes** while it still moves.
- **Windows: repairing or uninstalling Meshloom leaves your other firewall rules alone.** It used to remove every rule named "Meshloom". A failed installation no longer leaves its rule behind.
- **Windows: the box that asks what to do with your data has the Meshloom icon.**

### Français

Des corrections après la 5.2.0. La base de données ne change pas.

#### Bon à savoir

- **Les nouveaux contrôles de mise à jour commencent à la mise à jour suivante.** C’est la version que vous quittez qui fait la mise à jour : le passage de la 5.2.0 à la 5.2.1 se fait donc encore à l’ancienne.
- **Si vous avez testé une version candidate,** installez cette version depuis **Réglages → Mises à jour**. Votre machine reste ensuite sur la bêta jusqu’à ce que vous y choisissiez **Stable**.

#### Modifications

- Les outils de mise à jour et de canal des paquets Linux ne forment plus qu’un petit programme, partagé avec l’outil de mise à jour de Windows. Rien ne change pour vous.

#### Corrections

- **Un mot de passe trop court est maintenant signalé en rouge, avec une jauge.** Les pages qui créent l’administrateur, changent un mot de passe ou créent un utilisateur ne le disaient qu’en petit texte gris, et le bouton de la page de l’administrateur ne faisait rien. Le bouton dit maintenant ce qui manque, et les lecteurs d’écran annoncent le champ en cause.
- **Docker : une mise à jour dit quand le disque est plein.** Meshloom regarde la place libre avant de télécharger quoi que ce soit, et dit combien en libérer. L’ancien message était « docker compose pull failed ».
- **Une mise à jour lente n’est plus déclarée en échec au bout de 20 minutes** tant qu’elle avance.
- **Windows : réparer ou désinstaller Meshloom ne touche plus à vos autres règles de pare-feu.** Avant, toutes les règles nommées « Meshloom » étaient supprimées. Une installation qui échoue ne laisse plus sa règle derrière elle.
- **Windows : la fenêtre qui demande quoi faire de vos données porte l’icône de Meshloom.**

---

## [5.2.0] - 2026-12-21

Meshloom now runs on Windows, with its own installer. On the other systems, this version brings small corrections. The database does not change.

### Good to know on Windows

- **Windows warns you when you open the installer.** It is not signed with a Windows certificate yet: choose **More info**, then **Run anyway**. Edge may hold the download first: click **…**, then **Keep**, then the small arrow next to **Delete** and **Keep anyway**. Where Smart App Control is on, Windows blocks Meshloom, sometimes even its uninstaller. Do not turn that protection off for Meshloom: wait for a signed version. See [Windows shows a warning](https://meshloom.app/en/docs/install/#windows-shows-a-warning).
- **Tested on Windows 11 and Windows 10 22H2, with a network (TCP) radio and a USB radio.** Bluetooth radios and sleep have not been tested with the installed version. Extensions do not work on Windows.
- **No automatic way back.** If a version stops when it starts, run a good `Meshloom-Setup.exe` again: it repairs Meshloom and keeps your data.
- **Meshloom manages the contacts stored on your radio,** on every system: repeaters that are not favorites leave the radio when it connects, and stay in Meshloom. See [Radio](https://meshloom.app/en/docs/deep/radio/).
- **If you tested a release candidate,** install this version from **Settings → Updates**. Your machine then stays on the beta until you choose **Stable** there.

### Added

- **Meshloom for Windows.** Download `Meshloom-Setup.exe` from the release page and open it: Meshloom starts with Windows and updates from **Settings → Updates**. For 64-bit Windows 11 or Windows 10 22H2. [On Windows](https://meshloom.app/en/docs/install/#on-windows) explains each step.
- **The Windows installer can keep the PC awake while it is plugged in,** and still turn the screen off after 10 minutes. Both options are ticked at a first installation, and uninstalling puts your power settings back. [Power settings on Windows](https://meshloom.app/en/docs/install/#power-settings-on-windows).
- **The Windows uninstaller asks what to do with your data.** It keeps your messages, settings and accounts unless you choose to delete everything, and then asks you to confirm. [Uninstall on Windows](https://meshloom.app/en/docs/install/#uninstall-on-windows).

### Changed

- **Clearer words to connect a radio.** **Settings → Radio** says USB, network or Bluetooth, what to leave as it is, and what to do when no radio is found.

### Fixed

- **The progress bar of an update only moves forward.** It went back to zero at each step. During the long steps, the window now says that the bar can stand still for a few minutes. You see it from the update after this one: the version you leave draws the bar.
- **An update shows as done as soon as the new version runs**, instead of staying on “Restarting”.
- **The message of a failed update no longer comes back** once you have closed it, or once you have installed another version.
- **The time of the next automatic install is correct once you choose the beta**: if the install hours are open, the update starts at once instead of up to 6 hours later.
- **When the machine refuses a channel change, the reason is in your language.**
- **A Bluetooth search without Bluetooth says so in plain words**, and no longer shows a raw error. The error goes away when you pick USB or network.
- **The text of notifications is readable in the light themes**, like the version line of **Update available**.
- **Docker: `:latest` no longer moves before the release is out.** The image of a version now waits for its release to be published.

### Français

Meshloom tourne maintenant sous Windows, avec son propre installeur. Sur les autres systèmes, cette version apporte de petites corrections. La base de données ne change pas.

#### Bon à savoir sous Windows

- **Windows vous avertit à l’ouverture de l’installeur.** Il n’est pas encore signé avec un certificat Windows : choisissez **Informations complémentaires**, puis **Exécuter quand même**. Edge peut d’abord retenir le téléchargement : cliquez sur **…**, puis sur **Conserver**, puis sur la petite flèche à côté de **Supprimer** et sur **Conserver quand même**. Si le Contrôle intelligent des applications est activé, Windows bloque Meshloom, parfois même sa désinstallation. Ne désactivez pas cette protection pour Meshloom : attendez une version signée. Voir [Windows affiche un avertissement](https://meshloom.app/docs/install/#windows-affiche-un-avertissement).
- **Testé sur Windows 11 et Windows 10 22H2, avec une radio en réseau (TCP) et une radio USB.** Les radios Bluetooth et la mise en veille n’ont pas été testées avec la version installée. Les extensions ne fonctionnent pas sous Windows.
- **Pas de retour arrière automatique.** Si une version s’arrête au démarrage, relancez un bon `Meshloom-Setup.exe` : il répare Meshloom et garde vos données.
- **Meshloom gère les contacts enregistrés dans votre radio,** sur tous les systèmes : les répéteurs qui ne sont pas des favoris quittent la radio à la connexion, et restent dans Meshloom. Voir [Radio](https://meshloom.app/docs/deep/radio/).
- **Si vous avez testé une version candidate,** installez cette version depuis **Réglages → Mises à jour**. Votre machine reste ensuite sur la bêta jusqu’à ce que vous y choisissiez **Stable**.

#### Ajouts

- **Meshloom pour Windows.** Téléchargez `Meshloom-Setup.exe` depuis la page des versions et ouvrez-le : Meshloom démarre avec Windows et se met à jour depuis **Réglages → Mises à jour**. Pour Windows 11 ou Windows 10 22H2, en 64 bits. [Sous Windows](https://meshloom.app/docs/install/#sous-windows) explique chaque étape.
- **L’installeur Windows peut garder le PC allumé quand il est branché,** et éteindre quand même l’écran au bout de 10 minutes. Les deux options sont cochées à la première installation, et la désinstallation remet vos réglages d’alimentation. [Alimentation et veille sous Windows](https://meshloom.app/docs/install/#alimentation-et-veille-sous-windows).
- **La désinstallation sous Windows demande quoi faire de vos données.** Elle garde vos messages, vos réglages et vos comptes, sauf si vous choisissez de tout supprimer, et vous demande alors de confirmer. [Désinstaller sous Windows](https://meshloom.app/docs/install/#désinstaller-sous-windows).

#### Modifications

- **Des mots plus clairs pour relier une radio.** **Réglages → Radio** parle d’USB, de réseau ou de Bluetooth, dit ce qu’il faut laisser tel quel et quoi faire si aucune radio n’est trouvée.

#### Corrections

- **La barre de progression d’une mise à jour ne fait plus qu’avancer.** Elle revenait à zéro à chaque étape. Pendant les étapes longues, la fenêtre dit maintenant que la barre peut rester immobile quelques minutes. Vous le verrez à partir de la mise à jour suivante : c’est la version que vous quittez qui dessine la barre.
- **Une mise à jour est indiquée comme terminée dès que la nouvelle version tourne**, au lieu de rester sur « Redémarrage ».
- **Le message d’une mise à jour échouée ne revient plus** une fois que vous l’avez fermé, ou que vous avez installé une autre version.
- **L’heure de la prochaine installation automatique est exacte après le choix de la bêta** : pendant les heures d’installation, la mise à jour démarre tout de suite au lieu d’attendre jusqu’à 6 heures.
- **Quand la machine refuse un changement de canal, la raison est dans votre langue.**
- **Une recherche Bluetooth sans Bluetooth le dit simplement**, et n’affiche plus une erreur brute. L’erreur disparaît quand vous choisissez USB ou réseau.
- **Le texte des notifications est lisible dans les thèmes clairs**, comme la ligne de version de **Mise à jour disponible**.
- **Docker : `:latest` n’avance plus avant la sortie de la version.** L’image d’une version attend maintenant que celle-ci soit publiée.

---

## [5.1.1] - 2026-12-20

Choose between stable releases and the beta from Settings, with `apt`, `dnf` and Docker. The database does not change.

### Before you upgrade

- **Docker: run the usual installer once** to get the channel choice. The update from Settings installs 5.1.1 but keeps the old update helper. Nothing else changes if you do not.
- **If you tried a 5.1.1 release candidate,** update as usual. Your machine then stays on the beta until you choose stable in Settings > Updates.

### Added

- **Choose stable or beta in Settings > Updates.** On a Linux package or an installer-managed Docker install, an administrator can follow the release candidates, then the final release, or go back to stable. A change installs nothing and Meshloom never installs an older version. See [Try the pre-release](https://meshloom.app/en/docs/prerelease/#choose-the-beta-in-meshloom).
- **Docker: a stable or beta update channel.** The update helper of a Docker install can follow the release candidates, checked with the Meshloom release key, then the final release. A switch installs nothing and never goes back to an older version, and the usual installer never moves a machine to a release candidate. Run the installer again to get the new helper. See [Other install paths](https://meshloom.app/en/docs/deep/install-paths/#update-channel).
- **Linux packages can switch between stable releases and the beta.** `sudo /usr/lib/meshloom/set-channel beta` (or `stable`) changes which releases an `apt` or `dnf` install follows, without running the installer again. It installs nothing and never downgrades.

### Changed

- **Automatic updates wait for a confirmation on machines already on the beta.** If the pre-release installer put your machine there, Settings > Updates asks you to confirm the beta before anything installs on its own again. Updating by hand still works.
- **Release candidates keep your way back to the last final version.** Meshloom used to keep two copies of the database made before an upgrade, the oldest and the latest, so a few release candidates in a row could remove the one made from your last final version. That copy now stays until the next final version has started: three copies at most, four when Meshloom cannot tell which one it is.
- **The removals planned for 5.2.0 are postponed.** The Apprise output of fanout, the old push and notification routes and the archive of converted bots stay in 5.2.0. They are still deprecated and go away in a later release.

### Fixed

- **Docker: a failed download no longer breaks the pinned version.** `.env` keeps the version that runs until the new image is there.
- **Docker: the update helper tells release candidates apart.** It took `rc.2` and `rc.1` for the same version.
- **Meshloom starts on Windows again, from a checkout.** 5.0 and 5.1 stopped at once there. Extensions stay unavailable on Windows, and there is no Windows installer yet. The install guide has the command, with the option MQTT needs.
- **On Windows, messages about the serial port name COM ports.** Meshloom also says when Windows refuses the port, for example while the radio restarts.

### Français

Choisissez entre les versions stables et la bêta dans les Réglages, avec `apt`, `dnf` et Docker. La base de données ne change pas.

#### Avant la mise à jour

- **Docker : lancez une fois l’installateur habituel** pour avoir le choix du canal. La mise à jour depuis les Réglages installe la 5.1.1 mais garde l’ancien assistant de mise à jour. Rien d’autre ne change si vous ne le faites pas.
- **Si vous avez essayé une version candidate de la 5.1.1,** mettez à jour comme d’habitude. Votre machine reste ensuite sur la bêta jusqu’à ce que vous choisissiez stable dans Réglages > Mises à jour.

#### Ajouts

- **Choisissez stable ou bêta dans Réglages > Mises à jour.** Avec un paquet Linux ou une installation Docker faite par l’installateur, un administrateur peut suivre les versions candidates puis la version finale, ou revenir sur stable. Le changement n’installe rien et Meshloom n’installe jamais une version plus ancienne. Voir [Essayer la pré-version](https://meshloom.app/docs/prerelease/#choisir-la-bêta-dans-meshloom).
- **Docker : un canal de mise à jour stable ou bêta.** L’assistant de mise à jour d’une installation Docker peut suivre les versions candidates, vérifiées avec la clé de publication de Meshloom, puis la version finale. Changer de canal n’installe rien et ne revient jamais à une version plus ancienne, et l’installateur habituel ne fait jamais passer à une version candidate. Relancez l’installateur pour obtenir le nouvel assistant. Voir [Autres chemins d’installation](https://meshloom.app/docs/deep/install-paths/#canal-de-mise-à-jour).
- **Les paquets Linux peuvent passer des versions stables à la bêta, et revenir.** `sudo /usr/lib/meshloom/set-channel beta` (ou `stable`) change les versions que suit une installation `apt` ou `dnf`, sans relancer l’installeur. La commande n’installe rien et ne rétrograde jamais.

#### Modifications

- **Les mises à jour automatiques attendent une confirmation sur les machines déjà sur la bêta.** Si l’installateur de pré-version y a mis votre machine, Réglages > Mises à jour vous demande de confirmer la bêta avant que quoi que ce soit ne s’installe de nouveau tout seul. La mise à jour à la main fonctionne toujours.
- **Les versions candidates gardent votre chemin de retour vers la dernière version finale.** Meshloom gardait deux copies de la base faites avant une mise à niveau, la plus ancienne et la plus récente : quelques versions candidates de suite pouvaient donc supprimer celle de votre dernière version finale. Cette copie reste maintenant jusqu’au démarrage de la version finale suivante : trois copies au plus, quatre quand Meshloom ne peut pas dire laquelle c’est.
- **Les suppressions prévues pour la 5.2.0 sont reportées.** La sortie Apprise du fanout, les anciennes routes de notification et l’archive des bots convertis restent dans la 5.2.0. Elles restent dépréciées et disparaîtront dans une version ultérieure.

#### Corrections

- **Docker : un téléchargement raté ne casse plus la version épinglée.** `.env` garde la version qui tourne jusqu’à ce que la nouvelle image soit là.
- **Docker : l’assistant de mise à jour distingue les versions candidates.** Il prenait `rc.2` et `rc.1` pour la même version.
- **Meshloom démarre de nouveau sous Windows, depuis une copie du code.** Les versions 5.0 et 5.1 s’y arrêtaient aussitôt. Les extensions restent indisponibles sous Windows, et il n’y a pas encore d’installeur Windows. Le guide d’installation donne la commande, avec l’option dont MQTT a besoin.
- **Sous Windows, les messages sur le port série parlent de ports COM.** Meshloom dit aussi quand Windows refuse le port, par exemple pendant que la radio redémarre.

---

## [5.1.0] - 2026-12-19

Meshloom 5.1 shows what LoomGuard repeaters do with the traffic, and makes the repeater dashboard clearer and more reliable.

### Added

- **LoomGuard repeaters get their own block.** When a repeater runs the LoomGuard firmware, its dashboard shows how each hour went above the console, read when you ask: how busy the channel was, what was relayed, refused or lost, and who uses the airtime. Everything for an administrator, the summary then one part at a time for a guest. Each hour read is kept, so going back to it sends nothing over the radio. An administrator can also read and change its LoomGuard settings. See [LoomGuard repeaters](https://meshloom.app/en/docs/deep/loomguard/).

### Fixed

- **The repeater dashboard says which access you have.** After a sign-in it now shows whether the repeater granted administrator or guest access, and always offers **Log in again**. A guest login no longer makes the admin panes and the console wait 10 seconds per request for an answer that never comes: they say they need an administrator login. The room server tools do the same, and the search palette action uses the saved password when there is one.
- **A resumed repeater session checks itself when commands get no answer.** After a page reload, node info, radio settings and advert intervals could time out one command after another and come back empty although your radio is an administrator. Meshloom now renews the session with the access the repeater already gives your radio, then asks again. If that does not help, the pane says the repeater did not answer and keeps its last values. Values missing from a partial answer also stay, marked with the time they were last read.

### Français

Meshloom 5.1 montre ce que les répéteurs LoomGuard font du trafic, et rend le tableau de bord des répéteurs plus clair et plus fiable.

#### Ajouts

- **Les répéteurs LoomGuard ont leur propre bloc.** Quand un répéteur tourne sous firmware LoomGuard, son tableau de bord affiche au-dessus de la console comment chaque heure s’est passée, à la demande : l’occupation du canal, ce qui a été relayé, refusé ou perdu, et qui occupe le temps d’antenne. Tout pour un administrateur, le résumé puis une partie à la fois pour un invité. Chaque heure lue est gardée : y revenir n’envoie rien par radio. Un administrateur peut aussi lire et changer ses réglages LoomGuard. Voir [Répéteurs LoomGuard](https://meshloom.app/docs/deep/loomguard/).

#### Corrections

- **Le tableau de bord du répéteur indique votre accès.** Après la connexion, il affiche si le répéteur a accordé l’accès administrateur ou invité, et propose toujours **Se reconnecter**. Une connexion invité ne fait plus attendre 10 secondes par demande les volets d’administration et la console pour une réponse qui ne vient jamais : ils indiquent qu’ils demandent une connexion administrateur. Les outils des serveurs de salon font de même, et l’action de la palette de recherche utilise le mot de passe mémorisé s’il y en a un.
- **Une session de répéteur reprise se vérifie quand les commandes restent sans réponse.** Après un rechargement de la page, les informations du nœud, les réglages radio et les intervalles d’annonce pouvaient expirer commande après commande et revenir vides alors que votre radio est administratrice. Meshloom renouvelle désormais la session avec l’accès que le répéteur accorde déjà à votre radio, puis redemande. Si cela ne suffit pas, le volet dit que le répéteur n’a pas répondu et garde ses dernières valeurs. Les valeurs absentes d’une réponse partielle restent aussi, avec l’heure de leur dernière lecture.

---

## [5.0.0] - 2026-12-14

Meshloom 5.0 is the biggest release so far. Everyone now signs in with their own account, Python bots become sandboxed extensions, notifications go through the channels you choose, and the Feed puts everything in one timeline. Two optional services arrive in beta: Meshloom Remote, to open your Meshloom from anywhere, and the sharing of links and photos. This page is a summary: the [documentation](https://meshloom.app/en/docs/) has the details.

5.0 changes your database and there is no way back in place, so read *Before you upgrade* first.

### Before you upgrade

- **Read [Upgrading from 4.18](https://meshloom.app/en/docs/upgrade-4-18/).** It says what changes, where the automatic copy of your database is, and how to go back.
- **Prepare on 4.18.** Turn off automatic updates in **Settings → Updates** so the upgrade happens when you choose. Download a copy of the database (**Settings → Database → Download meshcore.db**) and keep it on another machine, then make a full backup. A copy downloaded on 5.0 cannot take you back.
- **There is no way back in place.** Meshloom copies the database before it changes it, and needs free disk space for that (the size of the database plus a quarter). To go back, use a new instance, or put your copy on a fresh 4.18.3 install: see [Going back to 4.18](https://meshloom.app/en/docs/upgrade-4-18/#going-back-to-418). Never run the 4.18 install script on a machine running 5.0.
- **Create the administrator account right away.** The first start asks for it. Create it from your local network, or with `meshloom-admin create-admin` on the machine. Do it at once if this Meshloom is reachable from the internet. Converted bots and trusted network rules stay off until an administrator turns them on.
- **With `apt`, `apt-get upgrade` keeps Meshloom on 4.18.** It lists `meshloom` as "kept back", without an error, because 5.0 recommends a new package (`bubblewrap`). Use `sudo apt upgrade` or `sudo apt-get full-upgrade` instead. The in-app update and the installer are not affected.
- **With `dnf`, add `bubblewrap` after the update from 4.18.** The in-app update does not add it: run `sudo dnf install bubblewrap && sudo systemctl restart meshloom`, or run the usual installer again. Without it, extensions run without operating-system isolation.
- **On a 5.0 release candidate** with the `apt` or `dnf` package, run the usual installer once: it moves the machine back to the stable package source ([details](https://meshloom.app/en/docs/prerelease/#after-the-final-release)).

### Highlights

- **Accounts for everyone.** Signing in is now mandatory, and the shared 4.x Basic password is gone. Each person has an account with a role (administrator, member, viewer, or kiosk for a wall screen), managed in **Settings → Users & Access**. Passwords need at least 10 characters, and common ones are refused. [Accounts and access](https://meshloom.app/en/docs/deep/access/).
- **Stronger sign-in.** Two-factor codes with recovery codes, passkeys, a code or link by e-mail, and your own OpenID Connect provider. Scripts and Home Assistant sensors use API tokens instead of a password, and **Pair a device** enrols a phone with a QR code. The Home Assistant add-on signs you in with your Home Assistant user.
- **Meshloom Remote (beta).** Open your Meshloom from anywhere through a relay, with no open port and no TwinRocket account. It is off by default. You allow each device by QR code or access request, and can revoke it. The relay can read the traffic it passes: for traffic nobody else can read, use your own tunnel. [Meshloom Remote](https://meshloom.app/en/docs/deep/remote/).
- **Links and photos (beta).** Short links and photo sharing through `meshl.ink`, off until an administrator accepts the terms. **Send a photo** in the composer removes position and camera data in your browser, and photos can be encrypted in private channels and direct messages. [Short links and photos](https://meshloom.app/en/docs/deep/share/).
- **Extensions replace Python bots.** Your bots are converted into local extensions, with their code and conversations kept. Each one stays off until an administrator reviews what it may do, in **Settings → Extensions**. Extensions run in their own sandboxed process, and the **Store** tab adds more from a GitHub repository. Echo and Auto-responder ship with Meshloom. [Extensions](https://meshloom.app/en/docs/deep/plugins/).
- **Notifications, your way.** **Settings → Notifications** holds as many channels as you want: e-mail, webhook, Web Push, ntfy, Discord, Apprise, and ready-made forms for Telegram, Gotify, Home Assistant, Pushover, Matrix, Signal, Slack and more. Your existing destinations come along. Choose what you receive: mentions, keywords, watched nodes, radio offline, quiet hours, do not disturb and digests. A heartbeat lets a service such as Healthchecks tell you when Meshloom itself is down. [Notifications](https://meshloom.app/en/docs/deep/notifications/).
- **The Feed.** One live timeline of channels, direct messages, control traffic and events, with filters you can bookmark. Its display mode turns it into a wall screen, and **Settings → Navigation** chooses the page Meshloom opens on. [The feed](https://meshloom.app/en/docs/around/#the-feed).
- **Safer by default.** Other websites can no longer use Meshloom through your browser. Wrong passwords slow sign-in down, and an address that keeps failing is banned for a while. Notification and integration secrets are encrypted. Webhooks refuse addresses on your network unless you allow them. Logs leave out message text by default. [Security](https://meshloom.app/en/docs/deep/security/).

### Other changes

- **Daily radio reboot.** **Settings → Radio → Advanced → Daily reboot** restarts the radio once a day at the time you pick. It is off by default, and can help a radio, often on Wi-Fi, that stops answering after a few days. [Daily reboot](https://meshloom.app/en/docs/deep/radio/#daily-reboot).
- **Keep channels on the radio** (**Settings → Radio → Messaging**, off by default) stops Meshloom from emptying the radio's channel slots at each connection.
- **Community.** It is now opt-in on a new installation, and an existing one keeps its setting. Remote and sharing need it. Community keeps an archive of what it received from your radio for one year, never public: leaving stops the collection, and you can ask for deletion. [Leaving](https://meshloom.app/en/docs/deep/community/#leaving).
- **Backups.** The full backup now holds accounts, notification channels and extensions, in a new format that 4.18 cannot fully read. **Include accounts** is ticked by default: untick it before giving a backup to anyone. **Download meshcore.db** leaves passwords and secrets out. Keep `secrets.key` with the database when you move an installation. [Back up your radio](https://meshloom.app/en/docs/backup/).
- **Sharing defaults.** Once sharing is on, its mode is **Automatic**: Send shortens long addresses without asking. Photos load by themselves; **Settings → Share: links and files** changes both.
- **Behind a reverse proxy**, list it in **Settings → Local Configuration → Trusted proxies**, otherwise every visitor seems to come from the proxy. [Behind a reverse proxy](https://meshloom.app/en/docs/deep/access/#behind-a-reverse-proxy).
- **Your data folder is private.** On Docker it is readable by Meshloom's own user only, and with the Linux package other local accounts can no longer read `/var/lib/meshloom`. Use `sudo` to copy the database, or **Settings → Database**.
- **Messages.** The server enforces the radio's size limit on every way of sending, the composer accepts a message of exactly that limit, a channel named with a `#` keeps its own key, and a deleted channel stays deleted.
- **Installer.** It installs Docker on Debian and Raspberry Pi OS when you choose Docker, keeps your `/etc/meshloom/meshloom.env`, and upgrades an installed Meshloom on `dnf`.
- **Repeater view.** The Neighbors map now fills its pane.
- **32-bit package (armhf).** It now declares what it needs: Debian 13 (trixie) or later, Raspberry Pi OS included, and `libffi8`. On an older 32-bit system it could install but not start; `apt` now refuses it before installing. [Which Pi?](https://meshloom.app/en/docs/rpi/#which-pi)
- **Apprise fanout is deprecated.** **Convert to a notification channel** moves an integration over in one click. The output goes away in 5.2.0.
- **For scripts.** HTTP Basic gets a 401: use `Authorization: Bearer` with an API token. The retired `MESHCORE_BASIC_AUTH_*`, `MESHCORE_DISABLE_BOTS` and `MESHLOOM_COMMUNITY*` variables are ignored, with a warning at start. A source install needs Python 3.13 or later. [API and device tokens](https://meshloom.app/en/docs/deep/access/#api-and-device-tokens).
- **License.** From 5.0.0, Meshloom is source-available under the Functional Source License (FSL-1.1-ALv2): you can use, modify and self-host it freely, except to offer a competing product or service; each version becomes Apache 2.0 two years after its release. Versions before 5.0.0 stay MIT. The plugin SDK and the official extensions are Apache 2.0.

### Known limits

- **Remote and sharing need Community, and Community needs the radio's key.** None of them works behind a radio proxy: connect the radio directly, or use the Meshloom that holds it. A new registration, link or file also needs another station to have heard your radio in the last 14 days. [Features that need Community](https://meshloom.app/en/docs/deep/community/#features-that-need-community).
- **Extensions without operating-system isolation on some systems.** With the Linux package, Ubuntu 24.04 and later refuse the sandbox of `bubblewrap`, so extensions run with Meshloom's own guards only, and **Settings → Extensions** says so. The same goes for macOS and for a machine without `bubblewrap`. On Windows, extensions are off. [Isolation](https://meshloom.app/en/docs/deep/plugins/#isolation).
- **A bot that imports a third-party library does not work.** A converted bot with `import requests`, for example, shows as running but fails on each message. [Bots from 4.18](https://meshloom.app/en/docs/deep/plugins/#bots-from-418-and-earlier).
- **No update takes you back.** Neither the updater nor the installer goes below 5.0, and Meshloom refuses to start on a database from a newer version. Keep your copy of the 4.18 data until you are sure.
- **Meshloom Remote has a monthly quota per instance.** [Limits](https://meshloom.app/en/docs/deep/remote/#limits).

---

### Français

Meshloom 5.0 est la plus grosse version à ce jour. Chacun se connecte désormais avec son propre compte, les bots Python deviennent des extensions isolées, les notifications passent par les canaux que vous choisissez, et le Fil réunit tout sur une seule chronologie. Deux services facultatifs arrivent en bêta : Meshloom Remote, pour ouvrir votre Meshloom de partout, et le partage de liens et de photos. Cette page est un résumé : la [documentation](https://meshloom.app/docs/) donne les détails.

La 5.0 modifie votre base de données et il n’y a pas de retour en place : lisez d’abord *Avant de mettre à jour*.

#### Avant de mettre à jour

- **Lisez [Passer de la 4.18 à la 5.0](https://meshloom.app/docs/upgrade-4-18/).** Elle dit ce qui change, où se trouve la copie automatique de votre base, et comment revenir en arrière.
- **Préparez-vous sur la 4.18.** Désactivez les mises à jour automatiques dans **Réglages → Mises à jour**, pour que la mise à jour se fasse quand vous le décidez. Téléchargez une copie de la base (**Réglages → Base de données → Télécharger meshcore.db**) et gardez-la sur une autre machine, puis faites une sauvegarde complète. Une copie téléchargée en 5.0 ne permet pas de revenir en arrière.
- **Il n’y a pas de retour en place.** Meshloom copie la base avant de la modifier, et il lui faut pour cela de la place libre sur le disque (la taille de la base plus un quart). Pour revenir en arrière, utilisez une nouvelle instance, ou remettez votre copie sur une installation neuve de la 4.18.3 : voir [Revenir à la 4.18](https://meshloom.app/docs/upgrade-4-18/#revenir-à-la-418). Ne lancez jamais le script d’installation de la 4.18 sur une machine en 5.0.
- **Créez tout de suite le compte administrateur.** Le premier démarrage le demande. Créez-le depuis votre réseau local, ou avec `meshloom-admin create-admin` sur la machine. Faites-le sans attendre si ce Meshloom est joignable depuis Internet. Les bots convertis et les règles de réseau de confiance restent éteints jusqu’à ce qu’un administrateur les active.
- **Avec `apt`, `apt-get upgrade` garde Meshloom en 4.18.** Il indique `meshloom` comme « kept back » (retenu), sans erreur, parce que la 5.0 recommande un nouveau paquet (`bubblewrap`). Utilisez plutôt `sudo apt upgrade` ou `sudo apt-get full-upgrade`. La mise à jour depuis l’application et l’installeur ne sont pas concernés.
- **Avec `dnf`, ajoutez `bubblewrap` après la mise à jour depuis la 4.18.** La mise à jour depuis l’application ne l’ajoute pas : lancez `sudo dnf install bubblewrap && sudo systemctl restart meshloom`, ou relancez l’installeur habituel. Sans lui, les extensions tournent sans l’isolation du système d’exploitation.
- **Sur une version candidate de la 5.0** avec le paquet `apt` ou `dnf`, lancez une fois l’installeur habituel : il remet la machine sur la source de paquets stable ([détails](https://meshloom.app/docs/prerelease/#après-la-version-finale)).

#### Les nouveautés

- **Des comptes pour tous.** Se connecter est désormais obligatoire, et le mot de passe Basic partagé de la 4.x disparaît. Chaque personne a un compte avec un rôle (administrateur, membre, lecteur, ou kiosque pour un écran mural), géré dans **Réglages → Utilisateurs et accès**. Les mots de passe font au moins 10 caractères, et les plus courants sont refusés. [Comptes et accès](https://meshloom.app/docs/deep/access/).
- **Une connexion plus solide.** Codes à deux facteurs avec codes de secours, passkeys, code ou lien par e-mail, et votre propre fournisseur OpenID Connect. Les scripts et les capteurs Home Assistant utilisent des jetons d’API au lieu d’un mot de passe, et **Appairer un appareil** enrôle un téléphone avec un QR code. L’add-on Home Assistant vous connecte avec votre utilisateur Home Assistant.
- **Meshloom Remote (bêta).** Ouvrez votre Meshloom de partout via un relais, sans port ouvert et sans compte TwinRocket. Il est désactivé par défaut. Vous autorisez chaque appareil par QR code ou demande d’accès, et pouvez le révoquer. Le relais peut lire le trafic qu’il transmet : pour un trafic que personne d’autre ne peut lire, utilisez votre propre tunnel. [Meshloom Remote](https://meshloom.app/docs/deep/remote/).
- **Liens et photos (bêta).** Liens courts et partage de photos via `meshl.ink`, désactivés tant qu’un administrateur n’a pas accepté les conditions. **Envoyer une photo**, dans la zone de saisie, retire la position et les données de l’appareil dans votre navigateur, et les photos peuvent être chiffrées dans les canaux privés et les messages directs. [Liens courts et photos](https://meshloom.app/docs/deep/share/).
- **Les extensions remplacent les bots Python.** Vos bots sont convertis en extensions locales, avec leur code et leurs conversations conservés. Chacun reste éteint jusqu’à ce qu’un administrateur examine ce qu’il peut faire, dans **Réglages → Extensions**. Les extensions tournent dans leur propre processus isolé, et l’onglet **Store** en ajoute d’autres depuis un dépôt GitHub. Echo et Auto-responder sont fournies avec Meshloom. [Extensions](https://meshloom.app/docs/deep/plugins/).
- **Des notifications à votre façon.** **Réglages → Notifications** accueille autant de canaux que vous voulez : e-mail, webhook, Web Push, ntfy, Discord, Apprise, et des formulaires prêts pour Telegram, Gotify, Home Assistant, Pushover, Matrix, Signal, Slack et d’autres. Vos destinations existantes suivent. Choisissez ce que vous recevez : mentions, mots-clés, nœuds surveillés, radio hors ligne, heures calmes, ne pas déranger et résumés. Un battement de cœur permet à un service comme Healthchecks de vous prévenir quand Meshloom lui-même est arrêté. [Notifications](https://meshloom.app/docs/deep/notifications/).
- **Le Fil.** Une seule chronologie en direct des canaux, des messages directs, du trafic de contrôle et des événements, avec des filtres que vous pouvez mettre en favori. Son mode affichage en fait un écran mural, et **Réglages → Navigation** choisit la page sur laquelle Meshloom s’ouvre. [Le fil](https://meshloom.app/docs/around/#le-fil).
- **Plus sûr par défaut.** Les autres sites ne peuvent plus utiliser Meshloom à travers votre navigateur. Les mauvais mots de passe ralentissent la connexion, et une adresse qui échoue sans cesse est bannie un moment. Les secrets des notifications et des intégrations sont chiffrés. Les webhooks refusent les adresses de votre réseau sauf si vous les autorisez. Les journaux omettent le texte des messages par défaut. [Sécurité](https://meshloom.app/docs/deep/security/).

#### Autres changements

- **Redémarrage quotidien de la radio.** **Réglages → Radio → Avancé → Redémarrage quotidien** redémarre la radio une fois par jour à l’heure choisie. Il est désactivé par défaut, et peut aider une radio, souvent en Wi-Fi, qui ne répond plus après quelques jours. [Redémarrage quotidien](https://meshloom.app/docs/deep/radio/#redémarrage-quotidien).
- **Garder les canaux sur la radio** (**Réglages → Radio → Messagerie**, désactivé par défaut) empêche Meshloom de vider les emplacements de canaux de la radio à chaque connexion.
- **Community.** Il est désormais désactivé par défaut sur une nouvelle installation, et une installation existante garde son réglage. Remote et le partage en ont besoin. Community garde pendant un an une archive de ce qu’il a reçu de votre radio, jamais publique : le départ arrête la collecte, et vous pouvez en demander la suppression. [Quitter Community](https://meshloom.app/docs/deep/community/#quitter-community).
- **Sauvegardes.** La sauvegarde complète contient désormais les comptes, les canaux de notification et les extensions, dans un nouveau format que la 4.18 ne lit pas entièrement. **Inclure les comptes** est coché par défaut : décochez-le avant de confier une sauvegarde à quelqu’un. **Télécharger meshcore.db** laisse de côté les mots de passe et les secrets. Gardez `secrets.key` avec la base quand vous déplacez une installation. [Sauvegarder votre radio](https://meshloom.app/docs/backup/).
- **Réglages par défaut du partage.** Une fois le partage activé, son mode est **Automatique** : Envoyer raccourcit les longues adresses sans demander. Les photos se chargent d’elles-mêmes ; **Réglages → Partage : liens et fichiers** change les deux.
- **Derrière un reverse-proxy**, déclarez-le dans **Réglages → Configuration locale → Proxies de confiance**, sinon tous les visiteurs semblent venir du proxy. [Derrière un reverse-proxy](https://meshloom.app/docs/deep/access/#derrière-un-reverse-proxy).
- **Votre dossier de données est privé.** Avec Docker, il n’est lisible que par l’utilisateur de Meshloom, et avec le paquet Linux les autres comptes locaux ne peuvent plus lire `/var/lib/meshloom`. Utilisez `sudo` pour copier la base, ou **Réglages → Base de données**.
- **Messages.** Le serveur applique la limite de taille de la radio quel que soit le mode d’envoi, la zone de saisie accepte un message d’exactement cette limite, un canal dont le nom commence par `#` garde sa propre clé, et un canal supprimé reste supprimé.
- **Installeur.** Il installe Docker sous Debian et Raspberry Pi OS quand vous choisissez Docker, garde votre `/etc/meshloom/meshloom.env`, et met à jour un Meshloom déjà installé avec `dnf`.
- **Vue répéteur.** La carte des voisins remplit maintenant son panneau.
- **Paquet 32 bits (armhf).** Il déclare désormais ce dont il a besoin : Debian 13 (trixie) ou plus récent, Raspberry Pi OS compris, et `libffi8`. Sur un système 32 bits plus ancien, il s’installait sans démarrer ; `apt` le refuse maintenant avant l’installation. [Choisir le Pi](https://meshloom.app/docs/rpi/#choisir-le-pi)
- **La sortie fanout Apprise est dépréciée.** **Convertir en canal de notification** y fait passer une intégration en un clic. Cette sortie disparaît en 5.2.0.
- **Pour les scripts.** HTTP Basic reçoit un 401 : utilisez `Authorization: Bearer` avec un jeton d’API. Les variables retirées `MESHCORE_BASIC_AUTH_*`, `MESHCORE_DISABLE_BOTS` et `MESHLOOM_COMMUNITY*` sont ignorées, avec un avertissement au démarrage. Une installation depuis les sources demande Python 3.13 ou plus récent. [Les jetons d’API et d’appareil](https://meshloom.app/docs/deep/access/#les-jetons-dapi-et-dappareil).
- **Licence.** Depuis la 5.0.0, Meshloom est publié en source disponible sous la Functional Source License (FSL-1.1-ALv2) : vous pouvez l’utiliser, le modifier et l’héberger vous-même librement, sauf pour proposer un produit ou service concurrent ; chaque version passe sous Apache 2.0 deux ans après sa sortie. Les versions antérieures à la 5.0.0 restent sous MIT. Le SDK des extensions et les extensions officielles sont sous Apache 2.0.

#### Limites connues

- **Remote et le partage ont besoin de Community, et Community de la clé de la radio.** Aucun d’eux ne fonctionne derrière un proxy radio : connectez la radio directement, ou utilisez le Meshloom qui la détient. Un nouvel enregistrement, lien ou fichier demande aussi qu’une autre station ait entendu votre radio dans les 14 derniers jours. [Fonctions qui ont besoin de Community](https://meshloom.app/docs/deep/community/#fonctions-qui-ont-besoin-de-community).
- **Des extensions sans isolation du système d’exploitation sur certains systèmes.** Avec le paquet Linux, Ubuntu 24.04 et suivantes refusent le bac à sable de `bubblewrap` : les extensions tournent alors avec les seules protections de Meshloom, et **Réglages → Extensions** le dit. Il en va de même sous macOS et sur une machine sans `bubblewrap`. Sous Windows, les extensions sont désactivées. [Isolation](https://meshloom.app/docs/deep/plugins/#isolation).
- **Un bot qui importe une bibliothèque tierce ne fonctionne pas.** Un bot converti avec `import requests`, par exemple, s’affiche en marche mais échoue à chaque message. [Les bots de la 4.18](https://meshloom.app/docs/deep/plugins/#les-bots-de-la-418-et-avant).
- **Aucune mise à jour ne vous ramène en arrière.** Ni le système de mise à jour ni l’installeur ne descendent sous la 5.0, et Meshloom refuse de démarrer sur une base d’une version plus récente. Gardez votre copie des données de la 4.18 tant que vous n’êtes pas sûr.
- **Meshloom Remote a un quota mensuel par instance.** [Limites](https://meshloom.app/docs/deep/remote/#limites).

---

## [4.18.3] - 2026-11-07

Meshloom now learns about new versions from Community, and some versions are no longer installed automatically.

### Changed

- **Version check through Community.** Every Meshloom, joined or not, asks `api.meshloom.app` for the latest version once every 6 hours, instead of asking GitHub. Your IP address reaches Community; nothing else is sent if you have not joined. While Community cannot be reached, new versions are not discovered and nothing is installed automatically.
- **Some updates must be started by hand.** Meshloom can be told not to install a version on its own, such as a new major version. If automatic updates are on, a banner says the update is available, and **Settings > Updates** says why. **Install now** still works.

### Fixed

- **Automatic updates start when their time window opens.** On Linux package installs, the update due at the start of the window could stop before it began, then report a timeout and wait 6 hours before trying again.

---

### Français

Meshloom découvre désormais les nouvelles versions par Community, et certaines versions ne s’installent plus automatiquement.

#### Modifications

- **Vérification des versions par Community.** Chaque Meshloom, membre ou non, demande la dernière version à `api.meshloom.app` une fois toutes les 6 heures, au lieu de la demander à GitHub. Votre adresse IP parvient à Community ; rien d’autre n’est envoyé si vous n’êtes pas membre. Tant que Community est injoignable, les nouvelles versions ne sont pas découvertes et rien ne s’installe automatiquement.
- **Certaines mises à jour se lancent à la main.** Meshloom peut recevoir la consigne de ne pas installer une version de lui-même, par exemple une nouvelle version majeure. Si les mises à jour automatiques sont activées, un bandeau indique que la mise à jour est disponible, et **Réglages > Mises à jour** en donne la raison. **Installer maintenant** reste disponible.

#### Corrections

- **Les mises à jour automatiques démarrent à l’ouverture de leur plage horaire.** Sur les installations par paquet Linux, la mise à jour prévue au début de la plage pouvait s’arrêter avant de commencer, puis signaler un délai dépassé et attendre 6 heures avant de réessayer.

---


## [4.18.2] - 2026-10-10

Re-running the installer on a Docker stack now keeps the changes you made to your compose file.

### Fixed

- **The installer keeps your edits to docker-compose.yml.** Upgrading from 4.17 means re-running the installer once. If you had edited your compose file, for instance to add a port, it stopped and asked you to edit the file by hand or to regenerate it, which lost your changes. It now lists your changes and offers to keep them, which is the default. It then updates only its own lines (the image and the update helper lines) and leaves yours alone. It checks the result with Docker Compose before writing anything and keeps a `docker-compose.yml.bak-<date>` copy. If it cannot adapt your file, it does not touch it and asks whether to regenerate it.
- **A stack in /root/meshloom is no longer replaced by an empty one.** Run as a regular user, the installer could not see a stack kept under `/root` and offered to create a new one in your home folder, which started on an empty database. It now stops and asks you to run it again as root.

---

### Français

Relancer l'installeur sur une installation Docker conserve désormais les modifications apportées à votre fichier compose.

#### Corrections

- **L'installeur garde vos modifications de docker-compose.yml.** Passer de la 4.17 à la 4.18 demande de relancer l'installeur une fois. Si vous aviez modifié votre fichier compose, par exemple pour ajouter un port, il s'arrêtait et vous demandait de modifier le fichier à la main ou de le régénérer, ce qui effaçait vos changements. Il liste maintenant vos modifications et propose de les garder, ce qui est le choix par défaut. Il ne met alors à jour que ses propres lignes (l'image et les lignes de l'assistant de mise à jour) et laisse les vôtres. Il vérifie le résultat avec Docker Compose avant d'écrire quoi que ce soit et garde une copie `docker-compose.yml.bak-<date>`. S'il ne sait pas adapter votre fichier, il n'y touche pas et vous demande s'il faut le régénérer.
- **Une installation dans /root/meshloom n'est plus remplacée par une installation vide.** Lancé en simple utilisateur, l'installeur ne voyait pas une installation rangée sous `/root` et proposait d'en créer une nouvelle dans votre dossier personnel, qui démarrait sur une base vide. Il s'arrête maintenant et vous demande de le relancer en root.

---


## [4.18.1] - 2026-10-10

Two fixes: the mesh visualizer no longer empties itself when the server clock is off, and the Home Assistant add-on radio proxy answers on its published port.

### Fixed

- **The mesh visualizer keeps its nodes when the server clock is off.** The graph drew each packet, then erased it within a second, leaving only your own node and "Listening for mesh traffic…". It compared the server's packet time with your browser's clock, so a server more than 5 minutes behind made every packet look stale. Live traffic is now timed by when your browser receives it. The same fix applies to the time windows of the raw packet statistics and to the live view.
- **Home Assistant add-on: the radio proxy is reachable.** The add-on publishes port 5051, but the proxy kept listening on 5001, so apps could not connect. It now listens on the published port.
- **Community MQTT settings are checked.** The WebSocket path must start with `/` and contain no spaces, and the email, if set, must look like an address.

---

### Français

Deux corrections : le visualiseur de mesh ne se vide plus quand l'horloge du serveur est décalée, et le proxy radio de l'add-on Home Assistant répond sur son port publié.

#### Corrections

- **Le visualiseur de mesh garde ses nœuds quand l'horloge du serveur est décalée.** Le graphe dessinait chaque paquet puis l'effaçait en moins d'une seconde, ne laissant que votre propre nœud et « En écoute du trafic mesh… ». Il comparait l'heure du paquet donnée par le serveur à l'horloge de votre navigateur : un serveur en retard de plus de 5 minutes rendait chaque paquet trop ancien. Le trafic en direct est maintenant daté à sa réception par votre navigateur. La même correction s'applique aux fenêtres de temps des statistiques de paquets bruts et à la vue en direct.
- **Add-on Home Assistant : le proxy radio est joignable.** L'add-on publie le port 5051, mais le proxy restait à l'écoute sur 5001 : les applications ne pouvaient pas s'y connecter. Il écoute maintenant sur le port publié.
- **Les réglages MQTT Community sont vérifiés.** Le chemin WebSocket doit commencer par `/` et ne contenir aucun espace, et l'e-mail, s'il est renseigné, doit ressembler à une adresse.

---


## [4.18.0] - 2026-10-10

Updates are now signed from end to end, and Meshloom opens faster and stays fast on busy meshes.

### Before you upgrade

- **Fedora: upgrade once by hand.** The 4.17 updater cannot move a Fedora install forward: it asks dnf to install a package that is already installed, which does nothing and still reports success. Run `sudo dnf upgrade --refresh meshloom` once. From 4.18 on, the in-app update works.
- **Docker installs made with the one-line installer: run it again once.** This switches your stack to the new, secured update helper. Your radio settings are kept, your compose file is backed up first, and the installer stops and shows you the difference if you edited that file. Until you do, Settings, Updates shows a banner reminding you.
- **The apt and dnf repository is now signed.** This is its first signed release. The key fingerprint is `D852 F2F0 892A BF37 9F52 D110 FB3E B7BB C439 35C8` (Meshloom Release Signing <releases@meshloom.app>). Package installs switch to it on their own during this upgrade.

### Security

- **Updates install only what Meshloom signed.** The part of the updater that runs as root no longer reads anything the app can write. It takes its target from the signed repository or signed release files, refuses unsigned or "trusted" sources, refuses downgrades, and stops rather than guess when something is off. Docker installs are pinned to an exact, verified image.
- **Signed release files.** Each release publishes a signed `SHA256SUMS` for its packages, release zip and installer, and a signed `OCI-DIGESTS` for the Docker image. Debian and RPM packages are signed too, and builds carry provenance attestations, so you can check where a file came from.
- **Map security fix.** The live map library is upgraded to MapLibre 6, which fixes a critical advisory (GHSA-jrc7-96c5-q579).

### Faster

- **The first load is about a third lighter.** Rarely used panels load when you open them, and only your language is downloaded.
- **Busy meshes no longer slow everything down.** A repeated advert is about 15 times cheaper to handle, unread counts about 19 times faster to compute, and channel messages are matched to their channel more directly. Since these all ran under the same database lock, every other request waits less too.
- **A slow browser tab no longer holds up the others.** Each open tab gets its own bounded queue. During a burst of radio traffic, raw packet frames are dropped for a tab that falls behind instead of disconnecting it.

### Fixed

- **Reconnecting is calmer and loses nothing.** After a dropped connection, the app retries with a growing delay instead of a fixed one, and a late snapshot can no longer overwrite newer messages that arrived live.
- **Numbers follow your language.** Counts and distances use your language's separators, for example `0,3` in French.
- **Shutdown and database upgrades are safer.** Each shutdown step is bounded and logged, the database is always closed, and each database upgrade is applied together with its version number, so an interrupted upgrade cannot leave it half done.

### What's new

- **Optional raw packet retention.** A new setting, `raw_packet_retention_days` (off by default), deletes packets that were never decrypted after that many days and gives the space back. Packets deleted this way cannot be decrypted later, even if you add the right channel or contact key. For now it is set through the API only.

---

### Français

Les mises à jour sont désormais signées de bout en bout, et Meshloom s'ouvre plus vite et reste rapide sur un réseau chargé.

#### Avant de mettre à jour

- **Fedora : mettez à jour une fois à la main.** Le système de mise à jour de la 4.17 ne fait pas avancer une installation Fedora : il demande à dnf d'installer un paquet déjà installé, ce qui ne fait rien et annonce pourtant un succès. Lancez une fois `sudo dnf upgrade --refresh meshloom`. À partir de la 4.18, la mise à jour depuis l'application fonctionne.
- **Installations Docker faites avec l'installeur en une ligne : relancez-le une fois.** Il fait passer votre installation au nouveau système de mise à jour sécurisé. Vos réglages radio sont conservés, votre fichier compose est sauvegardé d'abord, et l'installeur s'arrête en montrant la différence si vous l'avez modifié. D'ici là, Réglages, Mises à jour affiche un bandeau de rappel.
- **Le dépôt apt et dnf est maintenant signé.** C'est sa première version signée. L'empreinte de la clé est `D852 F2F0 892A BF37 9F52 D110 FB3E B7BB C439 35C8` (Meshloom Release Signing <releases@meshloom.app>). Les installations par paquet passent dessus d'elles-mêmes pendant cette mise à jour.

#### Sécurité

- **Les mises à jour n'installent que ce que Meshloom a signé.** La partie du système de mise à jour qui tourne en root ne lit plus rien que l'application peut écrire. Elle prend sa cible dans le dépôt signé ou les fichiers de version signés, refuse les sources non signées ou « de confiance », refuse les retours en arrière, et s'arrête plutôt que de deviner quand quelque chose cloche. Les installations Docker sont épinglées sur une image exacte et vérifiée.
- **Fichiers de version signés.** Chaque version publie un `SHA256SUMS` signé pour ses paquets, son archive et son installeur, et un `OCI-DIGESTS` signé pour l'image Docker. Les paquets Debian et RPM sont signés eux aussi, et les builds portent des attestations de provenance : on peut vérifier d'où vient un fichier.
- **Correctif de sécurité de la carte.** La bibliothèque de la carte en direct passe à MapLibre 6, qui corrige une alerte critique (GHSA-jrc7-96c5-q579).

#### Plus rapide

- **Le premier chargement est allégé d'environ un tiers.** Les panneaux peu utilisés se chargent à l'ouverture, et seule votre langue est téléchargée.
- **Un réseau chargé ne ralentit plus tout.** Une annonce répétée coûte environ 15 fois moins cher à traiter, les compteurs de non-lus se calculent environ 19 fois plus vite, et les messages de canal retrouvent leur canal plus directement. Comme tout cela passait par le même verrou de base de données, les autres requêtes attendent moins aussi.
- **Un onglet lent ne bloque plus les autres.** Chaque onglet ouvert a sa propre file bornée. Pendant une rafale de trafic radio, les paquets bruts sont abandonnés pour l'onglet qui prend du retard au lieu de le déconnecter.

#### Corrections

- **La reconnexion est plus sereine et ne perd rien.** Après une coupure, l'application réessaie avec un délai croissant plutôt que fixe, et un instantané en retard ne peut plus écraser des messages plus récents arrivés en direct.
- **Les nombres suivent votre langue.** Compteurs et distances utilisent les séparateurs de votre langue, par exemple `0,3` en français.
- **Arrêt et mises à niveau de la base plus sûrs.** Chaque étape de l'arrêt est bornée et journalisée, la base est toujours fermée, et chaque mise à niveau de la base est appliquée avec son numéro de version : une mise à niveau interrompue ne peut plus la laisser à moitié faite.

#### Quoi de neuf

- **Conservation des paquets bruts, en option.** Un nouveau réglage, `raw_packet_retention_days` (désactivé par défaut), supprime après ce nombre de jours les paquets jamais déchiffrés et récupère la place. Un paquet supprimé ainsi ne pourra plus être déchiffré, même si vous ajoutez plus tard la bonne clé de canal ou de contact. Pour l'instant, il se règle uniquement par l'API.

---


## [4.17.0] - 2026-10-07

The Home Assistant map is back, and "Mark all read" is now on the conversation list, one tap away.

### Fixed

- **The map shows again on Home Assistant.** The tiles had been replaced by an "access blocked" picture from OpenStreetMap. You get the real map back.

### What's new

- **"Mark all read" on the conversation list.** When some conversations are unread, a "Mark all read" control appears. One tap clears every unread badge. It used to sit in Tools, out of the way. It is now where you need it.

---

### Français

La carte revient sur Home Assistant, et « Tout lu » est maintenant sur la liste des conversations, à portée de pouce.

#### Corrections

- **La carte s'affiche de nouveau sur Home Assistant.** Les tuiles étaient remplacées par une image « accès bloqué » d'OpenStreetMap. La vraie carte est de retour.

#### Quoi de neuf

- **« Tout lu » sur la liste des conversations.** Dès qu'il reste des conversations non lues, un bouton « Tout lu » apparaît. Un geste efface tous les badges d'un coup. Il se cachait dans Outils ; il est maintenant là où on en a besoin.

---

## [4.16.1] - 2026-09-25

Naming your region no longer depends on a repeater answering.

### Fixed

- **Region discovery says what went wrong.** Every failure looked the same: a repeater out of range, a radio whose contact list is full and an unexpected error all reported "did not answer", which left a count and no next step. Each repeater now says which of those happened, and a full contact list, which fails every repeater at once for a reason none of them caused, is named as such.
- **Discovery gives a repeater a fair chance.** A single request was sent, though a lost packet over the air is ordinary, and every repeater got the same ten seconds whether it was next door or four hops away. A second request now goes out when nothing comes back, and the wait follows the distance, with a ceiling so one unreachable node cannot hold the sweep open.

### What's new

- **Propose regions from traffic you have already heard.** Asking repeaters is not the only way to name a region, and it is the one that depends on the radio reaching them. A packet cannot be asked which region it belongs to, but a proposed name can be checked against packets already stored, which needs no radio and answers in a second. Settings, Radio now offers this next to the discovery sweep: it proposes candidates from the scopes you are configured with and the places your repeaters are named after, says how much of your traffic each one explains, and adds the right one to the list in a click.

---

### Français

Nommer sa région ne dépend plus de la réponse d'un répéteur.

#### Corrections

- **La découverte des régions dit ce qui a échoué.** Toutes les erreurs se ressemblaient : un répéteur hors de portée, une radio dont le carnet de contacts est plein et une erreur inattendue affichaient toutes « n'a pas répondu », ce qui laissait un compteur et aucune marche à suivre. Chaque répéteur indique désormais laquelle s'est produite, et le carnet plein, qui fait échouer tous les répéteurs d'un coup pour une raison qu'aucun d'eux n'a causée, est nommé comme tel.
- **La découverte laisse sa chance à un répéteur.** Une seule requête partait, alors qu'un paquet perdu sur les ondes est banal, et chaque répéteur recevait les mêmes dix secondes qu'il soit voisin ou à quatre sauts. Une seconde requête part maintenant quand rien ne revient, et l'attente suit la distance, avec un plafond pour qu'un nœud injoignable ne retienne pas le balayage.

#### Quoi de neuf

- **Proposer des régions depuis le trafic déjà reçu.** Interroger les répéteurs n'est pas la seule façon de nommer une région, et c'est celle qui dépend de la radio pour les atteindre. On ne peut pas demander à un paquet de quelle région il vient, mais on peut confronter un nom proposé aux paquets déjà stockés, ce qui n'utilise pas la radio et répond en une seconde. Réglages, Radio propose désormais cela à côté du balayage : des candidats tirés de vos portées configurées et des lieux d'après lesquels vos répéteurs sont nommés, le nombre de paquets que chacun explique, et un clic pour ajouter le bon à la liste.

---

## [4.16.0] - 2026-09-23

Meshloom can run a radio test through Community and read the result on a map. Locate can show a coverage disk when Community knows a first repeater.

### What's new

- **A radio test with a map.** Tools → Test radio sends one flood, then shows who heard it and how the signal travelled. Meshloom ears wear the logo; other stations are coloured by role, as on the live map, and the margin lists them.
- **Coverage on Locate.** When Community knows a first repeater, Locate adds a coverage disk.

---

### Français

Meshloom peut lancer un test radio via Community et lire le résultat sur une carte. La localisation affiche aussi un disque de couverture quand Community connaît un premier répéteur.

#### Quoi de neuf

- **Un test radio avec carte.** Outils → Test radio : un flood, puis une carte de qui l’a entendu et du chemin du signal. Les oreilles Meshloom portent le logo ; les autres sont colorés selon leur rôle, comme sur Live. On les retrouve dans la marge.
- **Couverture à la localisation.** Quand Community connaît un premier répéteur, Localiser ajoute un disque de couverture.

---

## [4.15.0] - 2026-09-21

Meshloom shows more clearly what the radio is hearing. The traffic screen is easier to follow, the network has a notebook for its backstage, and after you send a message you can see how many stations heard it. The radio battery is back on screen.

### What's new

- **The traffic screen finally reads in plain words.** Tools → Packet feed: each line has a name you understand, not Unknown everywhere. You can search, filter, and pause the list. Tap a line to open the person, the map, or the network picture. You can look back at older traffic while live traffic keeps arriving.
- **A notebook for what the network does behind the scenes.** Tools → Control journal: logins, status checks, the small exchanges the network makes outside chat. It is laid out like conversations, not a dump of lines. Other people's private details stay hidden—you only see that something happened.
- **The "heard by" ear on what you send, too.** A small ear shows how many Community stations say they heard the message. It was already on incoming channel messages. It now appears on private messages and on what you send, and the number goes up as more stations hear it.
- **The radio battery visible again.** After a redesign, the charge had vanished from the screen. It is back next to the radio status; on a computer there is enough room to read it.

### Fixed

- **Docker install with the radio plugged in.** If the radio is on USB or Bluetooth, the installer finds it by itself. Several devices: it asks which one. A radio already on the network needs nothing extra.

---

### Français

Meshloom montre mieux ce que la radio entend. On s’y retrouve dans le trafic, on lit un carnet des coulisses du réseau, et après un message on voit combien de postes l’ont entendu. La batterie de la radio est revenue à l’écran.

#### Quoi de neuf

- **L’écran du trafic se lit enfin.** Outils → Flux de paquets : chaque ligne porte un nom qu’on comprend, au lieu de « Inconnu » partout. On peut chercher, filtrer, mettre la liste en pause. Un clic ouvre la personne, la carte ou le schéma du réseau. On peut remonter l’ancien trafic pendant que le direct continue d’arriver.
- **Un carnet pour les coulisses du réseau.** Outils → Journal de contrôle : connexions, demandes d’état, les petits échanges que le réseau se fait hors des discussions. C’est rangé comme des conversations, pas comme une pluie de lignes. Ce qui est privé chez les autres reste invisible ; on voit seulement qu’il s’est passé quelque chose.
- **L’oreille « qui a entendu », aussi sur ce qu’on envoie.** Une petite oreille indique combien de postes Community disent avoir entendu le message. Elle était déjà là sur les messages de salon reçus. Elle apparaît maintenant sur les messages privés et sur ceux qu’on envoie, et le chiffre monte quand d’autres l’entendent.
- **La batterie de la radio, de nouveau visible.** Après une refonte, le pourcentage avait disparu de l’écran. Il est revenu à côté de l’état de la radio ; sur ordinateur, il a assez de place pour se lire.

#### Corrections

- **Installer Docker avec la radio branchée.** Si la radio est en USB ou en Bluetooth, l’installateur la trouve tout seul. Plusieurs appareils : il demande lequel. Radio déjà sur le réseau : rien de plus à faire.

---

## [4.14.2] - 2026-09-20

A thumbs-up in the conversation list used to show up as coded text. A conversation you watched would slip down as others spoke. And the locate map could empty itself while Community was still thinking.

### What's new

- **The list now says who reacted.** In the chat itself the emoji was already on the message. The conversation list, though, showed `r:90fd:00`. It now reads as a sentence: Alice reacted 👍 to "see you at 8". A GIF or a place says so in plain words, too.
- **Pin keeps a chat at the top of the list.** Favourites are unchanged: still the shortcut row of faces at the top. Pinning is different—it holds a contact or channel up in the main list, still sorted among pins by who spoke last. Use the chevron on each row, or the same menu from the chat header: pin, notifications, mute, favourite, a channel's regional setting, leave or delete.

### Fixed

- **Locate someone from what you already know.** Start typing a name and matching contacts from your list show up right away. The map is drawn from your radio and local store first. If Community later adds people it has heard, those circles appear when they arrive. When Community is slow or silent, the local map stays put instead of going blank.

---

### Français

Un pouce en l'air, dans la liste, s'écrivait en code. Une conversation qu'on suivait glissait vers le bas quand d'autres parlaient. Et la carte de localisation pouvait se vider pendant que Community réfléchissait encore.

#### Quoi de neuf

- **Dans la liste, une réaction se lit comme une phrase.** Dans le fil, l'emoji était déjà sur le message. C'est la liste qui montrait `r:90fd:00`. Maintenant : Alice a réagi par 👍 à « on se voit à 20 h ». Un GIF ou un lieu s'écrivent aussi en clair.
- **Épingler garde un fil en haut de la liste.** Les favoris, eux, ne changent pas : toujours la rangée de raccourcis en haut. L'épingle, c'est autre chose — elle maintient un contact ou un salon en tête dans la liste principale, toujours triés entre épinglés selon le dernier message. Le chevron sur chaque ligne, ou le même menu depuis l'en-tête du fil : épingler, notifications, sourdine, favori, réglage régional du salon, quitter ou supprimer.

#### Corrections

- **Localiser quelqu'un avec ce qu'on connaît déjà.** On commence à taper un nom et les contacts correspondants de la liste apparaissent tout de suite. La carte se trace d'abord avec la radio et ce que Meshloom a en local. Si Community ajoute ensuite des personnes qu'il a entendues, les cercles s'affichent quand ils arrivent. Si Community est lent ou ne répond pas, la carte locale reste à l'écran au lieu de disparaître.

---

## [4.14.1] - 2026-09-19

The conversation header had two bells. One now picks how you are notified. The other is a speaker, and it mutes a channel for a while.

### Fixed

- **The bell is for notifications.** Open it and tick Push, Email and/or Webhook for that conversation. An old "bell on" used to turn every medium on, so people who only wanted a phone nudge got every message by email.
- **The slashed speaker is for mute.** Fifteen minutes, half an hour, one hour, a few hours, a day, or until you unmute.

---

### Français

L'en-tête d'une conversation avait deux cloches. L'une choisit maintenant comment on vous prévient. L'autre est un haut-parleur : elle met le salon en sourdine pour un temps.

#### Corrections

- **La cloche, c'est les notifications.** On l'ouvre, on coche Push, e-mail et/ou webhook pour cette conversation. Une ancienne cloche activée allumait tout, donc ceux qui voulaient juste une alerte sur le téléphone recevaient chaque message par e-mail.
- **Le haut-parleur barré, c'est la sourdine.** Quinze minutes, une demi-heure, une heure, quelques heures, une journée, ou jusqu'à ce qu'on le réactive.

---

## [4.14.0] - 2026-09-19

Meshloom can now call you when something is off. This release watches the nodes you already poll, delivers the news the way you want, and makes managing several Meshloom instances simpler.

### What's new

- **Telemetry alerts for the nodes you already watch.** A low battery or a silent repeater used to be something you noticed in a dashboard, if you were looking. Settings → Alerts now watches the nodes you already poll: battery, noise, a missing GPS fix, missed polls, and the sensor readings Meshloom already collects. Defaults apply everywhere; a single node can have its own thresholds. Alerts stay quiet until you track a node and turn a rule on.
- **Choose how each event reaches you.** Push was the only voice. Email and a webhook are now destinations you set once in Settings → Notifications.
- **Name the server, for people running more than one.** Someone with Meshloom at home, at work and at a relative's house had three interfaces that looked identical. A band across the top can now say which one you opened. It lives with the instance, so every phone and laptop sees the same name. Size, weight, a handful of fonts, and a colour you can tell apart at a glance. Empty means no band at all — still the default.
- **Favourites wear a star.** A long mixed list used to look the same for everyone. A small star on the avatar now marks the people and rooms you pinned.
- **Discovered hashtag rooms wait in their own inbox.** Channels Meshloom discovers from Meshloom Community no longer land in Chat as if you had joined them. They wait under Tools → Discovered channels until you adopt or refuse them, and they stay out of the usual notification noise. Rooms you already have stay where they are.

---

### Français

Meshloom peut désormais vous appeler quand quelque chose cloche. Cette version veille sur les nœuds que vous interrogez déjà, vous prévient comme vous le souhaitez, et rend plus simple la gestion de plusieurs instances de Meshloom.

#### Quoi de neuf

- **Des alertes de télémétrie pour les nœuds que vous suivez déjà.** Une batterie faible ou un répéteur silencieux, c'était quelque chose qu'on voyait sur un tableau de bord, si on regardait. Réglages → Alertes surveille désormais les nœuds que vous interrogez déjà : batterie, bruit, un GPS qui disparaît, des sondes manquées, et les capteurs que Meshloom collecte déjà. Les seuils par défaut s'appliquent partout ; un nœud peut avoir ses propres seuils. Les alertes restent silencieuses tant que vous ne suivez pas un nœud et n'activez pas une règle.
- **Choisissez comment chaque événement vous atteint.** La notification push était la seule voix. L'e-mail et un webhook sont désormais des destinations que vous réglez une fois dans Réglages → Notifications.
- **Nommez le serveur, pour ceux qui en font tourner plusieurs.** Quelqu'un avec Meshloom à la maison, au travail et chez un proche avait trois interfaces identiques. Un bandeau en haut de page peut désormais dire laquelle vous avez ouverte. Il vit avec l'instance, donc chaque téléphone et chaque ordinateur voient le même nom. Taille, graisse, quelques polices, et une couleur qu'on distingue d'un coup d'œil. Vide, c'est aucun bandeau — toujours le défaut.
- **Les favoris portent une étoile.** Une longue liste mélangée avait le même visage pour tout le monde. Une petite étoile sur l'avatar marque désormais les personnes et les salons que vous avez épinglés.
- **Les salons hashtag découverts attendent dans leur propre boîte.** Les canaux que Meshloom découvrent depuis Meshloom Community n'atterrissent plus dans Discussions comme si vous les aviez rejoints. Ils attendent sous Outils → Canaux découverts jusqu'à ce que vous les adoptiez ou les refusiez, et ils restent hors du bruit habituel des notifications. Les salons que vous avez déjà restent où ils sont.

---

## [4.13.6] - 2026-09-19

The mesh graph still labelled unknown hops as hex, even when Meshloom Community already knew the name.

### Changed

- **Name unknown graph nodes from Community.** Repeaters and other hops the radio does not know can pick up a Community directory name. An orange globe marks that it came from the directory, not your contact list.
- **Keep those lookups alive on a busy mesh.** Incoming packets no longer cancel the request, so names can still appear while traffic is flowing.

1-byte hops stay hex. A local contact or advert-path hint still wins.

---

### Français

Le graphe du mesh affichait encore les hops inconnus en hex, même quand Meshloom Community connaissait déjà le nom.

#### Modifications

- **Nommer les nœuds inconnus du graphe via Community.** Les répéteurs et autres hops que la radio ne connaît pas peuvent recevoir un nom de l’annuaire Community. Un globe orange indique que ça vient de l’annuaire, pas de votre liste de contacts.
- **Garder ces lookups vivants sur un mesh actif.** Les paquets entrants n’annulent plus la requête, donc les noms peuvent encore apparaître pendant que le trafic circule.

Les hops 1 octet restent en hex. Un contact local ou un hint de chemin d’advert gagne toujours.

---

## [4.13.5] - 2026-09-19

Install still painted a red `systemctl` error after a successful package upgrade, because Meshloom waited inside the service that the upgrade restarts.

### Changed

- **Click Install without the leftover systemctl error.** The app no longer blocks on `systemctl start`. It drops a request file; systemd starts the helper. The old process is killed so the tab sees a restart and reloads on the new version, even if the last job file still says failed.
- **The next Install click starts.** After this upgrade the update watcher is already running, so a later apply is not a silent 202.

Auto-update windows and non-package installs are unchanged.

---

### Français

Installer affichait encore une erreur `systemctl` rouge après une mise à jour de paquet réussie : Meshloom attendait à l’intérieur du service que l’upgrade redémarre.

#### Modifications

- **Cliquer sur Installer sans l’erreur systemctl résiduelle.** L’app ne bloque plus sur `systemctl start`. Elle pose un fichier de demande ; systemd lance le helper. L’ancien process est tué pour que l’onglet voie un redémarrage et se recharge sur la nouvelle version, même si le dernier job dit encore failed.
- **Le clic Installer suivant part.** Après cette mise à jour, le watcher est déjà actif, donc un apply plus tard n’est plus un 202 silencieux.

Les fenêtres d’auto-update et les installs hors paquet ne changent pas.

---

## [4.13.4] - 2026-09-18

`#live` was still painting Community nodes that had not advertised for days, because Stats treated every directory pull as a fresh sighting.

### Changed

- **Hide Community pins after 24 hours.** `#live` only keeps a directory pin if the node was last heard within 24 hours. Re-importing the catalogue no longer refreshes that clock.
- **Show a pin when a live packet has GPS.** An origin or hop with exact coordinates is drawn as soon as the frame arrives, without waiting for the next directory fetch.

`#map` and local GPS contacts are unchanged.

---

### Français

`#live` affichait encore des nœuds Community qui n’avaient plus annoncé depuis plusieurs jours : Stats prenait chaque rechargement de l’annuaire pour une nouvelle observation.

#### Modifications

- **Masquer les épingles Community après 24 heures.** Sur `#live`, une épingle d’annuaire ne reste que si le nœud a été entendu dans les 24 dernières heures. Relire le catalogue ne remet plus cette horloge à zéro.
- **Afficher une épingle dès qu’un paquet live a un GPS.** Une origine ou un saut avec des coordonnées exactes est dessiné à l’arrivée de la trame, sans attendre le prochain chargement de l’annuaire.

`#map` et les contacts GPS locaux ne changent pas.

---

## [4.13.3] - 2026-09-18

Give your mesh a voice. This release turns Live View into a living, breathing sensory experience with procedural sound effects, upgrades your mesh routing clarity with 2-byte path hashing by default, and proudly badges fellow Meshloom operators across the Community map.

### What's new

- **Hear the mesh pulse in real time.** Live View now features procedural audio synthesis for packets travelling across the air. Listen to your network with three distinct sound themes: gentle **Bubbles** for subtle monitoring, futuristic **Laser** pulses that shift pitch with travel time, or retro **8-bit** arcade bleeps. It is entirely synthesized in your browser (no extra assets to download), spatial and viewport-aware so off-screen traffic won't overwhelm you, polyphony-limited to 4 voices, and starts politely muted on every reload so it never plays uninvited.
- **2-byte path hashing by default for cleaner routes.** On busy meshes, 1-byte hop hashes collide constantly, muddying routes and traceroutes. Meshloom now automatically opts supported radios into 2-byte path hashing (up to 32 hops across 65,536 hash buckets), giving you dramatically sharper route visibility. If you intentionally prefer 1-byte, Meshloom remembers your choice across reconnects. A discreet banner in the app lets you know if your radio is still running 1-byte mode, with a one-click shortcut to settings.
- **Spot fellow Meshloom nodes on the Community map.** When viewing packet reach and observers who heard your transmission, nodes powered by Meshloom now proudly display the Meshloom mark next to their name. See your local Meshloom community grow at a glance.
- **Collapsible Live View legend.** Clean up your map viewport whenever you want: the entire map legend (packet types and roles) can now be collapsed down to a compact toggle with a single click, and your display preference is saved across sessions.
- **Quick adverts directly from Live View.** Trigger advertisements without leaving your map: two dedicated header buttons let you fire a Zero-hop advert to your direct neighbours or a Flood advert across the network with a single click.

---

### Français

Donnez de la voix à votre mesh. Cette version transforme la Vue Live en une véritable expérience sensorielle grâce à des effets sonores synthétisés en temps réel, améliore la précision de vos routes grâce au hachage de chemin sur 2 octets par défaut, et met en avant la communauté en affichant l'emblème Meshloom pour les nœuds du réseau.

#### Nouveautés

- **Écoutez le pouls du mesh en direct.** La Vue Live s'enrichit d'une synthèse audio procédurale qui donne vie aux paquets traversant les ondes. Trois ambiances sonores sont au choix : **Bulles** pour une ambiance douce et discrète, **Laser** pour des impulsions spatialisées dont le timbre varie avec le trajet, ou **8-bit** pour une touche rétro d'arcade. Entièrement généré par le navigateur (aucun fichier audio à charger), le son respecte votre champ de vision pour ne pas saturer lorsque du trafic survient hors écran, limite la polyphonie à 4 voix et reste poliment désactivé au chargement de la page pour ne jamais surprendre.
- **Hachage de chemin sur 2 octets par défaut pour des routes plus nettes.** Sur un mesh actif, le hachage sur 1 octet (limité à 256 valeurs) génère de fréquentes collisions qui brouillent l'affichage des routes et des traces. Meshloom bascule désormais automatiquement les radios compatibles en hachage sur 2 octets (jusqu'à 32 sauts parmi 65 536 combinaisons), garantissant une lisibilité bien supérieure. Si vous préférez conserver 1 octet, votre choix est désormais mémorisé d'une reconnexion à l'autre. Un bandeau discret vous signale si votre radio tourne encore en 1 octet, avec un accès direct aux réglages.
- **Repérez les nœuds Meshloom sur la carte Community.** Dans la fenêtre de portée des observateurs ayant capté votre message, les nœuds propulsés par Meshloom affichent désormais fièrement le logo Meshloom à côté de leur nom. Repérez en un clin d'œil vos pairs dans la région !
- **Légende repliable sur la Vue Live.** Gagnez de la place sur votre carte : l'intégralité de la légende (types de paquets et rôles) peut désormais être repliée en une pastille compacte d'un simple clic sur son chevron, et votre préférence est conservée d'une visite à l'autre.
- **Annonces rapides directement depuis la Vue Live.** Déclenchez vos annonces sans quitter la carte des yeux : deux boutons dédiés dans la barre d'en-tête vous permettent d'émettre une annonce Zéro saut (voisins directs) ou une annonce Flood (tout le réseau) d'un simple clic.

---

## [4.13.2] - 2026-09-18

After an in-app upgrade, the next Install click failed. The update helper rewrote the job status as root, so Meshloom could not start another apply.

#### Fixed

* **Install click after an upgrade:** The helper now leaves the update job file owned by `meshloom`. A leftover root-owned file is replaced in place. The next Install click can start.

---

### Français

Après une mise à jour depuis l’UI, le clic Installer suivant échouait. Le helper réécrivait le statut de mise à jour en root, donc Meshloom ne pouvait plus en relancer une.

#### Corrections

* **Clic Installer après une mise à jour :** Le helper laisse désormais le fichier de statut à `meshloom`. Un fichier resté root est remplacé sur place. Le clic Installer suivant peut partir.

---


## [4.13.1] - 2026-09-18

A 4.12 node that clicked Install went dark. The old package disabled the systemd unit on the way out, and nothing started it again.

#### Fixed

* **Service after in-app upgrade:** Upgrading the `.deb` / `.rpm` no longer runs `systemctl disable --now meshloom`. The apply helper starts the unit when the package is in. If a 4.12 → 4.13.0 click already stopped yours: `sudo systemctl enable --now meshloom`. The database is untouched.

---

### Français

Un nœud en 4.12 qui cliquait Installer se retrouvait sans interface. L’ancien paquet désactivait l’unit systemd en partant, et rien ne la relançait.

#### Corrections

* **Service après mise à jour depuis l’UI :** L’upgrade `.deb` / `.rpm` ne fait plus `systemctl disable --now meshloom`. Le helper relance l’unit une fois le paquet posé. Si un clic 4.12 → 4.13.0 a déjà tout arrêté : `sudo systemctl enable --now meshloom`. La base n’est pas touchée.

---

## [4.13.0] - 2026-09-17

#### Added & Changed

* **Desktop Messaging Behavior:** Pressing `Enter` on desktop environments now sends the message, reverting the behavior introduced in 4.11. `Shift+Enter` inserts a line break. Touchscreen devices retain the standard newline behavior.
* **Map Enhancements:** Detailed view for repeater neighbors now displays SNR, distance, and GPS coordinates directly on the map pin. Added a persistent display option that leaves labels visible on all mapped neighbors. Fixed a rendering bug where text-wrapping tooltips would incorrectly collapse.
* **Updates Management:** Added a dedicated settings page (Settings → Updates). Users can now check for updates, install immediately, or schedule automatic updates (specific weekdays and times). Update notifications are now unobtrusive, indicated by a single pulse on the radio status indicator.
* **Radio Location Picker:** Settings → Radio now features an interactive map for setting coordinates. The map centers on existing coordinates, falling back to the Community IATA location, the browser's timezone city, or a global view. Clicking the map automatically populates the coordinate fields.

#### Fixed

* **Raspberry Pi Installer:** Resolved an "illegal instruction" crash for Raspberry Pi 1 and the original Pi Zero (`armv6l` architectures). The installer no longer erroneously attempts to install the 32-bit `armv7l` package and correctly defaults to a source installation.
* **API Rate Limiting:** The Community service now properly handles HTTP 429 responses from the Stats API (limit: 30 upserts/hour/key) by pausing requests until the hourly limit resets, rather than continuously retrying.
* **Airport Search:** The Community airport list now includes latitude and longitude data provided by Stats, which feeds into the new location picker's IATA fallback.

#### Infrastructure & Documentation

* **Raspberry Pi Docs:** Updated the compatibility matrix to clearly define supported installation routes per board (e.g., clarifying that Pi 2 is strictly 32-bit).
* **CI/CD Pipeline (meshloom.app):** Commits modifying user documentation now trigger a webhook to automatically rebuild the companion site.
* **Build Pipeline Optimization:** The 32-bit package build (QEMU) is now decoupled from the main release workflow. Main releases (amd64, arm64, GitHub) deploy first, while the `armhf` build follows asynchronously. Compiled `armv7` wheels are now cached in GHCR, significantly reducing build times for C extensions.

---

### Français

#### Ajouts et Modifications

* **Messagerie sur bureau :** L'appui sur `Entrée` envoie désormais le message. `Maj+Entrée` permet d'insérer un saut de ligne. Les appareils tactiles conservent le saut de ligne sur `Entrée`.
* **Améliorations de la carte :** La vue détaillée des voisins affiche le SNR, la distance et les coordonnées GPS directement sur l'épingle. Ajout d'une option d'affichage permanent des libellés pour tous les voisins cartographiés. Les infobulles s'affichent désormais correctement sans s'écraser.
* **Gestion des mises à jour :** Nouvelle page dédiée (Réglages → Mises à jour) pour vérifier, installer immédiatement ou planifier les mises à jour automatiques (jours de la semaine et heure). La notification de mise à jour est désormais discrète (une seule impulsion sur l'indicateur d'état radio).
* **Sélecteur de position radio :** L'onglet Réglages → Radio intègre désormais une carte interactive. Elle se centre sur les coordonnées existantes, ou à défaut sur l'IATA Community, la ville du fuseau horaire du navigateur, ou une vue globale. Un clic sur la carte remplit automatiquement les champs.

#### Corrections

* **Installateur Raspberry Pi :** Résolution d'un crash sur les Raspberry Pi 1 et Zero d'origine (`armv6l`). L'installateur ne tente plus d'utiliser le paquet 32 bits (`armv7l`) et bascule correctement sur une installation depuis les sources.
* **Rate Limiting (API Stats) :** Le service Community gère correctement les erreurs HTTP 429 (limite de 30 envois/heure/clé). Au lieu de retenter en boucle, il suspend les requêtes jusqu'à la fin de l'heure en cours.
* **Recherche d'aéroports :** La liste des aéroports Community inclut désormais la latitude et la longitude fournies par Stats, utilisées par le nouveau sélecteur de position.

#### Infrastructure & Documentation

* **Documentation Raspberry Pi :** Mise à jour du tableau de compatibilité clarifiant les méthodes d'installation par modèle (ex: le Pi 2 est exclusivement 32 bits).
* **Pipeline CI/CD (meshloom.app) :** Toute modification de la documentation utilisateur déclenche une reconstruction automatique du site web.
* **Optimisation du pipeline de build :** La compilation du paquet 32 bits (sous QEMU) est détachée du flux principal. Les versions amd64, arm64 et GitHub sont publiées en premier, suivies par `armhf`. Les wheels compilés `armv7` sont désormais mis en cache dans GHCR, réduisant drastiquement le temps de compilation des extensions C.
---

## [4.12.2] - 2026-09-17

The armhf package 4.12.1 promised is actually published now.

### Fixed

- **The 32-bit Raspberry Pi package builds.** It is assembled in an emulated armv7 container, which had a compiler but not `make`, so the dependency that builds libsodium stopped it. Nothing else was wrong with it: the rest of 4.12.1 went out as intended while that one job failed on its own.
- **Signing in again after a proxy session expires.** Behind Cloudflare Access or a similar front, an expired session answered every request with a redirect to a login page on another origin. An open page never sees that page, so the interface stayed up with every call failing and no way to sign in. It now notices and offers to reload, which is the only thing such a proxy responds to.

---

### Français

Le paquet armhf annoncé par la 4.12.1 est réellement publié.

#### Corrections

- **Le paquet pour Raspberry Pi 32 bits se construit.** Il est assemblé dans un conteneur armv7 émulé, qui disposait d'un compilateur mais pas de `make`, ce qui bloquait la dépendance chargée de compiler libsodium. Rien d'autre n'était en cause : le reste de la 4.12.1 est sorti normalement pendant que ce seul job échouait.
- **Se reconnecter après l'expiration d'une session au niveau du proxy.** Derrière Cloudflare Access ou équivalent, une session expirée répondait à chaque requête par une redirection vers une page de connexion sur une autre origine. Une page déjà ouverte ne la voit jamais : l'interface restait affichée, tous les appels échouaient, et rien ne permettait de se reconnecter. Elle le détecte désormais et propose de recharger, seule action à laquelle un tel proxy réagit.

---

## [4.12.1] - 2026-09-17

A Raspberry Pi running the 32-bit Raspberry Pi OS can install Meshloom again, and this time from a package.

### Fixed

- **A 32-bit Raspberry Pi installs.** The apt repository held amd64 and arm64, and the installer offered it to any machine with apt without checking whether it carried anything for that architecture. A Pi 3 or a Pi 4 running the 32-bit system ended up with a repository that could not serve it, apt found no candidate, and the install stopped there. It now installs from an armhf package of its own, and the documentation no longer says to reflash in 64-bit.
- **The repository cannot disagree with what it holds.** Its architecture list was written by hand in three places, and one of them missing an entry is exactly what caused the above. It is now read from the packages themselves, and the installer reads it from the repository rather than keeping its own copy.
- **The Raspberry Pi image builds without the Pages signing key**, which was fetched at bake time and failed the build when it was missing.

### Notes

The armhf package is built under emulation, which is slow, so it is attached to the release shortly after the others rather than holding them up. The 64-bit image is still the recommendation for a Pi that can run it: it is faster.

---

### Français

Un Raspberry Pi sous Raspberry Pi OS 32 bits peut de nouveau installer Meshloom, et cette fois depuis un paquet.

#### Corrections

- **Un Raspberry Pi 32 bits s'installe.** Le dépôt apt ne contenait que amd64 et arm64, et l'installeur le proposait à toute machine disposant d'apt sans vérifier qu'il servait cette architecture. Un Pi 3 ou un Pi 4 en 32 bits se retrouvait avec un dépôt incapable de le servir, apt ne trouvait aucun candidat, et l'installation s'arrêtait là. Il s'installe désormais depuis un paquet armhf, et la documentation ne dit plus de reflasher en 64 bits.
- **Le dépôt ne peut plus contredire ce qu'il contient.** Sa liste d'architectures était écrite à la main à trois endroits, et c'est précisément l'oubli de l'une d'elles qui a causé le point ci-dessus. Elle est maintenant lue depuis les paquets eux-mêmes, et l'installeur la lit dans le dépôt au lieu d'en garder une copie.
- **L'image Raspberry Pi se construit sans la clé de signature Pages**, qui était téléchargée au moment de la cuisson et faisait échouer la construction quand elle manquait.

#### Remarques

Le paquet armhf est construit sous émulation, donc lentement : il est attaché à la release peu après les autres plutôt que de les retarder. L'image 64 bits reste la recommandation pour un Pi qui peut la faire tourner, elle est plus rapide.

---

## [4.12.0] - 2026-09-17

This release is about putting Meshloom on a Raspberry Pi and keeping a node current from the app. You flash a card that already has Meshloom on it, you open Settings → About when a newer version is out, and the node installs Meshloom — not the rest of the operating system.

### What's new
- **A Raspberry Pi image you can flash.** A Pi used to mean installing the OS, then Meshloom, then hoping the first boot had a network. `meshloom-rpi-lite-arm64.img.xz` is a Lite 64-bit card with Meshloom already on it, for the Pi 3 and later including the Zero 2 W. The first boot works offline. Wi-Fi, the user and SSH are set in Raspberry Pi Imager 2.0.6 or newer. A screen, if you have one, shows `http://meshloom.local:8000`.
- **About can install the next release.** 4.8 told you a newer version was out. This one can put it on the node, when the apply helper is there — a package install, or Docker that the installer set up. Automatic updates stay off until you turn them on. That path upgrades Meshloom only. It never runs a silent `apt upgrade` of the OS.
- **The other installs keep an honest recipe.** A Home Assistant add-on still updates in Home Assistant. A container or a source tree without a helper still says to update Meshloom by hand. Re-running the installer will put the helper on if it was missing.

### Upgrading

Package and installer-managed Docker nodes pick this up on the next upgrade. An older node that re-runs the one-liner gets the helper if it was missing. Automatic updates stay off. The Pi image is a new file on the GitHub release; flashing it is how you start from a card, not how you upgrade a node that already runs.

---

### Français

Cette version est consacrée à installer Meshloom sur un Raspberry Pi, et à le tenir à jour depuis l'application. Vous flashez une carte qui embarque déjà Meshloom, vous ouvrez Réglages → À propos quand une version plus récente est sortie, et le nœud installe Meshloom — pas le reste du système.

#### Quoi de neuf
- **Une image Raspberry Pi à flasher.** Un Pi voulait dire installer le système, puis Meshloom, puis espérer que le premier démarrage ait un réseau. `meshloom-rpi-lite-arm64.img.xz` est une carte Lite 64-bit avec Meshloom déjà dessus, pour le Pi 3 et plus, Zero 2 W compris. Le premier démarrage marche hors ligne. Le Wi-Fi, l'utilisateur et SSH se règlent dans Raspberry Pi Imager 2.0.6 ou plus récent. Un écran, s'il y en a un, affiche `http://meshloom.local:8000`.
- **À propos peut installer la prochaine release.** La 4.8 vous disait qu'une version plus récente était sortie. Celle-ci peut la poser sur le nœud, quand le helper d'application est là — une install paquet, ou un Docker que l'installateur a mis en place. Les mises à jour automatiques restent éteintes tant que vous ne les activez pas. Ce chemin ne met à jour que Meshloom. Il ne lance jamais un `apt upgrade` silencieux du système.
- **Les autres installs gardent une recette honnête.** Un add-on Home Assistant se met toujours à jour dans Home Assistant. Un conteneur ou une arborescence source sans helper dit encore de mettre à jour Meshloom à la main. Relancer l'installateur pose le helper s'il manquait.

#### Mise à jour

Les nœuds paquet et Docker gérés par l'installateur le reçoivent à la prochaine mise à jour. Un nœud plus ancien qui relance le one-liner récupère le helper s'il manquait. Les mises à jour automatiques restent éteintes. L'image Pi est un nouveau fichier sur la release GitHub ; la flasher, c'est partir d'une carte, pas mettre à jour un nœud qui tourne déjà.

---

## [4.11.0] - 2026-09-17

This release is about living with Meshloom on a foldable, a tablet and a desk. The list and the chat share the screen the way two apps do: you drag the split, you close it when you need the room, and it remembers how you left it. Conversations themselves are a little quieter, and the Meshloom mark finally has a home on the rail.

### What's new
- **The conversation list folds and moves.** A fixed column used to crush a chat or a repeater dashboard on a foldable. The split is now draggable, with a grip in the middle so you can see it is meant to be moved, and you can close the list when you want the whole width. Tablet and desktop each remember their own width, so opening the same instance on a narrow window does not steal the desk layout.
- **Favourites stay in reach.** They wrap onto another row instead of hiding in a sideways scroll, and a chevron puts them away when you want the list back.
- **Radio status lives in one place.** The little "Radio OK" pill in the header said the same thing as the one at the bottom of the rail, and neither said enough. The rail tile now names the transport, and the dialog is where you advertise — flood to tell the whole network you are here, zero-hop for the neighbours in range.
- **Compose is one menu, not three buttons.** Emoji, GIFs and a location sit behind one control, with tabs and a search for emoji the way GIFs already had one. The field just says Message. Send keeps the keyboard open; Enter starts a new line. A message's menu can copy the text.
- **Avatars read as initials.** A hashtag no longer eats the first letter (`#meshloom` is Me, Public is Pu). Two even letters, not a chopped word.
- **An expanded listener on the map keeps its path to itself.** Opening one observer used to draw every other observer's hops at the same time. Collapse, and the whole neighbourhood comes back.
- **The Meshloom mark sits at the top of the desktop rail.** It opens meshloom.app in a new tab, with room beneath it so a reach for Chat cannot miss. Chat is still Chat.

### Upgrading

Nothing to do. The split you set is stored in the browser; an older width is reused until you move it on that screen.

---

### Français

Cette version est consacrée à la vie avec Meshloom sur un pliable, une tablette et un bureau. La liste et la conversation se partagent l'écran comme deux applications : vous déplacez la séparation, vous la fermez quand vous avez besoin de la place, et elle se souvient de comment vous l'avez laissée. Les discussions elles-mêmes sont un peu plus calmes, et le logo Meshloom a enfin une place sur le rail.

#### Quoi de neuf
- **La liste des conversations se plie et se déplace.** Une colonne fixe écrasait un chat ou un tableau de répéteur sur un pliable. La séparation se tire désormais, avec une prise au milieu pour qu'on voie qu'elle est faite pour bouger, et vous pouvez fermer la liste quand vous voulez toute la largeur. Tablette et bureau retiennent chacun leur largeur, si bien qu'ouvrir la même instance dans une fenêtre étroite n'emprunte pas la disposition du bureau.
- **Les favoris restent à portée.** Ils passent sur une autre ligne au lieu de se cacher dans un défilement latéral, et un chevron les range quand vous voulez retrouver la liste.
- **L'état radio habite un seul endroit.** La pastille « Radio OK » du bandeau disait la même chose que celle en bas du rail, et ni l'une ni l'autre n'en disait assez. La tuile du rail nomme maintenant le transport, et c'est dans la fenêtre que vous annoncez — flood pour dire à tout le réseau que vous êtes là, zéro saut pour les voisins à portée.
- **Composer, c'est un menu, plus trois boutons.** Emoji, GIF et un lieu se tiennent derrière une seule commande, avec des onglets et une recherche d'emoji comme les GIF en avaient déjà une. Le champ dit simplement Message. Envoyer garde le clavier ouvert ; Entrée commence une nouvelle ligne. Le menu d'un message peut copier le texte.
- **Les avatars se lisent comme des initiales.** Un dièse ne mange plus la première lettre (`#meshloom` donne Me, Public donne Pu). Deux lettres égales, pas un mot coupé.
- **Un écoutant déplié sur la carte garde son chemin pour lui.** Ouvrir un observateur dessinait en même temps les sauts de tous les autres. Refermez, et tout le voisinage revient.
- **Le logo Meshloom siège en haut du rail desktop.** Il ouvre meshloom.app dans un nouvel onglet, avec de la place en dessous pour qu'un geste vers Discussions ne puisse pas le rater. Discussions reste Discussions.

#### Mise à jour
Rien à faire. La séparation que vous réglez est stockée dans le navigateur ; une ancienne largeur est réutilisée jusqu'à ce que vous la bougiez sur cet écran.

---

## [4.10.1] - 2026-09-16

Publishing works again after the project moved to a new GitHub owner. No change to the application itself.

### Fixed

- **Images publish again.** The image name was built from the repository path, which is fine until an owner has a capital letter in it. `TwinRocket` does, a registry reference must be lowercase, and every build failed the moment the project moved. Nothing had been published since, which left the Home Assistant add-on pointing at an image that did not exist.
- **The dependency layer survives a release.** A release changes one line in `pyproject.toml` and one in `uv.lock`, its own version, and those two files decided whether the build could reuse what it built last time. It could not, so every release recompiled eight C extensions under emulation for armv7: half an hour, measured, for a string the layer never reads.

### Upgrading

Update to 4.10.1 if you install from the Home Assistant add-on store or pull the image directly. 4.10.0 shipped the same application; it is the publishing around it that was broken.

---

### Français

La publication fonctionne de nouveau après le changement de propriétaire du dépôt GitHub. Aucun changement dans l'application elle-même.

#### Corrections

- **Les images se publient de nouveau.** Le nom de l'image était construit à partir du chemin du dépôt, ce qui marche tant qu'aucune majuscule ne s'y trouve. `TwinRocket` en contient, une référence de registre doit être en minuscules, et tous les builds ont échoué dès le déplacement du projet. Plus rien n'était publié depuis, ce qui laissait l'add-on Home Assistant pointer sur une image inexistante.
- **La couche de dépendances survit à une release.** Une release change une ligne dans `pyproject.toml` et une dans `uv.lock`, sa propre version, et ces deux fichiers décidaient si le build pouvait réutiliser ce qu'il avait construit la fois précédente. Il ne le pouvait pas, donc chaque release recompilait huit extensions C sous émulation pour armv7 : une demi-heure, mesurée, pour une chaîne que cette couche ne lit jamais.

#### Mise à jour

Passez en 4.10.1 si vous installez depuis le magasin d'add-ons Home Assistant ou si vous tirez l'image directement. La 4.10.0 embarquait la même application, c'est la publication autour qui était cassée.

---

## [4.10.0] - 2026-09-16

Meshloom says what to do when it has no radio yet, and the Home Assistant add-on stops looking abandoned.

### What's new

- **A new installation tells you what it needs.** Until a radio is configured there are no contacts, no messages and no packets, so every view was empty for a reason none of them could explain. A banner now says so and opens the radio settings. It appears only while the server reports no transport at all, and never covers the settings page it points at.
- **The add-on has an icon, a logo and a description.** It appeared in the Home Assistant store as a grey placeholder with one line of text. Its page now says what Meshloom does before it says how to install it.

### Under the hood

- **Release images build in a fraction of the time.** A commit-dependent value sat above the dependency layer in the Dockerfile, so every push rebuilt it — which on armv7 means compiling eight C extensions under emulation, measured at 21 minutes 47 seconds per build. It now rebuilds only when the dependencies actually change. Each architecture also builds on its own runner instead of sharing one, and arm64 no longer runs under emulation at all.
- **A test that failed at random no longer does.** It reused a lock left behind by another test, which made it fail depending on which worker it landed on rather than on anything in the code.

### Upgrading

Nothing to do. The banner only appears where there is genuinely nothing configured, and an older server that does not report the field is left alone rather than assumed to be broken.

---

### Français

Meshloom dit quoi faire quand aucune radio n'est configurée, et l'add-on Home Assistant cesse d'avoir l'air à l'abandon.

#### Quoi de neuf

- **Une installation neuve annonce ce qui lui manque.** Tant qu'aucune radio n'est configurée, il n'y a ni contacts, ni messages, ni paquets : chaque vue était vide pour une raison qu'aucune d'elles ne pouvait expliquer. Un bandeau le dit désormais et ouvre les réglages radio. Il n'apparaît que si le serveur signale l'absence totale de transport, et jamais par-dessus la page vers laquelle il renvoie.
- **L'add-on a une icône, un logo et une description.** Il apparaissait dans le magasin Home Assistant comme un cadre gris avec une ligne de texte. Sa page dit maintenant ce que fait Meshloom avant d'expliquer comment l'installer.

#### Sous le capot

- **Les images de release se construisent bien plus vite.** Une valeur dépendant du commit se trouvait au-dessus de la couche de dépendances dans le Dockerfile : chaque push la reconstruisait, ce qui sur armv7 signifie compiler huit extensions C sous émulation — 21 minutes 47 secondes par build, mesurées. Elle n'est plus reconstruite que lorsque les dépendances changent réellement. Chaque architecture se construit en outre sur sa propre machine au lieu de les partager, et arm64 ne passe plus du tout par l'émulation.
- **Un test qui échouait au hasard ne le fait plus.** Il réutilisait un verrou laissé par un autre test, ce qui le faisait échouer selon la machine sur laquelle il tombait plutôt que selon le code.

#### Mise à jour

Rien à faire. Le bandeau n'apparaît que là où rien n'est réellement configuré, et un serveur plus ancien qui ne renseigne pas le champ est laissé tranquille plutôt que supposé en panne.

---

## [4.9.1] - 2026-09-16

The Home Assistant add-on's panel opened blank. It works now.

### What's new

- **The add-on panel shows Meshloom.** Opening it from the sidebar gave a blank panel while the log showed a perfectly healthy start. Home Assistant serves an add-on inside a frame, and Meshloom refused to be framed at all — the browser gave up before it asked for anything. It now accepts being framed by a page on the same address, which is what Home Assistant does, and refuses everything else as before.
- **Meshloom can have an address of its own.** The panel is served under Home Assistant's own address, which means it cannot have a hostname of its own — and Web Push needs one. The add-on's **Network** panel now offers the web port. It is blank by default and nothing is opened until a port is filled in; set one, point a tunnel at it, and set `public_url` to the hostname you chose. Use `basic_auth_username` / `basic_auth_password` unless the tunnel authenticates for you.

### Upgrading

Update the add-on and reload the panel. Nothing changes for any other installation: the framing allowance is off unless the host asks for it, and the add-on is the only thing that does.

---

### Français

Le panneau de l'add-on Home Assistant s'ouvrait vide. C'est réparé.

#### Quoi de neuf

- **Le panneau de l'add-on affiche Meshloom.** L'ouvrir depuis la barre latérale donnait un panneau vide alors que le journal montrait un démarrage parfaitement sain. Home Assistant sert un add-on dans un cadre, et Meshloom refusait tout encadrement — le navigateur renonçait avant même de demander quoi que ce soit. Il accepte désormais d'être encadré par une page de la même adresse, ce que fait Home Assistant, et refuse tout le reste comme avant.
- **Meshloom peut avoir une adresse à lui.** Le panneau est servi sous l'adresse de Home Assistant, donc il ne peut pas avoir de nom d'hôte propre — et le Web Push en exige un. Le panneau **Réseau** de l'add-on propose maintenant le port web. Il est vide par défaut et rien n'est ouvert tant qu'aucun port n'y est mis ; renseignez-en un, faites pointer un tunnel dessus, et mettez dans `public_url` le nom d'hôte choisi. Utilisez `basic_auth_username` / `basic_auth_password` à moins que le tunnel n'authentifie à votre place.

#### Mise à jour

Mettez l'add-on à jour et rechargez le panneau. Rien ne change pour les autres installations : l'autorisation d'encadrement reste inactive tant que l'hôte ne la demande pas, et l'add-on est seul à le faire.

---

## [4.9.0] - 2026-09-16

Meshloom installs as a Home Assistant add-on, and now runs on a Raspberry Pi 3.

### What's new

- **Install it from Home Assistant.** If Home Assistant already runs on the machine that will host Meshloom, add the repository to its add-on store and install Meshloom there. The interface arrives in the sidebar, the database is kept with the rest of Home Assistant's data, and it starts and stops with it. The install guide has a one-click button for adding the repository.
- **A Raspberry Pi 3 is enough.** Images are now built for armv7 alongside the 64-bit ones, so the older Pi that many Home Assistant installations run on is covered.
- **The radio proxy port belongs to whoever publishes it.** Inside the add-on, Home Assistant decides which port is reachable, so Meshloom shows the port and says where to change it rather than accepting a value that would leave the proxy listening where nothing is forwarded. Nothing changes for any other installation.
- **An address can be stated rather than guessed.** `MESHCORE_PUBLIC_URL` tells Meshloom the address it is reached at from outside. Proxy headers describe the hop that happened to arrive, and a tunnel can rewrite or strip them; when it does, links built from what arrived point somewhere reachable only from inside. Setting it settles the question once.

### Upgrading

Nothing to do, and nothing changes for an existing installation: both new settings do nothing unless set, and the add-on is a way to install in addition to the ones that exist rather than a change to them.

Release images take longer to build now, since armv7 is compiled under emulation.

---

### Français

Meshloom s'installe comme add-on Home Assistant, et tourne désormais sur un Raspberry Pi 3.

#### Quoi de neuf

- **Installation depuis Home Assistant.** Si Home Assistant tourne déjà sur la machine qui hébergera Meshloom, ajoutez le dépôt à sa boutique de modules complémentaires et installez Meshloom depuis là. L'interface arrive dans la barre latérale, la base est conservée avec le reste des données de Home Assistant, et Meshloom démarre et s'arrête avec lui. Le guide d'installation contient un bouton pour ajouter le dépôt en un clic.
- **Un Raspberry Pi 3 suffit.** Les images sont maintenant construites pour armv7 en plus des architectures 64 bits, ce qui couvre le Pi plus ancien sur lequel tournent beaucoup d'installations Home Assistant.
- **Le port du proxy radio appartient à qui le publie.** Dans l'add-on, c'est Home Assistant qui décide du port joignable : Meshloom affiche donc le port et indique où le changer, au lieu d'accepter une valeur qui laisserait le proxy à l'écoute là où rien n'est redirigé. Rien ne change pour les autres installations.
- **Une adresse peut être déclarée plutôt que devinée.** `MESHCORE_PUBLIC_URL` indique à Meshloom l'adresse à laquelle il est joint depuis l'extérieur. Les en-têtes de proxy décrivent le saut qui est arrivé, et un tunnel peut les réécrire ou les supprimer ; les liens construits à partir de ce qui est arrivé pointent alors vers un endroit joignable seulement de l'intérieur. La renseigner tranche la question une fois pour toutes.

#### Mise à jour

Rien à faire, et rien ne change pour une installation existante : les deux nouveaux réglages n'ont aucun effet tant qu'ils ne sont pas renseignés, et l'add-on est une façon d'installer en plus des existantes, pas une modification de celles-ci.

Les images de release mettent désormais plus longtemps à se construire, armv7 étant compilé sous émulation.

---

## [4.8.0] - 2026-09-16

This release is about the live map. It now keeps going for as long as you leave it open, it draws every kind of traffic in its own colour, and it holds on to what arrives in a rush instead of letting it go. Meshloom also tells you when a newer version is out.

### What's new

- **The live map stays alive.** Until now it filled up quietly: within a minute of opening it, the space it keeps for animations was taken by packets that were queued to be drawn and never got their turn, so the map went still while traffic kept flowing in. The longer you left the tab open, the emptier it looked. It now keeps pace for as long as you watch it.
- **Every kind of packet has its own colour.** Half the traffic used to arrive in the same neutral grey, simply because only five of the network's message kinds had a colour of their own. Requests, replies, group messages, route announcements, traces and the rest are now each recognisable at a glance, and grey has gone back to meaning what it should: something we genuinely could not identify.
- **A busy mesh no longer loses packets on the way to the screen.** When more arrived at once than the map could animate, the surplus was dropped. It now waits its turn and is drawn a moment later, and the oldest is only ever let go once the wait itself gets too long.
- **Hiding a packet kind no longer empties the map.** Filtering the map down to what interests you used to work against you: the hidden traffic still took up the room reserved for drawing, and within seconds nothing else could appear. Filters now do only what you asked of them.
- **The listeners panel tells the truth about how far a message travelled.** For every node that reported hearing a message, the panel showed the same hop count, taken from the first copy of the packet anyone reported rather than from each listener's own account of the route it took. Nodes hundreds of kilometres apart were all credited with hearing it directly. Each listener now carries the route it actually reported, so the hop counts differ from one to the next the way they always should have.
- **A node that never announced its position is no longer placed off the coast of Africa.** A radio with no GPS fix broadcasts zeroes, and zero is a real place on a map: the point where the equator meets the Greenwich meridian, in the Gulf of Guinea. Around one node in twenty was being pinned there, which put a listener 5,400 km from a message it had heard from next door and made the longest-distance figure meaningless. A radio that has not said where it is now simply has no pin.
- **Meshloom tells you when an update is available.** A discreet notice appears when a newer release has been published, with a link to what changed. Instances that have opted out of Community still get it — a fix is worth knowing about either way.

---

### Français

Cette version est consacrée à la carte live. Elle tient désormais la distance aussi longtemps que vous la laissez ouverte, elle dessine chaque type de trafic dans sa propre couleur, et elle conserve ce qui arrive en rafale au lieu de le laisser filer. Meshloom vous signale aussi la sortie d'une nouvelle version.

#### Quoi de neuf

- **La carte live ne s'endort plus.** Jusqu'ici elle se remplissait en silence : une minute après son ouverture, la place qu'elle réserve aux animations était occupée par des paquets en attente de dessin qui n'obtenaient jamais leur tour, si bien que la carte se figeait alors que le trafic continuait d'arriver. Plus l'onglet restait ouvert, plus elle paraissait vide. Elle suit maintenant le rythme aussi longtemps que vous la regardez.
- **Chaque type de paquet a sa couleur.** La moitié du trafic arrivait dans le même gris neutre, simplement parce que cinq types de messages seulement disposaient d'une couleur propre. Les requêtes, les réponses, les messages de groupe, les annonces de route, les traces et les autres sont désormais reconnaissables d'un coup d'œil, et le gris a retrouvé son sens : quelque chose que nous n'avons vraiment pas su identifier.
- **Un mesh chargé ne perd plus de paquets en route vers l'écran.** Quand il en arrivait plus d'un coup que la carte ne pouvait en animer, le surplus était abandonné. Il attend maintenant son tour et se dessine un instant plus tard ; seul le plus ancien finit par être laissé de côté, et uniquement si l'attente devient trop longue.
- **Masquer un type de paquet ne vide plus la carte.** Filtrer la carte pour ne garder que ce qui vous intéresse jouait contre vous : le trafic masqué occupait toujours la place réservée au dessin, et en quelques secondes plus rien d'autre ne pouvait apparaître. Les filtres ne font désormais que ce que vous leur demandez.
- **Le panneau des écoutes dit la vérité sur la distance parcourue par un message.** Pour chaque nœud ayant signalé avoir entendu un message, le panneau affichait le même nombre de sauts, tiré de la première copie du paquet signalée par quiconque plutôt que du trajet rapporté par chaque écoutant. Des nœuds séparés de centaines de kilomètres se voyaient tous crédités d'une écoute directe. Chaque écoutant porte désormais le trajet qu'il a réellement rapporté, si bien que les nombres de sauts diffèrent de l'un à l'autre comme ils auraient toujours dû le faire.
- **Un nœud qui n'a jamais annoncé sa position n'est plus placé au large de l'Afrique.** Une radio sans point GPS diffuse des zéros, et zéro est un lieu réel sur une carte : l'endroit où l'équateur croise le méridien de Greenwich, dans le golfe de Guinée. Environ un nœud sur vingt s'y retrouvait épinglé, ce qui plaçait un écoutant à 5 400 km d'un message qu'il avait entendu d'à côté et rendait la distance maximale dénuée de sens. Une radio qui n'a pas dit où elle se trouve n'a désormais tout simplement pas de repère.
- **Meshloom vous signale les mises à jour.** Un message discret apparaît lorsqu'une version plus récente a été publiée, avec un lien vers ce qui a changé. Les instances qui ont refusé Community le reçoivent aussi : un correctif mérite d'être connu dans tous les cas.

---

## [4.7.6] - 2026-09-15

The unread badge could show a conversation waiting while the unread filter found none to open.

### What's new

- **The unread badge and the unread filter now count the same thing.** The badge counted how many unread counters were not zero, while the filter counted conversations it could actually put on screen. A counter can outlive what it belonged to — a channel that was deleted, a contact this client has not loaded — so the badge could advertise a conversation nobody was able to open. Both now start from the conversations themselves.

---

### Français

Le badge de non-lus pouvait annoncer une conversation en attente alors que le filtre « Non lues » n'en trouvait aucune à ouvrir.

#### Quoi de neuf

- **Le badge de non-lus et le filtre « Non lues » comptent désormais la même chose.** Le badge comptait les compteurs non nuls, tandis que le filtre comptait les conversations qu'il pouvait réellement afficher. Un compteur peut survivre à ce à quoi il appartenait — un canal supprimé, un contact que ce client n'a pas chargé — si bien que le badge pouvait annoncer une conversation que personne ne pouvait ouvrir. Les deux partent maintenant des conversations elles-mêmes.

---

## [4.7.5] - 2026-09-15

The conversation list said how the last message was encoded rather than what it was.

### What's new

- **A GIF, a location pin or a reaction is named in the conversation list.** These travel across the mesh as ordinary text — a GIF is sent as `g:` followed by an id — and the conversation has always drawn them as a picture, a map or an emoji. The list showed the text as it arrived, so a conversation whose last message was a GIF read `g:APqEbxBsVIkWSuFpth`. It now reads GIF, a pin shows the name its sender gave the place, and a reaction shows its emoji. An ordinary message is left exactly as written.

---

### Français

La liste des conversations disait comment le dernier message était encodé plutôt que ce qu'il était.

#### Quoi de neuf

- **Un GIF, une position ou une réaction sont nommés dans la liste des conversations.** Ces contenus circulent sur le mesh sous forme de texte ordinaire — un GIF s'envoie sous la forme `g:` suivi d'un identifiant — et la conversation les a toujours dessinés comme une image, une carte ou un emoji. La liste, elle, affichait le texte tel qu'il arrivait : une conversation dont le dernier message était un GIF affichait `g:APqEbxBsVIkWSuFpth`. Elle affiche désormais GIF, une position montre le nom que son expéditeur a donné au lieu, et une réaction montre son emoji. Un message ordinaire reste exactement tel qu'il a été écrit.

---

## [4.7.4] - 2026-09-15

Opening the packet analyser on a phone left no way out of it.

### What's new

- **A dialog can no longer open underneath the status bar.** The packet analyser's title and its close control ended up in the strip iOS draws its own status bar over: blurred, out of reach, and with nothing else to close the screen with. Dialogs are now bounded by the space the device actually leaves them, so what they put at the top stays reachable.

---

### Français

Ouvrir l'analyseur de paquet sur un téléphone ne laissait aucun moyen d'en sortir.

#### Quoi de neuf

- **Une fenêtre ne peut plus s'ouvrir sous la barre d'état.** Le titre de l'analyseur de paquet et son bouton de fermeture se retrouvaient dans la bande où iOS dessine sa propre barre d'état : flous, hors d'atteinte, et sans autre moyen de quitter l'écran. Les fenêtres sont désormais bornées par la place que l'appareil leur laisse réellement, de sorte que ce qu'elles placent en haut reste accessible.

---

## [4.7.3] - 2026-09-15

Two screens could not be left. Message search and the repeater dashboard take the whole screen on a phone, and neither offered a way back to where you came from.

### What's new

- **Message search and the repeater dashboard can be left again.** Both fill the screen on a phone, and neither had a back control: once inside, the only way out was the browser's own gesture, which an installed app does not have. Both now carry the same control every other screen does.
- **The proxy settings say where their values go.** Every other group of settings states whether it writes to the radio, to Meshloom or to this browser, and whether the change applies at once. This one gave only its name, which is the one thing you already knew.

---

### Français

Deux écrans ne pouvaient pas être quittés. La recherche de messages et le tableau de bord d'un répéteur occupent tout l'écran sur un téléphone, et ni l'un ni l'autre ne proposait de revenir d'où l'on venait.

#### Quoi de neuf

- **On peut de nouveau quitter la recherche de messages et le tableau de bord d'un répéteur.** Les deux remplissent l'écran sur un téléphone et n'avaient aucun bouton de retour : une fois dedans, il ne restait que le geste du navigateur, dont une application installée ne dispose pas. Ils portent désormais le même contrôle que tous les autres écrans.
- **Les réglages du proxy disent où vont leurs valeurs.** Chaque autre groupe de réglages indique s'il écrit dans la radio, dans Meshloom ou dans ce navigateur, et si le changement s'applique immédiatement. Celui-ci ne donnait que son nom, c'est-à-dire la seule chose que vous saviez déjà.

---

## [4.7.2] - 2026-09-14

This release rebuilds the desktop around three columns, gives the left rail a configurable set of entries, and moves interface preferences off each browser and onto the instance, so the same Meshloom looks the same from every device reaching it.

### What's new

- **The desktop is a rail, a list, and the content.** The single 240px column that mixed the tools with the conversations is gone: with thirty channels the tools left the screen entirely, and every row truncated the name, the preview and the time together. The rail offers the same destinations the phone's bar does, so a place added to one can no longer be missing from the other.
- **The column beside the rail belongs to what you are looking at.** Conversations while you are in conversations, the section list while you are in settings, and nothing at all for the map and the tools — each of those is one full-width view, and the list was taking 384px from panes that lay out two columns of their own.
- **Every tool has its own place on the rail**, and you decide which ones and in what order. Settings → Navigation arranges it: move an entry up or down, take one off, put it back. It starts with everything on it, since removing what you do not use is easier than discovering what you never saw.
- **Interface preferences follow you between devices.** The rail's arrangement and the colour theme are kept with the instance rather than in each browser, so setting them on a computer is enough for the phone that reaches the same Meshloom.
- **The theme no longer flashes on load.** The page is served with the theme already applied instead of being told afterwards, and following the operating system is answered before any script runs. A device seeing the instance for the first time corrects itself once and then never again.
- **The radio status says what it knows.** The dot was enough to notice something was wrong and never enough to act on it: it opens a read-out of the radio's state, how this app is reaching it, which radio and firmware answered, and whether a proxy is in the way — without offering to change anything.
- **Android gets its own chrome.** Installed on Android, the bar runs edge to edge with the indicator behind the icon, the back control is a plain arrow, writing a new message is a floating button, and sending is a circle — the platform's conventions rather than another platform's.
- **Leaving settings takes you where you asked.** Choosing a destination from settings could return you to whatever was open beforehand instead.

### Note for upgrades

This release adds a column to the settings table. The change is additive and nothing is rewritten, but the upgrade does touch the database, so take a copy of it first if you keep one.

---

### Français

Cette version reconstruit le desktop autour de trois colonnes, rend la barre de gauche configurable, et sort les préférences d'interface de chaque navigateur pour les rattacher à l'instance : le même Meshloom se présente de la même façon depuis tous vos appareils.

#### Quoi de neuf

- **Le desktop, c'est une barre, une liste et le contenu.** L'unique colonne de 240 px qui mélangeait les outils et les conversations disparaît : avec trente canaux, les outils sortaient de l'écran, et chaque ligne tronquait ensemble le nom, l'aperçu et l'heure. La barre propose les mêmes destinations que celle du téléphone, si bien qu'un endroit ajouté à l'une ne peut plus manquer à l'autre.
- **La colonne à côté de la barre appartient à ce que vous regardez.** Les conversations quand vous y êtes, la liste des sections dans les réglages, et rien du tout pour la carte et les outils — chacun est une vue pleine largeur, et la liste prenait 384 px à des panneaux qui déploient déjà deux colonnes à eux.
- **Chaque outil a sa place dans la barre**, et vous choisissez lesquels et dans quel ordre. Réglages → Navigation s'en charge : monter, descendre, retirer, remettre. Elle démarre avec tout, parce que retirer ce dont on ne se sert pas est plus facile que découvrir ce qu'on n'a jamais vu.
- **Les préférences d'interface vous suivent d'un appareil à l'autre.** L'agencement de la barre et le thème sont conservés avec l'instance plutôt que dans chaque navigateur : les régler sur un ordinateur suffit pour le téléphone qui atteint le même Meshloom.
- **Le thème ne clignote plus au chargement.** La page est servie avec le thème déjà appliqué au lieu d'en être informée après coup, et « suivre le système » trouve sa réponse avant le moindre script. Un appareil qui découvre l'instance se corrige une fois, puis plus jamais.
- **L'état de la radio se raconte.** Le point suffisait à remarquer un problème, jamais à agir dessus : il ouvre un relevé de l'état de la radio, de la manière dont l'application l'atteint, de quel modèle et quel micrologiciel ont répondu, et si un proxy se trouve sur le chemin — sans rien proposer de modifier.
- **Android a son propre habillage.** Installée sur Android, la barre va d'un bord à l'autre avec l'indicateur derrière l'icône, le retour est une flèche simple, écrire un message est un bouton flottant et envoyer est un rond : les conventions de la plateforme plutôt que celles d'une autre.
- **Quitter les réglages vous emmène où vous avez demandé.** Choisir une destination depuis les réglages pouvait vous ramener à ce qui était ouvert auparavant.

#### À noter pour la mise à jour

Cette version ajoute une colonne à la table des réglages. Le changement est additif et rien n'est réécrit, mais la mise à jour touche bien la base : si vous en gardez une copie, faites-la avant.

---

## [4.7.1] - 2026-09-14

A client connecting to a Meshloom proxy could be told the radio had been swapped, and offered to erase its mesh history to adopt a node that does not exist.

### What's new

- **A proxy no longer claims an identity it does not have.** While a Meshloom is still coming up it knows neither its radio's key nor its own stored one, and it answered connecting clients with a key of all zeros and the name "Meshloom". That is a well-formed key, so the client compared it against the identity it was bound to, found it different, and offered to erase every mesh contact and message in order to adopt it. The proxy now answers with its real key, or with an error while it has none — a client that cannot be told the truth is told nothing.
- **An all-zero key is treated as no key at all.** The other half of the same fix, on the receiving side: a client refuses to read zeros as an identity whatever sent them, so it waits instead of proposing to erase anything. A radio whose key is genuinely different still raises the same warning it always did.

---

### Français

Un client se connectant à un proxy Meshloom pouvait s'entendre dire que la radio avait été remplacée, et se voir proposer d'effacer son historique mesh pour adopter un nœud qui n'existe pas.

#### Quoi de neuf

- **Un proxy n'annonce plus une identité qu'il n'a pas.** Pendant qu'un Meshloom démarre, il ne connaît ni la clé de sa radio ni la sienne en base, et il répondait aux clients qui se connectaient par une clé entièrement nulle et le nom « Meshloom ». Cette clé est bien formée : le client la comparait à l'identité à laquelle il est lié, la trouvait différente, et proposait d'effacer tous les contacts et messages mesh pour l'adopter. Le proxy répond désormais avec sa vraie clé, ou par une erreur tant qu'il n'en a pas — un client à qui on ne peut pas dire la vérité ne s'entend rien dire.
- **Une clé entièrement nulle vaut absence de clé.** L'autre moitié du même correctif, côté réception : un client refuse de lire des zéros comme une identité, quel que soit l'émetteur, et attend au lieu de proposer d'effacer quoi que ce soit. Une radio dont la clé est réellement différente déclenche toujours le même avertissement qu'avant.

---

## [4.7.0] - 2026-09-14

This release rebuilds the phone app around a bar at the bottom of the screen, and rebuilds the live map on a new engine. Installed on a phone, Meshloom now fills the screen and stays put.

### What's new

- **The phone app is navigated from the bottom.** Four destinations — conversations, map, tools, settings — on a bar that is always there, instead of a drawer behind a burger. The app header is gone with it: the radio state moved onto the screens that need it, and settings became a destination of its own.
- **Conversations are one list.** Channels and direct conversations sit together, newest first, with search, filters for unread, favourites, groups and direct, and a row of favourites at the top. It is the whole screen, not a drawer over one.
- **Tools have a screen.** The packet feed, the live map, the mesh visualiser, trace, RF locate, message search and the channel finder are a list with a line each saying what they are for. Each opens full screen with a way back.
- **Settings open on an index.** The sections are grouped by where their values go — the radio, the app, the data it keeps — rather than dropping straight into the radio one.
- **Installed on a phone, the app fills the screen and stays put.** The skeleton no longer drifts when you drag it, only content scrolls, and the keyboard no longer leaves the layout a third shorter than the screen for the rest of the session. Double-tapping no longer leaves the page zoomed.
- **A conversation has one scroll.** Reaching the top loads older messages without losing your place, and the composer stays reachable whatever the draft's length or the keyboard's state.
- **The live map is rebuilt.** Packets land on a MapLibre and deck.gl map as they are heard, with trails and hops coloured by packet type rather than grey, and zero-hop ears drawn where traffic was heard directly.
- **The dark map works again.** CARTO's free tiles began answering with an "API KEY REQUIRED" watermark past a certain zoom. The dark basemap is OpenStreetMap now, and it follows your theme without being asked.
- **Both maps open on your nodes.** Arriving frames everything being heard instead of restoring wherever the last visit ended; a control puts the whole mesh back once you have panned away.
- **Through the proxy, your own messages are yours.** A message sent from a connected client was filed under the contact it was sent to, as though they had written it.

---

### Français

Cette version reconstruit l'application téléphone autour d'une barre en bas de l'écran, et refait la carte live sur un nouveau moteur. Installé sur un téléphone, Meshloom occupe maintenant tout l'écran et ne bouge plus.

#### Quoi de neuf

- **L'application téléphone se navigue par le bas.** Quatre destinations — discussions, carte, outils, réglages — sur une barre toujours présente, au lieu d'un tiroir derrière un menu burger. L'en-tête de l'application disparaît avec lui : l'état de la radio a rejoint les écrans qui en ont besoin, et les réglages sont devenus une destination à part entière.
- **Les conversations forment une seule liste.** Salons et conversations directes ensemble, les plus récentes d'abord, avec recherche, filtres non lues / favoris / groupes / directs, et une rangée de favoris en haut. C'est tout l'écran, pas un tiroir par-dessus.
- **Les outils ont leur écran.** Le flux de paquets, la carte live, le visualiseur mesh, trace, la localisation RF, la recherche de messages et le chercheur de canaux forment une liste, chacun avec une ligne qui dit à quoi il sert. Chacun s'ouvre en plein écran avec un retour.
- **Les réglages s'ouvrent sur un index.** Les sections sont groupées selon l'endroit où vont leurs valeurs — la radio, l'application, les données qu'elle conserve — au lieu d'atterrir directement dans celle de la radio.
- **Installée sur un téléphone, l'application occupe tout l'écran et reste en place.** Le squelette ne dérive plus quand on tire la page, seul le contenu défile, et le clavier ne laisse plus la mise en page d'un tiers trop courte pour le reste de la session. Un double tap ne laisse plus la page zoomée.
- **Une conversation n'a qu'un seul défilement.** Arriver en haut charge les messages plus anciens sans perdre sa place, et la zone de saisie reste atteignable quelle que soit la longueur du brouillon ou l'état du clavier.
- **La carte live est refaite.** Les paquets arrivent sur une carte MapLibre et deck.gl au moment où ils sont entendus, avec des traces et des sauts colorés par type de paquet plutôt qu'en gris, et les oreilles zéro-hop dessinées là où le trafic a été entendu en direct.
- **La carte sombre refonctionne.** Les tuiles gratuites de CARTO se sont mises à répondre par un filigrane « API KEY REQUIRED » au-delà d'un certain zoom. Le fond sombre est désormais OpenStreetMap, et il suit votre thème sans qu'on le lui demande.
- **Les deux cartes s'ouvrent sur vos nœuds.** Arriver cadre tout ce qui est entendu au lieu de restaurer l'endroit où s'était arrêtée la visite précédente ; un bouton remet tout le mesh à l'écran une fois qu'on s'en est éloigné.
- **À travers le proxy, vos messages sont les vôtres.** Un message envoyé depuis un client connecté était classé sous le contact à qui il était destiné, comme s'il l'avait écrit.

---

## [4.6.1] - 2026-09-13

This release lets a second client use this radio without unplugging anything. A phone app or another Meshloom can talk to the mesh through this instance, and Web Push stops refusing the https address of your own server.

### What's new

- **A second client, without pulling the cable.** Sharing a radio used to mean unplugging it from one machine and plugging it into another. Settings > Proxy now lets Meshloom present itself as a MeshCore companion over TCP: a phone app or another Meshloom connects to it and sends and receives through this instance, while the radio stays exactly where it is.
- **Connected clients hear everything the radio hears.** Not only channel text. Adverts, paths, acks, traces and direct messages all come through, the same traffic this node overhears.
- **What a connected client cannot touch.** It cannot rename the node, change the radio settings, or take the private key with it. The companion protocol has no password either, so keep this on a network you trust.
- **Two Meshlooms, one identity.** A second Meshloom connecting here has to start on a fresh database, or explicitly adopt this node's identity. And aiming a Meshloom's own radio connection at its own proxy is refused, since it would only be talking to itself.
- **Web Push accepts the address of your own instance.** Putting your server's https address in the VAPID contact field, or leaving the Docker variable empty, used to stop notifications from ever being sent — the library refused the value without saying so. An https address now works, Meshloom keeping only the beginning of it, and an empty variable falls back to the built-in default.

---

### Français

Cette version permet à un second client d'utiliser cette radio sans rien débrancher. Une appli téléphone ou un autre Meshloom peut parler au mesh à travers cette instance, et Web Push cesse de refuser l'adresse https de votre propre serveur.

#### Quoi de neuf

- **Un second client, sans débrancher le câble.** Partager une radio voulait dire la retirer d'une machine pour la brancher sur une autre. Réglages > Proxy permet maintenant à Meshloom de se présenter comme un companion MeshCore en TCP : une appli téléphone ou un autre Meshloom s'y connecte, envoie et reçoit à travers cette instance, et la radio reste là où elle est.
- **Les clients connectés entendent tout ce que la radio entend.** Pas seulement le texte des salons. Les annonces, les chemins, les acks, les traces et les messages directs passent aussi, exactement le trafic que ce nœud capte.
- **Ce qu'un client connecté ne peut pas toucher.** Il ne peut pas renommer le nœud, modifier les réglages radio, ni emporter la clé privée. Le protocole companion n'a pas de mot de passe non plus : gardez tout ça sur un réseau de confiance.
- **Deux Meshloom, une seule identité.** Un second Meshloom qui se connecte ici doit démarrer sur une base neuve, ou adopter explicitement l'identité de ce nœud. Et brancher la radio d'un Meshloom sur son propre proxy est refusé : il ne ferait que se parler à lui-même.
- **Web Push accepte l'adresse de votre propre instance.** Mettre l'adresse https de votre serveur dans le champ de contact VAPID, ou laisser la variable Docker vide, empêchait les notifications de partir : la bibliothèque refusait la valeur sans rien dire. Une adresse https fonctionne maintenant, Meshloom n'en gardant que le début, et une variable vide retombe sur la valeur par défaut fournie.

---

## [4.6.0] - 2026-09-13

This release is about the interface rather than the mesh. The visualizer gets its graph back, the radio settings page stops hiding which button saves what, the repeater dashboard remembers what it was told, and a good part of the app finally fits on a phone.

### What's new

- **The mesh visualizer shows the mesh.** The control panels sat on top of the graph and covered more than half of it on a laptop — all of it on a phone — and the only way to close them was a checkbox inside the panel, which then left it hovering over the nodes anyway. Controls now live in a toolbar above the graph, grouped by what they do, and open one at a time. Touching the graph closes them. The visualizer was also drawing the same graph twice, one copy permanently invisible; it now draws it once.
- **The radio settings page says what each Save covers.** Two identical-looking checkboxes sat side by side: one was saved by a button further up the page, the other saved itself the moment you ticked it. Ticking the first and leaving the page lost the change without a word. Settings are now grouped by where they are written — to the radio, to Meshloom, or to this browser — each group carries its own Save, greyed out until you change something in that group, and the page splits into tabs so sending an advert no longer means scrolling past five screens.
- **The repeater dashboard opens on what it already knows.** Reloading emptied all nine panels, and the only way to see them again was to ask the repeater over the air — for its name, its radio settings, its regions, things that rarely change. The last answer is kept along with the time it arrived, so the page opens on it and only queries the mesh when you ask. It also stops sending you back to the login form on every reload.
- **The neighbours map is legible and framed on your repeater.** The links to zero-hop neighbours were drawn so faintly they disappeared over the map, and the map opened zoomed to street level on your repeater alone. It now opens centred on your repeater, zoomed out enough to show most of its neighbours, with links coloured by signal. You can switch between the map and the list, refresh either, and expand the map to full screen on a phone.
- **Loading everything tells you where it is.** Panels are fetched one at a time, because the radio answers one question at a time. Only one used to show anything; the other eight looked like panels nobody had asked for. Each now says whether it is being fetched or waiting its turn, the header counts the run down, and you can stop it. Refreshing a panel no longer wipes the values it was showing.
- **Buttons are readable.** Primary buttons were painted with the brand gradient, and white text on its cyan end was close to invisible. They are now solid, with text that passes accessibility contrast. The gradient stays where it belongs, on the logo.
- **The interface fits on a phone.** The theme button sat just outside the screen edge on every page. The conversation filter scrolled away with the list it filters. Opening a settings section from a link showed everything collapsed. All fixed, and every screen was checked at phone, tablet and desktop widths.
- **Empty screens stop promising what cannot come.** The packet feed told you packets would appear in real time while the radio was disconnected. It now says the radio is not connected and points at the control that fixes it.

---

### Français

Cette version concerne l'interface plutôt que le mesh. Le visualiseur rend son graphe, la page des réglages radio cesse de cacher quel bouton enregistre quoi, le tableau de bord d'un répéteur se souvient de ce qu'on lui a dit, et une bonne partie de l'application tient enfin sur un téléphone.

#### Quoi de neuf

- **Le visualiseur mesh montre le mesh.** Les panneaux de contrôle étaient posés sur le graphe et en couvraient plus de la moitié sur un portable — la totalité sur un téléphone — et la seule façon de les fermer était une case à cocher située dans le panneau, qui le laissait ensuite flotter au-dessus des nœuds. Les contrôles sont maintenant dans une barre d'outils au-dessus du graphe, groupés par usage, et s'ouvrent un à la fois. Toucher le graphe les referme. Le visualiseur dessinait aussi deux fois le même graphe, dont une copie invisible en permanence ; il ne le dessine plus qu'une fois.
- **La page des réglages radio dit ce que chaque Enregistrer couvre.** Deux cases d'apparence identique se trouvaient côte à côte : l'une était enregistrée par un bouton situé plus haut dans la page, l'autre s'enregistrait dès qu'on la cochait. Cocher la première et quitter la page perdait le changement sans un mot. Les réglages sont désormais groupés par destination — la radio, Meshloom, ou ce navigateur — chaque groupe porte son propre Enregistrer, grisé tant que rien n'a changé dans ce groupe, et la page se divise en onglets : envoyer une annonce ne demande plus de faire défiler cinq écrans.
- **Le tableau de bord d'un répéteur s'ouvre sur ce qu'il sait déjà.** Un rechargement vidait les neuf panneaux, et le seul moyen de les revoir était d'interroger le répéteur par les ondes — pour son nom, ses réglages radio, ses régions, des valeurs qui changent rarement. La dernière réponse est conservée avec l'heure à laquelle elle est arrivée : la page s'ouvre dessus et n'interroge le mesh que si vous le demandez. Elle ne vous renvoie plus non plus au formulaire de connexion à chaque rechargement.
- **La carte des voisins est lisible et cadrée sur votre répéteur.** Les liens vers les voisins à zéro saut étaient tracés si pâles qu'ils disparaissaient sur la carte, et celle-ci s'ouvrait au niveau de la rue sur votre seul répéteur. Elle s'ouvre maintenant centrée sur lui, dézoomée de quoi montrer la majorité de ses voisins, avec des liens colorés selon le signal. Vous pouvez basculer entre la carte et la liste, rafraîchir l'une ou l'autre, et agrandir la carte en plein écran sur un téléphone.
- **Le chargement complet dit où il en est.** Les panneaux sont récupérés un par un, parce que la radio ne répond qu'à une question à la fois. Un seul le montrait ; les huit autres ressemblaient à des panneaux que personne n'avait demandés. Chacun indique maintenant s'il est en cours de récupération ou en attente de son tour, l'en-tête décompte la progression, et vous pouvez arrêter. Rafraîchir un panneau n'efface plus les valeurs qu'il affichait.
- **Les boutons sont lisibles.** Les boutons principaux étaient peints avec le dégradé de la marque, et le texte blanc sur son extrémité cyan était quasiment invisible. Ils sont désormais unis, avec un texte qui respecte les contrastes d'accessibilité. Le dégradé reste là où il a sa place : sur le logo.
- **L'interface tient sur un téléphone.** Le bouton de thème dépassait du bord de l'écran sur toutes les pages. Le filtre des conversations défilait hors de vue avec la liste qu'il filtre. Ouvrir une section de réglages depuis un lien affichait tout replié. Tout est corrigé, et chaque écran a été vérifié en largeurs téléphone, tablette et bureau.
- **Les écrans vides cessent de promettre l'impossible.** Le flux de paquets annonçait des paquets en temps réel alors que la radio était déconnectée. Il dit maintenant que la radio n'est pas connectée et pointe le contrôle qui règle ça.

---

## [4.5.0] - 2026-09-13

This release keeps polishing the ears on your messages. Your own radio stops counting itself as a listener, a count that turned out wrong is no longer kept for a whole day, and the observer panel finally says something true about messages you received.

### What's new

- **Your own radio is no longer one of the ears.** A radio does not hear its own transmissions, so counting it inflated every badge by one. It is now removed on the server rather than in the interface, which also means the number on the badge and the list in the detail panel can no longer disagree.
- **A count that was wrong is corrected within the hour.** Final counts used to be held for a full day, so a correction made on the directory side could not reach a browser already holding the old answer. They are now held for an hour instead. The directory is still protected — it is what decides a count is final in the first place, not this cache.
- **The observer panel reads correctly on received messages.** It said "your message was heard by these observers" even when the message was not yours. It now simply says "this message".

---

### Français

Cette version continue de peaufiner les oreilles de vos messages. Votre propre radio cesse de se compter comme auditrice, un comptage qui s’avère faux n’est plus conservé une journée entière, et le panneau des observateurs dit enfin quelque chose de juste sur les messages reçus.

#### Quoi de neuf

- **Votre propre radio n’est plus une oreille.** Une radio n’entend pas ses propres émissions : la compter gonflait chaque badge d’une unité. Elle est désormais retirée côté serveur plutôt que dans l’interface, ce qui garantit aussi que le nombre affiché sur le badge et la liste du panneau de détail ne puissent plus diverger.
- **Un comptage erroné est corrigé dans l’heure.** Les comptages définitifs étaient conservés une journée entière, si bien qu’une correction faite côté annuaire ne pouvait pas atteindre un navigateur détenant déjà l’ancienne réponse. Ils ne sont plus conservés qu’une heure. L’annuaire reste protégé : c’est lui qui décide qu’un comptage est définitif, pas ce cache.
- **Le panneau des observateurs est juste sur les messages reçus.** Il annonçait « votre message a été entendu par ces observateurs » même quand le message n’était pas le vôtre. Il dit maintenant simplement « ce message ».

---

## [4.4.0] - 2026-09-13

This release is about the ears on your messages — the badge showing which other radios heard a packet. They come back when they were missing, they stop announcing a direct hop for a node on the other side of the country, and they stop asking the shared directory the same settled question forever.

### What's new

- **Every listener counts again.** The shared directory reports some of the radios it knows without a public key, and Meshloom was quietly discarding exactly those. That is why messages showed no ear at all, or fewer than had really heard them. All of them are counted now, and a radio known through two different directories counts once instead of twice.
- **Distant nodes no longer look like neighbours.** Hop details are passed along as the directory reports them, instead of being rebuilt on the way through, so an observer hundreds of kilometres away is no longer shown as a direct contact at zero hops.
- **A count that fails to load tries again.** If the directory was unreachable on the first attempt, the badge stayed empty until you reloaded the page. Meshloom now retries, spacing the attempts out so an unreachable directory is not hammered.
- **Settled counts stay settled.** A message older than ten minutes will never gain a new listener, so the directory now says when a count is final and Meshloom keeps it. Scrolling back through a long conversation no longer asks again about every message you pass.

Also: a count is only treated as final once an answer has actually been received, so a directory that was briefly down no longer freezes an empty badge in place for good.

---

### Français

Cette version porte sur les oreilles de vos messages — le badge qui indique quelles autres radios ont entendu un paquet. Elles reviennent quand elles manquaient, elles cessent d’annoncer un saut direct pour un nœud à l’autre bout du pays, et elles cessent de reposer indéfiniment à l’annuaire partagé une question déjà tranchée.

#### Quoi de neuf

- **Chaque auditeur compte à nouveau.** L’annuaire partagé signale certaines des radios qu’il connaît sans clé publique, et Meshloom écartait silencieusement celles-là précisément. D’où des messages sans aucune oreille, ou avec moins d’oreilles que de radios les ayant réellement entendus. Toutes sont désormais comptées, et une radio connue via deux annuaires différents compte une fois au lieu de deux.
- **Les nœuds lointains ne passent plus pour des voisins.** Les détails de saut sont transmis tels que l’annuaire les rapporte, au lieu d’être reconstruits au passage : un observateur à des centaines de kilomètres n’est plus présenté comme un contact direct à zéro saut.
- **Un comptage qui échoue réessaie.** Si l’annuaire était injoignable au premier essai, le badge restait vide jusqu’au rechargement de la page. Meshloom réessaie maintenant, en espaçant les tentatives pour ne pas marteler un annuaire hors service.
- **Les comptages tranchés le restent.** Un message de plus de dix minutes ne gagnera jamais un nouvel auditeur : l’annuaire indique donc quand un comptage est définitif, et Meshloom le conserve. Remonter une longue conversation ne réinterroge plus chaque message traversé.

Aussi : un comptage n’est considéré comme définitif qu’une fois une réponse réellement reçue, si bien qu’un annuaire momentanément hors service ne fige plus un badge vide pour de bon.

---

## [4.3.0] - 2026-09-13

This release adds an optional shared directory of nearby nodes, gathers every notification setting into one screen, and makes conversations easier to read.

### What's new

- **A shared directory of the nodes around you.** New databases join Meshloom Community, where this radio can publish the packets it overhears. Pooling those observations is what lets Meshloom name the repeaters a message passed through, show who else heard it, and narrow down where a node is. Set your area by searching for the nearest airport by name in Settings > Community; a banner asks for that code until you save one, and you can dismiss the banner if you would rather not join. Leaving is a single toggle in the same place, and existing databases are never opted in for you.
- **One screen for notifications.** Settings > Notifications now holds your registered devices, what notifies you by default, per-conversation exceptions, and the contact address Apple requires. Notifications come from the browser, so they still arrive when the Meshloom tab is closed; the old in-tab desktop alerts are gone. The bell in a conversation header is now a plain on/off switch, and Meshloom can also tell you the first time it hears a new companion, repeater, or sensor.
- **A channel finder that looks further back.** It now searches the channel packets you already stored but could not read, instead of only what arrived while the page was open. It also tries a bundled list of common MeshCore channel names, plus the hashtag names shared by nodes near your airport when Community is on — names only, never keys.
- **A more readable conversation.** The message column is centered on screen, and the sidebar shows an excerpt of the last message in each thread. Send now refuses a message that is too long for one radio packet instead of quietly cutting it short.

Also: new and upgraded databases get a `#meshloom` channel, and an existing `#remoteterm` is left alone. Dark map tiles accept an optional CARTO API key. Clicking an observer badge no longer hangs on “Loading observers…”.

To create a new database without joining Community: `MESHLOOM_COMMUNITY=0`.

---

### Français

Cette version ajoute un annuaire partagé des nœuds proches, en option, regroupe tous les réglages de notification sur un seul écran et rend les conversations plus lisibles.

#### Quoi de neuf

- **Un annuaire partagé des nœuds autour de vous.** Les nouvelles bases rejoignent Meshloom Community, où cette radio peut publier les paquets qu’elle capte. C’est la mise en commun de ces observations qui permet à Meshloom de nommer les répéteurs traversés par un message, de montrer qui d’autre l’a entendu et de situer approximativement un nœud. Définissez votre zone en cherchant l’aéroport le plus proche par son nom dans Réglages > Community : un bandeau réclame ce code jusqu’à ce que vous l’enregistriez, et vous pouvez le masquer si vous préférez ne pas participer. Quitter tient à un seul interrupteur au même endroit, et les bases existantes ne sont jamais inscrites à votre place.
- **Un seul écran pour les notifications.** Réglages > Notifications regroupe désormais vos appareils enregistrés, ce qui vous prévient par défaut, les exceptions par conversation et l’adresse de contact qu’Apple exige. Les notifications viennent du navigateur : elles arrivent donc même quand l’onglet Meshloom est fermé, et les anciennes alertes affichées dans l’onglet disparaissent. La cloche d’une conversation est maintenant un simple interrupteur, et Meshloom peut aussi vous signaler la première fois qu’il entend un nouveau compagnon, répéteur ou capteur.
- **Un chercheur de salons qui remonte plus loin.** Il fouille maintenant les paquets de salon déjà stockés mais illisibles, au lieu des seuls paquets arrivés pendant que la page était ouverte. Il essaie aussi une liste fournie de noms de salons MeshCore courants, ainsi que les noms de hashtags partagés par les nœuds proches de votre aéroport quand Community est activé — les noms seulement, jamais les clés.
- **Une conversation plus lisible.** La colonne des messages est centrée à l’écran et la barre latérale affiche un extrait du dernier message de chaque fil. L’envoi refuse désormais un message trop long pour un paquet radio, au lieu de le tronquer sans le dire.

Aussi : les bases neuves et mises à jour reçoivent un salon `#meshloom`, et un `#remoteterm` existant est laissé en place. Les tuiles sombres de la carte acceptent une clé d’API CARTO optionnelle. Un clic sur un badge d’observateur ne reste plus bloqué sur « Chargement des observateurs… ».

Pour créer une base neuve sans rejoindre Community : `MESHLOOM_COMMUNITY=0`.

---

## [4.2.1] - 2026-09-13

Observer-reach badges work again when Meshloom Community is on. CoreScope’s `POST /api/packets/observations` is ingest, not a batch query; counts now fall back to per-packet detail instead of hiding every ear.

### Highlights

- Flood-message observer ears come back with Community enabled, even without a manual CoreScope URL

### Fixed

- Bug: Community observer-reach counts treated CoreScope `POST /api/packets/observations` as a query. That route is ingest-only, so the directory call failed and the UI hid every badge. Counts now fall back to `GET` packet detail, the same path hop-name resolution already used

---

### Français

Les badges observateurs refonctionnent quand Meshloom Community est activé. Le `POST /api/packets/observations` de CoreScope est un ingest, pas une requête batch ; les comptages retombent sur le détail par paquet au lieu de cacher toutes les oreilles.

#### Points forts

- Les oreilles sur les messages flood reviennent avec Community, même sans URL CoreScope manuelle

#### Corrections

- Bug : les comptages observateurs Community traitaient le `POST /api/packets/observations` CoreScope comme une requête. Cette route est un ingest, l’appel directory échouait, et l’UI cachait chaque badge. Les comptages retombent maintenant sur le détail `GET` par hash, le même chemin que la résolution des nœuds

---

## [4.2.0] - 2026-09-13

Optional **Meshloom Stats** observer community: join from Settings, bind a 3-letter IATA code, and this server can publish overheard packets to the official Stats hosts. Existing installs stay off until you join.

### Highlights

- New **Settings > Meshloom Stats** pane to join, bind IATA, and see community contribution stats
- One opt-out stops both publish and community directory calls. Directory can fall back to a manual CoreScope URL in Radio-App
- Observer-reach detail can show hop paths and origin when the directory returns them

### Added

- Feature: Opt-in Meshloom Stats settings (`/api/community`), IATA bind, and a hidden system MQTT publisher (not listed in Fanout CRUD)
- Feature: Stats JWT includes `iata`. Existing databases stay opted out; `MESHLOOM_COMMUNITY=1` only seeds new installs
- Feature: Observer-reach views can render hop paths and origin metadata

### Changed

- Misc: Python, React 19, Vitest 5, and Playwright. Tailwind stays on 3; TypeScript stays on 5
- Misc: Backup restore keeps the SQLite dump intact but honest, validates directory restore before writes, and bounds in-memory CoreScope caches

### Fixed

- Bug: Repeater CLI `send_cmd` after meshcore 2.3.9 required a contact type
- Bug: OSM map tiles were blocked; the map now sends a Referer and uses the official tile URL
- Bug: Module-level asyncio locks broke when pytest-asyncio created a new event loop
- Bug: Joining Meshloom Stats did not turn on hop names, locate, or observer-reach UI; those stayed gated on the manual CoreScope toggle

---

### Français

Communauté d’observateurs **Meshloom Stats** en option : rejoindre depuis les Réglages, associer un code IATA à 3 lettres, et ce serveur peut publier les paquets entendus vers les hôtes Stats officiels. Les installs existantes restent hors ligne tant que tu n’as pas rejoint.

#### Points forts

- Nouvel onglet **Réglages > Meshloom Stats** pour rejoindre, associer l’IATA, et voir les stats de contribution
- Un seul opt-out arrête la publication **et** les appels directory communautaires. Le directory peut retomber sur une URL CoreScope manuelle dans Radio-App
- Le détail observateurs peut afficher les chemins de sauts et l’origine quand le directory les fournit

#### Ajouts

- Fonction : réglages Meshloom Stats opt-in (`/api/community`), association IATA, et publisher MQTT système invisible (pas dans le CRUD Fanout)
- Fonction : le JWT Stats inclut `iata`. Les bases existantes restent opt-out ; `MESHLOOM_COMMUNITY=1` ne seed que les nouvelles installs
- Fonction : les vues observateurs peuvent afficher chemins de sauts et métadonnées d’origine

#### Changements

- Divers : Python, React 19, Vitest 5 et Playwright. Tailwind reste en 3 ; TypeScript reste en 5
- Divers : la restauration de backup garde le dump SQLite intact mais honnête, valide le restore directory avant écriture, et borne les caches CoreScope en mémoire

#### Corrections

- Bug : le CLI répéteur `send_cmd` après meshcore 2.3.9 exigeait un type de contact
- Bug : les tuiles OSM étaient bloquées ; la carte envoie un Referer et utilise l’URL officielle
- Bug : les locks asyncio de module cassaient quand pytest-asyncio créait une nouvelle boucle
- Bug : rejoindre Meshloom Stats n’activait pas l’UI des noms de sauts, locate, ni portée observateurs ; elle restait liée au toggle CoreScope manuel

---

## [4.1.3] - 2026-09-11

Settings > Radio always offers USB serial, TCP, and Bluetooth. A missing port or a failed BLE scan no longer hides those choices. Re-running the Linux installer is an upgrade: it remembers the language and names the version change.

### Highlights

- Serial, TCP, and Bluetooth stay visible in **Settings > Radio** even when this host cannot see a device yet
- Saved language on the Linux one-liner, plus an explicit upgrade prompt (`4.1.2` → `4.2.3`)

### Changed

- Misc: Transport capability flags are always selectable. Missing serial ports or a missing Bluetooth adapter are shown as hints, not as a reason to hide the picker
- Misc: Loading radio settings no longer runs a BLE discovery scan. Scan stays on the **Scan** button
- Misc: systemd grants `bluetooth` when that group exists (`SupplementaryGroups`, `After=bluetooth.target`) so a later BLE choice can work
- Misc: Linux installer remembers `en` / `fr` in `installer.conf` and asks to upgrade (or reinstall) instead of “Start the installation?”



### Fixed

- Bug: USB and Bluetooth disappeared from Settings when no `/dev/ttyUSB*` / `/dev/ttyACM*` was listed, or when a 2-second BLE scan timed out
- Bug: Serial “unavailable” copy always talked about Docker. It now mentions `dialout` on a normal host, and container device mapping only inside a container

---



### Français

Réglages > Radio propose toujours le série USB, TCP et Bluetooth. Un port absent ou un scan BLE raté ne masque plus ces choix. Relancer l’installeur Linux est une mise à jour : la langue est mémorisée, et le changement de version est nommé.

#### Points forts

- Série, TCP et Bluetooth restent visibles dans **Réglages > Radio**, même si l’hôte ne voit pas encore de périphérique
- Langue mémorisée sur le one-liner Linux, et une question d’upgrade explicite (`4.1.2` → `4.2.3`)



#### Changements

- Divers : les transports restent sélectionnables. Ports série absents ou pas d’adaptateur Bluetooth = avertissement, pas un bouton caché
- Divers : ouvrir les réglages radio ne lance plus de scan BLE. Le scan reste sur le bouton **Rechercher**
- Divers : systemd ajoute `bluetooth` quand le groupe existe (`SupplementaryGroups`, `After=bluetooth.target`) pour un BLE choisi plus tard
- Divers : l’installeur Linux retient `en` / `fr` dans `installer.conf` et demande une mise à jour (ou une réinstall) au lieu de « Lancer l’installation ? »



#### Corrections

- Bug : USB et Bluetooth disparaissaient des réglages sans `/dev/ttyUSB*` / `/dev/ttyACM*`, ou si un scan BLE de 2 s expirait
- Bug : le texte « série indisponible » parlait toujours de Docker. Il parle de `dialout` sur un hôte normal, et du mapping de device seulement dans un conteneur

---



## [4.1.2] - 2026-09-11

The Linux one-liner actually downloads the GitHub package again before installing it. 4.1.1 named the tempfile `.deb` but skipped the download, so apt tried to install an empty file.

### Highlights

- Service install from the latest published `.deb` / `.rpm` downloads the package again



### Fixed

- Bug: the installer created an empty `/tmp/meshloom.*.deb` and `apt-get install` failed with `could not locate member control.tar` / `read, still have 8 to read but none left`

---



### Français

L’installeur Linux retélécharge le paquet GitHub avant de l’installer. La 4.1.1 nommait le fichier temporaire `.deb` mais sautait le téléchargement, donc apt installait un fichier vide.

#### Points forts

- L’installation service depuis le `.deb` / `.rpm` publié retélécharge le paquet



#### Corrections

- Bug : l’installeur créait un `/tmp/meshloom.*.deb` vide et `apt-get install` échouait avec `could not locate member control.tar` / `read, still have 8 to read but none left`

---



## [4.1.1] - 2026-09-11

The Linux one-liner can install the latest GitHub `.deb` again. Apt was rejecting a valid package because the tempfile had no `.deb` suffix.

### Highlights

- Service install from the latest published `.deb` / `.rpm` works again on Debian, Ubuntu, and Fedora



### Fixed

- Bug: `apt-get install` of the downloaded release package failed with `Unsupported file /tmp/tmp.… given on commandline` because the tempfile had no `.deb` extension

---



### Français

L’installeur Linux peut à nouveau installer le `.deb` GitHub. Apt refusait un paquet valide parce que le fichier temporaire n’avait pas le suffixe `.deb`.

#### Points forts

- L’installation service depuis le `.deb` / `.rpm` publié fonctionne à nouveau sur Debian, Ubuntu et Fedora



#### Corrections

- Bug : `apt-get install` du paquet téléchargé échouait avec `Unsupported file /tmp/tmp.… given on commandline` parce que le fichier temporaire n’avait pas l’extension `.deb`

---



## [4.1.0] - 2026-09-11

Flood messages can now show how many CoreScope MQTT observers heard the same packet, and chat metadata no longer wraps into the text.

### Highlights

- Optional **observer** ear on flood messages when CoreScope is enabled and at least one observer published the packet
- Click the ear for the observer list, hop/distance summary, and a map
- Date, time, observer count, path, and ACK sit on one line under the message body



### Added

- Feature: Persist firmware packet hashes on stored messages (`packet_hash`, `observer_reach_eligible`) so floods can be matched to CoreScope observations
- Feature: `POST /api/directory/packets/reach-counts` and `GET /api/directory/packets/{hash}/reach` — batch counts for visible floods, then a detail photo (list + map). One opted-in CoreScope instance only (`directory_enabled` + `directory_url`)
- Feature: Chat ear badge on channel floods, and on DMs only when a flood echo arrives. Hidden when the count is 0. Young floods refresh every 8s for 1 minute, then every 60s until 10 minutes; outgoing first lookup waits 20s



### Changed

- Misc: Message time, observer ear, hops / ACK, and region badge move to a single metadata row under the body. The sender name stays above incoming first-in-group messages



### Fixed

- Bug: Observer counts are looked up against the virtualizer’s oldest-first list, not the newest-first REST page
- Bug: Replacing the `messages` array no longer cancels in-flight CoreScope count fetches
- Bug: Empty CoreScope batch responses fall back to a per-hash GET so a live count can still appear
- Bug: Observer detail map has a real height and Leaflet CSS, so the dialog is usable

---



### Français

Les messages flood peuvent maintenant montrer combien d’observateurs MQTT CoreScope ont entendu le même paquet, et les métadonnées du chat ne se mélangent plus au texte.

#### Points forts

- Oreille **observateurs** optionnelle sur les floods quand CoreScope est activé et qu’au moins un observateur a publié le paquet
- Clic sur l’oreille : liste des observateurs, résumé sauts / distance, et carte
- Date, heure, nombre d’observateurs, chemin et ACK sur une seule ligne sous le message



#### Ajouts

- Fonction : conservation du hash firmware sur les messages stockés (`packet_hash`, `observer_reach_eligible`) pour les apparier aux observations CoreScope
- Fonction : `POST /api/directory/packets/reach-counts` et `GET /api/directory/packets/{hash}/reach` — comptages par lot pour les floods visibles, puis une photo de détail (liste + carte). Une seule instance CoreScope opt-in (`directory_enabled` + `directory_url`)
- Fonction : pastille oreille sur les floods canal, et sur les DM seulement si un écho flood arrive. Masquée si le compte est 0. Les floods jeunes se rafraîchissent toutes les 8 s pendant 1 minute, puis toutes les 60 s jusqu’à 10 minutes ; le premier lookup sortant attend 20 s



#### Changements

- Divers : l’heure, l’oreille, les sauts / ACK et le badge de région passent sur une seule ligne de métadonnées sous le corps. Le nom de l’expéditeur reste au-dessus des premiers messages d’un groupe entrant



#### Corrections

- Bug : les comptages d’observateurs sont lus sur la liste oldest-first du virtualizer, pas sur la page REST newest-first
- Bug : remplacer le tableau `messages` n’annule plus les lookups CoreScope en cours
- Bug : un lot CoreScope vide bascule sur un GET par hash pour qu’un compte puisse quand même apparaître
- Bug : la carte de détail a une hauteur réelle et le CSS Leaflet, donc le dialogue est utilisable

---



## [4.0.0] - 2026-09-11

First public **Meshloom** release. This is a new product branch of Jack Kingsman’s [Remote Terminal for MeshCore](https://github.com/jkingsman/Remote-Terminal-for-MeshCore), via [Ian Langworth’s 3.19.0 line](https://github.com/statico/remoteterm-meshcore/releases/tag/3.19.0). The original MIT copyright stays in `LICENSE.md`.

Meshloom is the same job as before — an always-on web client for a MeshCore companion radio — with a bilingual UI, a named identity for the database, radio setup in the browser, and a few observation tools the radio cannot do alone.

### Highlights

- English / French UI, toasts, push notifications, and installer
- Radio transport is chosen in **Settings > Radio** (USB, TCP, or BLE). The radio stays paused until that is set
- The database binds to the radio’s public key on first use (or after an upgrade from an unbound 3.x database)
- **RF Locate** draws conservative 0-hop coverage disks. It never invents a lat/lon pin
- Optional **CoreScope** directory to name unknown hops and search nodes
- New Linux installer, `.deb` / `.rpm` packages, and `ghcr.io/bagl3y/meshloom`
- In-browser Web Serial flasher for official MeshCore firmware



### Added

- Feature: Complete EN/FR i18n for the operator UI, toasts, and web push
- Feature: RF Locate (`#locate` / `#locate/{key}`) — unique identity, then 0-hop disks from local hearings and/or CoreScope (`local` / `corescope` / `mixte`). Ambiguous queries return 409 with candidates
- Feature: CoreScope directory proxy — hop resolve (2/3-byte only), node search, reach, and neighbors. Radio contacts stay authoritative over the overlay
- Feature: Local-only contact groups, optional stale-contact purge, and JSON backup/restore of contacts, channels, settings, and groups (plus a SQLite snapshot). The radio private key is never in the backup
- Feature: Richer chat — emoji picker, optional Giphy (browser-local API key), MeshCore Open reactions, hop-count badges, path inspector, and a MeshCore share QR
- Feature: Meshloom-branded Web Serial flasher for official companion / repeater / room-server firmware
- Feature: Linux one-liner installer at `https://get.meshloom.app` (systemd or Docker, EN/FR, root-or-sudo)
- Feature: Native `meshloom` `.deb` / `.rpm` for amd64 and arm64; Docker image `ghcr.io/bagl3y/meshloom`
- Feature: Portainer GitOps compose (`docker-compose.dev.yaml` + `.env.example`)
- Feature: EN/FR user docs in `docs/user/` (published at [https://meshloom.app/docs/](https://meshloom.app/docs/))



### Changed

- Breaking: Project, packages, and paths are Meshloom — image `ghcr.io/bagl3y/meshloom`, unit `meshloom`, data `/var/lib/meshloom`, env `/etc/meshloom/meshloom.env`
- Breaking: Radio transport is no longer configured with `MESHCORE_SERIAL_PORT`, `MESHCORE_TCP_HOST`, or `MESHCORE_BLE_ADDRESS`. Set it in the UI
- Breaking: An existing database without `radio_bound_public_key` opens the identity dialog (`identity_unbound_legacy`). Bind without wipe if this is the same radio; wipe mesh contacts/messages if it is a different device. A live key mismatch closes ingest until you adopt or reject
- Breaking: AUR packaging is removed. Use the installer, `.deb` / `.rpm`, or Docker
- Breaking: The installer no longer prompts for bots or HTTP Basic auth. Set `MESHCORE_DISABLE_BOTS` and optional `MESHCORE_BASIC_AUTH_*` in the environment yourself
- Misc: First Meshloom branding (cyan-to-violet theme) and renamed release artifacts (`meshloom-prebuilt-frontend-…`)
- Misc: Installer uses `as_root` / `priv` so it works on root-only hosts without assuming `sudo`
- Misc: Marketing site no longer lives in this repo; the README points at `docs/user/`



### Fixed

- Bug: Identity gate no longer deadlocks the radio lock when setup is paused
- Bug: Background radio sync does not write while the identity gate is closed
- Misc: Drop the unused vendored decoder, dead assets, and orphaned release scripts



### Install

```bash
/bin/bash -c "$(curl -fsSL https://get.meshloom.app)"
```

Then open [http://127.0.0.1:8000](http://127.0.0.1:8000) and choose the radio under **Settings > Radio**. Do not pipe the installer into `bash` — it needs a real terminal.

- Docker: `ghcr.io/bagl3y/meshloom` (see `docker-compose.example.yml`)
- Docs: [https://meshloom.app/docs/](https://meshloom.app/docs/)
- Trusted network only. There are no user accounts. Bots can run arbitrary Python unless `MESHCORE_DISABLE_BOTS=true`



### Upgrade from Remote Terminal / 3.19.0

1. Install Meshloom (new image or package). Keep the existing SQLite file if you want the history (`./data` or the old data directory).
2. Set transport in **Settings > Radio**. Env-based serial/TCP/BLE settings are ignored.
3. Confirm the identity dialog. **Previous key: unknown** means the database predates binding, not that the radio changed.
4. Re-apply bot disable / Basic auth in `/etc/meshloom/meshloom.env` or Compose if you still want them.

Meshloom 4.0.0 diverged at 3.19.0. Later 3.x features from other forks are not included.

### Credits

Jack Kingsman built the original client. Ian Langworth carried the 3.x line this release starts from. Thank you both.

---



### Français

Première version publique de **Meshloom**. C’est une nouvelle branche du [client web MeshCore de Jack Kingsman](https://github.com/jkingsman/Remote-Terminal-for-MeshCore), à partir de la [ligne 3.19.0 d’Ian Langworth](https://github.com/statico/remoteterm-meshcore/releases/tag/3.19.0). Le copyright MIT d’origine reste dans `LICENSE.md`.

Meshloom fait le même métier qu’avant — un client web toujours à l’écoute d’une radio compagnon MeshCore — avec une interface bilingue, une identité liée à la base, la radio configurée dans le navigateur, et quelques outils d’observation qu’une radio seule ne peut pas faire.

#### Points forts

- Interface, toasts, notifications push et installeur en anglais / français
- Le transport radio se choisit dans **Réglages > Radio** (USB, TCP ou BLE). La radio reste en pause tant que ce n’est pas fait
- La base se lie à la clé publique de la radio au premier usage (ou après une mise à niveau depuis une base 3.x sans liaison)
- **RF Locate** dessine des disques de couverture 0-saut prudents. Il n’invente jamais un point lat/lon
- Annuaire **CoreScope** optionnel pour nommer les sauts inconnus et chercher des nœuds
- Nouvel installeur Linux, paquets `.deb` / `.rpm`, et image `ghcr.io/bagl3y/meshloom`
- Flasher Web Serial dans le navigateur pour le firmware MeshCore officiel



#### Ajouts

- Fonction : i18n EN/FR complète pour l’interface opérateur, les toasts et le web push
- Fonction : RF Locate (`#locate` / `#locate/{clé}`) — identité unique, puis disques 0-saut à partir des écoutes locales et/ou de CoreScope (`local` / `corescope` / `mixte`). Une requête ambiguë renvoie 409 avec des candidats
- Fonction : proxy d’annuaire CoreScope — résolution de sauts (2/3 octets seulement), recherche de nœuds, portée et voisins. Les contacts radio restent la source de vérité face à l’overlay internet
- Fonction : groupes de contacts locaux, purge optionnelle des contacts trop vieux, et sauvegarde / restauration JSON des contacts, canaux, réglages et groupes (plus un cliché SQLite). La clé privée de la radio n’est jamais dans la sauvegarde
- Fonction : chat plus riche — sélecteur d’emoji, Giphy optionnel (clé API locale au navigateur), réactions MeshCore Open, pastilles de nombre de sauts, inspecteur de chemin, et QR de partage MeshCore
- Fonction : flasher Web Serial aux couleurs Meshloom pour le firmware officiel compagnon / répéteur / serveur de salon
- Fonction : installeur Linux en une ligne sur `https://get.meshloom.app` (systemd ou Docker, EN/FR, root ou sudo)
- Fonction : paquets natifs `meshloom` `.deb` / `.rpm` amd64 et arm64 ; image Docker `ghcr.io/bagl3y/meshloom`
- Fonction : compose GitOps Portainer (`docker-compose.dev.yaml` + `.env.example`)
- Fonction : docs utilisateur EN/FR dans `docs/user/` (publiées sur [https://meshloom.app/docs/](https://meshloom.app/docs/))



#### Changements

- Cassant : le projet, les paquets et les chemins sont Meshloom — image `ghcr.io/bagl3y/meshloom`, unité `meshloom`, données `/var/lib/meshloom`, env `/etc/meshloom/meshloom.env`
- Cassant : le transport radio ne se configure plus avec `MESHCORE_SERIAL_PORT`, `MESHCORE_TCP_HOST` ou `MESHCORE_BLE_ADDRESS`. On le règle dans l’interface
- Cassant : une base existante sans `radio_bound_public_key` ouvre le dialogue d’identité (`identity_unbound_legacy`). Lier sans effacer si c’est la même radio ; effacer contacts et messages mesh si c’est un autre appareil. Un décalage de clé en direct ferme l’ingest jusqu’à adoption ou refus
- Cassant : le paquet AUR est retiré. Utiliser l’installeur, les `.deb` / `.rpm`, ou Docker
- Cassant : l’installeur ne demande plus les bots ni l’auth HTTP Basic. Régler soi-même `MESHCORE_DISABLE_BOTS` et, au besoin, `MESHCORE_BASIC_AUTH_*` dans l’environnement
- Divers : première identité visuelle Meshloom (thème cyan–violet) et artefacts de release renommés (`meshloom-prebuilt-frontend-…`)
- Divers : l’installeur utilise `as_root` / `priv` pour fonctionner sur un hôte root-only sans supposer `sudo`
- Divers : le site vitrine n’est plus dans ce dépôt ; le README pointe vers `docs/user/`



#### Corrections

- Bug : le verrou d’identité ne bloque plus le verrou radio quand l’initialisation est en pause
- Bug : la sync radio en arrière-plan n’écrit plus tant que le verrou d’identité est fermé
- Divers : suppression du décodeur vendored inutilisé, des assets morts et des scripts de release orphelins



#### Installation

```bash
/bin/bash -c "$(curl -fsSL https://get.meshloom.app)"
```

Puis ouvrir [http://127.0.0.1:8000](http://127.0.0.1:8000) et choisir la radio dans **Réglages > Radio**. Ne pas piper l’installeur dans `bash` : il a besoin d’un vrai terminal.

- Docker : `ghcr.io/bagl3y/meshloom` (voir `docker-compose.example.yml`)
- Docs : [https://meshloom.app/docs/](https://meshloom.app/docs/)
- Réseau de confiance seulement. Pas de comptes utilisateurs. Les bots peuvent exécuter du Python arbitraire sauf si `MESHCORE_DISABLE_BOTS=true`



#### Mise à niveau depuis Remote Terminal / 3.19.0

1. Installer Meshloom (nouvelle image ou paquet). Garder le fichier SQLite existant pour conserver l’historique (`./data` ou l’ancien répertoire de données).
2. Régler le transport dans **Réglages > Radio**. Les réglages serial/TCP/BLE par variables d’environnement sont ignorés.
3. Confirmer le dialogue d’identité. **Clé précédente** : **Inconnue** signifie que la base précède la liaison, pas que la radio a changé.
4. Remettre la désactivation des bots / l’auth Basic dans `/etc/meshloom/meshloom.env` ou Compose si vous les voulez encore.

Meshloom 4.0.0 a divergé à la 3.19.0. Les fonctions 3.x plus récentes des autres forks ne sont pas incluses.

#### Crédits

Jack Kingsman a écrit le client d’origine. Ian Langworth a porté la ligne 3.x dont part cette version. Merci à tous les deux.
