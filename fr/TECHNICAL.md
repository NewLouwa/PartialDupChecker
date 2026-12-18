# Fonctionnement technique

[English](../TECHNICAL.md) · Français

Le plugin interroge Stash par GraphQL. Il conserve ses empreintes perceptuelles dans un index SQLite distinct. Les bandes de hachage servent à présélectionner les scènes. L’alignement temporel et la couverture des passages déterminent la catégorie. Les seuils limitent les comparaisons, sans garantir l’absence de faux positifs.

## Persistance

Choisissez un disque local persistant pour `PDC_DB`. Par défaut, le fichier se trouve dans le répertoire temporaire sous `.partialdup.sqlite`. Le mode WAL nécessite un stockage local. Sauvegardez l’index et ses fichiers associés avant toute migration.

La pause d’une analyse vidéo complète enregistre l’état et `full_checkpoint` dans une seule transaction. Pendant la confirmation, le plan contient les identités de fichiers, les candidats ordonnés, le curseur, les résultats, le temps écoulé et le cache. La reprise vérifie les réglages et les scènes. La confirmation indépendante utilise le fichier `.reconfirm.sqlite`.

## Langue et tests

La clé locale `partial_dup_checker.language` accepte `en` ou `fr`. Aucun réglage linguistique ne modifie les empreintes ou les identifiants GraphQL. Les tests utilisent `python -m unittest test_partialdup`, `python check_worker.py` et `node check_ui.cjs`. Pour les détails de l’algorithme et les exemples en ligne de commande, consultez les [notes complètes](../TECHNICAL.md) et le [guide anglais](../HELP.md).
