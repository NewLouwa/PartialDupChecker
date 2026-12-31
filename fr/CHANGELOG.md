# Nouveautés

[English](../CHANGELOG.md) · Français

## 0.21.5

- Le lien du menu natif fonctionne au clavier dans Stash et Ember. Les choix du navigateur et du serveur sont respectés pour le menu et la barre d’outils.

## 0.21.4

- La corbeille accepte une image ou une vidéo qui a plusieurs fichiers identiques : ils partent tous ensemble, ou aucun, et **Restaurer** les remet tous. Leur liste s’affiche avant la confirmation.
- Un tel média n’est pas touché si ses fichiers diffèrent, si l’un d’eux appartient aussi à la copie conservée, ou si aucune copie conservée n’est trouvée sur le disque. C’est aussi le cas sans corbeille.
- Les fichiers placés dans une archive ne sont jamais touchés.
- Les refus sont regroupés par raison, en une phrase courte.

## 0.21.3

- Une pause demandée pendant que **Confirmer uniquement** choisissait encore ses paires laissait toutes les actions sur les vidéos bloquées. Elle les libère maintenant tout de suite, et **Reprendre** choisit de nouveau les paires.
- Pendant une analyse, la page indique qu’il faut la mettre en pause pour supprimer, fusionner ou ignorer des vidéos.
- Une scène qui contient plusieurs fichiers affiche un lien vers Stash, à la place d’un bouton **Supprimer le fichier** que la corbeille refuserait.

## 0.21.2

- Les images et les vidéos supprimées de Stash depuis l’analyse sont ignorées. Un seul élément absent ne bloque plus la page (« image with id ... not found ») ni une suppression.
- La langue suit celle de l’interface de Stash tant que vous n’en choisissez pas une dans l’en-tête.
- **Supprimer le fichier** a sa propre place en bas de chaque vidéo, loin de **Fusionner**.

## 0.21.1

- L’analyse des images a son propre état. Une analyse de vidéos en cours ou en pause ne masque plus les doublons d’images et n’empêche plus d’en lancer une.
- L’onglet Images compte les paires restant à revoir et indique combien d’images la dernière analyse a comparées, à côté du nombre d’images dans Stash.
- Les images retirées de Stash depuis l’analyse n’apparaissent plus dans les groupes.

## 0.21.0

**Nouveau en 0.21.0** · [GPU NVIDIA distant](HELP.md#gpu-nvidia-distant-facultatif) facultatif pour déporter le décodage et le calcul des empreintes. Le mode Auto reste local.

## 0.20.0

Dans **Réglages → Analyse vidéo → Accélération adaptative**, choisissez **Auto**, **CPU adaptatif uniquement** ou **Désactivée**. Le mode auto est activé par défaut. Il essaie le décodage matériel lorsqu’un périphérique compatible est visible et reprend sur CPU si le pilote refuse le fichier et que le délai le permet.

Sous Linux, le plugin vérifie la charge, la mémoire disponible, la pression sur les ressources et les limites Docker entre deux décodages. Il peut traiter les deux fichiers non mis en cache d’une même paire en parallèle avec au moins six processeurs disponibles et 3 Gio libres si la charge est faible. Le mode désactivé conserve le comportement standard de FFmpeg. La vitesse affichée indique les secondes de vidéo décodées par seconde écoulée. Elle varie selon le fichier.

## 0.19.0

La confirmation estime le temps de décodage restant. Dépliez les paires non vérifiées pour retrouver les fichiers en échec et les réessayer séparément.

Les clips plus courts que l’intervalle fournissent leur première image. Une seule image ne valide pas une correspondance en confirmation approfondie. Le délai FFmpeg est au minimum de 600 s par défaut. Pour les vidéos longues, le plugin prévoit 30 s plus un quart de la durée, avec un plafond de 7 200 s sauf minimum configuré plus élevé.

## 0.18.2

- Affichage des jours restants et de la date d’expiration dans la corbeille.
- Délai de 0 à 3 650 jours configurable en français et en anglais. Zéro conserve la purge manuelle.
- Ajout d’un outil de simulation et de purge à planifier sur le serveur. L’installation seule ne programme aucune suppression.

## 0.18.1

- Interface anglaise par défaut et français configurable par navigateur.
- Aide traduite et documentation dans les deux langues.
- Pause de l’analyse vidéo complète avec libération de la file Stash. Reprise de la confirmation à partir des résultats enregistrés.

## 0.18.0

Tri individuel ou par lot, exclusions réversibles, historique, comparaison et fusion sélective des métadonnées.

Les versions précédentes sont détaillées dans [l’historique complet](../CHANGELOG.md).
