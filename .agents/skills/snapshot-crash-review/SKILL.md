---
name: snapshot-crash-review
description: Examiner en lecture seule la cohérence après crash du CAS, des manifestes SQLite et de la récupération de Snapshot Backup Engine.
---

# Review de cohérence après crash

Lire `AGENTS.md`, le plan approuvé et le diff ou milestone demandé. Ne pas modifier le code, réparer un dépôt réel ou fusionner. Toute expérimentation utilise une copie jetable.

- Reconstituer les états entre lecture source, écriture temporaire, hashing, relecture de validation, flush, synchronisation fichier, publication du nom et synchronisation des dossiers.
- Vérifier qu'un objet existant n'est pas écrasé et qu'une corruption ou absence produit une erreur explicite.
- Identifier le point unique rendant le snapshot visible. Examiner transactions explicites, contraintes, clés étrangères par connexion et absence de référence publiée avant durabilisation des objets.
- Examiner un commit réussi dont la réponse CLI est perdue. Une exception autour du commit ne prouve pas un rollback.
- Vérifier verrou inter-processus et libération après mort du détenteur. Ne pas supprimer/recréer un fichier de verrou utilisé.
- Laisser SQLite récupérer son journal. Le nettoyage ne touche que des temporaires reconnus, sans suivre de liens ni supprimer d'objet final.
- Distinguer temporaires incomplets, objets orphelins valides, références manquantes et corruption. La récupération est idempotente et ne publie pas les données d'une ancienne opération incomplète.

Tester les frontières avec injections d'E/S et arrêts de sous-processus synchronisés par barrières. Réouvrir dans un processus neuf, puis vérifier et restaurer tous les snapshots visibles. Couvrir ENOSPC, écritures partielles, erreurs de synchronisation, avant commit et après commit avant réponse.

Ne pas assimiler SIGKILL à une panne électrique : examiner séparément synchronisations et hypothèses filesystem/matériel. Rapporter chaque défaut avec scénario, emplacement, impact et correction attendue, puis PASS / FAIL / SKIPPED pour chaque garantie et les limites des preuves. Une review est indépendante uniquement si son auteur n'a pas implémenté la modification.
