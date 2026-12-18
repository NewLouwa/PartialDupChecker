# Installation et distribution

[English](../SOURCE.md) · Français

Suivez la [procédure dans Stash](README.md). La source doit pointer vers le fichier brut `source/index.yml` de GitHub. Le gestionnaire de plugins vérifie le ZIP à partir de son empreinte SHA-256.

## Dépendances

Prévoyez Python, requests, Pillow, NumPy, FFmpeg et FFprobe dans l’environnement qui exécute le plugin. Le paquet inclut un exemplaire de NumPy pour CPython 3.12 sur Alpine x86-64. Pour une autre plateforme, installez les bibliothèques natives adaptées. Les variables `PDC_FFMPEG` et `PDC_FFPROBE` permettent de préciser les exécutables.

## Distribution locale

Pour une installation manuelle, copiez le dossier du plugin sous `plugins/partial_dup_checker/`, puis rechargez les plugins dans Stash. Pour votre propre source, utilisez `build_source.sh` dans une copie de travail dédiée. Ce script recrée `dist/`. Placez les dépendances compatibles dans `_vendor/` avant la construction si nécessaire. Hébergez `index.yml` et `partial_dup_checker.zip` dans le même dossier accessible à Stash. Le ZIP comprend les pages en anglais et le dossier `fr/`.
