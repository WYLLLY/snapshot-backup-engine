# Snapshot Backup Engine — Consignes agents

## État et périmètre

Projet Python CLI de sauvegarde locale versionnée et dédupliquée. Stack imposée : Python 3.14, pathlib, hashlib SHA-256, sqlite3, shutil, Typer, Rich, pytest, Ruff et mypy.

Le plan `docs/technical-plan.md` a été validé explicitement dans le chat le 6 novembre 2026. L'utilisateur autorise l'implémentation séquentielle M1 → M2 → M3 et les fusions lorsque les validations sont vertes, suivies d'une review indépendante finale et de tests. Ne pas redemander les autorisations déjà données ; les reviews indépendantes avant intégration restent requises.

L'autorisation de créer ce fichier, les Skills et Git/GitHub n'autorise aucune implémentation. Avant un travail applicatif, obtenir un plan technique approuvé et une autorisation explicite pour le milestone concerné. Ne pas démarrer le suivant sur la seule base de tests verts.

## Produit et contraintes

- M1 : CLI, parcours du filesystem et stockage des objets.
- M2 : snapshots, manifestes SQLite, déduplication et restauration.
- M3 : intégrité, reprise après interruption, tests avancés et CI.
- Architecture locale et compacte : aucun serveur, cloud, réseau applicatif, chiffrement, synchronisation, interface web ou gestion avancée de volumes.
- Ne jamais écrire, déplacer, supprimer ou modifier volontairement les métadonnées des fichiers source. Documenter séparément les effets possibles de la lecture sur atime.
- Ne jamais restaurer un fichier ou un temporaire hors de la destination. Refuser traversées de chemins, écrasements non autorisés et évasions par symlink.
- Le plan approuvé doit fixer plateformes, politiques de symlinks/permissions, chemins acceptés, conflits de destination et limites des sources actives avant leur implémentation.
- Un contenu est identifié par SHA-256 ; ne jamais utiliser seulement taille/mtime comme preuve d'identité.
- Valider et rendre durables les objets avant de publier leurs références. Un crash peut laisser des objets orphelins ; il ne doit pas publier de snapshot incomplet.
- SQLite : transactions explicites, contraintes, clés étrangères activées sur chaque connexion, migration/version du schéma explicites. Aucune atomicité commune filesystem/SQLite supposée.

## TDD et SOLID

Pour M1, M2 et M3 : test comportemental avant implémentation, Red observé pour la raison attendue, Green minimal, Refactor, puis régression complète. Conserver les commandes et résultats Red/Green dans un compte rendu durable. Ne jamais fabriquer une preuve Red après coup. Une erreur d'import ou de configuration n'est pas une preuve comportementale.

Tester les garanties de stockage sur de vrais fichiers et SQLite sur de vraies bases, avec sous-processus pour les verrous et crashs. Les doubles servent à injecter des erreurs précises ; ils ne prouvent pas la durabilité réelle.

Appliquer SOLID avec pragmatisme : CLI sans logique de stockage, parcours séparé du CAS, catalogue SQL séparé des octets, services dépendant de contrats étroits. Ne pas ajouter de frameworks, repositories génériques ou couches spéculatives.

## Skills à charger selon la tâche

- Implémentation d'un milestone autorisé : [.agents/skills/snapshot-milestone/SKILL.md](.agents/skills/snapshot-milestone/SKILL.md).
- Review des écritures, transactions, crashs et récupération : [.agents/skills/snapshot-crash-review/SKILL.md](.agents/skills/snapshot-crash-review/SKILL.md).
- Review des chemins, symlinks, permissions et restauration : [.agents/skills/snapshot-restore-review/SKILL.md](.agents/skills/snapshot-restore-review/SKILL.md).
- Utiliser les Skills génériques disponibles `git-workflow`, `verification` et `adversarial-review` lorsqu'ils correspondent à la tâche. Ne pas les recopier ici. Ne pas utiliser `implement-milestone`, spécifique au projet Payment & Ledger.

## Vérification et compte rendu

Quand le code et l'outillage existent : exécuter pytest sans filtre pour la régression, `ruff check .`, `ruff format --check .` et mypy en mode strict sur le package réel. Le plan et la configuration du projet déterminent les commandes exactes ; ne pas prétendre les avoir exécutées avant leur existence.

Présenter PASS / FAIL / SKIPPED séparément, avec tests réussis, échoués, en erreur et ignorés. Un prérequis absent ou un contrôle obligatoire ignoré ne vaut pas PASS. Les tests SIGKILL ne prouvent pas une résistance à une vraie coupure électrique.

Le README doit décrire une démonstration reproductible de sauvegarde, déduplication, historique, restauration et vérification, ainsi que les limites réellement établies. Ne jamais annoncer de résultat non mesuré.

## Git et revue

- Travailler sur une branche ciblée ; ne pas développer directement sur main.
- Préserver les changements non expliqués, inspecter les diffs et stage uniquement les fichiers de la tâche.
- Commits atomiques Conventional Commits ; aucune donnée sauvegardée, clé, base locale ou fixture privée dans Git.
- Une PR par milestone, avec preuves TDD et validations ; review par un humain ou un agent distinct de l'auteur avant intégration.
- Toute fusion et toute exposition publique exigent une approbation explicite de l'utilisateur. Un dépôt privé reste privé sans nouvelle autorisation.
- Ne pas activer auto-merge, forcer un push, réécrire un historique partagé ou contourner des checks.
- En fin de tâche, rapporter branche, commit, PR, synchronisation distante et limites de validation réellement constatées.
