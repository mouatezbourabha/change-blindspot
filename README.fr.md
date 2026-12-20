# Change Blindspot

Savoir ce qu'un changement de code va toucher, **avant** de le faire.

Change Blindspot lit un projet Python, TypeScript ou JavaScript sur ton ordinateur. Des vérificateurs de types
(Pyright et le compilateur TypeScript) établissent qui utilise quoi. L'outil en déduit ce qu'un changement casse,
ce qu'il touche et quels tests relancer. Il n'exécute jamais ton code, ne modifie aucun fichier, et dit
clairement ce qu'il ne sait pas.

![Simulation en Python](docs/images/python-fr.png)

## Installer

Il faut [uv](https://docs.astral.sh/uv/), Git et Node.js 22.13 ou plus récent.

```
uv sync
npm ci --ignore-scripts --prefix src/change_blindspot/parser/extractor
npm ci --ignore-scripts --prefix src/change_blindspot/parser/pyright
npm ci --ignore-scripts --prefix dashboard
npm run build --prefix dashboard
uv run python -m change_blindspot doctor
```

## Le tableau de bord

```
uv run python -m change_blindspot dashboard CHEMIN_DU_PROJET
```

**Première fois ?** Clique sur **Guide** dans le menu : il explique l'outil et lance un exemple tout prêt.
Le tableau de bord s'ouvre dans le navigateur, en français si ton navigateur l'est. La langue se change dans les réglages.

## Le terminal

```
uv run python -m change_blindspot simulate CHEMIN ma_fonction --delete
uv run python -m change_blindspot simulate CHEMIN ma_fonction --rename nouveau_nom
uv run python -m change_blindspot simulate CHEMIN ma_fonction --signature "(a: int, b: int) -> int"
uv run python -m change_blindspot impact CHEMIN
uv run python -m change_blindspot deps CHEMIN ma_fonction
```

`simulate` dit ce qui casserait. `impact` part de tes changements non committés. `deps` dit qui utilise une
fonction. Ajoute `--lang en` avant la commande pour l'anglais, et `--help` après pour les options.

## En cas de problème

| Message | Quoi faire |
|---|---|
| Dépôt introuvable | Vérifie le chemin. Mets-le entre guillemets s'il contient des espaces |
| Ce n'est pas un dépôt Git | `impact` a besoin de Git. `simulate` et `deps` marchent sans |
| ... correspond à 2 symboles | Donne un nom plus complet, comme `Classe.methode` ou `fichier.py#fonction` |
| Pyright n'est pas installé | Lance la commande indiquée dans le message |
| Erreur inattendue | C'est un bug de l'outil. Les détails sont dans `.change-blindspot/crash.log`, dans ton dossier utilisateur |

## Limites en Python

Sans annotations de types, l'outil sait moins souvent sur quel objet une méthode est appelée. Ces appels sont
listés comme inconnus, jamais devinés. Le code chargé à l'exécution (`importlib`, `getattr`) est invisible.

La documentation complète est en anglais : [README](README.md), [méthode](docs/methodology.md),
[sécurité](docs/security.md), [limites](docs/limitations.md).
