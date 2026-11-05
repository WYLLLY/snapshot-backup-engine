# Snapshot Backup Engine

Projet d'outil Python CLI de sauvegarde locale versionnée et dédupliquée.

**Statut : implémentation autorisée, moteur en préparation.** Le [plan technique](docs/technical-plan.md) a été validé le 6 novembre 2026. Aucun milestone n'est encore livré.

## Objectif prévu

Créer des snapshots complets, identifier les contenus par SHA-256, conserver les objets dans un stockage adressé par contenu et enregistrer les manifestes dans SQLite. Lister, restaurer et vérifier les sauvegardes, avec publication cohérente après interruption.

Stack prévue : Python 3.14, pathlib, hashlib, sqlite3, shutil, Typer, Rich, pytest, Ruff et mypy. Le produit reste local, sans serveur, cloud, chiffrement ni interface web.

## Milestones prévus

- **M1** — CLI, parcours du filesystem et stockage des objets.
- **M2** — Snapshots, manifestes SQLite, déduplication et restauration.
- **M3** — Intégrité, reprise après interruption, tests avancés et CI.

Chaque milestone exige une autorisation explicite, un cycle TDD Red → Green → Refactor, la régression et une review indépendante.

## Instructions de contribution

Lire [AGENTS.md](AGENTS.md) avant toute intervention. Les Skills propres au projet couvrent :

- [Implémentation d'un milestone](.agents/skills/snapshot-milestone/SKILL.md).
- [Review de cohérence après crash](.agents/skills/snapshot-crash-review/SKILL.md).
- [Review des restaurations et chemins](.agents/skills/snapshot-restore-review/SKILL.md).

Les exemples d'installation et de sauvegarde/restauration seront ajoutés avec les commandes réellement implémentées. Ne pas utiliser ce dépôt comme outil de sauvegarde à ce stade.

## M1 — commandes disponibles

```sh
python3.14 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.lock
.venv/bin/python -m pip install --no-deps -e .
.venv/bin/sbe --repo ./local-data/repo init
.venv/bin/sbe --repo ./local-data/repo scan ./source
.venv/bin/pytest
.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/mypy --strict src
```

Créer le parent `local-data` avant init ; source et dépôt doivent être disjoints. Linux/macOS sur disque local sont les plateformes prévues. Les liens symboliques et fichiers spéciaux sont refusés ; les sources sont lues sans écriture volontaire, mais le système peut mettre à jour atime. La lecture d'une source active n'est pas un snapshot filesystem atomique.

M1 fournit init/scan et le stockage CAS interne, pas encore backup/restore. Les preuves sont conservées dans [docs/verification/m1.md](docs/verification/m1.md).
