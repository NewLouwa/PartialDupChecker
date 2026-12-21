# DupChecker 0.21.0 – Essai sur vidéos synthétiques

[Mesures brutes](../remote/results.csv) · [English](../remote/RESULTS.md)

Sur une RTX 3060 de 12 Go, le mode mixte conserve le H.264 sur CPU et envoie le HEVC au GPU. Il réduit de 42,1 % le temps de création des empreintes. Le décodage distant systématique ralentit les deux vidéos H.264.

| Mode | CPU de référence | Mode testé | Temps gagné |
|---|---:|---:|---:|
| GPU pour tous les fichiers | 12,9644 s | 9,4524 s | 27,1 % |
| GPU pour le HEVC | 12,4317 s | 7,1995 s | 42,1 % |

Chaque ligne additionne les médianes de trois essais par fichier, en alternant l’ordre des traitements avec une référence CPU à quatre threads. Deux conteneurs sur le même hôte partagent les fichiers locaux en lecture seule et communiquent sur un réseau Docker interne avec authentification TLS mutuelle. NVDEC décode la vidéo et le CPU du service calcule les empreintes. Les 102 empreintes et leurs horodatages correspondent exactement à chaque passage.

Les mesures incluent les appels du client. Elles excluent le parcours du catalogue, la comparaison des paires et la latence du stockage entre VM. Les vidéos sont en 4:2:0 sur 8 bits à 30 images/s.

## Reproduire en environnement isolé

Lancer `python3 remote/fixtures.py /tmp/new-fixtures` avec FFmpeg et les deux encodeurs. Monter le nouveau dossier en lecture seule sous /media dans les deux conteneurs. Configurer le service et le client avec des certificats de test dédiés selon [l’aide](HELP.md). Depuis la racine des sources dans le conteneur CPU avec Python, NumPy, FFmpeg et ffprobe, conserver les assertions activées et lancer les deux essais.

```sh
PYTHONPATH=. PDC_BENCH_THREADS=4 PDC_BENCH_MODE=remote python3 remote/benchmark.py
PYTHONPATH=. PDC_BENCH_THREADS=4 PDC_BENCH_MODE=remote-hevc python3 remote/benchmark.py
```
