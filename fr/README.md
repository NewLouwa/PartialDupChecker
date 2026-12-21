# Partial Duplicate Checker pour Stash

[English](../README.md) · **Français** · [Guide utilisateur](HELP.md) · [Nouveautés](CHANGELOG.md)

Retrouvez un extrait dans une vidéo plus longue, comparez deux montages côte à côte et repérez les images similaires. DupChecker complète la recherche de doublons intégrée à Stash. Il compare des images prélevées tout au long des vidéos pour vous amener directement aux passages communs.

**Nouveau en 0.20.0** · Dans **Réglages → Analyse vidéo → Accélération adaptative**, choisissez **Auto**, **CPU adaptatif uniquement** ou **Désactivée**. Le mode auto est activé par défaut. Il essaie le décodage matériel lorsqu’un périphérique compatible est visible et reprend sur CPU si le pilote refuse le fichier et que le délai le permet.

![Trois vidéos fictives avec les filtres ouverts et les miniatures masquées](../docs/images/review-fr.png)

*Stash 0.32.1 sous Docker, données simulées et miniatures masquées pour cette démonstration.*

<details>
<summary>Voir la démo animée des filtres et de la corbeille</summary>

![Ouverture des filtres, saisie du seuil de 90 % et consultation des jours restants dans la corbeille](../docs/images/demo-fr.gif)

</details>

## Comment interpréter une correspondance ?

| Résultat | Exemple | À vérifier |
| --- | --- | --- |
| **Doublon** | Deux encodages couvrent la même vidéo du début à la fin. | Comparez la qualité de l’image, les pistes audio et les sous-titres. |
| **Extrait** | Un clip de quatre minutes correspond aux minutes 12 à 16 d’une scène plus longue. | Regardez le début et la fin de chaque version pour repérer les différences. |
| **Coupe / Montage** | Une compilation reprend des passages de plusieurs vidéos. | Vérifiez si des séquences inédites séparent les passages communs. |

Dans un groupe, A et B peuvent partager un passage, B et C un autre, sans que A et C aient d’images en commun. **Comparez chaque fichier à la copie que vous comptez conserver.**

## Installation dans Stash

Si la source NewLouwa existe déjà, conservez son chemin et mettez à jour le plugin depuis **Plugins installés**. Attendez la fin de toute analyse.

1. Ouvrez **Paramètres → Plugins** et ajoutez une source dans les plugins disponibles.
2. Indiquez `NewLouwa` comme nom et `newlouwa` comme chemin local. Collez cette adresse dans le champ URL de la source.

   ```text
   https://newlouwa.github.io/Stash-Plugins/index.yml
   ```

3. Sélectionnez **Partial Duplicate Checker**, lancez l’installation et actualisez la page. Ouvrez **Partial Dup** dans le menu.
4. Choisissez **Language → Français**. L’entrée du menu devient **Doublons**. Le navigateur mémorise ce choix pour cette instance de Stash.

Python 3, FFmpeg et FFprobe doivent être accessibles dans l’environnement de Stash. Avec Docker, vérifiez leur présence dans le conteneur. Python utilise `requests`, `Pillow` et `numpy`. Le paquet propose une version de secours de NumPy pour Alpine x86-64 avec CPython 3.12. Consultez les [détails du paquet](SOURCE.md).

<details>
<summary>Installation manuelle et stockage persistant</summary>

Depuis le dépôt, lancez `./install.ps1` sous Windows ou `./install.sh /chemin/vers/plugins` sous Linux ou macOS. Vous pouvez aussi copier le dossier du plugin dans `plugins/partial_dup_checker/`. Rechargez les plugins dans Stash, puis actualisez le navigateur.

Dans un environnement Python classique, installez les dépendances avec `python3 -m pip install requests Pillow numpy`. Si FFmpeg ou FFprobe ne figure pas dans le chemin de recherche des exécutables, indiquez son emplacement dans les paramètres du plugin.

Avant la première analyse, définissez `PDC_DB` avec le chemin absolu d’une base SQLite sur un stockage local persistant. Sinon, l’index utilise le dossier temporaire. Conservez le registre voisin `.trash` avec la base. Si un index existe déjà, préservez les deux avant tout changement de chemin.

</details>

## Examiner le premier groupe

1. Lancez **Vidéos → Analyser les vidéos**. Par défaut, le mode **Hybride** présélectionne les candidats à partir des vignettes Stash, puis FFmpeg vérifie les passages communs. Les analyses suivantes réutilisent les empreintes des fichiers inchangés. **Confirmer uniquement** reprend un index existant.
2. Cliquez sur **Comparer** pour synchroniser la lecture, puis sur **Conserver** pour protéger une copie. En mode **Manuel**, aucune copie n’est protégée automatiquement.
3. Choisissez **Ignorer la paire** pour masquer un rapprochement ou **Ignorer la sélection** pour exclure des scènes des prochaines analyses. Revenez sur ces choix dans **Historique** ou **Médias ignorés**.
4. Pour préserver les métadonnées, ouvrez **Fusionner** et choisissez les champs à transférer. **Supprimer la sélection** affiche un récapitulatif des chemins et des copies protégées.

Pour une analyse longue, cliquez sur **Pause** et attendez **Progression enregistrée**. Videz la sélection avant de reprendre la confirmation. Pour les photos, ouvrez **Images** et vérifiez l’option de création de galeries avant l’analyse.

## Corbeille et restauration

> [!WARNING]
> La restauration récupère uniquement le fichier à son emplacement initial. Stash supprime la fiche et ses métadonnées. Réanalysez le dossier après restauration. Vider la corbeille, purger les fichiers expirés ou supprimer sans corbeille est irréversible.

| Objectif | Réglage |
| --- | --- |
| Conserver les fichiers jusqu’à la purge manuelle | Laissez **Utiliser la corbeille temporaire** activé et réglez le délai sur **0**. C’est le réglage initial. |
| Conserver les fichiers 30 jours | Ouvrez **Corbeille**, saisissez **30** et enregistrez. Vérifiez les échéances, puis [testez et planifiez la purge](HELP.md#purge-planifiée). |
| Récupérer un fichier | Cliquez sur **Corbeille → Restaurer le fichier** avant la purge, puis réanalysez son dossier. |

Le délai court depuis la mise en corbeille. **Un changement de durée s’applique aussi aux fichiers déjà présents.** Réduire ce délai peut rendre certains fichiers supprimables dès le prochain contrôle.

![Corbeille avec un délai de 30 jours et les échéances de trois fichiers fictifs](../docs/images/trash-fr.png)

[Guide et raccourcis](HELP.md) · [Installation](SOURCE.md) · [Algorithme et index](TECHNICAL.md) · [Nouveautés](CHANGELOG.md)
