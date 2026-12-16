# Opti-PC — PC Optimizer AI

Assistant personnel local pour Windows 11, en français, avec un mode SAFE et des actions manuelles soumises à confirmation.

## Version consolidée 2.0.0 (prototype)

- Outils de diagnostic, nettoyage avec quarantaine, rangement du bureau, démarrage, réparation Windows et mises à jour.
- Monitoring CPU/RAM/GPU et température NVIDIA, si le pilote fournit les mesures.
- Assistant Ollama facultatif, dictée ponctuelle et analyse d'images choisies par l'utilisateur.
- Préférences locales et ouverture d'applications prédéfinies. Pas de pilotage autonome de la souris, ni de shell accessible au modèle.

Le programme n'a pas encore été testé sur une machine Windows réelle. Les gains de performances ne sont pas garantis. Le modèle IA ne doit pas recevoir de données sensibles et ne peut pas exécuter des commandes libres.

## Installation et publication

Le ZIP complet d'installation et l'archive de mise à jour sont fournis séparément. La présence de ce README ne signifie pas qu'une Release est publiée.

1. Télécharger le ZIP d'installation, l'extraire et lancer `Lancer.bat` (Python 3.11+ avec Tkinter).
2. Pour publier une nouvelle version, créer une Release stable avec un tag `vX.Y.Z` et joindre `PC-Optimizer-AI-update.zip` (uniquement `optimizer.py` à la racine, avec la même version dans le code).
3. Vérifier le code, la provenance et l'empreinte avant toute installation. Le logiciel recherche les Releases stables et exige une confirmation avant remplacement, puis sauvegarde l'ancien programme.

Ne jamais publier les journaux, fichiers privés, clés API, préférences ou données de quarantaine dans ce dépôt public.
