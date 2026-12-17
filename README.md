# Snapshot Backup Engine

CLI Python de sauvegarde locale versionnée et dédupliquée. Chaque snapshot conserve un manifeste complet dans SQLite ; les contenus SHA-256 sont stockés une seule fois dans un CAS local.

M1–M3 sont implémentés : sauvegarde, restauration, vérification, récupération et CI. Les validations locales et CI Ubuntu/macOS ont passé. [Plan approuvé](docs/technical-plan.md) · [Consignes de contribution](AGENTS.md).

## Installation

CPython 3.14, Linux ou macOS, filesystem local avec hardlinks, verrouillage et synchronisation de dossiers. Windows et filesystems réseau/FUSE ne sont pas supportés.

```sh
python3.14 -m venv .venv
.venv/bin/python -m pip install --upgrade pip==26.2
.venv/bin/python -m pip install -r requirements-dev.lock
.venv/bin/python -m pip install --no-deps --no-build-isolation -e .
.venv/bin/sbe --help
```

Le parent du dépôt doit exister ; init exige un chemin de dépôt inexistant. Le dépôt reste privé par défaut ; aucune connexion réseau n'est utilisée par le moteur.

## Démonstration reproductible

Toutes les modifications ci-dessous sont effectuées par l'opérateur dans un dossier jetable ; le moteur ne modifie jamais les sources.

```sh
DEMO=$(mktemp -d)
mkdir "$DEMO/source" "$DEMO/source/empty"
printf alpha > "$DEMO/source/a"
printf alpha > "$DEMO/source/b"
printf old > "$DEMO/source/old"
.venv/bin/sbe --repo "$DEMO/repo" init
.venv/bin/sbe --repo "$DEMO/repo" scan "$DEMO/source"
S1=$(.venv/bin/sbe --repo "$DEMO/repo" backup "$DEMO/source")

# Renommage, modification, suppression et nouveau doublon.
mv "$DEMO/source/a" "$DEMO/source/renamed"
printf beta > "$DEMO/source/b"
rm "$DEMO/source/old"
cp "$DEMO/source/renamed" "$DEMO/source/added"
S2=$(.venv/bin/sbe --repo "$DEMO/repo" backup "$DEMO/source")

.venv/bin/sbe --repo "$DEMO/repo" snapshots
.venv/bin/sbe --repo "$DEMO/repo" ls "$S1"
.venv/bin/sbe --repo "$DEMO/repo" ls "$S2"
.venv/bin/sbe --repo "$DEMO/repo" restore "$S1" "$DEMO/restore-s1"
.venv/bin/sbe --repo "$DEMO/repo" restore "$S2" "$DEMO/restore-s2"
cmp "$DEMO/restore-s1/a" "$DEMO/source/renamed"
cmp "$DEMO/restore-s2/b" "$DEMO/source/b"
test -f "$DEMO/restore-s1/old"
test ! -e "$DEMO/restore-s2/old"
test -d "$DEMO/restore-s2/empty"
.venv/bin/sbe --repo "$DEMO/repo" backup "$DEMO/source"
.venv/bin/sbe --repo "$DEMO/repo" verify
.venv/bin/sbe --repo "$DEMO/repo" verify --snapshot "$S1"
.venv/bin/sbe --repo "$DEMO/repo" recover
```

S1 nécessite deux objets distincts. S2 ajoute seulement le contenu beta : trois objets au total. Le troisième snapshot ne crée aucun objet supplémentaire. L'ancien contenu old reste disponible dans S1. La déduplication se fait par fichier entier, sans compression ni découpage en blocs.

## Commandes

| Commande après `sbe --repo PATH` | Comportement |
|---|---|
| `init` | Créer un dépôt neuf |
| `scan SOURCE` | Inventorier sans enregistrer de contenus |
| `backup SOURCE` | Publier un snapshot ; UUID seul sur stdout après commit |
| `snapshots` | Lister versions et compteurs |
| `ls UUID` | Afficher toutes les entrées du manifeste |
| `restore UUID DEST` | Restaurer vers une destination inexistante |
| `verify [--snapshot UUID]` | Contrôler SQLite, manifestes et octets |
| `recover` | Nettoyer les temporaires reconnus et diagnostiquer les orphelins |

Codes : 0 succès ; 1 E/S ou source ; 2 argument/chemin ; 3 intégrité ; 4 dépôt occupé ; 130 interruption utilisateur. Le UUID d'opération est aussi annoncé sur stderr avant la lecture : un commit peut réussir même si la réponse finale est perdue.

## Sécurité et métadonnées

- Sources ouvertes en lecture seule, jamais supprimées ou modifiées volontairement. Le système peut mettre à jour atime à la lecture.
- Tout symlink, lien cassé, FIFO, socket ou périphérique annule la sauvegarde ; aucun élément n'est ignoré silencieusement. Les franchissements de st_dev sont refusés.
- Source/dépôt et destination/dépôt/sources enregistrées sont disjoints. Aucun écrasement ou restauration en place. Même une destination vide existante est refusée.
- Les chemins absolus, dot/dotdot, séparateurs répétés, antislash, deux-points, NUL, contrôles et noms non UTF-8 sont refusés. Les autres noms Unicode ne sont pas normalisés. Une collision de casse à destination échoue sans écrasement.
- Les ouvertures relatives à des descripteurs ne suivent pas les symlinks. Les racines doivent rester stables ; un administrateur ou processus hostile du même compte pouvant déplacer les racines n'est pas couvert par ce modèle.
- rwx ordinaires et mtime_ns sont conservés selon la précision du filesystem. Aucun propriétaire, ACL, xattr, resource fork, bit spécial ou disposition sparse n'est conservé.
- Les hardlinks source donnent des fichiers restaurés indépendants. Aucun hardlink vers les objets CAS. Les fichiers de contrôle SQLite du dépôt (base, journal, WAL et SHM) doivent être réguliers et posséder un seul lien physique : une copie partagée avec une source fait refuser le dépôt avant ouverture ou récupération SQLite.

## Atomicité et récupération

Layout : `metadata.sqlite3`, `.lock`, `objects/ab/<sha256>` et `tmp/<uuid>/<uuid>.part`. Dossiers 0700, temporaires 0600 et objets 0400. Un objet final est validé par relecture puis synchronisé, publié sans écrasement et ses dossiers synchronisés avant référence SQL. Un objet existant est revérifié, jamais réparé par remplacement silencieux.

SQLite utilise transactions explicites, contraintes STRICT, clés étrangères activées par connexion, journal DELETE et synchronous=EXTRA. Un unique commit publie le manifeste complet et son en-tête immuables. La migration v1→v2 est transactionnelle. Le premier processus garde le verrou exclusif jusqu’à la fin des écritures. Une deuxième commande reçoit immédiatement `Repository busy` (code 4) et peut être relancée après la fin de la première. Conserver le fichier `.lock` en place.

Après interruption, rouvrir normalement le dépôt : SQLite récupère son propre journal. Exécuter verify et recover. Recover supprime seulement les temporaires de format reconnu, conserve les fichiers inconnus et tous les objets finaux. Des objets orphelins valides peuvent rester ; ils sont signalés et réutilisables par la sauvegarde suivante. Aucun GC ou effacement de snapshots n'est proposé. Ne jamais supprimer manuellement les journaux SQLite.

Une initialisation interrompue sans métadonnées valides n'est pas un dépôt sain ; choisir un autre chemin après diagnostic. Une corruption est détectée, sans réparation automatique ni mécanisme d'authentification contre une modification malveillante complète du dépôt.

La restauration est atomique par fichier : ses temporaires restent dans la destination et sont vérifiés avant publication. Un arrêt peut laisser un arbre partiel ; recommencer dans une autre destination. Recover ne supprime jamais un arbre restauré. Ne jamais utiliser un arbre issu d’une commande interrompue ou terminée en erreur : succès de la commande et vérification font partie de la procédure de restauration. Le dépôt contient les octets des sauvegardes et le catalogue SQLite en clair ; SHA-256 vérifie l’intégrité, il ne chiffre pas les données. Pour des sources sensibles, conserver dépôt et destination sur un volume chiffré appartenant à l’opérateur et ne pas les partager.

## Limites de cohérence

Les contrôles d'identité, taille, mode, mtime et ctime avant/après lecture et avant commit détectent de nombreux changements, mais ne garantissent pas une image globale à un instant unique. Les fichiers sont lus à des instants différents ; des changements après le dernier contrôle ou masqués par la précision des métadonnées peuvent échapper à la détection. Arrêter les applications qui écrivent ou fournir une copie cohérente préparée par l'opérateur.

Les tests SIGKILL valident des morts de processus. La résistance à une vraie coupure électrique dépend du respect des synchronisations par le filesystem et le matériel ; elle n'est pas démontrée par ces tests. Aucune performance n'est revendiquée sans mesure.

## Développement et preuves

```sh
.venv/bin/pytest
.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/mypy --strict src
```

TDD Red → Green → Refactor, preuves conservées dans [M1](docs/verification/m1.md), [M2](docs/verification/m2.md) et [M3](docs/verification/m3.md), puis les [corrections de la review finale](docs/verification/final-review.md). Tests sur fichiers/SQLite réels, contraintes, concurrence inter-processus, injections d'E/S et SIGKILL piloté par barrières. La CI exécute Python 3.14 sur Ubuntu et macOS avec actions épinglées par SHA et résultats JUnit.

Architecture compacte : CLI → services backup/restore/maintenance → filesystem, CAS et catalogue SQLite ; modèles immuables et responsabilités séparées. Les Skills de milestone et de review sont référencés dans AGENTS.md. Aucune fusion sans autorisation utilisateur et review indépendante.
