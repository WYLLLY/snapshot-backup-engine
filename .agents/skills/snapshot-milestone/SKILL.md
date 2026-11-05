---
name: snapshot-milestone
description: Implémenter exactement un milestone autorisé de Snapshot Backup Engine avec TDD strict et vérification réelle du filesystem et de SQLite.
---

# Implémenter un milestone

Lire `AGENTS.md`, le plan technique approuvé, l'autorisation courante et l'état Git avant toute modification. Sans plan approuvé ou autorisation du milestone, rester sur le travail documentaire demandé ; ne pas démarrer le moteur.

1. Identifier les critères du seul milestone autorisé et ses contrats hérités. Ne pas commencer le suivant.
2. Pour chaque comportement : test d'abord, Red observé pour la raison attendue, Green minimal, Refactor au vert. Conserver les commandes et résultats ; les erreurs d'import ou setup ne valent pas Red.
3. Utiliser de vrais fichiers et des bases SQLite sur disque pour les garanties de persistance. Les doubles injectent des erreurs précises, sans prouver une résistance réelle au crash.
4. Préserver les sources et confiner les écritures. Respecter les politiques du plan pour symlinks, permissions, plateformes et conflits de destination.
5. Séparer CAS, manifestes et publication. Rendre les objets validés durables avant le commit du snapshot ; ne pas présumer de transaction commune filesystem/SQL.
6. Conserver des manifestes complets et tester suppression, renommage et modification sans dépendance implicite à un snapshot précédent.

Exécuter les tests ciblés puis la suite complète, Ruff et mypy selon la configuration réelle. Livrer un compte rendu durable avec preuves Red/Green, PASS / FAIL / SKIPPED et limites.

Pour les chemins sensibles, appliquer les Skills locaux `snapshot-crash-review` et `snapshot-restore-review`. La review indépendante exige un autre auteur. Utiliser `git-workflow` pour branche, commits et PR. Ne pas fusionner sans approbation explicite, ni démarrer le milestone suivant.
