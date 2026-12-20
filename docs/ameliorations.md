# Convertia Studio — améliorations à venir

> Analyse du projet au **20 décembre 2026**, sur la base de **v2.16.0**
> (commit `e04a65f`, Lot 12 « audio avancé »). Ce document est un carnet
> d'idées / backlog, pas encore un plan d'implémentation.
>
> Légende : **P0** = bug / risque de perte de données, **P1** = quick win à
> forte valeur, **P2** = fonctionnalité importante, **P3** = confort / plus
> tard. Effort indicatif : **S** (quelques heures), **M** (1–2 jours),
> **L** (plusieurs jours), **XL** (chantier).

---

> **Mise à jour — v2.17.0 (20 décembre 2026)** : le **Lot 13 « Correctifs &
> finitions »** a traité les points 1.1 à 1.9 de ce carnet. Les autres
> sections restent le backlog ouvert pour les lots suivants.

## 1. Bugs et incohérences constatés dans le code

### 1.1 Pochette perdue en sortie MP4·AAC — **P0, S**
- **Constat** : `AudioFormat("mp4", …)` déclare `supports_cover = True`
  (`convertia_studio/audio/formats.py`), mais ses `container_args` contiennent
  `"-vn"`. Quand `encode_file` mappe la pochette (`-map 0:<pic> -c:v copy`),
  `-vn` la supprime ensuite.
- **Vérifié** : un MP3 avec pochette converti en `mp4` donne
  `attached_picture == None`, alors que `m4a`, `flac` et `alac` la conservent.
- **Correctif** : retirer `-vn` du conteneur MP4 (les `-map` restreignent déjà
  les flux), ou ne l'ajouter que lorsqu'aucune pochette n'est mappée ; ajouter
  un test dédié dans `tests/test_audio_pipeline.py`.

### 1.2 Le benchmark vidéo efface pistes et profil actif — **P0, S**
- **Constat** : `VideoPage._benchmark_finished`
  (`convertia_studio/gui/pages/video_page.py`, ~lignes 1600–1607) fait :
  `self._audio_tracks = None`, `self._subtitle_tracks = ()`,
  `self._active_profile = None`. Lancer « Benchmark CPU/GPU » remet donc à
  zéro la sélection manuelle des pistes et le profil en cours.
- **Correctif** : ne réinitialiser que `_benchmark_worker` / `_benchmarking`,
  puis rafraîchir les contrôles. Ajouter un test GUI offscreen.

### 1.3 Profil vidéo perdu au changement de source — **P1, S**
- **Constat** : dans `VideoPage._source_ready`, `self._active_profile = None`
  est exécuté avant le `if self._active_profile: self.apply_profile(...)`
  (branche morte). Contrairement aux pages Audio et Image, un profil choisi
  n'est pas réappliqué à la vidéo suivante, alors que la barre de profil
  l'affiche toujours.
- **Correctif** : conserver `_active_profile` et le réappliquer comme sur
  Audio/Image, ou réinitialiser aussi le combo de profils (choisir le
  comportement et le tester).

### 1.4 Bouton `NeonButton` trop étroit dans les dialogues — **P1, S**
- **Constat** : `NeonButton` a un `sizeHint` de 80 px ; avec l'icône et le
  texte, « Appliquer » / « Convertir » est tronqué dans un dialogue où le
  bouton n'est pas étiré. `TrackDialog` n'a pas encore de largeur minimale
  (contrairement aux correctifs ponctuels ajoutés à `ConfirmDialog`,
  `GrabFrameDialog` et `AudioTreatmentsDialog`).
- **Correctif** : surcharger `sizeHint()` / `minimumSizeHint()` de
  `NeonButton` pour calculer `texte + icône + marges`, puis retirer les
  `setMinimumWidth(...)` copiés dans chaque dialogue. Vérifier visuellement
  tous les dialogues.

### 1.5 Risque d'écrasement via lien symbolique / lien physique — **P0, S**
- **Constat** : `paths.normalize_path` / `same_path` utilisent
  `os.path.abspath` / `normcase`, sans résoudre les liens. Un source
  `lien.wav` pointant vers `reel.wav` et une sortie `reel.wav` passent le
  contrôle « sortie ≠ source », puis `os.replace` remplace le fichier réel.
- **Correctif** : utiliser `os.path.realpath` et, quand les deux fichiers
  existent, `os.path.samefile` ; ajouter des tests (symlink + hardlink).

### 1.6 Le lot ne demande pas de confirmation — **P1, S**
- **Constat** : les pages Audio/Image/Vidéo affichent `ConfirmDialog` avant
  de convertir ; `BatchDialog._start` (`gui/batch_dialog.py`) démarre
  directement. Pour un lot de centaines de fichiers, un récapitulatif
  (familles, formats, nombre de fichiers, dossier de sortie, réglages repris,
  espace disponible) est attendu.
- **Correctif** : réutiliser `ConfirmDialog` juste avant `_worker.start()`,
  avec note sur les fichiers déjà convertis / l'écrasement.

### 1.7 Textes et intégrations obsolètes — **P1, S**
- `convertia_studio/__init__.py` : docstring « audio aujourd'hui » alors que
  l'application gère audio, image et vidéo.
- `scripts/publish_github.sh` : description limitée à l'audio et « 9 formats ».
- `build/linux/convertia-studio.desktop` : `MimeType` très incomplet (pas
  d'OGG/Opus/WAV/AIFF, HEIC/AVIF/TIFF, AVI/MOV/TS, RAW…).
- `README.md` / `CHANGELOG.md` : vérifier que toutes les captures
  (`docs/apercu-*.png`) sont à jour avec le thème courant.

### 1.8 Pistes audio par défaut ignorées en vidéo — **P1, S**
- **Constat** : `video/engine.py::selected_audio_tracks` retourne
  `info.audio_tracks[:1]` quand `audio_tracks is None`. Les métadonnées
  `default` des pistes sont pourtant lues par `describe`.
- **Correctif** : sélectionner par défaut la première piste marquée
  `default` (ou la première sinon), et préremplir `TrackDialog` avec ce choix ;
  conserver aussi les dispositions `default` des pistes audio comme fait pour
  les sous-titres.

### 1.9 Divers polish / exactitude — **P1, S**
- Estimation audio : « ≈ 0.0 Mio » pour les petits fichiers → afficher
  `< 0,1 Mio` ou des Ko (`audio_page._update_size_hint`).
- Les durées très courtes arrondissent à « 2 s » pour 1,5 s dans certains
  résumés (`format_duration`) ; afficher une décimale sous 10 s.
- `diagnostic.py` : ajouter versions Qt / Pillow / pillow-heif / rawpy,
  filtres ffmpeg utiles, présence des modules optionnels, locale et DPI.
- Rester synchronisé avec le README pour les formats et options audio
  (normalisation, tempo, extrait, fondus, égaliseur).

---

## 2. Audio

### 2.1 Aperçu audio et lecture — **P2, L**
La page Audio n'a aucune visualisation graphique, contrairement à Image et
Vidéo.
- **Waveforme** de la source (décodage ffmpeg ou mixage projet), avec
  marqueurs d'extrait et de fondus manipulables à la souris.
- **Lecture / arrêt** de la source ou de l'extrait choisi (QtMultimedia si
  disponible, sinon piste d'aperçu via ffmpeg ; attention au poids dans le
  bundle).
- Curseur de position et raccourcis clavier (Espace, flèches) cohérents avec
  la page Vidéo.
- Afficher la **durée de sortie** en direct à côté de la waveform.

### 2.2 Analyse audio de la source — **P2, M**
- Afficher codec, débit, fréquence, canaux, **tags** (titre, artiste, album,
  date, pochette), chapitres, valeur de crête et **loudness EBU R128**
  (`ffmpeg ebur128` / `volumedetect`).
- Alerte si la source sature (crête ≥ 0 dBFS) ou si le projet Audacity a des
  crêtes > 1.0 avant décodage.
- Estimation de taille avant / après plus fine, et comparatif comme sur
  Vidéo (barres avant/après).

### 2.3 Formats et réglages de sortie — **P2, M**
- Ajouter des sorties utiles : **AAC brut (`.aac`)**, **WMA**, **AC3**,
  **MP2** (et éventuellement Ogg Opus `.ogg`), avec badge et débit.
- Exposer explicitement la **profondeur de sortie** pour FLAC/ALAC (16/24 bits)
  et vérifier les sorties multicanal.
- Choix des **canaux** plus riche que « Mixe en mono » : source, mono,
  stéréo (downmix 5.1 → stéréo ou upmix mono → stéréo).
- **Bitrate personnalisé** (champ libre `192k`, `V0`, etc.) en plus des
  préréglages.
- **Dithering** TPDF optionnel pour les exports PCM 16/24 bits (documenté
  comme non restitué aujourd'hui).
- **Éditeur de métadonnées** de sortie (titre, artiste, album, année,
  commentaire, pochette) ; aujourd'hui on ne peut que conserver ou supprimer.
- Vérifier/ajouter la **pochette en MP4** (voir 1.1) et offrir un choix
  « conserver / remplacer / retirer » la pochette.

### 2.4 Traitements audio — **P2, M**
Le lot 12 pose une bonne base ; suites naturelles :
- **Suppression de silence** en début/fin (trim automatique).
- **Compresseur / limiteur** doux pour podcast, **dé-esseur** léger,
  **réduction de bruit** simple (afftdn) avec réglage débutant.
- **Pitch** indépendant du tempo (en plus du tempo actuel), et vitesse hors
  presets 0,5–2× depuis l'interface.
- **Normalisation en deux passes** (mesure puis gain linéaire) pour un
  résultat plus juste que le mode dynamique de `loudnorm`.
- **Préréglages de traitements** : Voix / Podcast, Musique, Archive,
  Notification.

### 2.5 Projets Audacity et performance — **P2, M**
- **Extrait sur projet volumineux** : le projet est actuellement entièrement
  mixé en RAM avant le filtre `atrim`. Pour un extrait court d'un projet
  long, mixer seulement la plage demandée (ou découper les clips avant
  mixage) éviterait l'avertissement mémoire et accélérerait fortement.
- Export par **tronçons** / streaming pour les très longs projets.
- Pistes tempo et étiquettes (`timetrack` / `labeltrack`) : au moins les
  signaler dans le diagnostic du projet (aujourd'hui ignorées silencieusement).
- Support des effets temps réel non stockés : documenter clairement dans la
  carte source (peut-être un lien vers l'aide).

---

## 3. Image

### 3.1 Couleur de fond pour la transparence — **P1, M**
- `_prepare_for_format` aplatit toute transparence sur `#FFFFFF` ; aucune
  option UI. `ImageSettings` ne contient même pas de champ `background`
  (utilisé via `getattr` pour la rotation).
- Ajouter un sélecteur de couleur (blanc, noir, personnalisé) + aperçu, et
  l'utiliser aussi pour les rotations arbitraires. Répercuter dans profils,
  CLI (`--background`) et lot.

### 3.2 Filigrane / texte — **P2, M**
- Incruster un **logo PNG/SVG** (position, marge, opacité, taille
  proportionnelle) ou un **texte** (police, couleur, ombre) sur les images
  et, à terme, sur les vidéos.
- Aperçu en direct dans la page Image.

### 3.3 Formats et encodage — **P2, M**
- Export **ICO** (multi-tailles favicon) et **GIF** ; support des **images
  animées** WebP/GIF (aujourd'hui seule la première image est conservée) avec
  choix « première image / animation ».
- Options d'encodage avancées : sous-échantillonnage chroma JPEG, WebP sans
  perte, niveau de compression PNG, effort AVIF, métadonnées à conserver
  séparément (EXIF / XMP / ICC / orientation).
- Profondeur/qualité par format dans les profils.

### 3.4 Retouche et confort — **P2, M**
- **Coller depuis le presse-papiers** (capture d'écran) pour convertir
  directement une image copiée.
- Comparaison **avant / après** côte à côte ou curseur rideau (aujourd'hui
  bascule d'aperçu).
- Historique des réglages / bouton « Réinitialiser » comme sur Audio.
- Recadrage : ratios déjà présents dans `CropDialog` ; ajouter des repères
  de résolution cible dans le dialogue et un bouton « centrer ».
- Lot : proposer **redimensionner** (max largeur/hauteur), **rotation** et
  **fond** dans les réglages repris par le lot (aujourd'hui le lot ignore
  taille, rotation et recadrage).

---

## 4. Vidéo

### 4.1 Aperçu et édition plus riches — **P2, L**
- La lecture d'aperçu actuelle remplace la vignette toutes les 0,5 s, sans
  son. Ajouter une **vraie prévisualisation** (QtMultimedia / ffmpeg) ou au
  moins une cadence plus fluide et le son.
- **Recadrage libre** à la souris dans l'aperçu (avec ratios), comme pour les
  images ; aujourd'hui seuls cadres préréglés + « remplir/ajuster » existent.
- **Filigrane** et incrustation de texte (partagé avec Image).
- Marqueurs / chapitres visibles sur la timeline d'aperçu.

### 4.2 Encodage et formats — **P2, L**
- **Taille cible** (ex. « ≤ 100 Mo ») avec calcul de débit / 2 passes, en
  complément du CRF.
- Nouveaux formats : **MKV · H.265**, **WebM · VP8**, **AV1** (SVT-AV1 ou
  matériel si détecté), H.265 **10 bits** là où le backend le permet.
- **HDR → SDR** (tone mapping) et conservation des métadonnées HDR ;
  aujourd'hui impossible, signalé dans README.
- **Désentrelacement** (`yadif`) et stabilisation optionnelle.
- Audio vidéo : normalisation loudness, AC3/FLAC dans MKV, choix de langue /
  piste par défaut ; aujourd'hui AAC/Opus seulement.
- Accélération : choix manuel du périphérique VAAPI quand plusieurs GPU,
  matrices de support par codec, message d'erreur détaillé si le GPU échoue,
  et prise en charge AV1 matériel à terme.
- **Sous-titres** : incrustation (burn-in) dans la vidéo, extraction en
  `.srt`/`.ass`, conversion entre formats ; aujourd'hui seulement copie ou
  conversion texte vers `mov_text`/`webvtt`.
- Flux vidéo multiples : au moins choisir la piste vidéo à conserver.

### 4.3 Page et préparation — **P1, M**
- Afficher la **durée produite** (extrait/vitesse) dans le récapitulatif, en
  plus des dimensions et du poids estimé.
- Bouton **réinitialiser les réglages** de la page (hors source).
- Respecter le profil actif lors du changement de source (cf. 1.3) et ne pas
  l'effacer après benchmark (cf. 1.2).
- Sélectionner par défaut les pistes marquées `default` dans la source
  (cf. 1.8).
- Estimateur : inclure le surcoût matériel / avertissement si le GPU n'est
  pas disponible après changement de format.

---

## 5. Traitement par lot

- **Confirmation finale** avant lancement (cf. 1.6) : familles, fichiers,
  formats, réglages, dossier de sortie, espace requis.
- **Réglages modifiables dans le lot** sans fermer la fenêtre : soit des
  profils par famille, soit un bouton « Réglages… » ouvrant la page ou un
  résumé éditable. Aujourd'hui les réglages sont figés à l'ouverture et
  repris silencieusement des pages.
- **Liste détaillée des fichiers** : voir les fichiers détectés, en exclure
  certains, voir la destination prévue, le poids estimé, et le statut par
  ligne (en cours / OK / échec / ignoré).
- **Estimation du poids de sortie** par famille et au total, pas seulement
  la taille source ; vérifier l'espace disque avec cette estimation.
- **Politique de conflit** : globale (demander une fois pour tout le lot),
  ou par fichier ; mémoriser le choix.
- **Relancer les échecs** ou « Convertir à nouveau » avec journal.
- **Journal exportable** en `.txt` mais aussi `.csv` / `.json` (date, durée,
  taille source/sortie, avertissements).
- **Glisser-déposer de fichiers** dans le dialogue de lot, et pas seulement
  un dossier via la fenêtre principale.
- Concurrence : mode « auto » selon les familles (les vidéos consomment déjà
  tous les cœurs), et affichage clair de la limite.
- **Ligne de commande pour le lot** : dossier source, récursivité, formats
  par famille, concurrence, profils, sortie JSON (voir section 8).

---

## 6. Interface et expérience transversale

### 6.1 Profils — **P1, M**
- **Préréglages intégrés** par page (ex. Audio : Podcast, Musique sans perte,
  Archive, Notification ; Image : Web, Photo, Impression, Favicon ; Vidéo :
  Web, Archive, Mobile, Rapide).
- **Importer / exporter** les profils (`profiles.json`), dupliquer, renommer,
  définir un profil par défaut.
- Gestionnaire de profils unique (liste, description, date de modification).
- Aujourd'hui chaque `ProfileBar` crée son propre `ProfileStore` et recharge
  depuis le disque ; un profil modifié dans une page n'est pas visible dans
  une autre instance tant qu'elle n'est pas rechargée.

### 6.2 Fichiers et flux de travail — **P2, M**
- **Glisser-déposer multiple** : aujourd'hui un dépôt de plusieurs fichiers
  n'en traite qu'un (`dropEvent` fait `break`). Proposer une file d'attente
  ou router chaque fichier vers sa page / le lot.
- **Fichiers récents** et rejouer une conversion avec les mêmes réglages.
- **Historique des conversions** persistant (JSON) : source, sortie, format,
  durée, poids, avertissements, bouton « ouvrir le dossier » / « relancer ».
- Conversion en file d'attente multi-familles (lancer un audio puis une
  image sans attendre).
- **Notifier la fin** : notification système (Windows toast / freedesktop),
  clignotement déjà présent, option sonore.
- Progression dans la barre des tâches Windows / l'icône de lanceur Linux.
- **Réinitialiser la page** (image et vidéo n'ont pas d'équivalent du bouton
  de réinitialisation audio) et « rétablir les réglages par défaut » global.
- Ouvrir le dossier de sortie ou le fichier produit avec un simple clic
  après conversion (déjà partiellement présent).

### 6.3 Ergonomie et accessibilité — **P2/P3, M**
- Thème clair / sombre (ou au minimum respect du thème système / contraste
  élevé).
- Navigation clavier complète, raccourcis documentés (`Ctrl+O`,
  `Ctrl+Entrée` déjà là) ; ajouter `F1` aide et une barre de menus ou un menu
  contextuel.
- Accessibilité : noms/descriptions accessibles sur les boutons et cartes
  peints à la main (`FormatCard`, `NavButton`, `DropZone`), focus visible,
  test avec lecteur d'écran ; tailles de police / DPI élevés.
- Traductions (au moins anglais) si l'application doit être partagée ;
  centraliser les chaînes.
- Messages d'erreur : résumer les erreurs ffmpeg en langage clair tout en
  gardant le détail copiable dans le journal.
- Taille de fenêtre minimale 1120×760 : vérifier les pages à 1280×720 et en
  haute résolution ; la page Vidéo et le lot ont déjà des zones défilantes.

---

## 7. Mises à jour et diagnostic

- **Téléchargement intégré** : la vérification actuelle ouvre seulement la
  page GitHub. Proposer de télécharger l'asset adapté (Windows/Linux),
  vérifier son **SHA-256** (fourni dans `SHA256SUMS.txt`) avant de lancer
  l'installateur ou de remplacer l'AppImage.
- Vérification automatique au démarrage (discrète, option désactivable),
  « ignorer cette version », notes de version dans une fenêtre dédiée,
  progression du téléchargement.
- Afficher la date de sortie et la taille des assets.
- **Diagnostic** : bouton « copier le rapport », ouverture directe du dossier
  des diagnostics, rapport plus complet (versions des dépendances, filtres
  ffmpeg, test matériel, configuration active, dernière erreur).
- Journal de session / fichier log rotatif dans le dossier de configuration
  pour le support.
- Vérifier la robustesse mémoire / disque avant chaque téléchargement.

---

## 8. Ligne de commande (CLI)

- `--profile NOM` et `--list-profiles` pour réutiliser les profils nommés
  des pages.
- Mode **lot** : `--batch DOSSIER` avec `--recursive`, `--image-format`,
  `--video-format`, `--audio-format`, `--concurrency`, `--skip-existing` /
  `--replace-existing`, `--dry-run`.
- Sortie **machine-lisible** : `--json` (résumé, chemins, tailles, durées,
  avertissements) pour scripts/CI ; codes de retour documentés.
- `--dry-run` (afficher le plan et les filtres sans encoder).
- Nouveaux réglages exposés au fur et à mesure : `--background` image,
  personnalisation audio, cible de poids vidéo, incrustation de sous-titres,
  filigrane…
- Compléments : complétion shell (bash/zsh/fish), page de manuel générée,
  `--help` par section (`--help-audio`, etc.).
- `--open` / `--open-folder` après conversion.

---

## 9. Distribution, packaging et CI

### 9.1 Intégrations système
- **Windows** :
  - associations de fichiers (« Ouvrir avec Convertia Studio ») et entrée de
    menu contextuel « Convertir avec Convertia Studio » ;
  - installation par utilisateur (sans admin) en option ;
  - mode portable : config et profils dans le dossier de l'application ;
  - paquet Winget / Scoop, et signature Authenticode quand un certificat sera
    disponible (SmartScreen).
- **Linux** :
  - compléter le `MimeType` du `.desktop` (tous les formats reconnus) ;
  - ajouter `AppData` / `metainfo.xml` et plusieurs tailles d'icônes ;
  - paquet **Flatpak** (déjà identifié comme étape ultérieure), éventuellement
    AUR en plus du PKGBUILD, Snap ou dépôt `.deb` stable ;
  - AppImage : flux de mise à jour (zsync/update info) si compatible avec le
    runtime épinglé ;
  - `package_deb.sh` : installer aussi la licence et éventuellement une page
    de manuel.
- **macOS** : si c'est un objectif, ajouter build et bundle `.app` / DMG
  (aujourd'hui seules les sources sont mentionnées).

### 9.2 CI GitHub Actions
- Lancer aussi les **tests unitaires sous Linux** (le job Windows les lance
  déjà ; le job Linux fait de la compilation et des smoke tests uniquement).
- Ajouter un job **pyflakes** / lint (dépendance légère), et éventuellement
  mesure de couverture.
- Ajouter des **smoke tests GUI offscreen** (`QT_QPA_PLATFORM=offscreen`)
  sur les pages et dialogues clés, et un smoke test audio dans l'exécutable
  compilé (les smoke tests compilés couvrent image/vidéo, pas encore l'audio).
- Le test CI RAW télécharge un fichier externe (`raw.kdc` depuis GitHub) :
  le remplacer par un petit fixture local pour éviter une dépendance réseau.
- Épingler les Actions par SHA (aujourd'hui `actions/checkout@v4`,
  `softprops/action-gh-release@v2`, etc.) pour la chaîne
  d'approvisionnement.
- Mettre en cache les dépendances Python / PyInstaller pour accélérer les
  builds ; générer les notes de version de la Release depuis `CHANGELOG.md`
  au lieu du texte générique.
- Durcir/annoncer les téléchargements externes (ffmpeg, outils AppImage) :
  versions datées plutôt que `continuous` quand c'est possible, hash déjà
  vérifiés.
- Prévoir un rappel / procédure pour mettre à jour ffmpeg épinglé et les
  hashes (documenté dans `README`/script).

---

## 10. Qualité de code, architecture et performances

- **Mutualiser** les utilitaires dupliqués : `parse_timecode` existe dans
  `video/engine.py` et `audio/effects.py` ; `format_duration` dans
  `audio/project.py` et `video/engine.py` ; `human_size` dans
  `image/engine.py` importé par le lot/vidéo. Créer un petit module
  `convertia_studio/text.py` / `utils.py`.
- **Registres de formats et profils** : validation/schema de profil versionnée,
  migration des profils plus tard, tests de compatibilité.
- **PyInstaller** : `build/convertia_studio.spec` maintient une liste
  manuelle de `hiddenimports` (deux entrées ajoutées au lot 12). Ajouter un
  test ou une collecte automatique (`collect_submodules`) pour éviter les
  oublis.
- **Tests** : 171 tests unitaires, mais pas de tests GUI dans la suite CI ;
  ajouter quelques tests offscreen (instanciation page, profils, dialogues)
  et des tests de régression pour chaque bug de la section 1. Vérifier aussi
  les branches d'erreur (timeouts ffmpeg, permissions refusées, noms
  Unicode/Windows).
- **Performance** :
  - audit de `project.render` (mémoire et temps sur gros projets) ;
  - mise en cache du probe/thumbnail pour les aperçus vidéo ;
  - vérifier le coût des estimations (échantillon vidéo) sur disque lent ;
  - batch : concurrence adaptée au type de média.
- **Nettoyage/robustesse** : temporaires supprimés en cas de crash,
  permissions de fichiers (umask) sous Windows/Linux, chemins très longs,
  noms avec caractères spéciaux.
- **Journalisation** : centraliser les messages (console GUI, CLI, fichier
  log) avec niveaux et horodatage.

---

## 11. Lots suggérés pour la suite

| Lot proposé | Contenu | Priorité | Effort |
| --- | --- | --- | --- |
| **13 — Correctifs & finitions** | 1.1 pochette MP4, 1.2 benchmark vidéo, 1.3 profil vidéo, 1.4 `NeonButton`, 1.5 liens source/sortie, 1.6 confirmation lot, 1.7 textes/MimeType, 1.8 piste audio par défaut, 1.9 polish, tests de régression | P0/P1 | S–M |
| **14 — Aperçu audio & analyse** | waveform + lecture, marqueurs extrait/fondus, loudness/crête, métadonnées enrichies, estimation de taille plus lisible | P2 | L |
| **15 — Profils & presets** | préréglages intégrés, import/export/renommage/duplication/défaut, gestionnaire unique | P1 | M |
| **16 — Image avancée** | fond de transparence, filigrane/texte, ICO/GIF/animations, collage presse-papiers, options d'encodage, lot image (taille/rotation) | P2 | M |
| **17 — Vidéo avancée** | recadrage libre, prévisualisation réelle, taille cible/2 passes, AV1/VP8/H.265 MKV, sous-titres burn-in/extraction, audio loudness | P2 | L–XL |
| **18 — Lot & automatisation** | réglages modifiables dans le lot, liste de fichiers/exclusions, exports CSV/JSON, CLI lot/profils/JSON/dry-run | P2 | M |
| **19 — Mise à jour & distribution** | téléchargement/vérification SHA/installation, associations fichiers Windows/Linux, Flatpak, CI durcie (tests Linux, lint, SHA-pin, fixtures) | P2 | M–L |
| **20 — Confort & accessibilité** | thème clair/sombre, historique, récents, notifications, accessibilité, raccourcis, i18n | P3 | M–L |

### Ordre conseillé
1. **Lot 13** d'abord : les bugs 1.1 à 1.5 sont peu coûteux et évitent des
   pertes de fonctionnalités / de données.
2. **Lot 14** (aperçu audio) : c'est le plus gros manque d'ergonomie par
   rapport aux pages Image et Vidéo.
3. **Lot 15** (profils/préréglages) : très visible, réutilise l'existant.
4. Ensuite 16/17/18 selon l'usage prioritaire (images, vidéos ou
   automatisation).
5. 19 et 20 en continu.

---

## 12. Checklist de validation pour chaque futur lot

- Tests unitaires + nouveaux tests de régression (Linux et Wine/Windows).
- `pyflakes convertia_studio tests` et `git diff --check`.
- Test GUI offscreen des écrans modifiés et mise à jour des captures `docs/`.
- Smoke tests sur l'exécutable compilé (CLI audio/image/vidéo).
- Mise à jour `CHANGELOG.md`, `README.md`, `__version__`, puis `release.sh`.
- Vérification de la Release : assets présents, `SHA256SUMS.txt`, archive
  Linux et AppImage (version, `--check-update`).
