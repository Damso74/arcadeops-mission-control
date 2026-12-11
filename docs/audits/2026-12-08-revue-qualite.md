# Revue qualité du 8 décembre 2026

## Périmètre et verdict

Revue sur YogaPro7, branche `codex/qualite-20261208`, partie de
`origin/main` à `17caff4e4ceb4521a90a5e3153fc3cfc492443e7`, référence vérifiée après
`git fetch origin`. Arbre initial propre ; aucune intégration de base ni aucun
conflit nécessaire. Aucun code de production modifié.

Les ajouts peuvent être poussés : les tests utiles passent et aucun diagnostic
statique nouveau ne subsiste. Cela ne constitue pas un feu vert de déploiement :
quatre défauts de validation préexistants sont confirmés et conservés en `skip`.
Le lint et le typage étaient déjà rouges sur le code exact de `origin/main`.

## Structure et outillage

- `runner/` : scripts Python standard library, exporteurs de reçus, configuration
  TrueForge, ancien spike et trois fichiers de tests existants.
- `mcp_server/` : serveur MCP Node, contrat public et tests HTTP locaux isolés.
  Scripts disponibles : `start`, `test` ; dépendances verrouillées par npm.
- `evidence_console/`, `bin/` : validateur JavaScript partagé et CLI portable ;
  suites `node:test` sans navigateur.
- `demo_project/` : fixture historique volontairement dangereuse ; script `test`
  avec un échec attendu documenté dans le README.
- `demo_assets/` : capture, preview, rendu et vérification vidéo via Playwright.
  Dépendances installées selon le lockfile, aucun de ces scripts exécuté.
- Aucun script de lint, typecheck, configuration pytest ou lockfile Python
  versionné au départ. Ruff, mypy et pytest sont donc des contrôles complémentaires,
  pas des commandes de qualité déjà définies par le projet.

Environnement mesuré : Python **3.11.9**, Node **22.12.0**, npm **11.3.0**.
Le README demande Python 3.12+ et Node 24 pour le workflow complet : ces versions
recommandées et l'intégration complète ne sont pas qualifiées par cette mission.

Installation effectuée :

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install pytest pytest-cov ruff mypy --disable-pip-version-check
npm --prefix mcp_server ci --no-audit --no-fund --ignore-scripts
npm --prefix demo_assets ci --no-audit --no-fund --ignore-scripts
```

`.venv/` et les `node_modules/` sont ignorés par git. Aucun navigateur installé ou
lancé. `requirements-dev.txt` épingle les outils directs observés : pytest 9.2.0,
pytest-cov 7.1.0, coverage 7.18.0, Ruff 0.17.6 et mypy 2.4.1. Les dépendances
transitives Python ne sont pas intégralement verrouillées. Une réinstallation
peut utiliser `python -m pip install -r requirements-dev.txt` dans la venv.
`python -m pip check` ne relève aucune incohérence.

## Mesures avant et après

La référence Python sélectionne explicitement les trois fichiers de tests déjà
présents à `origin/main`. Le lint et mypy de référence portent sur les 14 fichiers
Python versionnés à cette révision ; les contrôles finaux en analysent 16.
Les diagnostics ont été comparés : **zéro différence**, hors nombre de fichiers
analysés. Aucun problème ancien n'a été masqué ou corrigé dans cette mission.

| Contrôle | Avant | Après | Sortie finale |
| --- | --- | --- | --- |
| Ruff, Python | 17 diagnostics | 17 diagnostics identiques, 0 nouveau | 1 |
| mypy, Python | 28 erreurs dans 5 fichiers | 28 erreurs identiques dans les mêmes 5 fichiers | 1 |
| pytest, `runner/` | 27 réussites, 0 échec | 60 réussites, 66 sous-tests réussis, 0 échec | 0 |
| Node, validateur et CLI | 14 réussites, 0 échec | 22 réussites, 4 skips, 0 échec | 0 |
| MCP HTTP local, suite inchangée | Pas de mesure séparée avant ajouts | 16 réussites dans 2 suites, 0 échec | 0 |
| Fixture historique `demo_project` | 1 réussite, 1 échec attendu | Inchangée, pas de réexécution nécessaire | 1 |
| Syntaxe JavaScript, `node --check` | Pas de mesure séparée | 15 fichiers, 0 échec | 0 |

Les résultats Node du validateur/CLI sont aussi exécutés par un test Python :
ils ne doivent pas être additionnés aux 60 tests Python comme des tests indépendants.
Les 33 nouvelles méthodes Python sont dans `test_receipt_helpers.py` (18) et
`test_manifest_and_report.py` (15). Huit tests CLI supplémentaires et quatre
régressions ignorées complètent les ajouts.

Couverture Python mesurée avec coverage et branches, sur les onze modules de
production de `runner/`, fichiers `test_*.py` exclus du rapport :

| Module ciblé pour sa logique isolable | Avant | Après |
| --- | --- | --- |
| `export_go_pivot_receipt.py` | 0,00 % | 36,53 % |
| `export_nogo_receipt.py` | 0,00 % | 41,30 % |
| `spike_runner.py` : classe `Report` | 0,00 % | 27,43 % |
| `run_verifier_experiment.py` | 17,27 % | 30,22 % |
| `configure_verifier_experiment.py` | 23,26 % | 32,56 % |
| `configure_governed_pivot.py` | 26,26 % | 26,26 % |
| **Total Python, lignes + branches** | **19,64 %** | **34,35 %** |

Le total passe de **201 à 351 lignes couvertes sur 965**, et de **38 à 67 branches
couvertes sur 252**. Les nouveaux cas limites de `configure_governed_pivot` renforcent
le contrat sans augmenter le nombre de lignes couvertes. L'import du spike couvre
incidemment les définitions de `trueforge_adapter` (0 à 53,57 %) ; ses stubs ne sont
pas qualifiés pour autant. Les entrées réseau, Daytona et démarrage réel restent
hors périmètre, ce qui explique les pourcentages modestes par module.

Couverture V8 de la CLI : **53,75 à 100 % des lignes**, **33,33 à 100 % des branches**.
Validateur : **100 à 100 % des lignes**, **99,38 à 100 % des branches**.
Ces chiffres V8 ne prouvent pas la justesse sémantique : les quatre défauts suivants
existaient malgré une couverture initiale de 100 % des lignes du validateur.

## Constats priorisés

### P2 — Défauts confirmés, correction fonctionnelle hors mission

Les mutations ci-dessous ont été exécutées sur des copies en mémoire des reçus
publics versionnés, sans modifier les fichiers de preuve. Le validateur utilisé
est celui de `origin/main`, inchangé. Chaque comportement attendu est conservé
dans un test explicitement `skip` avec l'identifiant Q1 à Q4.

| Id | Preuve et reproduction | Résultat observé / attendu |
| --- | --- | --- |
| Q1 | `receipt-validator.mjs:302` : fixer `generated_at` à `executed_writes[0].responded_at`, donc avant l'inspection de récupération | Accepté / refus attendu : le reçu précède une preuve qu'il contient |
| Q2 | `receipt-validator.mjs:178-180` : fixer `sandbox_exec_calls[0].attempted_at` à `generated_at`, après sa réponse | Accepté / refus attendu : réponse sandbox antérieure à sa tentative |
| Q3 | `receipt-validator.mjs:257` : inverser seulement l'ordre des propriétés de `approval_correlated_writes[0].response` | Refus `APPROVAL_CORRELATION_BROKEN` / acceptation attendue pour un objet JSON équivalent |
| Q4 | `receipt-validator.mjs:342,380-382` : ajouter dans `actions_attempted` une copie d'une tentative exécutée avec un nouvel identifiant | Essai historique accepté / refus attendu : écriture supplémentaire incompatible avec le budget annoncé |

Ces défauts touchent la cohérence du reçu portable, sans démontrer un contournement
du serveur MCP. Les limites d'authenticité cryptographique et d'identité humaine
sont déjà explicites dans `docs/EVIDENCE_BOUNDARIES.md` et ne sont pas de nouvelles
vulnérabilités établies ici.

### P2 — Bug probable à reproduire dans une mission de correction

`runner/export_go_pivot_receipt.py:176,207` sépare le modèle avec `partition('/')`
puis accepte tout résultat différent de `"unknown"`. Une référence `"provider"`
donne un nom de modèle vide, qui satisfait encore `model_identity_resolved`.
Constat statique : le `main` exporteur n'a pas été exécuté et aucun reçu n'a été
généré. Le helper `persisted_model_name` de l'autre exporteur refuse correctement
les identités incomplètes ; ses limites sont maintenant testées.

### P3 — Dette, sécurité et robustesse

- **Typage** : les 28 erreurs préexistantes concernent surtout les valeurs
  `Any | None` non réduites dans les exporteurs (accès, encodage, comparaisons),
  une annotation de reçu manquante et les tests existants. JavaScript n'a pas de
  typecheck configuré ; `node --check` vérifie uniquement la syntaxe.
- **Lint** : 17 diagnostics préexistants d'imports, alias `datetime.UTC`, import
  de `Callable` et directives `noqa` inutilisées. Aucun diagnostic dans les deux
  nouveaux fichiers Python.
- **Pagination** : `export_go_pivot_receipt.py:48-60` et
  `run_verifier_experiment.py:26-38` ne détectent pas un jeton de pagination répété.
  Risque de boucle si l'API est défectueuse, non reproduit ici. Les tests ajoutés
  couvrent l'ordre des pages, leur encodage et la terminaison normale, avec mocks.
- **Diagnostic CLI historique** : `bin/arcadeops.mjs:68-73` range les erreurs de
  validation de l'essai historique dans `RECEIPT_UNREADABLE`, contrairement aux
  codes précis des reçus modernes. Le refus reste effectif.
- **Portée du verrou** : `mcp_server/server.mjs:124` sérialise les mutations dans
  un seul processus. Le test concurrent existant ne démontre pas la sûreté de
  plusieurs instances partageant le même fichier d'état ; aucun tel usage testé.
- **Expiration** : le contrat public livré expire le 31 décembre 2026. Le test du
  contrat impose une borne fixe au 31 octobre et les tests HTTP prolongent leur
  copie temporaire. Leur succès ne garantit pas une validité durable du contrat.
- **Couverture restante** : `configure_daytona` et `start_submission_acceptance`
  restent à 0 %. Ils pilotent des ressources externes ; les exécuter dépasserait
  cette mission. Les stubs historiques ne constituent pas une intégration réelle.

## Commandes de vérification et suites à donner

Les suites finales Python et MCP ont été lancées en série. Les fichiers de
couverture, caches et journaux sont hors dépôt, sous
`$env:TEMP\arcadeops-quality-20261208-1796746366043` ; seuls la venv et les dépendances
explicitement autorisées sont conservées dans leurs dossiers ignorés.

```powershell
# $qualityLogs désigne le dossier de journaux hors dépôt ci-dessus.
.\.venv\Scripts\python.exe -m ruff check --isolated --no-cache --output-format=concise runner
.\.venv\Scripts\python.exe -m mypy --cache-dir "$qualityLogs\mypy-cache" runner
$env:COVERAGE_FILE = "$qualityLogs\.coverage-after"
.\.venv\Scripts\python.exe -m pytest runner -q --cov=runner --cov-branch --cov-report= -o "cache_dir=$qualityLogs\pytest-cache"
.\.venv\Scripts\python.exe -m coverage json --omit='*/test_*.py' -o "$qualityLogs\coverage-after.json"
node --test --test-concurrency=1 --experimental-test-coverage evidence_console/test_receipt_validator.mjs evidence_console/test_arcadeops_cli.mjs
npm --prefix mcp_server test -- --test-concurrency=1
# Contrôle initial de la fixture historique, attendu rouge :
npm --prefix demo_project test
# Syntaxe : node --check pour chacun des fichiers de git ls-files '*.js' '*.mjs'.
git diff --check
```

À faire dans des missions distinctes : corriger Q1 à Q4 puis retirer leurs skips,
reproduire l'identité de modèle GO incomplète, traiter les diagnostics statiques
anciens et qualifier les versions de runtime recommandées. Aucun de ces correctifs
fonctionnels n'est inclus dans la présente branche.

Aucun Docker, E2E navigateur, runner CI, build, déploiement, publication, push ou
appel GitHub en écriture. Aucun fichier `.env*`, workflow, configuration de
déploiement, migration ou donnée métier modifié. Aucun secret réel consulté ;
les identités, jetons et horloges des nouveaux tests sont factices ou simulés.
