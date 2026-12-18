# DupChecker pour Stash

[English](../README.md) · Français

DupChecker recherche les doublons vidéo, les extraits, les montages et les images proches. Il compare des empreintes réparties dans le temps afin de retrouver les passages communs. Vérifiez les résultats avant de supprimer un média.

## Installation et langue

Dans Stash, ouvrez **Settings → Plugins → Available Plugins → Add Source**. Utilisez le nom `PartialDup`, le chemin local `partialdup` et l’adresse suivante.

```text
https://raw.githubusercontent.com/NewLouwa/PartialDupChecker/source/index.yml
```

Installez **Partial Duplicate Checker**, puis ouvrez **Partial Dup**. Choisissez **Language → Français** en haut de page. L’anglais est utilisé par défaut. Pour revenir à l’anglais, choisissez **Langue → English**. Chaque navigateur mémorise son choix pour cette adresse Stash si le stockage local est autorisé.

Les noms des tâches dans Stash, certains diagnostics techniques et les données de la bibliothèque gardent leur langue d’origine.

## Premier tri

1. Ouvrez **Vidéos → Analyser les vidéos**. Sélectionnez **Confirmer uniquement** pour vérifier les correspondances d’un index existant.
2. Comparez les passages. Un groupe peut réunir des versions différentes. Choisissez **Conserver** sur la copie à protéger.
3. Utilisez **Ignorer la sélection** pour exclure les vidéos des recherches futures sans supprimer les fichiers.
4. Vérifiez les métadonnées avec **Fusionner**. Avant suppression, contrôlez les chemins et l’état de la corbeille. La restauration récupère le fichier seul.

Consultez le [guide utilisateur](HELP.md), les [instructions d’installation](SOURCE.md), les [notes techniques](TECHNICAL.md) et les [nouveautés](CHANGELOG.md).
