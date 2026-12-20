<p align="center"><img src="https://raw.githubusercontent.com/Hermod-Engine/.github/main/docs/portal/assets/hermod.jpeg" alt="Hermod logo" width="96" height="96"></p>

# dsh-hermod-thor — exécuteur électronique Hermod

[English](README.md) · [中文](README.zh.md) · [Français](README.fr.md) · [Portail documentaire](https://hermod-engine.github.io/.github/)

> Préversion : `dsh-hermod@0.2.0` est publié sur npm au sein du bundle Hermod.

Thor transforme votre spécification produit en vrais fichiers de conception électronique et les contrôle avec KiCad. Chaque résultat est une preuve structurée avec version d'outil, chemins, avertissements et codes d'erreur — rien n'est déclaré réussi sans l'accord réel de KiCad.

## Ce qu'il fait pour vous

- **Générer un schéma depuis une spécification.** Construit un schéma KiCad avec entrée d'alimentation (ou un connecteur USB Type-C lorsqu'une interface de données USB est demandée, avec D-/D+ reliées au MCU), régulateur 3,3 V optionnel et condensateurs de découplage, MCU, capteurs/écran I²C, pull-ups et masse, puis lance ERC réel avant de réussir.
- **Générer un PCB respectueux de l'enveloppe.** Place les composants sur une grille déterministe adaptée à l'enveloppe (connecteur ancré, découplage près des cibles, nets à fort fanout pondérés), route une carte double face avec vias et lance DRC réel. Résultat : placement, ordre des voies de bus et métriques (HPWL, longueurs de pistes).
- **Exporter tout ce dont l'aval a besoin** : SVG de schéma avec géométrie fils/broches pour le surlignage, SVG de carte, export CSV de nomenclature, netlist en huit formats, STEP pour les contrôles mécaniques et paquet de fabrication (Gerber, perçage Excellon, position CSV).
- **Contrôler l'essentiel** : ERC et DRC réels avec références/nets normalisés ; lint de nomenclature (MPN manquant, doublons, cycle de vie) ; analyse d'alimentation continue (chute sur rail, fenêtres de tension, budget de courant) ; précontrôles DFM (fermeture du contour, panélisation, règle de bord, impédance microstrip IPC-2141) ; diagnostic d'environnement.
- **Ne jamais prétendre** : si KiCad manque ou si un export échoue, Thor renvoie un code structuré comme `KICAD_MISSING`, `ERC_ERROR`, `DRC_ERROR`, `BOARD_ENVELOPE_TOO_SMALL` ou `IMPEDANCE_OUT_OF_TOLERANCE`.

## Architecture en un coup d'œil

[![Pipeline électronique Thor](https://raw.githubusercontent.com/Hermod-Engine/dsh-hermod-thor/main/docs/diagrams/electrical-pipeline.fr.svg)](https://raw.githubusercontent.com/Hermod-Engine/dsh-hermod-thor/main/docs/diagrams/electrical-pipeline.fr.svg)

*De la spécification au schéma, à la carte, au STEP et aux preuves de fabrication via des scripts Python et `kicad-cli`.*

## L'utiliser depuis le canevas

Aucun appel manuel nécessaire. Dans le canevas Hermod :

- L'onglet de conception produit utilise Thor pour générer schéma et PCB et affiche composants/nets, avertissements, métriques de placement et position des connecteurs.
- Le point de contrôle électronique lance ERC et DRC et relie les violations aux broches du schéma et aux pastilles du PCB.
- L'onglet fabrication utilise Thor pour les fichiers Gerber/perçage/position et les résultats DFM.

## Outils

| Outil | Résultat |
| --- | --- |
| `thor_check_environment` | Disponibilité/version KiCad, environnement Python |
| `thor_generate_schematic` | `.kicad_sch` généré, compteurs composants/nets, ERC réel |
| `thor_generate_board` | `.kicad_pcb` généré, placement, métriques de routage, connecteurs, DRC réel |
| `thor_export_schematic` | SVG intégrable plus composants, nets, broches et fils analysés |
| `thor_export_pcb` | Dessin SVG du PCB pour aperçu |
| `thor_run_erc` / `thor_run_drc` | Violations normalisées avec références et nets |
| `thor_export_bom` | Lignes de nomenclature depuis l'export CSV KiCad |
| `thor_export_netlist` | Netlist en huit formats avec nombre de lignes et octets |
| `thor_export_step` | Modèle STEP de carte avec chemin absolu et taille |
| `thor_export_manufacturing` | Fichiers Gerber, perçage et position avec tailles |
| `thor_check_dfm` | Fermeture du contour, panélisation, contrôle d'impédance |
| `thor_dc_analysis` | Chute de rail, fenêtres de tension des charges, budget de courant |
| `thor_lint_bom` | MPN manquant, doublons, cycle de vie et contraintes |

## Configuration

| Champ | Défaut | Description |
| --- | --- | --- |
| `pythonPath` | Windows `python` ; macOS/Linux `python3` | Interpréteur Python ; `HERMOD_PYTHON` prioritaire |
| `scriptsDir` | `scripts/` du paquet | Répertoire des scripts Python |
| `timeoutMs` | `30000` | Délai maximal par script |
| `maxOutputBytes` | `1048576` | Limite de capture stdout |

Recherche de KiCad : paramètre explicite → `KICAD_CLI_PATH` → `PATH` → répertoires d'installation de la plateforme (bundle macOS, Linux `/usr/bin` / `/snap/bin`, Windows `Program Files\KiCad\<version>\bin`).

## Limites

- Le générateur de départ couvre un vocabulaire ciblé (entrée d'alimentation ou USB Type-C, régulateur 3,3 V optionnel, un MCU, capteur/écran I²C, découplage, pull-ups, masse). Les demandes non prises en charge sont signalées comme lacunes avant génération.
- Le placement est un échafaudage en grille déterministe avec routage double face, pas un routeur automatique complet.
- Les connecteurs utilisent des enveloppes nominales pour calculer les ouvertures du boîtier.
- L'analyse continue couvre la chute série en régime établi et le budget de courant ; elle ne remplace pas une simulation transitoire, AC ou SPICE.

## Développement

```sh
cd dsh-hermod-thor
pnpm install
pnpm typecheck
pnpm test
pnpm build
```

Voir [État et limites](https://github.com/Hermod-Engine/.github/blob/main/docs/status.fr.md) et le [portail documentaire](https://hermod-engine.github.io/.github/).
