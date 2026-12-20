# Journal des versions

## 2.17.0 — 20 décembre 2026

Correctifs et finitions (lot 13) :

- la **pochette intégrée** est de nouveau conservée lors d'une conversion
  audio vers **MP4 · AAC** (l'option `-vn` la supprimait) ;
- le **benchmark vidéo** ne remet plus à zéro les pistes sélectionnées ni le
  profil actif ;
- le **profil vidéo** est de nouveau réappliqué lorsqu'on charge une nouvelle
  source, comme sur les pages Audio et Image ;
- les boutons principaux (`NeonButton`) calculent leur largeur en fonction du
  texte et de l'icône : plus de libellé tronqué dans les dialogues, dont
  « Pistes audio et sous-titres » ;
- la comparaison source / sortie (`same_path`) résout les **liens symboliques
  et physiques** pour ne jamais écraser le fichier réel derrière un lien ;
- le **traitement par lot** affiche un **récapitulatif de confirmation**
  (familles, formats, réglages, nombre de fichiers, sortie, remplacements)
  avant de démarrer ;
- la **piste audio marquée « défaut »** de la vidéo source est présélectionnée
  et ses drapeaux `default` / `forced` sont conservés dans la sortie ;
- durées courtes affichées avec une décimale (`1,5 s`), estimation audio en
  Ko/Mio lisible au lieu de `0.0 Mio`, diagnostic enrichi (Qt, numpy, Pillow,
  pillow-heif, rawpy, modules optionnels, locale, écran/DPI, filtres ffmpeg) ;
- textes et intégrations mis à jour : description du dépôt, `MimeType` Linux
  complet, captures Image et Audio rafraîchies, backlog d'améliorations ajouté
  dans `docs/ameliorations.md` ;
- 10 nouveaux tests (dont 6 tests GUI hors écran) ;
- version 2.17.0.

## 2.16.0 — 20 décembre 2026

Audio avancé (lot 12) :

- nouvelle fenêtre **« Traitements audio… »** sur la page Audio, avec un
  résumé des traitements actifs sous le bouton ;
- **extrait** début / fin (secondes ou `mm:ss`) sur les fichiers audio comme
  sur les projets Audacity, avec durée de sortie et poids estimé mis à jour ;
- **fondus** d'entrée et de sortie réglables (en secondes) ;
- **normalisation du volume EBU R128** (`loudnorm`, vrai pic limité à
  −1,5 dBTP) aux cibles −14, −16 ou −23 LUFS, avec retour à la fréquence
  d'échantillonnage d'origine ;
- **vitesse (tempo)** de 0,5× à 2× sans changement de hauteur (`atempo`,
  jusqu'à 0,25×–4× en ligne de commande) ;
- **égaliseur** graves / aigus de −12 à +12 dB ;
- validation des réglages avant conversion (extrait vide, fondus trop longs,
  valeurs hors bornes) avec message explicite ;
- les traitements durables sont enregistrés dans les **profils** et repris
  par le **traitement par lot** ; l'extrait, propre à chaque source, en est
  exclu ;
- ligne de commande : `--start`, `--end`, `--fade-in`, `--fade-out`,
  `--normalize [LUFS]`, `--speed` (tempo audio), `--bass`, `--treble` ;
- repli sans ffmpeg pour l'extrait et les fondus sur les projets Audacity ;
- 17 nouveaux tests sur les réglages, les filtres et les conversions ;
- version 2.16.0.

## 2.15.0 — 12 décembre 2026

Finitions de l'interface vidéo et des sorties :

- le nom du fichier de sortie **suit le format choisi** (`.mp4`, `.webm`,
  `.mkv`…) en conservant le nom personnalisé ; le problème du `.mp4` figé est
  corrigé pour Audio, Image et Vidéo ;
- **lecteur d'aperçu vidéo** : bouton Lire/Arrêter, sauts de −5 s, −1 s, +1 s
  et +5 s, en plus de la barre de position ;
- les cartes de format n'affichent plus la petite extension répétée sous le
  nom du format ;
- **fenêtre récapitulative** des réglages (source, sortie, format, qualité,
  pistes, métadonnées…) avant chaque conversion ;
- extraction d'image vidéo via une petite fenêtre de choix **PNG / JPEG /
  WebP**, avec confirmation d'écrasement ;
- le détail de la vidéo entrante affiche désormais la **cadence en i/s** ;
- version 2.15.0.

## 2.14.0 — 12 décembre 2026

Distribution Linux étendue :

- **AppImage** portable pour toutes les distributions Linux, construite avec
  appimagetool et un runtime type2 épinglés par empreinte SHA-256 ;
- **PKGBUILD Arch Linux / CachyOS** généré à chaque Release avec la version et
  l'empreinte de l'archive Linux ; installation par `makepkg -si` ;
- icône et fichier `.desktop` inclus dans l'archive portable, réutilisés par
  le paquet Debian, l'AppImage et le PKGBUILD ;
- l'installateur Windows reste non signé ; la signature sera ajoutée lorsqu'un
  certificat sera disponible ;
- Flatpak reste une étape ultérieure (runtime/SDK lourds à intégrer à la CI).

## 2.13.1 — 12 décembre 2026

- correction de la vérification des mises à jour dans l'application
  compilée : le bundle de CA de `certifi` est maintenant embarqué, ce qui
  évite l'erreur `CERTIFICATE_VERIFY_FAILED` sous Linux ;
- `certifi` ajouté aux dépendances de compilation Windows et Linux.

## 2.13.0 — 12 décembre 2026

Distribution (lot 10) :

- **installateur Windows Inno Setup** avec raccourcis menu/Bureau et
  désinstalleur (non signé pour l'instant, avertissement SmartScreen) ;
- **paquet Debian/Ubuntu** `.deb` installé dans `/opt/convertia-studio`, avec
  entrée de menu, icône et associations de fichiers ;
- vérification manuelle des mises à jour depuis le pied de fenêtre ou
  `--check-update`, avec ouverture de la page GitHub si une version plus
  récente existe ;
- workflows CI : compilation de l'installateur Windows et du paquet `.deb`,
  publication des deux nouveaux fichiers dans la Release ;
- tests de la comparaison de versions et de l'API de mise à jour, 154 tests,
  version 2.13.0.

## 2.12.0 — 12 décembre 2026

Finitions et robustesse (lot 9) :

- traitement par lot : lorsque des sorties existent, choix explicite
  **Ignorer / Remplacer / Renommer / Annuler** ; le remplacement écrase la
  sortie au lieu de créer `-2`, `-3`… ;
- contrôle de l'espace disque **global** avant un lot, en plus du contrôle de
  chaque fichier ;
- nettoyage automatique des fichiers temporaires `.convertia-*` abandonnés
  depuis plus de 24 h (après un crash) ;
- mémorisation du dernier dossier de sortie de chaque page ;
- fin de conversion signalée par un clignotement de la fenêtre (barre des
  tâches) ;
- export du journal du lot en `.txt` ;
- rapport de crash automatique dans `diagnostics/` avec trace complète, en
  plus du rapport de diagnostic ;
- tests du remplacement, du nettoyage et des rapports de crash, 150 tests,
  version 2.12.0.

## 2.11.0 — 12 décembre 2026

Fiabilité et diagnostic (lot 8) :

- **contrôle de l'espace disque** avant l'écriture audio, image et vidéo :
  une marge de sécurité est réservée et un message explicite invite à libérer
  de la place au lieu de lancer un encodage qui échouera ;
- **rapport de diagnostic** depuis le pied de fenêtre ou `--diagnostic` :
  version, système, chemins et version de ffmpeg, espace libre, encodeurs
  matériels détectés ;
- **ffmpeg épinglé** dans la CI : builds BtbN datés, URL et empreinte SHA-256
  fixes pour Linux et Windows, au lieu de l'archive `latest` mouvante ;
- tests du contrôle d'espace et du diagnostic, 147 tests, version 2.11.0.

## 2.10.0 — 12 décembre 2026

Profils et confort (lot 7) :

- **profils nommés** pour Audio, Image et Vidéo : enregistrement des réglages
  actuels (format, qualité, débit, options) dans un fichier JSON, application
  en un clic, remplacement et suppression ; les profils survivent aux mises à
  jour et sont repris après le chargement d'une nouvelle source ;
- **mémoire de la fenêtre** : taille/position et dernière page ouverte sont
  restaurées au démarrage ;
- bouton **« Ouvrir »** à côté du fichier de sortie des pages Audio, Image et
  Vidéo, ainsi que dans le traitement par lot ;
- les réglages de profil ne contiennent pas la découpe, le recadrage ni les
  pistes, qui dépendent de la source ;
- tests du stockage des profils, 139 tests, version 2.10.0.

## 2.9.0 — 11 décembre 2026

Confort du traitement par lot et veille (lot 6.1) :

- **fichiers déjà convertis** : le lot compare la date de la sortie et de la
  source ; si des sorties sont déjà à jour, une boîte propose de les ignorer
  ou de convertir quand même. Les fichiers ignorés ne sont plus renommés en
  `-2`, `-3`… ;
- **maintien de l'éveil** pendant les conversions, les benchmarks et les
  traitements de lot : inhibition `idle`/`sleep` via `systemd-inhibit` sous
  Linux, `caffeinate` sous macOS et `SetThreadExecutionState` sous Windows,
  avec un verrou partagé et relâché à la fin ;
- **parallélisme** : le nombre de fichiers simultanés se choisit désormais
  dans une liste 1 → 8, sans champ texte ni suffixe supprimable ;
- tests du verrou d'éveil et du saut des sorties existantes, 134 tests,
  version 2.9.0.

## 2.8.0 — 11 décembre 2026

Pistes audio et sous-titres (lot 6) :

- **plusieurs pistes audio** : sélection dans une boîte « Pistes audio /
  sous-titres », conservation de la première par défaut, encodage au même
  codec/débit ou copie de toutes les pistes compatibles ;
- **sous-titres** : sélection des pistes, copie en MKV, conversion du texte en
  `mov_text` pour MP4/MOV et en WebVTT pour WebM ; les sous-titres image (PGS,
  DVD) restent réservés au MKV et sont signalés lorsqu'ils sont ignorés ;
- langues, titres et dispositions « défaut »/« forcé » conservés ;
- options `--audio-tracks`, `--all-audio`, `--sub-tracks`, `--all-subs` ;
- estimation du poids et journal du lot adaptés au nombre de pistes ; les
  avertissements de sous-titres ignorés remontent dans le bilan ;
- la copie de flux accepte désormais plusieurs pistes audio et convertit les
  sous-titres texte si le conteneur cible l'exige ;
- tests multi-pistes MP4/WebM/MKV, 130 tests, version 2.8.0.

## 2.7.0 — 11 décembre 2026

Métadonnées (lot 5) :

- **images** : conservation de l'EXIF, du XMP, du profil ICC et de la
  résolution ; orientation EXIF appliquée puis retirée pour éviter une double
  rotation ; option « Supprimer la position GPS » (IFD GPS et XMP de
  localisation) ;
- **audio** : recopie des tags (titre, artiste, album, année…) et de la
  pochette intégrée vers MP3, M4A/MP4/ALAC et FLAC quand le format les
  accepte ; les tags d'un projet Audacity sont repris ;
- **vidéo** : recopie des métadonnées et des chapitres, y compris en copie de
  flux ;
- options globales `--strip-metadata` et `--strip-gps`, cases correspondantes
  dans les pages Image, Audio et Vidéo ; les réglages sont repris par le lot ;
- les formats qui ne peuvent pas recevoir une pochette (OGG, Opus, WAV, AIFF)
  conservent au moins leurs tags ;
- tests des trois familles, 123 tests, version 2.7.0 ;
- les builds Windows et Linux embarquent le même ffmpeg BtbN (VAAPI, AMF,
  NVENC, QSV), avec repli gyan pour Windows si GitHub est indisponible.

## 2.6.0 — 8 décembre 2026

Accélération matérielle, phase 2 (lot 4) :

- **H.264 matériel** en plus du H.265 : MP4, MOV et MKV peuvent utiliser
  VAAPI, NVENC, QSV ou AMF ; WebM/VP9 reste logiciel ;
- la détection essaie désormais **les deux codecs** par backend et indique
  ceux qui sont réellement utilisables (`--list-gpu`, sélecteur) ;
- **calibration de qualité** : le curseur CRF est converti en QP/CQ avec un
  décalage par backend (VAAPI +4 en H.265 / +5 en H.264, autres +2) pour
  rapprocher le débit du processeur ; l'interface affiche « QP n » quand le
  GPU est actif ;
- le **benchmark** fonctionne aussi en H.264 et affiche le format comparé ;
- le repli processeur et les avertissements restent actifs pour chaque
  fichier, y compris en lot ;
- H.265 10 bits et AV1 matériel restent hors périmètre (le matériel ciblé,
  Polaris/RX 570, ne les encode pas) ; les sorties restent en 8 bits.

## 2.5.1 — 8 décembre 2026

- correction de la détection GPU dans l'application Linux compilée :
  PyInstaller ajoutait son dossier `_internal` à `LD_LIBRARY_PATH`, ce qui
  faisait charger son libstdc++ par le pilote VAAPI et empêchait
  l'initialisation (`GLIBCXX_...` manquant). Les processus ffmpeg/ffprobe
  reçoivent maintenant un environnement nettoyé de ce dossier ;
- ajout explicite des modules matériel et benchmark à la recette PyInstaller.

## 2.5.0 — 8 décembre 2026

Accélération matérielle H.265 (lot 3) :

- **détection réelle** des encodeurs H.265 VAAPI, NVENC, QSV et AMF : chaque
  backend est validé par un micro-encodage (un encodeur seulement listé par
  ffmpeg mais sans pilote est écarté) ;
- **sélecteur** « Accélération » sur la page Vidéo (processeur, automatique ou
  backend détecté) et options `--gpu` / `--list-gpu` en ligne de commande ;
- mappage des réglages de qualité vers QP/CQ selon le backend, avec presets de
  vitesse adaptés ; **AMD** visé en priorité : VAAPI sous Linux, AMF sous
  Windows ;
- **repli automatique** sur le processeur si le backend demandé est absent ou
  si l'encodage matériel échoue, avec un avertissement explicite ;
- **benchmark intégré** (bouton « Benchmark CPU/GPU », option `--benchmark`) :
  même extrait, même qualité, temps et poids comparés pour chaque encodeur ;
- la version Linux embarque désormais un ffmpeg BtbN compilé avec **VAAPI**
  (l'ancien binaire statique ne l'activait pas) ; Windows utilise le ffmpeg
  gyan avec AMF/NVENC/QSV ;
- l'accélération matérielle concerne pour l'instant **H.265 uniquement** ;
  H.264, VP9 et la copie de flux restent inchangés.

## 2.4.1 — 8 décembre 2026

- correction de l'affichage de la ligne « OK : … » sous Windows lorsque la
  sortie est redirigée : le signe `−` (et `≈`) n'existe pas en cp1252. La sortie
  est désormais en UTF-8 pour les pipes/fichiers, et les caractères non
  représentables sont remplacés sur un terminal.

## 2.4.0 — 8 décembre 2026

Performance et confort (lot 2) :

- **copie de flux vidéo** (remux) : une case « Copie rapide — sans
  réencodage » et l'option `--copy` copient les pistes telles quelles quand le
  codec source est accepté par le conteneur cible. Conversion quasi
  instantanée, qualité intacte, découpe alignée sur les images clés ; les
  transformations (taille, cadence, rotation, vitesse) sont désactivées et
  l'audio est supprimé si le conteneur ne l'accepte pas ;
- **traitement par lot en parallèle** : 1 à 8 fichiers à la fois (2 par
  défaut), progression agrégée et annulation toujours immédiate ;
- **cache d'images décodées** : l'aperçu, l'estimation et la conversion d'une
  même image ne la décodent plus qu'une fois ; cache LRU borné en mémoire,
  verrou par fichier pour les conversions simultanées ;
- **estimation vidéo affinée** : après chaque réglage, un court encodage
  d'échantillon (moins de 3 s) mesure le vrai poids du codec choisi, puis
  extrapole ; l'estimation heuristique reste affichée en attendant ;
- **démarrage plus léger** : `rawpy` et `pillow-heif` ne sont chargés qu'au
  premier fichier concerné, le test des encodeurs vidéo attend l'ouverture de
  la page Vidéo et la version de ffmpeg est réutilisée après la détection ;
- correction d'un accès à un libellé inexistant pour les vidéos sans durée
  connue, et fermeture propre des tuyaux ffmpeg (plus d'avertissement de
  ressource).

## 2.3.2 — 7 décembre 2026

Robustesse (lot 1) :

- **annulation** des conversions audio, image et vidéo, y compris le fichier en
  cours d'un lot : bouton « Annuler », arrêt du processus ffmpeg, suppression
  des fichiers partiels (écriture atomique dans un fichier temporaire) ;
- la fermeture de la fenêtre annule la conversion en cours au lieu d'attendre
  ou de laisser un worker derrière elle ;
- lecture de `stderr` dans un thread séparé : plus de blocage possible sur un
  ffmpeg bavard ;
- avertissement d'écrêtage aussi pour FLAC/ALAC, et remontée des avertissements
  d'étirement Audacity ;
- garde-fous mémoire : image source 200 Mpx / sortie 120 Mpx, vidéo 8K, projet
  audio limité à 6 Gio avec avertissement dès 1,5 Gio ;
- gestion des vidéos à **durée inconnue** (découpe et estimation désactivées,
  progression indéterminée) ;
- le CRF et la qualité ne sont plus réinitialisés au changement de format ;
- lanceur Linux : **Wayland pur**, absence de session graphique, dossier
  `noexec` détectés avec un message clair.

## 2.3.1 — 7 décembre 2026

Correctifs de robustesse (lot 0) :

- un fichier audio converti vers sa propre extension (WAV→WAV, FLAC→FLAC,
  MP3→MP3) propose désormais un nom en `-converti` au lieu de la source ;
- dans le traitement d'un dossier, choisir le dossier source comme dossier de
  sortie ne vide plus l'analyse ; les collisions de noms ne tiennent plus
  compte de la casse sous Windows ;
- `--speed` et `--fps` sont validés (0, valeurs négatives ou aberrantes) ;
- l'étirement et le rééchantillonnage des clips Audacity utilisent le ffmpeg
  embarqué, plus seulement celui du PATH ;
- l'aperçu d'une image RAW/HEIC est préparé hors du fil graphique (vignette
  embarquée du RAW quand elle est assez grande), ce qui supprime les gels à
  l'ouverture et au recadrage ;
- plus de fenêtres console fugitives sous Windows lors des appels à
  ffmpeg/ffprobe ;
- bouton « Choisir… » du dossier de sortie désactivé pendant une conversion,
  et formats d'image indisponibles retirés de la liste du lot.

## 2.3.0 — 27 novembre 2026

- **Vidéo** : nouveau format de sortie **MOV** (QuickTime, H.264 + AAC),
  pratique pour Apple et les logiciels de montage.
- **Image** : lecture et écriture **HEIC/HEIF** (photos Apple) via
  `pillow-heif`, avec transparence et qualité réglable.
- **Image** : lecture des **RAW d'appareil photo** (`.raw`, `.dng`, `.cr2`,
  `.cr3`, `.nef`, `.arw`, `.orf`, `.rw2`, `.raf`, `.srw`, `.pef`, `.kdc`…)
  via `rawpy`/LibRaw, avec balance des blancs de l'appareil.
- Grille des formats d'image passée à quatre colonnes pour accueillir HEIC.
- Dépendances `pillow-heif` et `rawpy` ajoutées aux compilations Windows et
  Linux ; tests HEIC/RAW/MOV et conversions de contrôle dans la CI.

## 2.2.1 — 24 novembre 2026

- **Lanceur Linux `ConvertiaStudio.sh`** : vérifie les bibliothèques Qt
  (xcb-cursor, xcb-icccm, xkbcommon-x11, OpenGL/EGL, fontconfig, dbus…),
  détecte la distribution et propose d'installer les paquets manquants avec
  apt, dnf, pacman ou zypper (sudo, ou pkexec en session graphique), puis
  démarre l'application.
- `./ConvertiaStudio.sh --check` diagnostique sans rien installer ;
  `CONVERTIA_NO_INSTALL=1` désactive l'installation automatique.
- Message explicite si la distribution est trop ancienne (glibc).
- L'archive Linux est désormais compilée sur Ubuntu 22.04 (glibc plus
  ancienne) pour démarrer sur davantage de distributions.
- Le lanceur est inclus dans l'archive et documenté dans le README.

## 2.2.0 — 23 novembre 2026

Traitement d'un **dossier entier** :

- bouton « Traiter un dossier… » dans la barre latérale, ou glisser-déposer
  d'un dossier sur la fenêtre ou une page ;
- analyse du dossier (option « inclure les sous-dossiers »), classement des
  fichiers en images / vidéos / audio, extensions non gérées ignorées ;
- une ligne par famille : nombre de fichiers, poids, format de sortie
  modifiable, rappel des réglages repris de la page correspondante
  (qualité image, CRF et audio vidéo, débit et profondeur audio) ;
- dossier de sortie choisi (par défaut `<dossier>/converti`), arborescence
  conservée, aucun fichier source écrasé (suffixes `-2`, `-3` au besoin) ;
- progression globale et par fichier, journal détaillé, annulation, bilan
  des conversions réussies et des échecs ;
- reprend le correctif Linux 2.1.3 (ffmpeg statique et repli sur le système).

## 2.1.3 — 23 novembre 2026

- Correctif Linux : les binaires ffmpeg / ffprobe de l'archive sont désormais
  **statiques** (plus de dépendance aux bibliothèques de la distribution).
- Un binaire embarqué qui ne démarre pas (bibliothèque manquante, binaire
  cassé) est détecté et ignoré au profit du ffmpeg du `PATH` ; le test est
  mis en cache.
- Message d'erreur explicite quand ffmpeg / ffprobe est introuvable ou
  inutilisable.
- La CI Linux teste maintenant une conversion vidéo complète avec
  l'exécutable et les binaires embarqués.

## 2.1.2 — 23 novembre 2026

Section **Vidéo** complète, et nouveau sélecteur de taille pour l'image :

- analyse des vidéos (durée, dimensions, cadence, codecs, débits, poids) ;
- sorties MP4 · H.264, MP4 · H.265, WebM · VP9 et MKV · H.264, avec détection
  des encodeurs disponibles dans ffmpeg ;
- découpe début / fin, repositionnable depuis la vignette de contrôle ;
- tailles HD, Full HD, 2K, Ultra HD 4K, 8K, portrait, carré ou personnalisées,
  avec ajustement (bandes noires) ou remplissage (rognage) ;
- qualité CRF, vitesse d'encodage, cadence, rotation, vitesse de lecture ;
- audio AAC / Opus, copie sans réencodage ou suppression ;
- vignette à la position choisie, extraction de l'image courante en PNG,
  estimation du poids et comparaison avant / après ;
- glisser-déposer routé selon le type réel du fichier (audio, image, vidéo) ;
- ligne de commande : `--video`, `--crf`, `--start`, `--end`, `--fps`,
  `--speed`, `--fill`, `--no-audio`, `--audio-copy`, `--list-video-formats` ;
- image : la taille se choisit désormais dans un panneau (HD → 8K, carré,
  portrait) ou en dimensions personnalisées ; l'aperçu reflète la compression ;
- tests vidéo et conversions de contrôle dans la CI Windows.

## 2.1.1 — 23 novembre 2026

- L'aperçu reflète la compression : il est encodé dans le format cible (JPEG,
  WebP ou PNG) avec la qualité choisie, ce qui montre les artefacts quand le
  curseur descend.
- L'en-tête de l'aperçu rappelle le format et la qualité simulés.

## 2.1.0 — 23 novembre 2026

Section **Image** complète :

- recadrage interactif à la souris, avec proportions prédéfinies (1:1, 4:3,
  3:2, 16:9, 9:16, originale) ;
- redimensionnement en pixels avec conservation des proportions ;
- rotation 90 / 180 / 270° et miroir horizontal ou vertical ;
- compression JPEG, WebP et AVIF avec curseur de qualité ;
- sorties PNG, TIFF et BMP sans perte, transparence conservée ou aplatie sur
  fond blanc selon le format ;
- aperçu du résultat, bascule avant / après, dimensions et poids estimé en
  direct, comparaison du poids avant / après avec écart en pourcentage ;
- ligne de commande étendue : `-Q/--quality`, `--resize`, `--crop`,
  `--rotate`, `--flip-h`, `--flip-v`, `--list-image-formats` ;
- glisser-déposer routé automatiquement vers la page Audio ou Image ;
- Pillow embarqué dans les distributions Windows et Linux.

## 2.0.0 — 21 novembre 2026

Réécriture complète sous le nom **Convertia Studio**.

- interface graphique PySide6 : thème sombre néon, navigation Audio / Image /
  Vidéo, cartes de format animées, glisser-déposer dans toute la fenêtre,
  progression détaillée et journal coloré ;
- 9 formats de sortie : MP4·AAC, M4A·AAC, M4A·ALAC, MP3, OGG·Vorbis, Opus, FLAC,
  WAV et AIFF, avec débit / profondeur PCM / fréquence / mono ;
- entrées élargies : projets Audacity `.aup4` **et `.aup3`** (y compris
  `*unsaved`), plus tout fichier audio ou vidéo (ffmpeg) ;
- support des anciens projets Audacity 3.0–3.3 (deux séquences dans un clip) ;
- étirement de clips rendu avec `rubberband` (hauteur préservée), replis
  `atempo` puis interpolation ;
- exécutable Windows autonome avec ffmpeg embarqué (Wine + PyInstaller) ;
- ligne de commande complète, tests unitaires et générateur de projets de test.

## 1.0.0 — 15 novembre 2026

Première version, en ligne de commande et Tkinter : conversion d'un unique
`.aup4` vers MP4, WAV ou FLAC.
