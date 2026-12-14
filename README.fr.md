<p align="center"><img src="https://raw.githubusercontent.com/Hermod-Engine/.github/main/docs/portal/assets/hermod.jpeg" alt="Hermod logo" width="96" height="96"></p>

# dsh-hermod-thor

[English](README.md) · [中文](README.zh.md) · [Français](README.fr.md) · [Docs portal](https://hermod-engine.github.io/.github/)

> Préversion : Hermod 0.1.0 est publié sur npm (`dsh-hermod@0.1.0` et sept paquets de plugins) ; la bêta peut toujours s'installer à partir d'archives locales.

Exécuteur électrique Hermod. Node.js ne gère que le cycle de vie du plugin DSH, la validation des paramètres et les E/S des processus enfants ; tous les calculs électriques sont effectués dans `scripts/*.py`, qui reçoivent du JSON via stdin et renvoient un unique objet de preuve JSON via stdout.

## Architecture

[![Pipeline de preuves électriques Thor](https://raw.githubusercontent.com/Hermod-Engine/dsh-hermod-thor/main/docs/diagrams/electrical-pipeline.fr.svg)](https://raw.githubusercontent.com/Hermod-Engine/dsh-hermod-thor/main/docs/diagrams/electrical-pipeline.fr.svg)

*Chaque export et contrôle KiCad contribue à une seule enveloppe de preuve JSON ; KiCad absent produit une erreur structurée.*

## État actuel (Jalon 25-E : synthèse de PCB tenant compte de l’enveloppe)

| Outil | Rôle | Dépendances |
|---|---|---|
| `thor_check_environment` | Détecter Python / `kicad-cli` / `pcbnew`, renvoyer les capacités et versions de la chaîne d'outils | Aucune |
| `thor_lint_bom` | Valider la BOM : références manquantes/dupliquées, MPN manquant, quantité invalide ; renvoyer la BOM normalisée | Bibliothèque standard Python uniquement |
| `thor_export_step` | Appeler `kicad-cli pcb export step` pour exporter un STEP ; renvoie `KICAD_MISSING` structuré en l'absence de KiCad, avec un `resolvedOutputPath` absolu et `bytes` | KiCad (facultatif) |
| `thor_run_erc` | Exécuter `kicad-cli sch erc --format json`, renvoyer les compteurs d'erreurs/avertissements et la preuve par violation | KiCad (facultatif) |
| `thor_run_drc` | Exécuter `kicad-cli pcb drc --format json`, y compris les éléments non connectés et la cohérence schématique | KiCad (facultatif) |
| `thor_export_bom` | Appeler `kicad-cli sch export bom` pour exporter un CSV et l'analyser en BOM ligne par ligne | KiCad (facultatif) |
| `thor_export_netlist` | Appeler `kicad-cli sch export netlist` pour exporter un netlist (8 formats dont sexpr/xml/spice) | KiCad (facultatif) |
| `thor_export_schematic` | Appeler `kicad-cli sch export svg` pour exporter le schéma, et analyser le netlist kicadsexpr en données de composants/réseaux | KiCad (facultatif) |
| `thor_generate_schematic` | Compiler une spécification de conception Heimdall en schéma KiCad déterministe à symboles intégrés et le valider par un ERC réel | KiCad (pour la validation) |
| `thor_generate_board` | Compiler la même spécification en PCB KiCad bicouche déterministe (placement selon la connectivité, proximité des condensateurs de découplage et bus ordonnés par longueur), validé par un DRC réel | KiCad (pour la validation) |
| `thor_export_pcb` | Appeler `kicad-cli pcb export svg --mode-single` pour exporter les dessins de couches PCB ; par défaut `F.Cu,B.Cu,F.Silkscreen,Edge.Cuts` | KiCad (facultatif) |
| `thor_export_manufacturing` | Appeler `kicad-cli pcb export gerbers/drill/pos` pour exporter les Gerber, le perçage Excellon et les coordonnées de placement CSV, en renvoyant la liste des fichiers et leurs tailles | KiCad (facultatif) |
| `thor_dc_analysis` | Analyse DC localisée des rails d'alimentation : chute de tension par résistance série, fenêtres de tension des charges et budget de courant | Bibliothèque standard Python uniquement |
| `thor_check_dfm` | Pré-vérification DFM locale : fermeture et dimensions des Edge.Cuts, panélisation/rails de process, règles d'impédance microstrip | Bibliothèque standard Python uniquement |

KiCad 10.0.8 est installé sur cette machine (`/Applications/KiCad/KiCad.app`) ; `thor_check_environment` rapporte la version réelle, et `thor_export_step` a exporté un STEP depuis un `.kicad_pcb` minimal sur matériel réel (corps de carte 612 mm³). En l'absence de KiCad, l'outil renvoie toujours un `KICAD_MISSING` structuré, sans planter.

Ordre de résolution de `kicad-cli` : paramètre `kicadCliPath` → variable d'environnement `KICAD_CLI_PATH` → `PATH` → bundle d'application macOS (`/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli`). L'installation via le cask Homebrew nécessite sudo pour créer `/Library/Application Support/kicad` ; sans sudo, il est possible de monter directement le DMG officiel et de copier le répertoire `KiCad` dans `/Applications`.

## Vérifications ERC / DRC

Les deux outils utilisent le rapport JSON de KiCad (`--format json --severity-all`) :

```json
{
  "passed": false,
  "tool": "thor_run_drc",
  "library_version": "hermod-thor-kicad-check@0.1.0",
  "errors": [{ "code": "DRC_ERROR", "message": "shorting_items: ..." }],
  "details": {
    "counts": { "error": 2, "warning": 2, "exclusion": 0, "unknown": 0 },
    "unconnectedItems": 0,
    "schematicParity": 0,
    "violations": [{ "severity": "error", "type": "shorting_items", "description": "..." }],
    "kicadVersion": "10.0.8",
    "reportPath": "/tmp/board.drc.json"
  }
}
```

Règles de réussite : la présence d'une violation de niveau `error`, d'un élément non connecté (`DRC_UNCONNECTED`) ou d'un problème de cohérence schématique (`DRC_SCHEMATIC_PARITY`) fait échouer la vérification ; les `warning` / `exclusion` ne sont renvoyés qu'à titre de preuve. Le rapport ERC est agrégé depuis tous les `sheets[].violations` (le DRC utilise les `violations` de premier niveau) ; chaque violation normalise `refs` / `nets` (extraits de la description de l'élément, par exemple `J1`, `[GND]` ; les parenthèses de type de broche ERC ne sont pas confondues avec des réseaux), et les entrées d'erreur portent le premier `refDes`. Le DRC analyse aussi les empreintes/pads (y compris `uuid`) du `.kicad_pcb` et mappe chaque élément vers `ref` / `pin` / `net` : la correspondance exacte d'UUID de pad est prioritaire ; si le fichier n'a pas d'UUID, repli sur la position à 0,05 mm + le réseau ; `details.pcbMapping` renvoie `pads` / `padsWithUuid` / `footprintsWithUuid`. Les UUID d'élément ERC correspondent aux UUID de broche du `.kicad_sch`, ce qui permet au canevas de converger vers une broche précise. Le chemin du rapport est par défaut le répertoire du projet et peut être défini avec `outputPath`.

## Export BOM / netlist

`thor_export_bom` appelle `kicad-cli sch export bom` ; les champs par défaut sont `Reference,Value,Footprint,QUANTITY` (libellés `Refs,Value,Footprint,Qty`), `excludeDnp` est pris en charge, et le CSV est analysé en `rows` avec `csv.DictReader` :

```json
{
  "passed": true,
  "tool": "thor_export_bom",
  "library_version": "hermod-thor-export-bom@0.1.0",
  "evidence": [{ "kind": "bom", "detail": "/tmp/bom.csv (81 bytes)" }],
  "errors": [],
  "details": {
    "rowCount": 1,
    "rows": [{ "Refs": "R1", "Value": "10k", "Footprint": "Resistor_SMD:R_0603_1608Metric", "Qty": "1" }],
    "columns": ["Refs", "Value", "Footprint", "Qty"],
    "resolvedOutputPath": "/tmp/bom.csv"
  }
}
```

`thor_export_netlist` prend en charge `kicadsexpr` / `kicadxml` / `cadstar` / `orcadpcb2` / `spice` / `spicemodel` / `pads` / `allegro`, et renvoie `format`, `lineCount` et `bytes`. Les deux outils renvoient un `KICAD_MISSING` structuré en l'absence de KiCad, `INPUT_NOT_FOUND` si l'entrée manque, et `BOM_EXPORT_FAILED` / `NETLIST_EXPORT_FAILED` en cas d'échec d'export, sans planter. La BOM exportée peut être transmise directement à `thor_lint_bom` pour valider les références/MPN/quantités.

`thor_export_schematic` appelle d'abord `kicad-cli sch export svg --exclude-drawing-sheet --no-background-color` (la sortie est un répertoire, nom de fichier `<stem>.svg`), puis exporte et analyse le netlist avec `kicad-cli sch export netlist --format kicadsexpr`, en renvoyant `svgPath` / `svgBytes` / `pages`, `components`, `nets` (`code` / `name` / `class` / `nodes[{ref,pin,pintype}]`) ainsi que `componentCount` / `netCount` / `truncated`. La sortie va par défaut dans un répertoire temporaire déterministe `<tmp>/hermod-schematic/<stem>-<pathHash>`.

Le script analyse aussi la connectivité géométrique du `.kicad_sch` source : il lit les décalages de broches `lib_symbols`, les `at`/`mirror` des instances de symbole, les fils, jonctions et étiquettes, regroupe segments/broches/étiquettes par connectivité de coordonnées (union-find), puis les apparie aux ensembles de nœuds du netlist, en renvoyant `wires[{code,name,x1,y1,x2,y2}]`, `pins[{ref,pin,x,y,netCode,netName}]`, `wireCount` et `geometryTruncated` (fils/broches tronqués à 2000 entrées chacun). Les coordonnées correspondent aux tracés de fils du SVG KiCad (mm), ce qui permet au canevas d'étendre la mise en évidence des réseaux aux fils ; le SVG KiCad lui-même ne porte pas d'identifiant de réseau, la correspondance `<desc>` des références reste donc une mise en évidence au niveau composant. Les préfixes des étiquettes locales de la feuille racine (`/GND` → `GND`) sont normalisés dans les noms de réseaux et de broches rapportés, afin que les réseaux du schéma correspondent aux étiquettes et aux contrats de broches du micrologiciel. Codes d'erreur : `KICAD_MISSING`, `INPUT_NOT_FOUND`, `INVALID_INPUT`, `SCHEMATIC_EXPORT_FAILED`, `NETLIST_EXPORT_FAILED`, `NETLIST_PARSE_FAILED`, `SCHEMATIC_PARSE_FAILED`.

## Synthèse de schéma (M25-B)

`thor_generate_schematic` reçoit la spécification de conception de Heimdall et écrit un `.kicad_sch` complet sans modèle externe. Il traduit le vocabulaire bêta pris en charge — entrée d'alimentation, LDO 3,3 V facultatif, un MCU, capteurs/écran I2C, deux résistances de tirage, condensateurs de découplage et un drapeau d'alimentation de masse — en symboles intégrés, fils et étiquettes de réseau nommées. Les UUID dérivent d'un espace de noms fixe et du nom de l'exigence : la même spécification produit donc une sortie identique octet par octet.

Le fichier généré intègre ses symboles et s'ouvre sans bibliothèque de projet. Avec `validate:true` (par défaut), Thor exécute immédiatement `kicad-cli sch erc --format json --severity-all` ; toute violation de niveau error renvoie `passed:false` avec des entrées `ERC_ERROR`, les avertissements restant des preuves. `KICAD_MISSING` est renvoyé si la validation est demandée sans KiCad. `details` contient `schematicPath`, `bytes`, `components`, `connections`, `erc{passed,errors,warnings,reportPath}` et `notes`. Il s'agit d'un échafaudage déterministe, pas d'un circuit conforme aux fiches techniques : les MPN concrets, le brochage et la disposition PCB viennent toujours de la sélection et des artefacts suivants. Vérification en état installé : le profil DSH a généré un schéma de 20 490 B pour une exigence environnementale ; `kicad-cli sch erc` réel a renvoyé 0 erreur / 8 avertissements de bibliothèque, et `kicad-cli sch export netlist` + `canvas.schematic` ont exposé 7 composants / 5 réseaux / 23 fils.

## Synthèse de PCB (M25-C)

`thor_generate_board` compile la même spécification en `.kicad_pcb` bicouche déterministe. Les composants sont alignés ; chaque broche est une pastille traversante reliée par une courte piste verticale F.Cu à un bus horizontal B.Cu propre à son réseau, des vias relient chaque piste à son bus, et un rectangle Edge.Cuts ferme la carte. Les UUID dérivent du même espace de noms fixe : la même spécification produit une carte identique octet par octet. Avec `validate:true`, Thor exécute `kicad-cli pcb drc --format json --severity-all` ; toute violation de niveau error ou tout élément non connecté échoue avec `DRC_ERROR` / `DRC_UNCONNECTED`, les avertissements restent des preuves, et KiCad absent renvoie `KICAD_MISSING`. `details` contient `boardPath`, `bytes`, `widthMm` / `heightMm`, `componentCount`, `netCount`, `trackCount`, `viaCount`, `components`, `nets` et `drc{passed,errors,warnings,unconnected,reportPath}`. Le placement et le routage sont un échafaudage déterministe, pas une disposition de production : l’optimisation de surface, d’impédance et thermique reste à faire. Vérification en état installé : 7 composants / 5 réseaux / 27 pistes / 22 vias sur une carte de 230,54 × 72,16 mm ; `kicad-cli pcb drc` réel a renvoyé 0 erreur / 0 non connecté / 7 avertissements de bibliothèque de empreintes. La carte générée passe aussi les outils aval existants : `thor_export_step` a produit un STEP de 42 672 B et `thor_export_pcb` un SVG PCB de 73 067 B.

## Placement tenant compte de l’enveloppe (M25-E)

`thor_generate_board` lit désormais `spec.mechanical.envelope`. Sans enveloppe, il conserve le placement sur une ligne. Avec une enveloppe, il place les composants sur une grille déterministe, choisit le nombre de colonnes tenant et de plus petite surface, conserve 4 mm de dégagement au boîtier et 8 mm de marge de carte, centre la carte sur l’origine et route chaque réseau sur son propre bus B.Cu. `details` ajoute `placement` (`row` / `grid`), `columns`, `rows`, `fitsEnvelope` et l’`envelope` analysée ; si aucune grille ne tient, il renvoie `BOARD_ENVELOPE_TOO_SMALL` avec `requiredWidthMm` / `requiredDepthMm` et n’écrit aucune carte. Vérification en état installé : une enveloppe de 120 × 80 × 30 mm a produit une grille 4 × 2 sur une carte de 70,32 × 58,16 mm, le DRC réel a rapporté 0 erreur / 0 non connecté, la boîte englobante STEP était de 70,32 × 58,16 × 1,52 mm, et la contenance Magni a réussi face à l’enveloppe de l’exigence. Les métadonnées de carte rapportent aussi le placement des connecteurs : `details.connectors` liste chaque connecteur d’échafaudage (`id`, `reference`, `kind`, `edge`, `positionMm`, `widthMm`, `depthMm`, `heightMm`, `centerMm`), `details.bounds` donne le contour final dans les coordonnées carte/STEP et une ligne de preuve `connectors` nomme le bord ; la génération de boîtier Magni consomme ces descripteurs pour les ouvertures de paroi.

## Placement et routage conscients de la connectivité (M32)

Le modèle de circuit inclut désormais des condensateurs de découplage : `C1` (100 nF sur le rail logique) et, lorsqu’un régulateur est présent, `C2` (1 uF sur le rail d’entrée), tous deux avec un symbole `hermod:C` intégré et une connexion à `GND`. Le placement en grille avec enveloppe n’est plus dans l’ordre des indices : `place_parts` calcule des poids de connexion par paires à partir du netlist en réduisant les réseaux à fort fanout (`1 / (fanout - 1)`), ancre le connecteur dans la première cellule, puis affecte chaque composant suivant à la cellule libre minimisant la distance de Manhattan pondérée ; `C1` est épinglé près du MCU et `C2` près du régulateur/de l’entrée. Les voies de bus sont ordonnées par nombre de pastilles décroissant (égalité : ordre du netlist) pour raccourcir les montées F.Cu des réseaux à fort fanout. `details` ajoute `partPlacements`, `laneOrder` et `routingMetrics{hpwlMm,riserLengthMm,busLengthMm,totalTrackLengthMm}` ainsi qu’une ligne de preuve `layout`. Vérification en état installé : une exigence de 120 × 80 × 30 mm a généré une grille 4 × 2 sur une carte de 67,84 × 58,16 mm avec 8 composants / 5 réseaux / 27 pistes / 22 vias, `J1` sur le bord avant à -24,65, `C1` adjacent à `U2` et `C2` adjacent à `U1`, HPWL 220,16 mm et 597,06 mm de longueur totale de pistes (la disposition sur une ligne rapporte 1333,28 mm), DRC réel 0 erreur / 0 non connecté / 8 avertissements de bibliothèque ; le STEP (42 367 B), le boîtier de 60 755 B avec l’ouverture J1 et la porte mécanique (`Proposed`, révision 8) passent toujours.

## Dessins de couches PCB

`thor_export_pcb` utilise la commande vérifiée `kicad-cli pcb export svg --mode-single --layers <layers> --output <out.svg> <board.kicad_pcb>` pour générer un dessin PCB d'une page ; `layers` peut remplacer les quatre couches par défaut. Renvoie `details.svgPath` / `bytes` / `layers` / `layerCount` / `resolvedOutputPath` ; codes d'erreur `KICAD_MISSING`, `PCB_NOT_FOUND`, `PCB_EXPORT_FAILED`, `INVALID_INPUT`, avec une limite SVG de 16 Mo.

## Paquet de fabrication (M19-C)

`thor_export_manufacturing` exécute successivement `kicad-cli pcb export gerbers` (par défaut `F.Cu,B.Cu,F.Silkscreen,F.Mask,Edge.Cuts`), `pcb export drill` (Excellon) et `pcb export pos --format csv --units mm`, en écrivant dans le répertoire de sortie par défaut `<board>-manufacturing/{gerber,drill}` et `position.csv`. Renvoie :

```json
{
  "passed": true,
  "tool": "thor_export_manufacturing",
  "library_version": "hermod-thor-export-manufacturing@0.1.0",
  "details": {
    "gerber": { "directory": "…/gerber", "files": [{ "name": "…", "path": "…", "bytes": 582 }], "fileCount": 4, "bytes": 2991, "edgeCuts": true },
    "drill": { "directory": "…/drill", "files": [{ "name": "board.drl", "path": "…", "bytes": 262 }], "fileCount": 1, "bytes": 262 },
    "position": { "path": "…/position.csv", "bytes": 100, "rowCount": 1, "sideCounts": { "top": 1, "bottom": 0 } },
    "totalBytes": 3353
  }
}
```

Codes d'erreur `KICAD_MISSING`, `PCB_NOT_FOUND`, `GERBER_EXPORT_FAILED`, `DRILL_EXPORT_FAILED`, `POSITION_EXPORT_FAILED`, `INVALID_INPUT` ; si Edge.Cuts manque, qu'il n'y a pas de fichier de perçage, aucune ligne de coordonnées, ou que le paquet dépasse 64 Mo, l'outil renvoie `MANUFACTURING_EMPTY`. Tous les chemins proviennent de la sortie réelle des processus enfants, aucun fichier n'est fabriqué ; le script ne lit/écrit que le répertoire de sortie spécifié et n'effectue aucun envoi vers une usine de circuits.

## Pré-vérification DFM (M19-D)

`thor_check_dfm` analyse les Edge.Cuts du `.kicad_pcb` (`gr_line`/`gr_arc`/`gr_rect`/`gr_circle`/`gr_poly`), fusionne les extrémités avec une tolérance de 0,02 mm pour déterminer la fermeture, et calcule les dimensions de la boîte englobante. Entrées facultatives :

- `panel{widthMm,heightMm,gapMm,edgeRailMm,minEdgeRailMm,minPanels}` : calcule colonnes/lignes/nombre de pièces et taux d'utilisation selon les rails de process et l'espacement ; un rail inférieur au minimum déclenche `EDGE_RAIL_TOO_SMALL`, un panneau qui ne rentre pas `PANEL_FIT_FAILED`, un nombre de pièces insuffisant `PANEL_TOO_FEW`, et un taux d'utilisation inférieur à 50 % n'est qu'un warning.
- `impedance{stackup{dielectricHeightMm,traceThicknessMm,dielectricConstant},rules[{name?,net?,traceWidthMm,targetOhm,toleranceOhm?}]}` : calcule avec la formule microstrip IPC-2141 `87/√(εr+1.41)·ln(5.98h/(0.8w+t))` ; un stackup manquant déclenche `STACKUP_MISSING`, un dépassement de tolérance `IMPEDANCE_OUT_OF_TOLERANCE`.

Toutes les vérifications ne lisent que des fichiers locaux et calculent de façon déterministe, sans réseau ni envoi vers une usine de circuits. Sans spécification de panélisation/impédance, la vérification correspondante est marquée `checked:false`, sans deviner.

## Analyse DC d'alimentation (M21-D)

`thor_dc_analysis` effectue une analyse DC localisée pour chaque rail d'alimentation : la tension source, après chute dans les éléments série (RdsOn du load switch, résistance de contact du connecteur, DCR du faisceau/ferrite), alimente les charges parallèles.

- Entrée `rails[{id,label?,sourceVoltage,maxCurrent?,elements[{id,kind?,resistanceOhm}],loads[{id,cardId?,currentA,voltageMin?,voltageMax?}]}]`, unités V/A/Ω.
- Calcule le courant total, la résistance série, la chute de tension et la tension de charge ; vérifie `voltageMin`/`voltageMax` par charge et donne la marge.
- Codes d'erreur : `RAIL_OVERCURRENT`, `LOAD_UNDERVOLTAGE`, `LOAD_OVERVOLTAGE`, `RAIL_COLLAPSE`, `INVALID_POWER_DC`.
- Confiance `high` (budget résistif statique) ; ne couvre pas les transitoires de charge, les boucles AC ni une simulation niveau SPICE, et la sortie indique explicitement ces limites.
- Heimdall l'appelle à l'étape `cross_domain` selon le champ `powerDc` du contrat ; lorsque ce champ est fourni, un échec bloque l'étape et génère un point de risque `Critical`, tandis que son absence ignore la vérification.

## Contrat de service

Le plugin expose les capacités de l'exécuteur via `ctx.provide('hermodElectrical', new ThorService(runner, onResult))`, pour l'appel par `stageEvidence` de Heimdall :

```ts
interface ThorService {
  checkEnvironment(signal): Promise<ThorResult>
  lintBom({ components }, signal): Promise<ThorResult>
  exportStep({ projectPath, outputPath?, kicadCliPath? }, signal): Promise<ThorResult>
  runErc({ projectPath, outputPath?, kicadCliPath? }, signal): Promise<ThorResult>
  runDrc({ projectPath, outputPath?, kicadCliPath? }, signal): Promise<ThorResult>
  exportBom({ projectPath, outputPath?, fields?, labels?, excludeDnp?, kicadCliPath? }, signal): Promise<ThorResult>
  exportNetlist({ projectPath, outputPath?, format?, kicadCliPath? }, signal): Promise<ThorResult>
  exportSchematic({ projectPath, outputDir?, kicadCliPath? }, signal): Promise<ThorResult>
  exportPcb({ projectPath, outputPath?, layers?, kicadCliPath? }, signal): Promise<ThorResult>
}
```

Les outils du modèle et le service partagent la même implémentation ; les vérifications déclenchées par une porte de validation publient donc aussi `hermod/executor-result`, et les traces Kvasir ne manquent jamais.

## Contrat de preuve unifié

Chaque script doit produire un objet JSON :

```json
{
  "schema_version": "thor.evidence.v1",
  "passed": false,
  "tool": "thor_lint_bom",
  "library_version": "hermod-thor-bom-lint@0.1.0",
  "evidence": [{ "kind": "ruleset", "detail": "..." }],
  "errors": [{ "code": "MISSING_MPN", "message": "R1 is missing mpn.", "refDes": "R1" }],
  "details": { "normalized": [], "total_quantity": 0 }
}
```

Le `parseThorResult` côté Node valide les types de `passed` / `tool` / `library_version` / `evidence` / `errors` / `details` ; si la sortie du script viole le contrat, l'outil échoue directement et ne transmet jamais de données sales à Heimdall.

## Reflux d'événements

Après chaque exécution d'outil, publie `hermod/executor-result` :

```ts
{
  at, executor: 'thor', tool, passed,
  library_version, errors, evidence, details
}
```

Kvasir écoute cet événement et compresse les échecs en traces de niveau B « symptôme → cause racine → contre-mesure ».

## Gestion des processus enfants

Contraintes strictes de `PythonRunner` :

- **Cycle de vie** : `ctx.effect(() => () => runner.dispose())` dans `apply` ; tous les processus enfants survivants sont tués au déchargement du plugin.
- **Annulation** : écoute `exec.signal`, envoie `SIGKILL` au processus enfant à l'annulation, et l'outil se termine par `AbortError`.
- **Délai** : `timeoutMs` déclenche un kill forcé et renvoie une preuve structurée `TIMEOUT`.
- **Limite de sortie** : `maxOutputBytes` évite de saturer la mémoire ; un dépassement renvoie `OUTPUT_TOO_LARGE`.
- **Isolation** : démarrage avec `python` (Windows) ou `python3` (macOS/Linux) et `-I`, en ignorant le site utilisateur et les chemins d'environnement ; liste blanche de noms de script `^[a-z0-9_]+\.py$`, et vérification que le chemin résolu ne s'échappe pas de `scriptsDir`.
- **E/S** : entrée via stdin, stdout n'accepte qu'un seul objet JSON ; les diagnostics vont sur stderr.

Les échecs de la couche transport (échec de spawn, délai, non-JSON, sortie vide) sont également convertis en preuve unifiée (`library_version: "unknown"`, `errors[0].code` valant `SPAWN_ERROR` / `TIMEOUT` / `NON_JSON_OUTPUT`, etc.) ; aucune exception brute n'est lancée au LLM.

## Configuration

| Champ | Valeur par défaut | Description |
|---|---|---|
| `pythonPath` | Windows `python` ; macOS/Linux `python3` | Interpréteur Python ; `HERMOD_PYTHON` peut remplacer la valeur par défaut |
| `scriptsDir` | `scripts/` du paquet | Répertoire des scripts Python |
| `timeoutMs` | `30000` | Délai maximal strict par script |
| `maxOutputBytes` | `1048576` | Limite de capture de stdout |

## Chaîne d'outils multiplateforme

L'ordre de recherche de `kicad-cli` est fixe : paramètre explicite → `KICAD_CLI_PATH` → `PATH` → répertoire d'installation de la plateforme. Les répertoires de plateforme sont maintenus de façon centralisée par `scripts/toolchain.py` (partagé par tous les scripts, plus de valeurs codées en dur dans chacun) :

- **macOS** : `/Applications/KiCad/KiCad.app/Contents/{MacOS,Helpers}/kicad-cli`, `/opt/homebrew/bin`, `/usr/local/bin`.
- **Linux** : `/usr/bin`, `/usr/local/bin`, `/snap/bin`, `/opt/homebrew/bin`.
- **Windows** : `%ProgramFiles%\KiCad\{10.0,9.0,8.0,7.0}\bin\kicad-cli.exe`, `%ProgramFiles%\KiCad\bin`, chemins équivalents sous `%ProgramFiles(x86)%` et `%LOCALAPPDATA%\Programs`.

Les scripts sont toujours démarrés avec `-I`, donc `toolchain.py` est importé explicitement via `sys.path.insert(0, <scripts dir>)` ; sans KiCad, l'outil renvoie un `KICAD_MISSING` structuré sans deviner de commande.

## Développement

```sh
cd dsh-hermod-thor
pnpm install
pnpm typecheck
pnpm test
pnpm build
```

Les tests démarrent réellement des processus enfants Python et couvrent : l'aller-retour JSON normal, le script manquant, l'évasion de chemin, l'interpréteur manquant, la sortie non JSON, le délai, l'annulation, le succès/échec de la BOM, la chaîne d'outils STEP manquante, ainsi que l'événement `hermod/executor-result` ; lorsque Python est disponible, `toolchain.spec.ts` vérifie aussi la liste des candidats de plateforme (déduplication comprise). Lorsque `kicad-cli` est détecté, des fixtures exécutent en plus un export STEP réel, l'ERC (0 violation), le DRC (0 erreur / preuves d'avertissement), une fixture d'erreur DRC (court-circuit → `DRC_ERROR`, repli positionnel mappant `ref`/`pin`/`net`), une fixture DRC avec UUID de pads (mapping par UUID, `padsWithUuid=2`), ainsi que la BOM (1 ligne, `R1`/`Qty=1`), le netlist `kicadsexpr`, l'export du paquet de fabrication (4 Gerber / 1 perçage / 1 ligne de coordonnées) et la pré-vérification DFM (contour de carte fermé 20×20 mm, panélisation 4×4=16 pièces, règle microstrip 53,52 Ω) ; tout est ignoré automatiquement sans KiCad. L'analyse DC (`thor_dc_analysis`) couvre le succès, la surintensité et l'entrée invalide, sans nécessiter KiCad. Les tests de génération de schéma couvrent la sortie déterministe, la variante sans I2C, les spécifications invalides et un ERC KiCad réel sans erreur. Les tests de génération de PCB couvrent la sortie identique octet par octet, les comptes composants/réseaux/pistes/vias, le placement en grille selon l’enveloppe, le rejet d’une enveloppe trop petite et des DRC KiCad réels sans erreur ni élément non connecté. Linux (Ubuntu 24.04 + KiCad 10.0.8) a été entièrement régressé 42/42.

## Montage local dans DSH

```yaml
- insert:
    - id: hermod-thor
      name: '/absolute/path/to/dsh-hermod-thor/lib/index.js'
      config:
        pythonPath: python3
```

```sh
npx @deepseek-ai/dsh@0.2.2-rc.5 --patch /tmp/hermod.cordis.yml --profile web --no-open
```

## Suite

- Ajouter la détection des répertoires de modèles 3D à l'export STEP, pour couvrir l'assemblage complet de la carte avec les modèles de composants ;
- Ajouter une régression de bout en bout dans un vrai DSH pour l'export BOM et netlist (actuellement vérifié manuellement une fois dans un vrai DSH) ;
- Le STEP peut déjà être transmis au `magni_geometry_check` de Magni pour les vérifications géométriques/interférences BRep.
