# Guide utilisateur

[English](../HELP.md) · Français

Le sélecteur **Language → Français** reste accessible pendant la pause. Le changement de langue conserve la sélection active.

## Analyser et reprendre

Le mode **Hybride** présélectionne les correspondances sur les vignettes puis les vérifie avec FFmpeg. Le mode **Rapide** se limite aux vignettes et peut manquer de courts extraits. Le mode **Approfondi** décode chaque vidéo. Pour réduire les faux positifs, augmentez la durée minimale commune ou réduisez la distance de Hamming. Les nouveaux réglages s’appliquent à la prochaine analyse.

Cliquez sur **Pause** et attendez le message de sauvegarde. L’analyse vidéo complète libère alors la file de Stash. Pendant la confirmation, le point de reprise conserve les paires, les résultats et les empreintes décodées. Videz la sélection puis cliquez sur **Reprendre la confirmation**. Une pause pendant les étapes précédentes peut nécessiter de relire la liste et de recalculer les candidats. Les scènes inchangées déjà indexées sont réutilisées. Annuler la tâche ne garantit pas le même point de reprise.

## Comprendre et trier les résultats

| Catégorie | Signification |
|---|---|
| Doublon | Contenu proche sur toute la durée |
| Extrait | Passage continu partagé avec une vidéo plus longue |
| Coupe/Montage | Recouvrement partiel, éventuellement dans un ordre différent |

Une seule correspondance peut faire apparaître tout un groupe dans les filtres. Deux vidéos peuvent être liées par une troisième. Utilisez **Comparer** avant de décider. La copie protégée est entourée de vert. En mode manuel, toutes les copies peuvent être cochées.

- **Ignorer la paire** masque un seul lien. **Ignorer dans ce groupe** masque les liens directs actuels de la vidéo. Utilisez **Historique → Rétablir** pour rétablir une paire.
- **Ignorer la sélection** exclut les scènes choisies des résultats actuels et futurs. **Ignorer le groupe** inclut aussi la copie protégée. Utilisez **Médias ignorés → Réintégrer**.
- **Fusionner** présente les différences entre la source et la copie à conserver. Vérifiez le sens de la flèche et cochez les champs souhaités. Les listes conservent les entrées existantes.
- **Supprimer le fichier** ou **Supprimer la sélection** ouvre un récapitulatif. Vérifiez les chemins, les métadonnées et les cases cochées. Le gain d’espace est estimatif.

## Corbeille et images

La corbeille temporaire est activée par défaut. **Restaurer le fichier** remet celui-ci à son emplacement initial. Relancez l’analyse du dossier dans Stash pour réimporter le fichier. La fiche et les métadonnées d’origine ne sont pas restaurées. Vider la corbeille ou supprimer avec la corbeille désactivée est irréversible.

Dans **Images**, le filtre Exact exige des empreintes identiques. Strict accepte une distance maximale de deux. Normal utilise le seuil configuré. L’option de regroupement peut créer des galeries lors de l’analyse suivante. Vérifiez son état et les identifiants exclus.

## Raccourcis et dépannage

J et K parcourent les groupes, C ouvre la comparaison et les chiffres 1 à 9 choisissent la copie à conserver. Espace commande la lecture, les flèches déplacent la position de cinq secondes et Échap ferme la fenêtre.

Si une scène manque, vérifiez le montage du fichier et les vignettes dans Stash. Si la langue ne reste pas enregistrée, vérifiez les autorisations de stockage local du navigateur. Pour les dépendances, consultez [Installation](SOURCE.md).

## Purge planifiée

Dans **Corbeille**, choisissez un délai de 1 à 3 650 jours. Zéro désactive l’expiration automatique. Le réglage est commun au serveur. Vérifiez les échéances des fichiers existants avant d’activer la purge. Chaque jour représente 24 heures depuis la mise en corbeille.

Depuis le dossier du plugin installé, lancez la simulation avec le compte de Stash, dans le même environnement et avec le même `PDC_DB` ou dossier temporaire. Remplacez `/data` par la racine absolue de la bibliothèque contenant `.dupchecker-trash`. Sous Docker, utilisez le chemin du conteneur.

```sh
python3 pdc_retention.py --root /data
```

Contrôlez le délai `days`, les fichiers éligibles `eligible` et les entrées protégées `protected`. La simulation supprime toujours zéro fichier. Vérifiez la base et la bibliothèque visées. Prévoyez une tâche par racine de bibliothèque.

**La suppression définitive** nécessite l’option `--apply`. Une fois la simulation vérifiée, adaptez les chemins et programmez cette commande toutes les heures avec cron ou le planificateur du système, dans le même environnement que Stash.

```sh
python3 /chemin/vers/partial_dup_checker/pdc_retention.py --root /data --apply
```

La purge est reportée si une analyse est en cours ou en pause enregistrée. Elle écarte les entrées non confirmées, les fichiers hors de la corbeille ciblée et les fichiers dont l’identité a changé. Consultez les champs `busy`, `protected` et `removed` du journal du planificateur. Un fichier échu reste en corbeille jusqu’à la prochaine purge réussie.

## Reprise ciblée

Les clips plus courts que l’intervalle fournissent leur première image. Une seule image ne valide pas une correspondance en confirmation approfondie. Le délai FFmpeg est au minimum de 600 s par défaut. Pour les vidéos longues, le plugin prévoit 30 s plus un quart de la durée, avec un plafond de 7 200 s sauf minimum configuré plus élevé.

Après trois décodages réussis, l’estimation pondère les fichiers restants par durée et exclut le cache. Elle ne couvre pas la publication finale des résultats. À la fin de la confirmation, ouvrez **Paires non vérifiées** puis **Réessayer** ou **Réessayer tous les fichiers en échec**. Un nouvel essai peut aussi décoder le second fichier de la paire. Les paires ignorées, modifiées ou déjà traitées manuellement sont protégées. Les anciens journaux donnent parfois une cause approximative.

## Accélération adaptative

Dans **Réglages → Analyse vidéo → Accélération adaptative**, choisissez **Auto**, **CPU adaptatif uniquement** ou **Désactivée**. Le mode auto est activé par défaut. Il essaie le décodage matériel lorsqu’un périphérique compatible est visible et reprend sur CPU si le pilote refuse le fichier et que le délai le permet.

Sous Linux, le plugin vérifie la charge, la mémoire disponible, la pression sur les ressources et les limites Docker entre deux décodages. Il peut traiter les deux fichiers non mis en cache d’une même paire en parallèle avec au moins six processeurs disponibles et 3 Gio libres si la charge est faible. Le mode désactivé conserve le comportement standard de FFmpeg. La vitesse affichée indique les secondes de vidéo décodées par seconde écoulée. Elle varie selon le fichier.

Pour le GPU, FFmpeg doit prendre en charge VAAPI ou CUDA. Le périphérique de rendu Linux ou NVIDIA et les pilotes doivent être accessibles dans le conteneur Stash. Le plugin ne change ni les permissions ni la configuration Docker. Les formats incompatibles avec le transfert NV12 utilisent le CPU. Les empreintes et les comparaisons restent sur CPU. Les réglages de performance ne modifient pas la signature des points de contrôle.

### GPU NVIDIA distant facultatif

Dans **Réglages → Analyse vidéo → Accélération adaptative**, sélectionnez **GPU NVIDIA distant** après avoir raccordé le service. Le mode Auto reste inchangé. Le service utilise NVDEC et sélectionne les images sur le GPU, puis son CPU les réduit et calcule les empreintes. L’index, les comparaisons et la corbeille restent côté Stash. Ne montez ni la base ni le dossier des plugins sur le service. Ne lui transmettez pas de clé Stash.

1. Sur un hôte Docker privé équipé de NVIDIA Container Toolkit, utilisez les sources du dépôt. Définissez `PDC_BIND_IP` avec l’adresse privée, `PDC_MEDIA` avec la racine partagée et `PDC_SERVER_TLS` avec le dossier contenant `ca.crt`, `server.crt` et `server.key`. Utilisez une autorité dédiée, un certificat serveur valide pour le nom DNS choisi et un certificat client dédié. Conservez la clé de l’autorité hors ligne. Autorisez la lecture pour l’utilisateur du conteneur (UID et GID 65534 par défaut, configurables via `PDC_UID` et `PDC_GID`). Réservez le port TCP 9443 à l’hôte Stash.
2. Lancez `docker compose -f remote/compose.yaml up -d --build` depuis la racine du dépôt. Les montages sont en lecture seule. Le service accepte un seul traitement à la fois et refuse les nouveaux travaux dès 65 % de charge GPU, 50 % de charge du décodeur ou moins de 1 Gio de mémoire vidéo libre. Ces contrôles s’effectuent au début de la requête.
3. Dans le conteneur Stash, configurez `PDC_REMOTE_URL=https://gpu.example.internal:9443`, `PDC_REMOTE_ROOT=/data` et `PDC_REMOTE_TLS=/run/pdc-client`. Montez en lecture seule le dossier client contenant `ca.crt`, `client.crt` et `client.key`. Les deux racines doivent présenter les mêmes chemins relatifs. Appliquez ces changements pendant une fenêtre de maintenance.
4. Enregistrez le mode distant dans DupChecker. Le client transmet le chemin relatif, la taille, une empreinte partielle du fichier, la durée, l’intervalle et le délai via TLS mutuel. Il reçoit uniquement les empreintes vidéo et les informations de contrôle. L’empreinte partielle sert à détecter une erreur de correspondance. Elle ne vérifie pas l’intégrité du fichier entier. En cas d’indisponibilité, d’incompatibilité ou de surcharge, le CPU local reprend dans le temps restant et le processus attend 30 secondes avant de retenter le GPU. Les fichiers hors de la racine restent locaux.
5. Pour revenir en arrière, choisissez **CPU adaptatif uniquement** ou **Auto**. Une fois la requête active terminée, arrêtez le service facultatif avec `docker compose -f remote/compose.yaml down`. Aucune conversion de l’index n’est nécessaire.

Le service compile FFmpeg 8.0.1 avec NVDEC pour le H.264 et le HEVC en NV12 sur 8 bits. Les autres codecs et formats, notamment les sources 10 bits, peuvent revenir au CPU. La construction vérifie les sommes de contrôle des sources téléchargées. Le pilote NVIDIA doit être compatible avec le Video Codec SDK 13. Utilisez la même version de FFmpeg que Stash et comparez les empreintes sur des extraits représentatifs avant d’activer le traitement distant avec un index existant. Des compilations différentes peuvent modifier le classement des doublons.

**GPU distant pour HEVC uniquement** vérifie le premier flux vidéo avec FFprobe. Les autres codecs et les formats inconnus restent sur le CPU adaptatif. Le mode distant général tente tous les conteneurs pris en charge.

### Accès aux vidéos du GPU distant

Avec le répertoire personnel par défaut de Stash, vous pouvez omettre les trois variables d’environnement. Placez `ca.crt`, `client.crt`, `client.key` et un fichier privé `client.json` contenant `{"url":"https://gpu.example.internal:9443","root":"/data"}` dans `~/.stash/plugin-data/partial_dup_checker/remote/` à l’intérieur du conteneur Stash. Réservez l’accès au compte Stash. Conservez ces fichiers hors du dossier du plugin. Si une des trois variables est définie, les trois sont obligatoires.

Dans **Réglages → Analyse vidéo**, les deux options d’accélération distante utilisent le même sélecteur d’accès.

- **Interne** (par défaut) utilise le partage en lecture seule décrit ci-dessus. Aucune vidéo n’est envoyée par le plugin. Si le fichier est absent ou différent, le CPU local prend le relais.
- **Transfert temporaire chiffré** nécessite un choix explicite. Le client envoie un fichier entier à la fois via TLS mutuel après validation de sa taille par le service. Le fichier reçoit un nom générique et le service le supprime après traitement ou échec. Pour utiliser uniquement le transfert, omettez `PDC_MEDIA` et créez un répertoire vide `remote/empty`. Conservez `PDC_REMOTE_ROOT` côté Stash pour limiter les fichiers admissibles.

Docker Compose utilise un système de fichiers temporaire avec une limite de 1 Gio par vidéo. Les fichiers plus grands restent sur le CPU local. Pour relever la limite, ajustez ensemble `PDC_TRANSFER_MIB`, `PDC_TMP_SIZE` et `PDC_MEMORY` en prévoyant de la mémoire pour le décodage. Pour refuser tout transfert, réglez `PDC_TRANSFER_MIB=0`. Le délai de traitement inclut le transfert. Utilisez un service privé de confiance dans les deux modes.
