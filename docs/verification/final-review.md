# Review globale après M1–M3 et corrections

## État examiné initialement

M1, M2 et M3 fusionnés sur main `5d8dd6d`. CI Python3.14 Ubuntu/macOS PASS : https://github.com/WYLLLY/snapshot-backup-engine/actions/runs/42131748444 . La review indépendante globale et 80 tests verts ont néanmoins confirmé deux défauts :

- P1 : un hardlink source vers metadata.sqlite3 pouvait être modifié par le commit de sauvegarde. Reproduction indépendante par comparaison SHA-256 avant/après.
- P2 : la racine CAS absente/unsafe donnait code1 dans verify global et restore, au lieu du code3 d'intégrité.

Ces défauts ont été corrigés après les fusions, dans une branche et PR dédiées ; ils ne sont pas présentés comme couverts par la première validation M3.

## Red → Green → Refactor

`tests/test_final_review.py` écrit avant correction : `final-review-red.txt`, sept échecs comportementaux (base hardlinkée, trois sidecars partagés, trois types de racine CAS invalide).

Correction minimale : contrôle lstat régulier/nlink=1 de la base et des sidecars AVANT sqlite3.connect ; contrôle des racines objects/tmp sans suivi de lien ; traitement d'intégrité également lors de la validation CAS et du parcours verify. Pas d'effacement, de réparation silencieuse ni de modification de source. Refactor limité aux frontières d'ouverture existantes.

Régressions supplémentaires : alias d'une base v1 refusé avant migration, perte du CAS dans une session déjà ouverte. Elles renforcent les corrections introduites et ne sont pas présentées comme de nouveaux Red.

## Résultats locaux

- PASS : `.venv/bin/pytest -q` — 89 passed, 0 failed, 0 errors, 0 skipped ; final-review-green.txt.
- PASS : Ruff check / format --check, mypy strict sur dix modules et pip check.
- Review indépendante globale après corrections : PASS, aucun défaut bloquant restant relevé. Le reviewer a rejoué 89 tests, Ruff lint/format, mypy strict, pip check, CLI installée et diff-check. Probes supplémentaires : symlinks sur base et trois sidecars refusés sans modifier une sentinelle externe ; base FIFO refusée sans blocage.
- CI de la correction f3318f9 : PASS sur Ubuntu et macOS, événements push et pull_request (quatre checks). Runs : https://github.com/WYLLLY/snapshot-backup-engine/actions/runs/42159241382 et https://github.com/WYLLLY/snapshot-backup-engine/actions/runs/42159246601 . Les modifications ultérieures de ce rapport sont documentaires ; les checks de la tête de PR sont également contrôlés avant fusion.
- SKIPPED : coupure électrique physique, aucune résistance matérielle déduite des SIGKILL.

Les limites du README restent applicables : source active sans instantané global, filesystem local, racines stables, compte de confiance, restauration atomique par fichier. Aucune protection prétendue contre un acteur modifiant les hardlinks après le contrôle.
