# Préparation du terrain à grande vitesse

Ce premier réglage donne davantage de CPU au serveur qui prépare le monde.
Il vise un essai à 500 km/h sur un processeur à 8 cœurs physiques / 16 threads.
Il ne constitue pas une validation de conduite sans pauses à cette vitesse.

## Installation et retour arrière

Cet outil configure une **installation BeamNG.Earth 1.8 ou plus récente** dont
la page Performance a enregistré les options CPU. La branche historique 1.7 de
ce dépôt ne lit pas ces options : l'outil ne met pas à jour son serveur.

Fermer le jeu et son application compagnon. Remplacer le chemin ci-dessous par
le dossier utilisateur indiqué dans BeamNG, puis prévisualiser :

```powershell
python tools/configure_streaming.py --user-dir "D:\BeamNG.drive\current" --cores 4
```

Ajouter `--apply` pour appliquer. L'outil sauvegarde les octets du fichier
d'origine dans `settings/streaming-backups/` et ne change que deux options :

| Option | Valeur de l'essai |
| --- | --- |
| Cœurs physiques du serveur | 4 |
| Priorité du serveur | normale |

Le serveur applique ces options au **prochain démarrage**. Avec huit cœurs
physiques, quatre restent au jeu ; ce partage peut diminuer ses FPS lorsque sa
physique utilise déjà beaucoup de CPU. Ne pas appliquer quatre cœurs à toutes
les machines sans examiner leur configuration.

Pour revenir en arrière, fermer le jeu et le compagnon, puis remettre la
sauvegarde indiquée par l'outil à la place de `settings/beamngEarth.json`.

## Pourquoi ne pas simplement doubler le terrain ?

Le terrain physique observé sur la version 1.9.1 fait environ 1 km de côté.
À 500 km/h, la voiture parcourt 1,39 km en dix secondes. Le serveur dispose
déjà d'une préparation prédictive de plusieurs blocs et télécharge certaines
données jusqu'à 4 km devant. Les données téléchargées restent à transformer en
terrain et en collisions. Doubler la largeur du terrain à résolution constante
quadruple le nombre d'échantillons à calculer et peut aggraver l'attente.

Ce réglage conserve la résolution, la taille du terrain, l'anticipation existante,
les distances d'affichage et la protection contre le sol manquant. Il ne limite
pas la vitesse et ne télécharge pas toute la France.

## Validation encore nécessaire en jeu

Comparer le même trajet, véhicule et vitesse, avec le même état de cache, avant
et après réglage. Séparer la première visite de la revisite. Mesurer les temps
des blocs dans `server.log`, le nombre et la durée des pauses de bord de terrain,
les FPS et la vitesse de simulation. Une sauvegarde ou un contrôle JSON réussi
ne prouve pas une amélioration de ces mesures.

Si le serveur reste trop lent à plus de 400 km/h, l'étape suivante est de mesurer
puis adapter le nombre de blocs construits devant la voiture à sa vitesse et
aux délais observés, avec un plafond de travail. L'agrandissement de ce tampon
doit être essayé sur le serveur réellement exécuté, avec ses tests de suivi et
de préchargement, avant déploiement.
