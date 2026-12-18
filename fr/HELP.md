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
