---
name: snapshot-restore-review
description: Examiner en lecture seule le confinement des restaurations et la protection des sources dans Snapshot Backup Engine.
---

# Review des chemins et restaurations

Lire `AGENTS.md`, le plan approuvé et le diff demandé. Relever toute politique produit manquante au lieu de l'inventer pendant la review. Ne pas modifier le code ni une vraie source. Utiliser des fixtures jetables et des sentinelles hors destination.

- Traiter chemins du manifeste et entrées filesystem comme non fiables. Examiner validation avant écriture et cohérence des parents.
- Couvrir chemins absolus, composants `..`, séparateurs, NUL, chemins Windows, Unicode, conflits de casse et collisions fichier/dossier selon les plateformes annoncées.
- Vérifier symlinks et substitutions entre contrôle et ouverture. Ni un préfixe de chaîne ni `resolve()` suivi d'une ouverture ordinaire ne prouvent le confinement.
- Examiner ouvertures par descripteurs et absence de suivi des liens sur chaque composant pertinent. Un remplacement par FIFO ne doit pas bloquer indéfiniment.
- Vérifier séparation source/dépôt/destination et alias physiques selon les hypothèses du plan.
- Tous les fichiers restaurés et temporaires restent dans la destination. Aucun hardlink vers source ou CAS ne permet de les modifier après restauration.
- Examiner permissions temporaires, métadonnées finales et bits spéciaux. Ne jamais modifier une source pour rétablir son atime.
- Une corruption produit une erreur ; aucun fichier vide ne remplace silencieusement un objet absent.
- Après interruption, distinguer fichiers complètement publiés et temporaires ; aucune réussite globale pour un arbre partiel.

Tester sur un vrai filesystem : manifeste hostile, symlink externe, substitution de composant par point d'injection, destination conflictuelle, objet tronqué, permissions insuffisantes et arrêt pendant copie. Vérifier sources et sentinelles sans assimiler atime à une écriture applicative.

Rapporter défauts, emplacements, reproduction, impact et limites des preuves. Expliciter les hypothèses contre un acteur déplaçant les racines ou contrôlant le compte local ; ne pas promettre une isolation absente des primitives employées. La review est indépendante uniquement si réalisée par un autre auteur.
