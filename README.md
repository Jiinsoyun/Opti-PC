# Opti-PC — PC Optimizer AI

Assistant personnel local pour Windows 11, en français, avec un mode SAFE et des actions manuelles soumises à confirmation.

## Version 2.2.0 (prototype)

- Outils de diagnostic, nettoyage avec quarantaine, rangement du bureau, démarrage, réparation Windows et mises à jour.
- Monitoring CPU/RAM/GPU et température NVIDIA, si le pilote fournit les mesures.
- Assistant Ollama facultatif, dictée ponctuelle et analyse d'images choisies par l'utilisateur.
- Préférences locales et ouverture d'applications prédéfinies. Pas de pilotage autonome de la souris, ni de shell accessible au modèle.

Le programme n'a pas encore été testé sur une machine Windows réelle. Les gains de performances ne sont pas garantis. Le modèle IA ne doit pas recevoir de données sensibles et ne peut pas exécuter des commandes libres.

Nouvelle interface v2.2.0 — Sur l’accueil, cliquez sur une carte pour lancer une analyse. Les autres outils sont regroupés sous Fichiers, Performances, Windows, Assistant IA et Logiciel. La courbe de l’accueil est décorative. Pour consulter les mesures, ouvrez Suivi en direct. Retour annule la sélection en attente. La vérification automatique des versions indique le résultat en haut à droite sans changer de page.

## Installation et publication

Le ZIP complet d'installation et l'archive de mise à jour sont fournis séparément. La présence de ce README ne signifie pas qu'une Release est publiée.

1. Télécharger le ZIP d'installation, l'extraire et lancer `Lancer.bat` (Python 3.11+ avec Tkinter).
2. Pour publier une nouvelle version, créer une Release stable avec un tag `vX.Y.Z` et joindre `PC-Optimizer-AI-update.zip` (uniquement `optimizer.py` à la racine, avec la même version dans le code).
3. Vérifier le code, la provenance et l'empreinte avant toute installation. Le logiciel recherche les Releases stables et exige une confirmation avant remplacement, puis sauvegarde l'ancien programme.

Ne jamais publier les journaux, fichiers privés, clés API, préférences ou données de quarantaine dans ce dépôt public.

## Publication automatisée (GitHub Actions)

Le workflow [Opti-PC - Tests et publication](https://github.com/Jiinsoyun/Opti-PC/actions/workflows/release.yml) est configuré. Il attend les fichiers `optimizer.py`, `Lancer.bat` et `LISEZ-MOI.txt` à la racine du dépôt. Ne pas importer le ZIP complet comme un seul fichier : décompresser puis déposer les fichiers à la racine, dans la branche `main`.

- Pour tester sans publier : Actions > Opti-PC - Tests et publication > Run workflow, laisser Publish décoché.
- Pour demander une publication après validation sur son PC : vérifier la constante VERSION du code, puis modifier `release-request.txt` à la racine de main avec le numéro exact (ex. `2.1.0`). Un push qui modifie ce fichier lance le workflow. Autre possibilité : Run workflow, cocher Publish et renseigner la version exacte.
- Les tests se déroulent sur un runner Windows avec Python 3.11. Les tests de suppression utilisent exclusivement des fichiers temporaires créés pour le test ; le diagnostic avant de jouer est vérifié en lecture seule, sans commande de réglage électrique.
- Si les tests réussissent, le workflow construit le ZIP d'installation, le ZIP de mise à jour contenant uniquement `optimizer.py` et les empreintes SHA-256. Pour une publication approuvée, un job séparé crée une Release brouillon, vérifie les empreintes et publie sur le canal stable. Aucun tag existant n'est écrasé.
- Le jeton GitHub Actions intégré est limité en lecture pour les tests, en écriture du contenu pour la publication. Aucun jeton personnel à communiquer. L'approbation d'installation sur le PC reste obligatoire.

Une exécution GitHub Actions complète doit encore être validée après import des sources. Les tests ne garantissent pas le bon fonctionnement sur tous les PC Windows. En cas d'échec, consulter Actions ; si une Release reste en brouillon, la vérifier avant toute republication et ne jamais remplacer silencieusement une version publiée.

## V2.1.1 — Sans profil Gaming

Suppression des boutons, commandes et fonctions de modification des profils électriques et du raccourci vers le Mode Jeu. Le diagnostic avant de jouer est en lecture seule. Aucun réglage CPU/GPU/RAM, alimentation, ventilation ou fréquence n'est modifié par ce diagnostic. Nettoyage volontaire et autres outils de maintenance conservés. Une ancienne version ayant déjà modifié le profil électrique ne sera pas restaurée automatiquement ; l'utilisateur peut vérifier son réglage dans Windows. Éviter de restaurer les anciennes versions qui contenaient ce profil.
