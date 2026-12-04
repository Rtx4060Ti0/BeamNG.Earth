# Base géographique France — Special French Map

Base locale de sources publiques pour BeamNG.drive et Forge Neo. Les scripts conservent les originaux, la provenance, les empreintes SHA-256, les dates et les limites de couverture. Ils ne constituent pas une carte BeamNG terminée.

## Données acquises le 4 décembre 2026

| Source | Couverture acquise | Détail et date |
|---|---|---|
| IGN BD TOPO | Archive nationale, édition 2026-09-15 | 39,48 Go d'archives ; 147,11 Go extraits ; géométries, attributs et précision documentée |
| IGN LiDAR HD | 19 dalles autour des deux secteurs pilotes | Nuages classifiés et MNT/MNS/MNH à maille native de 50 cm |
| IGN OCS GE | Loire 2022 et Isère 2024 | Couverture et usage du sol, nomenclature officielle conservée |
| IGN orthophotos | Beaulieu 2025 et A7/La Plaine 2024 | 50 dalles à 20 cm/pixel |
| CRAIG PCRS | Secteur A7/La Plaine uniquement | 121 dalles à 5 cm/pixel, vol du 26 juin 2019 |
| CRAIG LiDAR Saint-Étienne | 9 dalles autour de Beaulieu | Acquisition 2021 ; densité moyenne par dalle jusqu'à environ 103 points/m² ; classification sol non validée |

Les archives BD TOPO et OCS GE ont été extraites avec contrôle CRC de 7-Zip, vérification des tailles et lecture des métadonnées GeoPackage. Le contrôle intégral de toutes les pages SQLite n'a pas été effectué. Les empreintes des fichiers acquis sont conservées dans le catalogue. Le contrôle des orthophotos vérifie notamment leur résolution et leur emprise réelles ; la validation LiDAR supplémentaire ne contrôle qu'un échantillon de classification.

## Règle de précision

1. Retenir la résolution native la plus fine **dans l'emprise réellement couverte** ; une date plus récente départage les sources de même résolution.
2. Conserver les références plus récentes, même moins fines, pour identifier les changements depuis le vol ancien.
3. Distinguer taille du pixel, maille de terrain, densité des points et exactitude de position. Aucun agrandissement artificiel n'est présenté comme une nouvelle mesure.
4. Le terrain utilise uniquement un **MNT validé**, jamais directement un MNS, des toitures ou un nuage brut plus dense.
5. Croiser bâti BD TOPO, LiDAR classifié et images. OCS GE décrit des surfaces et usages ; une zone minérale n'est pas la preuve qu'un objet est un rocher. Les cas non déterminés restent inconnus.

Une orthophoto à 5 cm existe ici pour l'A7 ; cette acquisition ne démontre ni une couverture nationale à 5 cm ni un relief exact à 5 cm. À Beaulieu, le catalogue public PCRS consulté ne fournissait pas de dalle à 5 cm. Les photomaillages CRAIG nécessitant une demande au producteur n'ont pas été téléchargés.

## Organisation et utilisation Windows

Le dépôt par défaut est `E:\AI\Geodata\France`. Il peut être choisi avec la variable d'environnement `FRANCE_GEODATA_ROOT`. Les chemins de sources de la configuration initiale sont des exemples issus de l'installation locale ; vérifier les références aux PBF existants avant usage sur une autre machine.

- `sources/` : fichiers originaux IGN/CRAIG et extractions contrôlées.
- `catalogue/` et `catalogue.sqlite3` : réponses des producteurs, emprises, provenance, téléchargements.
- `runtime/` : instantanés publiés, index et matrices de terrain ; lectures seules par les consommateurs.
- `reports/` : vérifications, limites et déploiement.
- `backups/` : versions précédentes et tables de restauration.
- `tools/` : scripts sur l'installation locale ; dans le dépôt GitHub, ces scripts sont dans `tools/france_geodata/`.

Réutiliser Python et 7-Zip s'ils sont déjà installés. Installer les dépendances de `requirements.txt` dans un environnement dédié ; aucun modèle IA, Blender ni serveur MCP supplémentaire n'est nécessaire pour lire ces données. L'extracteur Windows attend 7-Zip dans `C:\Program Files\7-Zip\7z.exe`. Prévoir les archives, les fichiers extraits et une réserve de 150 Gio.

Exemples depuis le dossier des scripts, avec le Python de cet environnement :

```powershell
python france_geodata.py status
python query_context.py --lon 4.83305 --lat 45.47073 --radius 500 --limit 40
```

La lecture renvoie l'altitude MNT disponible, les bâtiments/routes/eaux, OCS GE et la meilleure image disponible au point demandé. Les résultats limités et couvertures manquantes sont explicitement signalés. Les requêtes nationales utilisent les index spatiaux du producteur ; un GeoPackage sans index est refusé pour éviter un parcours intégral.

## Acquisition reproductible

Ces commandes téléchargent des dizaines de gigaoctets ; consulter le plan et l'espace disponible avant de lancer `download`.

```powershell
python france_geodata.py plan
python france_geodata.py download --workers 2 --reserve-gib 150
python extract_sources.py OCSGE BDTOPO
python plan_ortho.py
python inspect_craig.py
python plan_craig.py
python plan_dense_lidar.py
python france_geodata.py download --workers 2 --reserve-gib 150
python build_runtime.py
python validate_detail.py
```

Le plan initial cible les deux secteurs pilotes et la BD TOPO nationale. Il ne lance pas un téléchargement de tout le LiDAR ou de toutes les images de France. `region` permet d'ajouter un secteur IGN ; les sélections CRAIG fournies ciblent les campagnes pilotes et doivent être adaptées à d'autres régions. Une relance conserve les fichiers dont le téléchargement est terminé et reprend les fichiers partiels lorsque le serveur le permet. Ne pas lancer deux extracteurs sur la même destination.

Tests reproductibles sans les grandes sources :

```powershell
python -m unittest test_download test_terrain test_source_context -v
```

## Intégration et état réel

Sur la machine pilote, un adaptateur local BeamNG utilise les MNT contrôlés dans leur couverture, puis garde son fournisseur existant ailleurs. L'empreinte du jeu de données participe à la clé des caches générés. Forge Neo reçoit le contexte IGN sans supprimer ses outils Internet, images ou Vision. Les sources PBF et leurs index existants sont référencés, sans copie ni modification.

**Les adaptations spécifiques de l'installation pilote ne sont pas automatiquement installées par ces scripts.** Le code publié ici fournit l'acquisition et la lecture de la base commune. Le branchement des orthophotos locales à 5 cm sur le rendu du jeu, la génération d'objets à partir d'OCS GE/BD TOPO et les contrôles physiques en jeu restent à réaliser. Il n'y a pas de validation visuelle ou de collisions attestée par ces seuls tests.

## Sources et licences

- [IGN : téléchargement Géoplateforme](https://cartes.gouv.fr/aide/fr/guides-utilisateur/utiliser-les-services-de-la-geoplateforme/telechargement/)
- [IGN : programme LiDAR HD](https://www.ign.fr/institut/programme-lidar-hd-vers-une-nouvelle-cartographie-3d-du-territoire)
- [CRAIG : données ouvertes et accès WebDAV public](https://ids.craig.fr/home/services/opendata/)
- [CRAIG : photographies aériennes](https://www.craig.fr/services/photographies-aeriennes)
- [CRAIG : PCRS](https://ids.craig.fr/home/services/pcrs/)

Conserver l'attribution et les conditions propres à chaque producteur. Les données IGN/CRAIG décrites ici sont référencées sous Licence Ouverte ; OpenStreetMap conserve ses propres obligations ODbL. La licence du code n'étend pas les droits sur des données tierces. Les archives, nuages, rasters, PBF et index locaux ne sont pas publiés dans GitHub.
