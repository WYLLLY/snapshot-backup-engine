# Snapshot Backup Engine — Plan technique approuvé

Plan validé explicitement dans le chat le 6 novembre 2026. L'utilisateur autorise M1 → M2 → M3, leurs fusions après validations, puis review indépendante finale et tests. Les reviews indépendantes avant intégration restent des contrôles supplémentaires. Ce document conserve les choix du plan présenté dans le chat.

## 1. Architecture et périmètre

CLI locale Python 3.14, pathlib, hashlib SHA-256, sqlite3, shutil, Typer, Rich ; pytest, Ruff et mypy strict. Linux et macOS sur filesystem local fournissant no-follow, descripteurs de dossiers, hardlinks, verrouillage et synchronisation. Aucun serveur, cloud, chiffrement, compression, découpage en blocs, rétention ou GC.

Chaque snapshot est un manifeste complet et indépendant. Un hash identifie les octets d'un fichier entier ; le CAS déduplique entre chemins et snapshots. Tous les fichiers sont relus et hashés à chaque sauvegarde, jamais déduits d'un cache taille/mtime.

Commandes : `sbe --repo PATH init`, `scan SOURCE`, `backup SOURCE`, `snapshots`, `ls UUID`, `restore UUID DEST`, `verify [--snapshot UUID]`, `recover`. Les UUID sont complets. Backup imprime uniquement l'UUID de succès sur stdout ; progression et UUID d'opération sur stderr. Codes : 0 succès, 1 E/S/source, 2 argument/chemin, 3 intégrité, 4 occupé, 130 interruption.

SOLID pragmatique : CLI sans SQL/hashing ; filesystem pour les chemins et primitives sûres ; object_store pour les octets ; catalog pour SQLite ; backup/restore pour les cas d'usage ; maintenance pour verify/recover ; types et erreurs séparés. Dépendances étroites, aucune couche générique spéculative. Une injection interne de pannes ne doit pas devenir un drapeau CLI public.

## 2. Sources, chemins et permissions

- Sources ouvertes uniquement en lecture ; aucune suppression, écriture, chmod, utime ou déplacement. La lecture peut changer atime via le système ; ne pas tenter de le corriger.
- Fichiers réguliers et dossiers, y compris vides. Tout symlink (même cassé), fichier spécial ou changement de st_dev annule l'opération entière. Aucun élément ignoré silencieusement.
- Ouverture O_NOFOLLOW ; dossiers O_DIRECTORY ; fichiers O_NONBLOCK puis vérification fstat pour éviter une FIFO substituée. Parcours relatif à des descripteurs pour prévenir les substitutions de composants.
- Chemins internes relatifs POSIX, `.` pour la seule racine. Refuser absolus, composants vides/dot/dotdot, doubles séparateurs, antislash, deux-points, NUL, contrôles et noms non représentables en UTF-8. Conserver les autres noms sans normalisation silencieuse. Parents canoniques obligatoires.
- Source et dépôt disjoints dans les deux sens. Destination disjointe du dépôt et des racines source enregistrées ; destination inexistante obligatoire, même un dossier vide est refusé.
- Stocker rwx & 0777 et mtime_ns. Restaurer uniquement ces bits ; exclure setuid/setgid/sticky, propriétaires, ACL, xattrs, resource forks et préservation sparse. Appliquer les métadonnées des dossiers du plus profond à la racine.
- Hardlinks source traités comme chemins séparés ; restaurations en fichiers indépendants, jamais hardlinks vers source/CAS.
- Hypothèses : compte local de confiance, racines et montages stables. Les descripteurs ne garantissent pas le confinement contre un administrateur déplaçant les racines pendant l'opération.

Comparer avant/après lecture dev, ino, taille, mtime_ns, ctime_ns et mode ; vérifier aussi dossiers et empreintes finales avant commit. Toute modification détectée annule sans retry silencieux. Cela ne constitue pas une image atomique à un instant unique : sources multi-fichiers actives peuvent rester incohérentes, changements après dernier contrôle ou précision des timestamps peuvent échapper à la détection. Pour une cohérence applicative, préparer une source au repos.

## 3. Stockage et SQL

Layout : `metadata.sqlite3`, `.lock` permanent, `objects/ab/<sha256-complet>`, `tmp/<operation-uuid>/<uuid>.part`. Dossiers privés 0700, temporaires 0600, objets 0400. Tmp et CAS sur le même filesystem. Le moteur ne modifie jamais un objet final existant.

SQLite STRICT (>=3.37), foreign_keys=ON sur chaque connexion avant transaction, journal_mode=DELETE, synchronous=EXTRA, busy_timeout=5000 ; fullfsync sur macOS. Connecter avec autocommit=True et utiliser BEGIN IMMEDIATE/COMMIT/ROLLBACK explicites, sans les méthodes Python commit/rollback inopérantes dans ce mode. Verrou flock exclusif non bloquant pour chaque commande, sans suppression du fichier .lock. Ouverture d'un dépôt existant sans création implicite.

Modèle SQL cible :

```sql
CREATE TABLE repository (
 id INTEGER PRIMARY KEY CHECK(id=1),
 format_version INTEGER NOT NULL CHECK(format_version=1),
 uuid TEXT NOT NULL CHECK(length(uuid)=36), created_ns INTEGER NOT NULL
) STRICT;
CREATE TABLE objects (
 digest TEXT PRIMARY KEY CHECK(length(digest)=64 AND digest NOT GLOB '*[^0-9a-f]*'),
 size INTEGER NOT NULL CHECK(size>=0), UNIQUE(digest,size)
) STRICT;
CREATE TABLE snapshots (
 id TEXT PRIMARY KEY CHECK(length(id)=36), source_root TEXT NOT NULL CHECK(substr(source_root,1,1)='/'),
 started_ns INTEGER NOT NULL, completed_ns INTEGER NOT NULL,
 entry_count INTEGER NOT NULL CHECK(entry_count>=1),
 file_count INTEGER NOT NULL CHECK(file_count>=0 AND file_count<entry_count),
 logical_bytes INTEGER NOT NULL CHECK(logical_bytes>=0),
 manifest_sha256 TEXT NOT NULL CHECK(length(manifest_sha256)=64 AND manifest_sha256 NOT GLOB '*[^0-9a-f]*')
) STRICT;
CREATE TABLE entries (
 snapshot_id TEXT NOT NULL, path TEXT NOT NULL, parent_path TEXT,
 kind TEXT NOT NULL CHECK(kind IN ('file','dir')), digest TEXT, size INTEGER,
 mode INTEGER NOT NULL CHECK(mode BETWEEN 0 AND 511), mtime_ns INTEGER NOT NULL,
 PRIMARY KEY(snapshot_id,path),
 FOREIGN KEY(snapshot_id) REFERENCES snapshots(id) DEFERRABLE INITIALLY DEFERRED,
 FOREIGN KEY(snapshot_id,parent_path) REFERENCES entries(snapshot_id,path) DEFERRABLE INITIALLY DEFERRED,
 FOREIGN KEY(digest,size) REFERENCES objects(digest,size),
 CHECK((kind='file' AND digest IS NOT NULL AND size IS NOT NULL AND size>=0)
    OR (kind='dir' AND digest IS NULL AND size IS NULL)),
 CHECK((path='.' AND parent_path IS NULL AND kind='dir')
    OR (path<>'.' AND parent_path IS NOT NULL AND parent_path<>path)),
 CHECK(path='.' OR (length(path)>0 AND substr(path,1,1)<>'/' AND substr(path,-1,1)<>'/'
    AND instr(path,'//')=0 AND instr('/'||path||'/','/../')=0 AND instr('/'||path||'/','/./')=0
    AND instr(path,char(92))=0 AND instr(path,':')=0 AND instr(path,char(0))=0))
) STRICT;
CREATE INDEX entries_digest_idx ON entries(digest);
CREATE INDEX snapshots_completed_idx ON snapshots(completed_ns,id);
```

Triggers interdisant UPDATE/DELETE des objets, snapshots et entrées ; INSERT d'entrée interdit si son snapshot existe déjà. Trigger de publication refusant racine absente, parent absent/non dossier/non canonique et compteurs incohérents. Python valide aussi UUID, Unicode, contrôles et hash. SQL ne prouve ni l'existence physique ni le hash d'un objet.

M1 crée repository/objects et user_version=1. M2 ajoute snapshots/entries et protections, migration 1→2 atomique sous verrou. M3 conserve v2. Refuser version inconnue ou plus récente ; migration ratée conserve la version précédente.

Manifeste : SHA-256 initialisé avec `SBE-MANIFEST-v1\n`, puis chaque entrée ORDER BY path COLLATE BINARY, tableau JSON `[path,parent_path,kind,digest,size,mode,mtime_ns]` avec ensure_ascii=True et séparateurs sans espaces, suivi de LF. Dossiers : digest/size null. Aucun manifeste externe ; pas de refcount. logical_bytes compte chaque chemin fichier, y compris doublons.

## 4. Publication, restauration et crash consistency

### Objet

Créer un temporaire exclusif ; copier/hash par blocs de 1 Mio ; contrôler source avant/après ; relire taille/hash du temporaire ; appliquer mode, flush puis synchroniser le fichier (F_FULLFSYNC macOS). Publier sans écrasement par hardlink du temporaire vers le CAS, synchroniser dossier final et parent des dossiers nouvellement créés, supprimer nom temporaire et synchroniser tmp. Seulement ensuite enregistrer l'objet. Si nom final existe, contrôler intégralement type/taille/hash ; réutiliser ou échouer, jamais remplacer.

### Snapshot

Sous verrou, annoncer UUID sur stderr, BEGIN IMMEDIATE, parcourir la source et rendre chaque objet durable avant sa référence SQL. Insérer toutes les entrées, vérifier les empreintes finales et la structure, calculer compteurs/hash, insérer l'en-tête snapshot en dernier et COMMIT. Afficher succès sur stdout uniquement après commit. Présence dans snapshots = publié ; aucun état building persistant.

Un crash précommit laisse au maximum objets orphelins et temporaires ; transaction annulée, anciens snapshots intacts. Un crash après commit avant réponse laisse un snapshot complet identifiable par UUID. Ne pas promettre rollback en cas d'issue de commit incertaine.

### Restauration

Valider tout le manifeste et son digest avant de créer une destination neuve 0700. Créer les dossiers sans suivre de liens. Pour chaque fichier, copier avec shutil.copyfileobj vers un temporaire dans son propre dossier destination, vérifier les octets copiés et relire le temporaire, appliquer métadonnées puis synchroniser et publier sans écrasement. Aucun staging frère hors destination. Appliquer ensuite métadonnées des dossiers et synchroniser. Collision de casse/normalisation = échec sans écrasement.

Atomicité par fichier seulement : un arrêt peut laisser un arbre partiel, jamais un succès global ni un fichier final partiellement publié. Pas de reprise automatique de restauration, ni suppression automatique de l'arbre partiel ; recommencer dans une nouvelle destination.

### Vérification et récupération

Verify : integrity_check, foreign_key_check, chemins/parents/compteurs/digest de manifestes et présence/type/taille/hash des objets. Sans filtre examiner aussi objets orphelins ; les orphelins valides sont signalés sans échec, les absences/corruptions échouent. Agréger les erreurs quand possible.

Recover sous verrou laisse SQLite gérer son journal natif, contrôle la base avant nettoyage, supprime seulement temporaires reconnus et synchronise les dossiers. Ne jamais supprimer journal SQLite, objet final ou publier un ancien manifeste. Nettoyage idempotent ; sauvegarde suivante repart d'un parcours complet et réutilise les objets durables. Init interrompu sans métadonnées valides = dépôt invalide, pas de suppression automatique.

Les tests SIGKILL prouvent les interruptions de processus, pas les pertes de caches matériels. Durabilité électrique conditionnée au respect des synchronisations par matériel et filesystem.

## 5. Milestones et validation

### M1 — CLI, parcours, CAS

Modèle : SourceEntry, SourceStamp, ObjectInfo, repository/objects v1. Modules : domain, filesystem, object_store, catalog initial, cli. Invariants : sources intactes, liens refusés, objets immuables et publiés après validation/sync, initialisation SQL transactionnelle, verrou inter-processus.

Tests avant code : aide/arguments ; scan vide/Unicode/cachés/dossiers vides ; fichiers vides/binaires/multiblocs ; deux chemins identiques = un objet ; symlinks/FIFO refusés ; permissions/chemins/dépôt imbriqué ; source remplacée/modifiée ; objet existant corrompu ; pannes écriture/sync/publication ; contraintes SQL ; verrou entre processus. Acceptation : CLI init/scan opérationnelle, CAS réel conforme, aucune publication partielle, sources inchangées hors atime, pytest/Ruff/mypy verts et preuve TDD + review indépendante.

### M2 — Snapshots, SQL, déduplication, restauration

Modèle : ManifestEntry, SnapshotInfo, tables v2 et triggers, migration atomique. Modules : backup, restore, extension catalog/cli. Invariants : manifeste complet immuable, parents corrects, références durables, transaction unique ; restauration confinée sans écrasement.

Tests : backup/restore vide et complet ; deux backups identiques sans nouvel objet ; suppression conservée dans ancien snapshot ; renommage sans nouvel objet ; modification avec ancienne version intacte ; fichier↔dossier ; métadonnées ; absence de hardlink CAS/destination ; manifeste hostile et corruption ; destination existante/symlink/traversée ; aucune écriture avant validation ; interruption avant commit ; autre connexion ne voit pas entrées non commitées ; migration rollback ; protections SQL. Acceptation : quatre commandes opérationnelles, chaque snapshot autonome, historique et déduplication exacts, source sûre et suite M1/M2 complète verte avec preuve TDD/review.

### M3 — Intégrité, récupération, CI

Modèle : VerificationReport et RecoveryReport, aucun nouvel état persistant. Modules maintenance et instrumentation interne de pannes. Invariants : recovery idempotent, anciens snapshots restaurables, aucun objet final supprimé ni corruption masquée.

Tests : erreurs et SIGKILL avant temporaire, après quelques blocs, avant validation, à flush/fsync, après nom CAS avant sync dossier, après objet durable avant SQL, pendant entrées, avant en-tête/commit, après commit avant réponse ; source active, ENOSPC/EACCES/EIO et écritures partielles ; arrêt restauration et nettoyage ; verrou libéré après mort ; corruption bit/troncature/suppression/symlink ; reprise avec réutilisation d'objets ; arbres générés avec graine fixe et fichiers volumineux. Barrières explicites, jamais sommeil arbitraire. Après chaque crash : réouvrir en processus neuf, vérifier et restaurer snapshots visibles. Acceptation : verify/recover et README reproductibles, suite complète et CI Python3.14 Linux/macOS vertes, review indépendante sans défaut bloquant.

### TDD, Git, CI et preuve

Pour chaque incrément : test comportemental, Red observé pour raison attendue, Green minimal, Refactor, puis régression. Erreur d'import/setup n'est pas Red. Archiver commandes et résultats durables dans docs/verification ; ne pas reconstruire un Red après coup. Tester fichiers/SQLite réels, mocks seulement pour erreurs ciblées.

Branches feature/m1-object-store, feature/m2-snapshots, feature/m3-recovery-ci ; commits Conventional Commits atomiques, PR par milestone, review indépendante avant intégration. L'utilisateur autorise déjà les fusions si validations vertes, puis review indépendante finale et nouveaux tests. Ne pas rendre le dépôt public. Préserver changements non liés, ne pas forcer l'historique.

CI M3 : Python3.14 Linux/macOS, actions officielles épinglées par SHA, installation reproductible par versions verrouillées, Ruff check + format --check, mypy strict, pytest sans filtre, CLI installée testée. Pas de pytest parallèle. Rapporter PASS/FAIL/SKIPPED et nombres distincts (passed/failed/errors/skipped). Un contrôle requis ignoré n'est pas vert.

Complexité : O(N log N) au plus pour le tri et O(B+R) pour les octets lus et les objets revérifiés. Le parcours itératif rouvre les dossiers composant par composant depuis le descripteur racine et revérifie leurs empreintes en fin de parcours. Le coût supplémentaire est proportionnel à la somme des profondeurs des chemins rouverts. Le nombre de descripteurs ouverts ne dépend pas de la profondeur. Mémoire O(N) métadonnées et buffers bornés ; CAS O(contenus distincts), manifestes O(N) par snapshot.

README français : installation, commandes, garanties/limites, politiques symlinks/permissions, récupération et démo jetable. S1 contient deux fichiers identiques, un distinct et un dossier vide ; l'opérateur renomme, modifie, supprime et ajoute une copie du premier contenu ; S2 crée un seul nouvel objet. Restaurer S1/S2 séparément, comparer arbres et métadonnées, refaire backup sans nouvel objet, verify. Démo corruption seulement sur copie jetable ; aucune métrique inventée.

## Précisions issues de la review finale

Avant toute ouverture/récupération/migration SQLite, refuser une base ou un sidecar existant (-journal/-wal/-shm) non régulier ou possédant plusieurs liens physiques. Cela empêche un commit de modifier une source hardlinkée au fichier de contrôle. Les racines objects/tmp manquantes ou remplacées par un lien/type incorrect sont des erreurs d’intégrité (code3), sans suivi des liens. Hypothèse conservée : compte de confiance et absence de substitution hostile après contrôle.
