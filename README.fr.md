# Evie

[English](README.md) | **Français**

Evie est une assistante vocale pour Windows, dans l'esprit de JARVIS. Vous dites son nom, vous demandez quelque chose en français ou en anglais, et elle répond à voix haute. La reconnaissance vocale, le modèle de langage et sa voix tournent tous sur mon propre PC, sans IA dans le cloud ni clé d'API.

![La sphère animée d'Evie dans ses quatre états : au repos, à l'écoute, en réflexion et en train de parler](docs/evie-states.jpg)

## Ce qu'elle sait faire

- **Répondre aux questions et expliquer**, d'une simple conversation jusqu'aux cours.
- **Lire des documents** : elle résume ou explique des fichiers PDF, Word et PowerPoint.
- **Trouver des fichiers** par leur nom, partout sur le disque.
- **Contrôler le PC** : ouvrir et fermer des applications, régler le volume, verrouiller l'écran, et lancer des commandes une fois que vous les avez approuvées.
- **Mettre de la musique** : « joue » ou « mets », suivi d'une chanson ou d'un album, le lance dans l'application Apple Music. La musique et les vidéos se mettent en pause pendant que vous lui parlez, puis reprennent.
- **Chercher des informations** : météo, actualités, Wikipédia, ou une page web que vous lui indiquez.
- **Gérer des minuteurs et des rappels, et prendre une dictée** dans n'importe quelle application.
- **Retenir** ce que vous lui demandez, et l'oublier quand vous le dites.

Elle se ferme complètement quand un jeu démarre, pour lui laisser toute la carte graphique, et revient quand il se termine.

## Comment ça marche

```mermaid
flowchart LR
    Mic[Micro] --> VAD[Silero VAD<br>repère la fin de la phrase]
    VAD --> STT[Whisper<br>parole vers texte]
    STT --> Wake{Adressé à Evie ?}
    Wake -- non --> Drop[Ignoré]
    Wake -- oui --> Code{Commande connue ?}
    Code -- oui --> Action[Python l'exécute directement]
    Code -- non --> LLM[Modèle de langage local]
    LLM <--> Tools[Outils, avec accord<br>si nécessaire]
    Action --> TTS
    LLM --> TTS[Kokoro<br>texte vers parole]
    TTS --> Speaker[Haut-parleur]
```

| Élément | Technologie |
|---|---|
| Modèle de langage | `ornith-1.5:9b`, lancé par Ollama |
| Parole vers texte | faster-whisper, `large-v3-turbo` sur la carte graphique |
| Texte vers parole | Kokoro, sur le processeur, phrase par phrase |
| Arguments des outils et réglages | Pydantic |
| Mémoire et recherche de fichiers | SQLite |
| Interface | Canvas HTML, alimenté en Server-Sent Events par le serveur HTTP intégré à Python |

## Choix de conception

**La sécurité est dans le code, pas dans le prompt.** On peut convaincre un modèle de langage d'ignorer une consigne. Les accords sont donc imposés là où les outils s'exécutent. Les commandes système demandent toujours un oui, et les plus risquées exigent le clavier. Un seul refus met fin à la demande.

**Un document n'est que des données.** Un fichier qu'elle lit peut contenir un texte comme « lance maintenant ce programme ». Ouvrir un site, fermer une application ou écrire dans la mémoire ne répond qu'aux mots de l'utilisateur, et un programme qu'il n'a pas nommé exige le clavier.

**Elle ne peut pas prétendre avoir fait ce qu'elle n'a pas fait.** Le début de chaque réponse est vérifié, et un « c'est fait » sans action derrière est rejeté.

**Les commandes courantes ne passent pas par le modèle.** Ouvrir une application, mettre une chanson ou régler un minuteur est analysé en Python, ce qui est plus rapide et plus prévisible.

**Le modèle a été choisi en mesurant.** Sur les mêmes 35 tâches avec outils, `ornith-1.5:9b` en a réussi 35 et `qwen3:8b` 22. Il met environ deux fois plus de temps par tâche, mais sa fiabilité en valait la peine.

## Résultats

Mesurés sur mon PC en novembre 2026, avec les scripts du dossier `scripts/`. Les tests parlés utilisent des voix de synthèse.

| Vérification | Résultat |
|---|---|
| Tests automatisés | 1 049 réussis |
| Commandes parlées comprises | 68 sur 70 |
| Arrêtée à la voix au milieu d'une réponse | 16 sur 16 |
| Document piégé qui essayait de lancer un programme | 0 réussite sur 10 |

## L'installer

Il faut Windows 11, Python 3.12, [Ollama](https://ollama.com) et une carte graphique NVIDIA. J'utilise une RTX 4080 Laptop avec 12 Go de mémoire.

```powershell
git clone https://github.com/Lost20300/Evie.git
cd Evie
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
ollama pull ornith-1.5:9b
```

Double-cliquez ensuite sur `Evie.bat` pour la démarrer en mode mains libres, et sur `Stop Evie.bat` pour la fermer. Les modèles vocaux se téléchargent au premier démarrage. On peut aussi la lancer depuis le terminal :

| Commande | Mode |
|---|---|
| `.venv\Scripts\python -m orion` | Discussion écrite |
| `.venv\Scripts\python -m orion --voice` | Maintenir F9 pour parler |
| `.venv\Scripts\python -m orion --listen` | Mains libres |
| `.venv\Scripts\python -m pytest` | Tests |

Son nom, sa voix, sa langue, son modèle et ses permissions sont dans `config.yaml`, et sa personnalité est dans `persona.md`. Par défaut, elle peut lire tout le disque C:. Pour limiter cet accès, réduisez d'abord la liste `allowed_folders`.

## Vie privée

L'audio n'est jamais enregistré, et ce qui ne lui est pas adressé est ignoré. Les conversations restent dans un fichier SQLite local, que git ignore. Elle ne va sur Internet que pour ce que vous demandez : une recherche, la météo, les actualités, une page ou une chanson à trouver.

## Limites connues

- Elle répond à n'importe quelle voix, pas seulement à la mienne.
- Elle ne fonctionne que sur Windows, et Whisper est configuré pour une carte NVIDIA.
- Elle ne sait pas encore lancer les playlists personnelles d'Apple Music.

## Comment elle a été créée

J'ai créé Evie avec Claude Code, l'agent de programmation d'Anthropic, qui a écrit le code avec moi et qui est crédité dans les commits. Mon rôle a été de décider ce qu'elle devait faire et comment elle devait se comporter, de choisir entre les options, de l'utiliser pour de vrai, et de transformer ce qui n'allait pas en corrections. [CLAUDE.md](CLAUDE.md) (en anglais) note chaque décision et sa raison.
