# Snapshot Backup Engine

Projet d'outil Python CLI de sauvegarde locale versionnée et dédupliquée.

**Statut : préparation du projet. Aucun moteur, test applicatif ou workflow CI n'est encore implémenté.** Le plan technique proposé dans le chat reste à valider et n'est pas enregistré dans ce dépôt.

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
