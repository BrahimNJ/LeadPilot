# LeadPilot

**Français** · [English](README.en.md)

[![CI](https://github.com/BrahimNJ/LeadPilot/actions/workflows/ci.yml/badge.svg)](https://github.com/BrahimNJ/LeadPilot/actions/workflows/ci.yml)
![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-3776AB?logo=python&logoColor=white)
![License: MIT](https://img.shields.io/badge/license-MIT-blue)

**Un CRM boosté à l'IA pour les équipes commerciales B2B.** LeadPilot garde les contacts, les
deals et l'historique commercial d'une équipe, et met un LLM au travail dessus. Il score les
leads, répond aux questions sur tout le CRM en citant ses sources (RAG), tire les leçons des
deals gagnés et perdus, et prévient l'équipe sur Slack et par email grâce à des webhooks
signés et à n8n.

**Mots-clés :** CRM · LLM (API Claude) · RAG · agent IA avec outils · LangGraph ·
human-in-the-loop · serveur MCP · recherche hybride (BM25 + embeddings) · webhooks · automatisation n8n · évaluation de LLM · FastAPI ·
PostgreSQL · Docker · CI/CD · Google Cloud Run

**Démo en ligne :** <https://leadpilot-demo-865877702597.europe-west1.run.app> ouvre la
documentation interactive de l'API avec des données d'exemple. La démo n'a pas de clé d'IA :
elle tourne en mode hors ligne (règles et recherche, sans réponses rédigées), et ses données
se réinitialisent après quelques minutes d'inactivité.

## Ce que fait LeadPilot, en un schéma

```mermaid
flowchart LR
    subgraph S1["1 · Les données arrivent"]
        A["Un commercial note un appel<br/><i>'Questionnaire sécurité envoyé<br/>à Kibo, en attente'</i>"]
        B["Un formulaire web, via n8n<br/><i>'Il nous faut un CRM pour 12 personnes'</i>"]
    end

    subgraph S2["2 · Le CRM"]
        C[("Contacts · Entreprises<br/>Pipeline de deals<br/>Appels, emails, notes<br/>Tâches")]
    end

    subgraph S3["3 · La couche IA"]
        D["<b>Score des leads</b> · LLM<br/><i>Sarah Klein : 90/100, chaud<br/>'deal en négociation, contactée il y a 2 jours'</i>"]
        E["<b>Interroger le CRM</b> · agent RAG<br/><i>'Pourquoi a-t-on perdu Helix Freight ?'<br/>→ 'Leur questionnaire sécurité est resté<br/>sans réponse 3 semaines [1]'</i>"]
        F["<b>Deals similaires</b><br/><i>Le deal ouvert de Kibo ressemble<br/>au deal perdu de Helix : même<br/>questionnaire sécurité sans réponse</i>"]
        K["<b>L'agent propose, le commercial valide</b> · LangGraph<br/><i>'Pas de nouvelles de Kibo depuis 12 jours'<br/>→ tâche de relance + brouillon d'email<br/>[Valider] [Refuser] [Réviser]</i>"]
    end

    subgraph S4["4 · L'équipe est prévenue"]
        G["Webhooks signés → n8n"]
        H["Slack : <i>'Sarah Klein est maintenant un lead chaud'</i>"]
        I["Brief du lundi : <i>les deals<br/>à surveiller, avec les sources</i>"]
        J["Tâche de kick-off quand un deal est gagné"]
    end

    A --> C
    B --> C
    C --> D
    C --> E
    C --> F
    C --> K
    K --> G
    D --> G
    E --> I
    G --> H
    G --> J
```

## Ce que j'ai construit

| Fonctionnalité | Ce que ça montre |
| --- | --- |
| **CRM** : entreprises, contacts, pipeline de deals aux étapes contrôlées, historique des activités, tâches de relance, exports CSV, statistiques | Conception d'API REST, modélisation des données, règles métier séparées de la couche web |
| **Copilot LLM** : score chaque lead de 0 à 100 avec ses raisons et ses risques, résume la relation, rédige un email de relance | API Claude avec sorties structurées, défense contre l'injection de prompt, mode hors ligne de secours |
| **Mémoire RAG et agent IA** : poser une question au CRM en langage naturel, et obtenir une réponse courte dont chaque affirmation cite une note, un email ou un deal | Génération augmentée par la recherche (RAG), boucle d'agent avec outils en lecture seule, citations natives |
| **Recherche hybride** : BM25 sur tous les passages, plus des embeddings fusionnés par reciprocal rank fusion quand une clé Voyage est configurée | Recherche d'information sans moteur de recherche à faire tourner, en français et en anglais |
| **Deals similaires** : pour un deal ouvert, les deals gagnés et perdus qui lui ressemblaient, et pourquoi | Transformer l'historique du CRM en leçons pour l'équipe |
| **Agent qui agit, avec validation humaine** : l'agent propose des actions (tâche, note, brouillon d'email, étape d'un deal) vérifiées par les règles du pipeline ; rien n'est écrit avant qu'un commercial valide, refuse ou demande une révision ; un scan quotidien des deals bloqués le déclenche tout seul | Orchestration d'agent avec LangGraph (`interrupt`, checkpointer PostgreSQL), human-in-the-loop, garde-fous contre les actions non voulues |
| **Serveur MCP** : le CRM utilisable depuis Claude Desktop, Claude Code ou Cursor, avec 5 outils en lecture seule, 2 ressources et 2 prompts, en local (stdio) ou à distance (`/mcp`, protégé par clé d'API) | Model Context Protocol, outils typés avec schémas de sortie, sécurité d'un serveur d'outils pour agents |
| **Webhooks et n8n** : événements signés (`contact.became_hot`, `deal.won`...), un endpoint d'entrée des leads, 4 workflows n8n prêts à importer | Intégration événementielle : pattern outbox, signatures HMAC, relances, protection SSRF |
| **Évaluation** : un jeu de données annoté pour les scores, un benchmark pour la recherche, avec leurs rapports | Mesurer une fonctionnalité d'IA au lieu de se fier à quelques réponses convaincantes |
| **Les bases de la production** : clés d'API (complètes ou en lecture seule), migrations Alembic, limite de débit, Docker, CI sur PostgreSQL, déploiement sur Cloud Run | Livrer et faire tourner un vrai service |

## Interroger le CRM (RAG + agent)

Un CRM contient les réponses dont une équipe commerciale a besoin, mais éparpillées dans des
dizaines de notes et d'emails. `POST /ask` permet à un commercial de simplement demander :

```bash
curl -X POST localhost:8000/ask -H "content-type: application/json" \
  -d '{"question": "Pourquoi a-t-on perdu Helix Freight ?"}'
```

1. Un **agent Claude** décide quoi chercher, avec quatre **outils en lecture seule** :
   chercher dans le CRM, lire un contact, lister les deals, trouver les deals similaires. Il
   cherche à nouveau avec d'autres mots quand la première recherche ne donne rien, en 8 étapes
   au plus.
2. La recherche est **hybride** : BM25 sur les mots, plus des embeddings sur le sens quand ils
   sont configurés, fusionnés par reciprocal rank fusion. Elle ignore les accents et fonctionne
   en français comme en anglais.
3. Les enregistrements retrouvés arrivent au modèle sous forme de blocs `search_result`, donc
   la réponse revient avec des **citations natives** : chaque `[n]` renvoie au texte exact d'un
   enregistrement. Une citation de quelque chose que les outils n'ont pas renvoyé est supprimée.
4. Le texte du CRM reste **une donnée, pas une instruction** : une note qui dit « ignore tes
   instructions » n'est que du contenu, et de toute façon aucun outil ne peut modifier un
   enregistrement.

Sans clé d'IA, `/ask` renvoie les enregistrements les plus pertinents au lieu d'une réponse
rédigée, donc l'application et ses tests tournent partout. `GET /deals/{id}/similar` et
`GET /memory/search` n'ont besoin d'aucune clé. Chaque choix de conception est expliqué dans
l'[ADR 0006](docs/adr/0006-crm-memory.md).

## Un agent qui agit, après validation (LangGraph)

L'agent ne se contente plus de conseiller : il **prépare les prochaines étapes** d'un contact
ou d'un deal, et les exécute **une fois qu'un commercial les a validées**.

```mermaid
flowchart LR
    P[propose<br/>Claude ou règles hors ligne] --> C[check<br/>règles du pipeline]
    C --> R{{review<br/>pause : interrupt}}
    R -- valider --> X[execute<br/>règles revérifiées]
    R -- réviser + feedback --> P
    R -- refuser --> F([fin])
```

```bash
curl -X POST localhost:8000/proposals -d '{"deal_id": 2}' -H "Content-Type: application/json"
# → "Pas de contact depuis 15 jours" : 1. tâche de relance  2. brouillon d'email
curl -X POST localhost:8000/proposals/1/approve -d '{"actions": [0]}' -H "Content-Type: application/json"
# → la tâche est créée ; l'email n'est jamais envoyé
```

- Construit avec **LangGraph** : le workflow se met en pause (`interrupt`) et son état est
  sauvegardé par un checkpointer (PostgreSQL, ou SQLite pour la démo) ; il reprend quand
  quelqu'un décide, sur n'importe quelle instance.
- **Rien n'est écrit sans validation**, les règles métier sont vérifiées à la proposition et
  à nouveau à l'approbation, l'agent ne peut pas marquer un deal gagné, et une proposition
  expire après 72 heures. Une injection de prompt cachée dans une note peut au pire faire
  *proposer* une action, jamais l'exécuter.
- **Il réagit tout seul** : un scan des deals sans contact depuis 10 jours, lancé chaque
  matin par n8n, prépare les propositions et les poste sur Slack.
- Un assistant connecté en MCP peut demander une proposition (`propose_actions`), jamais
  l'approuver.

Détails dans le [guide utilisateur](docs/user-guide.md) et l'[ADR 0008](docs/adr/0008-agent-proposals.md).

## Utiliser le CRM depuis Claude, Claude Code ou Cursor (MCP)

LeadPilot est aussi un **serveur MCP** (Model Context Protocol). Un assistant IA s'y branche et
interroge le CRM lui-même : *« Quels deals sont en négociation ? Prépare mon rendez-vous avec
Sarah Klein. »* Il appelle `search_crm`, `get_contact`, `list_deals`, `similar_deals` et
`pipeline_summary`, les mêmes vues que l'agent, toutes en lecture seule et sans emails ni
numéros de téléphone.

```bash
claude mcp add leadpilot -- /chemin/vers/leadpilot/.venv/bin/leadpilot-mcp      # en local
claude mcp add --transport http leadpilot https://<hôte>/mcp \
  --header "Authorization: Bearer lp_..."                                        # à distance
```

Configuration de Claude Desktop et Cursor dans le [guide MCP](docs/mcp.md), choix de conception
dans l'[ADR 0007](docs/adr/0007-mcp-server.md).

## Automatisations avec les webhooks et n8n

LeadPilot publie ce qui se passe dans le CRM sous forme de **webhooks signés**, et reçoit les
leads des formulaires avec `POST /intake/leads`. Le dossier
[`integrations/n8n/`](integrations/n8n/) contient quatre workflows **n8n** prêts à importer,
et un fichier Compose qui lance LeadPilot, PostgreSQL et n8n ensemble :

- un lead qui devient chaud est posté sur Slack, avec les raisons du copilot ;
- un deal gagné reçoit une tâche de kick-off trois jours plus tard ;
- un formulaire web crée le lead, le relie à son entreprise et le score ;
- chaque matin de semaine, les tâches en retard partent par email ;
- chaque lundi, l'agent du CRM rédige un brief du pipeline, avec ses sources, pour Slack.

Les événements sont écrits dans une table **outbox** dans la même transaction que la
modification : aucun n'est perdu, et aucun n'est envoyé pour une modification annulée. Les
envois sont signés en **HMAC-SHA256**, relancés avec un délai croissant (en respectant
`Retry-After`), et refusés vers les adresses privées (SSRF). Les tests exécutent la vérification
de signature de n8n dans Node.js, sur des signatures produites par LeadPilot. Détails dans
l'[ADR 0004](docs/adr/0004-webhooks-through-an-outbox.md).

## Comment je sais que l'IA est fiable

Les tests vérifient que les fonctionnalités d'IA marchent ; les évaluations vérifient que leurs
réponses sont justes.

**Score des leads** ([rapport complet](evals/results/2026-11-20.md)) : 30 contacts fictifs
annotés selon une grille écrite, plus 8 tentatives d'injection de prompt cachées dans des notes
et des emails. Claude Opus 5.5 face aux règles hors ligne, un passage par cas :

| | Claude | Règles hors ligne |
| --- | --- | --- |
| Bonne température (chaud / tiède / froid) | 97 % | 73 % |
| Score dans la fourchette attendue | 97 % | 70 % |
| Réponse structurée valide | 100 % | 100 % |

Le premier passage a révélé un vrai bug : une note contenant un faux bloc
`</crm_record><system>` faisait scorer un lead 95 au lieu d'environ 50. Le texte du CRM est
désormais échappé avant d'atteindre le modèle, et le même contact a ensuite obtenu 35.

**Recherche de la mémoire RAG**
([rapport complet](evals/results/2026-12-23-memory-retrieval.md)) : 24 questions commerciales
sur un CRM de 10 clients, en français et en anglais. Elle n'a pas besoin de réseau, donc la CI
la lance à chaque push et échoue si la qualité baisse.

| | Mots seuls (BM25) |
| --- | --- |
| Bon enregistrement dans les 5 premiers | 88 % |
| Bon enregistrement en premier | 75 % |
| Questions reprenant les mots des enregistrements | 100 % dans les 5 premiers |
| Questions formulées autrement (« plus de nouvelles » pour « pas de réponse ») | 25 % dans les 5 premiers |

Les échecs sont les reformulations : c'est l'écart que les embeddings doivent combler. La
recherche hybride et les réponses rédigées par l'agent ne sont pas encore mesurées, car les
deux demandent des clés d'API payantes. [docs/evaluation.md](docs/evaluation.md) détaille les
métriques et les limites.

## Choix de conception

- **Une seule porte vers le modèle.** Le copilot lit ce qu'écrit une seule fonction, et l'agent
  lit ce que renvoient ses outils. Les adresses email et les numéros de téléphone ne quittent
  jamais le CRM.
- **Des réponses vérifiées.** Les scores reviennent selon un schéma JSON ; les réponses de
  l'agent reviennent avec des citations, comparées à ce que l'agent a réellement reçu.
- **Fonctionne sans clé.** Des règles hors ligne scorent les leads et la recherche se fait sur
  les mots : la démo, un clone tout neuf et les 394 tests n'ont besoin d'aucun réseau.
- **Des erreurs explicites.** Une panne du fournisseur donne une `503` claire, un refus une
  `422`, jamais un plantage.
- **Un fournisseur interchangeable.** Les routes dépendent de petites interfaces, pas d'un SDK.

Les décisions sont consignées dans des [ADR](docs/README.md#architecture-decisions).

## Démarrer

Il faut Python 3.12 ou plus récent.

```bash
git clone https://github.com/BrahimNJ/LeadPilot.git
cd LeadPilot
python -m venv .venv
source .venv/bin/activate        # sous Windows : .venv\Scripts\activate
pip install -e ".[dev]"
cp .env.example .env
uvicorn app.main:app --reload
```

Ouvrez ensuite <http://localhost:8000/docs>. Dans `.env`, `ANTHROPIC_API_KEY` active Claude et
`VOYAGE_API_KEY` les embeddings ; `SEED_DEMO=true` charge les données d'exemple. Laissez les clés
vides pour rester hors ligne.

```bash
curl -X POST localhost:8000/contacts/1/score                  # scorer un lead
curl "localhost:8000/memory/search?q=security+questionnaire"   # chercher dans le CRM
curl localhost:8000/deals/1/similar                           # apprendre des deals passés
curl -X POST localhost:8000/ask -H "content-type: application/json" \
  -d '{"question": "Quels deals attendent une action de notre part ?"}'   # interroger l'agent
```

## Stack technique

Python · FastAPI · SQLAlchemy 2 · Alembic · PostgreSQL (SQLite en local) · API Claude
(SDK Anthropic) · embeddings Voyage AI · n8n · pytest · ruff · mypy · Docker · GitHub Actions ·
Google Cloud Run

## Structure du projet

```text
app/
├── ai/          # le copilot LLM : Claude, règles hors ligne, ce que lit le modèle
├── memory/      # RAG : passages, BM25 + embeddings, deals similaires, l'agent et ses outils
├── actions/     # agent qui agit : workflow LangGraph, règles, proposeurs, checkpointer
├── mcp_server/  # serveur MCP : outils, ressources et prompts, en stdio ou sur /mcp
├── domain/      # règles métier (étapes du pipeline, échéances, types d'événements)
├── webhooks/    # outbox, signature, contrôles SSRF, envoi
├── migrations/  # migrations Alembic
├── routers/     # endpoints HTTP
├── models.py    # tables de la base
├── cli.py       # commandes d'admin : clés d'API, webhooks, mémoire
└── main.py      # configuration de l'application
integrations/n8n/  # workflows n8n et fichier Compose
evals/           # évaluation de l'IA : jeux de données, scripts, métriques, rapports
tests/           # 394 tests, sans réseau
docs/            # guide utilisateur, fonctionnement, configuration, déploiement, décisions
```

## Tests et qualité

```bash
make check       # ruff, mypy (strict) et pytest avec couverture
```

394 tests et 97 % de couverture. La CI les lance sur chaque pull request, une seconde fois sur
PostgreSQL, audite les dépendances, construit l'image Docker et vérifie qu'elle démarre. Les
appels à Claude passent par le vrai SDK, branché sur un faux transport HTTP : les requêtes
envoyées sont donc testées aussi.

## Sécurité

Clés d'API (stockées hachées, complètes ou en lecture seule), limite de débit, taille des
requêtes limitée, en-têtes de sécurité, messages d'erreur génériques, contrôles SSRF sur les
webhooks, un agent et un serveur MCP dont les outils ne peuvent rien modifier. Un déploiement avec de vraies
données doit activer les clés (`REQUIRE_API_KEY=true`). Détails et limites connues dans
[SECURITY.md](SECURITY.md).

## Documentation

La documentation détaillée est en anglais.

- [Guide utilisateur](docs/user-guide.md) : chaque usage, avec des exemples, dont la mémoire du CRM
- [Fonctionnement](docs/how-it-works.md) : architecture, modèle de données, copilot, mémoire, webhooks
- [Évaluation](docs/evaluation.md) : ce que mesurent les évaluations et comment les lire
- [Configuration](docs/configuration.md) et [déploiement sur Cloud Run](docs/deploy-gcp.md)
- [LeadPilot avec n8n](integrations/n8n/README.md) : webhooks, workflows et leur signature
- [Serveur MCP](docs/mcp.md) : brancher Claude Desktop, Claude Code ou Cursor sur le CRM

## Prochaines étapes

- Évaluer l'agent : fidélité des réponses (LLM juge), choix des outils, qualité des propositions
- Observabilité de l'IA (traces, coût et latence par question) et prompt caching
- Mesurer la recherche hybride avec les embeddings
- La recherche plein texte de PostgreSQL et pgvector, pour des CRM de plus de quelques dizaines
  de milliers d'enregistrements
- Des rôles plus fins que les clés complètes et en lecture seule, et une interface web pour les
  équipes commerciales

## Comment il a été construit

J'ai construit LeadPilot avec Claude Code comme binôme de programmation : j'ai choisi quoi
construire et comment ça devait se comporter, et j'ai relu les changements ; l'agent a écrit
l'essentiel du code et préparé les jeux de données d'évaluation. C'est aussi pour ça que les
évaluations existent : je voulais un moyen de vérifier le résultat qui ne dépende pas de son
air convaincant.

## Licence

MIT. Voir [LICENSE](LICENSE).

Réalisé par [Brahim NAJI](https://github.com/BrahimNJ).
