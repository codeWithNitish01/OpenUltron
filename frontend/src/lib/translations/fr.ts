import type { Dictionary } from '../tr';

/** French. */
export const fr: Dictionary = {
  // status and transcript
  'Standby': 'En veille',
  'Listening': 'À l’écoute',
  'Listening for “Ultron”': 'En attente de « Ultron »',
  'Listening · follow-up {s}s': 'À l’écoute · tu peux continuer {s} s',
  'Processing': 'Traitement',
  'Speaking': 'Parle',
  'thinking': 'réflexion',
  'Transcript': 'Conversation',
  'No messages yet': 'Pas encore de messages',
  'You': 'Toi',
  'System': 'Système',
  'Start listening': 'Commencer à écouter',
  'Stop listening': 'Arrêter d’écouter',
  'Interrupt': 'Interrompre',
  'Fresh start.': 'On repart de zéro.',
  'Hands-free is on — say “Ultron”, then speak. You can also press Space or type below.':
    'Mains libres activé : dis « Ultron », puis parle. Tu peux aussi appuyer sur Espace ou écrire ci-dessous.',
  'Hands-free is on — speak anytime without pressing Space. You can also type below.':
    'Mains libres activé : parle quand tu veux, sans appuyer sur Espace. Tu peux aussi écrire ci-dessous.',
  'Press Space, tap the core, or enable Hands-free to speak. You can also type below.':
    'Appuie sur Espace, touche le noyau ou active Mains libres pour parler. Tu peux aussi écrire ci-dessous.',

  // notices
  'Speech recognition: {error}': 'Reconnaissance vocale : {error}',
  'Browser speech recognition unavailable ({error}); using local Whisper.':
    'La reconnaissance vocale du navigateur n’est pas disponible ({error}) ; j’utilise Whisper sur ce PC.',
  'Cloud unavailable, using local model ({error}).':
    'Le cloud n’est pas disponible ; j’utilise le modèle local ({error}).',
  'Ignored “{said}” (my own voice).': '« {said} » ignoré (c’était ma propre voix).',
  'Ignored “{said}” ({why}).': '« {said} » ignoré ({why}).',
  'Ignored “{said}” (not your voice).': '« {said} » ignoré (ce n’est pas ta voix).',
  'No answer: the brain and its backups all failed{reason}. See desktop-services.log.':
    'Pas de réponse : le cerveau et ses solutions de secours ont tous échoué{reason}. Regarde desktop-services.log.',
  "Didn't act on “{said}”: too short to tell it's you. Say a bit more, like “yes, please, Ultron” or “no, cancel that”, or type it.":
    'J’ai ignoré « {said} » : c’est trop court pour savoir si c’est toi. Dis une phrase un peu plus longue, comme « oui, s’il te plaît, Ultron » ou « non, annule ça, Ultron », ou écris-la.',
  'sounded like noise': 'ça ressemblait à du bruit',
  'no “Ultron” wake word — turn it off in Settings to talk freely':
    'tu n’as pas dit « Ultron » ; tu peux désactiver cette obligation dans les Paramètres',
  "Didn't catch that: {error}": 'Je n’ai pas compris : {error}',
  'Microphone unavailable: {error}': 'Le micro n’est pas disponible : {error}',

  // top bar and modes
  'Neural interface · online': 'Interface neuronale · en ligne',
  'Current time': 'Heure actuelle',
  'Vision mode': 'Mode vision',
  'Exit vision mode': 'Quitter le mode vision',
  'Exit vision': 'Quitter la vision',
  'Vision mode: show Ultron anything through your webcam':
    'Mode vision : montre ce que tu veux à Ultron avec ta webcam',
  'Activity log': 'Journal d’activité',
  'Exit voice mode (Esc)': 'Quitter le mode vocal (Échap)',
  'Hands-free': 'Mains libres',
  'Hands-free on': 'Mains libres activé',
  'Hands-free mode: start listening automatically without pressing Space.':
    'Mode mains libres : l’écoute démarre toute seule, sans appuyer sur Espace.',
  'Pilot': 'Pilote',
  'Pilot mode': 'Mode pilote',
  'Pilot mode: tell Ultron what to do and it drives your mouse and keyboard. Esc twice stops it.':
    'Mode pilote : dis à Ultron quoi faire et il utilise ta souris et ton clavier. Appuie deux fois sur Échap pour l’arrêter.',
  'ready': 'prêt',
  'looking': 'regarde',
  'waiting for your yes': 'attend ton oui',
  'done': 'terminé',
  'stopped': 'arrêté',
  'error': 'erreur',

  // system panel
  'System status': 'État du système',
  'health': 'santé',
  'CPU headroom': 'CPU libre',
  'Memory free': 'Mémoire libre',
  'GPU headroom': 'GPU libre',
  'GPU mem free': 'Mémoire GPU libre',
  'Disk free': 'Disque libre',
  'Battery': 'Batterie',
  'Brain link': 'Connexion IA',
  'Brain speed': 'Vitesse IA',
  'Self test': 'Autotest',
  'Model': 'Modèle',
  'Cloud · auto-fallback': 'Cloud · secours local',
  'Local only': 'Local uniquement',
  'Graphics': 'Graphismes',
  'Speed': 'Vitesse',
  'connecting…': 'connexion…',
  '{s} s to first word': '{s} s jusqu’au premier mot',
  'no reply yet': 'pas encore de réponse',
  'Ears': 'Oreilles',
  'Browser': 'Navigateur',
  'Whisper · local': 'Whisper · local',
  'Voice': 'Voix',
  'Uptime': 'Temps d’activité',

  // now, self test and bug bounty panels
  'What Ultron is doing': 'Ce que fait Ultron',
  'Now': 'Maintenant',
  'Nothing yet. Ask me to do something.': 'Rien pour l’instant. Demande-moi quelque chose.',
  '{n}s ago': 'il y a {n} s',
  '{n}m ago': 'il y a {n} min',
  '{n}h ago': 'il y a {n} h',
  '{state} · {n} checks · {s} s': '{state} · {n} vérifications · {s} s',
  'Running': 'En cours',
  'Done': 'Terminé',
  'passed': 'réussi',
  'failed': 'échoué',
  'Bug bounty': 'Bug bounty',
  'Hunt': 'Recherche',
  '{n} findings': '{n} découvertes',
  'No findings yet': 'Aucune découverte pour l’instant',
  'critical': 'critique',
  'high': 'élevé',
  'medium': 'moyen',
  'low': 'faible',
  'info': 'info',

  // chat bar and tool menu
  'Tools': 'Outils',
  'No matching tool.': 'Aucun outil ne correspond.',
  'Enable {tool}': 'Activer {tool}',
  'assistant': 'assistant',
  'pc': 'PC',
  'desktop': 'bureau',
  'browser': 'navigateur',
  'bugbounty': 'bug bounty',
  'self dev': 'Ultron lui-même',
  'sentinel mode': 'apparence',
  'Message Ultron': 'Message pour Ultron',
  'Type a command…': 'Écris une commande…',
  'Send': 'Envoyer',

  // activity log
  'Activity': 'Activité',
  'Close activity log': 'Fermer le journal d’activité',
  'Every tool Ultron used, newest first. Secrets and codes are hidden.':
    'Tous les outils utilisés par Ultron, du plus récent au plus ancien. Les secrets et les codes sont masqués.',
  'Nothing yet.': 'Rien pour l’instant.',

  // support card
  'Support Ultron ♥': 'Soutenir Ultron ♥',
  'Supporters join the Hall of fame ♥': 'Ceux qui soutiennent Ultron entrent au Panthéon ♥',
  '⭐ Star on GitHub': '⭐ Étoile sur GitHub',

  // settings
  'Settings': 'Paramètres',
  'Ultron settings': 'Paramètres d’Ultron',
  'Close settings': 'Fermer les paramètres',
  'Accessibility': 'Accessibilité',
  'ADHD mode (short answers, the next step first, one step at a time)':
    'Mode TDAH (réponses courtes, d’abord la prochaine étape, une étape à la fois)',
  'Theme': 'Thème',
  'Ultron red': 'Rouge Ultron',
  'Neon blue': 'Bleu néon',
  'Arc cyan': 'Cyan',
  'Crimson': 'Cramoisi',
  'Gold': 'Or',
  'Emerald': 'Émeraude',
  'Violet': 'Violet',
  'Look': 'Apparence',
  'Orb': 'Orbe',
  'Humanoid (Sentinel hologram, full screen)': 'Humanoïde (hologramme Sentinel, plein écran)',
  'Core': 'Noyau',
  'Neural orb (red dust cloud, reacts to every state)':
    'Orbe neuronal (nuage de poussière rouge, réagit à chaque état)',
  'Classic web (lighter, no WebGL)': 'Toile classique (plus légère, sans WebGL)',
  'Brain': 'Cerveau',
  'Cloud first (fast, free, auto-fallback)': 'Cloud d’abord (rapide, gratuit, secours local)',
  'Local only (private, slower)': 'Local uniquement (privé, plus lent)',
  'Speech recognition': 'Reconnaissance vocale',
  'Instant (browser, live captions; audio goes to Microsoft/Google)':
    'Instantanée (navigateur, sous-titres en direct ; le son est envoyé à Microsoft/Google)',
  'Private (local Whisper, ~2–4 s slower)': 'Privée (Whisper sur ce PC, ~2–4 s plus lente)',
  'Language you speak': 'Langue que tu parles',
  'Voice engine': 'Moteur vocal',
  'Ultron (deep, metallic)': 'Ultron (grave, métallique)',
  'Instant (browser neural voices)': 'Instantané (voix neuronales du navigateur)',
  'Kokoro (local, ~3 s per sentence)': 'Kokoro (local, ~3 s par phrase)',
  'Auto (best British voice)': 'Automatique (la meilleure voix britannique)',
  'George — British male': 'George — homme, britannique',
  'Lewis — British male': 'Lewis — homme, britannique',
  'Emma — British female': 'Emma — femme, britannique',
  'Isabella — British female': 'Isabella — femme, britannique',
  'Adam — American male': 'Adam — homme, américain',
  'Michael — American male': 'Michael — homme, américain',
  'Heart — American female': 'Heart — femme, américaine',
  'Bella — American female': 'Bella — femme, américaine',
  'Speaking speed': 'Vitesse de la voix',
  'Replies': 'Réponses',
  'Short and snappy': 'Courtes et directes',
  'Detailed': 'Détaillées',
  'Ultron calls you': 'Ultron t’appelle',
  'Created by (stays on this PC)': 'Créé par (reste sur ce PC)',
  'Your name': 'Ton nom',
  'Pause before Ultron answers': 'Pause avant la réponse d’Ultron',
  'Interrupt Ultron by talking over it (best with headphones)':
    'Interrompre Ultron en parlant par-dessus (mieux avec un casque)',
  'Mic sensitivity': 'Sensibilité du micro',
  'Noisy room': 'Pièce bruyante',
  'Low': 'Faible',
  'Normal': 'Normale',
  'High': 'Élevée',
  'Quiet room': 'Pièce calme',
  'Hands-free (start listening automatically without pressing Space)':
    'Mains libres (l’écoute démarre toute seule, sans appuyer sur Espace)',
  'Say “Ultron” to start (follow-ups within 30 s don’t need it)':
    'Dire « Ultron » pour commencer (inutile si tu continues dans les 30 s)',
  'Your voice': 'Ta voix',
  'Record my voice': 'Enregistrer ma voix',
  'Reset my voice and start fresh': 'Effacer ma voix et repartir de zéro',
  'Owner lock': 'Verrou du propriétaire',
  'Lock this Ultron to me': 'Réserver cet Ultron à moi seul',
  'On, only this window can change or restart Ultron. A copied build has no key, so it can’t claim to be yours. Off, Ultron runs open for anyone.':
    'Activé, seule cette fenêtre peut modifier ou redémarrer Ultron. Une copie n’a pas la clé, elle ne peut donc pas se faire passer pour la tienne. Désactivé, Ultron est ouvert à tout le monde.',
  'Phone': 'Téléphone',
  'Pair my phone': 'Associer mon téléphone',
  'On the phone: Ultron, Settings, Your PC, Linked to my PC, Scan the QR code. The phone also gets your AI keys (nothing else), so keep this code to yourself.':
    'Sur le téléphone : Ultron, Settings, Your PC, Linked to my PC, Scan the QR code. Le téléphone reçoit aussi tes clés d’IA (rien d’autre), alors garde ce code pour toi.',
  'PC address:': 'Adresse du PC :',
  'install Tailscale, sign in, then press Pair again':
    'installe Tailscale, connecte-toi, puis appuie encore sur Associer',
  'Pairing key:': 'Clé d’association :',
  'Once, in a terminal on this PC:': 'Une seule fois, dans un terminal de ce PC :',
  'Unpair all phones': 'Dissocier tous les téléphones',
  'Unpairing blocks phones from this PC, but AI keys already copied stay on the phone. If a phone is lost, replace your AI keys.':
    'Dissocier empêche les téléphones d’utiliser ce PC, mais les clés d’IA déjà copiées restent sur le téléphone. Si tu perds un téléphone, remplace tes clés d’IA.',
  'Supporter': 'Soutien',
  '♥ Thank you, {who}. New features reach you first, until {date}.':
    '♥ Merci, {who}. Tu reçois les nouveautés en premier, jusqu’au {date}.',
  '♥ Thank you, {who}. New features reach you first.': '♥ Merci, {who}. Tu reçois les nouveautés en premier.',
  'Supporter key': 'Clé de soutien',
  'Add key': 'Ajouter la clé',
  'That key is not valid, or it has run out.': 'Cette clé n’est pas valide ou a expiré.',
  'Supporters get new features about six weeks before everyone else. Everything else stays free.':
    'Ceux qui soutiennent Ultron reçoivent les nouveautés environ six semaines avant les autres. Tout le reste est gratuit.',
  'Replay the setup tour': 'Revoir la visite guidée',
  'Reset to defaults': 'Réinitialiser les paramètres',

  // vision mode
  'Camera unavailable: {error}': 'La caméra n’est pas disponible : {error}',
  '✋ Hold to stop': '✋ Maintiens pour arrêter',
  '☝ Hold to ask': '☝ Maintiens pour demander',
  'Stopped': 'Arrêté',
  'Looking…': 'Je regarde…',
  'Gestures off': 'Gestes désactivés',
  'Gestures on': 'Gestes activés',
  'Gestures failed': 'Les gestes ne marchent pas',
  'Gestures loading…': 'Chargement des gestes…',
  'Vision mode camera': 'Caméra du mode vision',
  'VISION': 'VISION',
  'camera on': 'caméra allumée',
  'no camera': 'pas de caméra',
  'starting camera': 'démarrage de la caméra',
  'Float the camera over other apps while Ultron works':
    'Garder la caméra au-dessus des autres applis pendant qu’Ultron travaille',
  'Full screen': 'Plein écran',
  'Hand gestures and object labels': 'Gestes de la main et noms des objets',
  '✋ hold while I talk: stop': '✋ maintiens pendant que je parle : je m’arrête',
  '☝ hold: “what is this?”': '☝ maintiens : « qu’est-ce que c’est ? »',

  // tour
  'Setup: {step}': 'Configuration : {step}',
  'Step {n} of {total}': 'Étape {n} sur {total}',
  'Welcome': 'Bienvenue',
  'Talking': 'Parler',
  'What I can do': 'Ce que je sais faire',
  'Your screen': 'Ton écran',
  'Ready': 'Prêt',
  "I'm Ultron": 'Je suis Ultron',
  'Your assistant on this PC. I answer questions, run your PC, read your mail, set reminders and check on your system, all by voice.':
    'Ton assistant sur ce PC. Je réponds aux questions, je pilote ton PC, je lis tes e-mails, je crée des rappels et je surveille ton système, le tout à la voix.',
  'This quick setup shows you around and learns your voice, so I only take orders from you. It takes about a minute.':
    'Cette visite rapide te montre l’essentiel et apprend ta voix, pour que je n’obéisse qu’à toi. Elle dure environ une minute.',
  'Talking to me': 'Comment me parler',
  'Start with **“Ultron”**, then ask. For a minute after I answer, just keep talking.':
    'Commence par **« Ultron »**, puis pose ta question. Pendant une minute après ma réponse, tu peux simplement continuer à parler.',
  'Press `Space`, click the orb, or toggle **Hands-free** to listen without pressing a button.':
    'Appuie sur `Espace`, clique sur l’orbe ou active **Mains libres** pour que j’écoute sans appuyer sur un bouton.',
  'Talk over me, or say **“stop”**, to cut me off.': 'Parle par-dessus moi, ou dis **« stop »**, pour m’interrompre.',
  'Prefer typing? Use the box at the bottom.': 'Tu préfères écrire ? Utilise le champ en bas.',
  'Anything that sends, deletes, pays or posts waits for your **“yes”**.':
    'Tout ce qui envoie, supprime, paie ou publie attend ton **« oui »**.',
  'Everyday': 'Au quotidien',
  'Weather, web search, news, reminders, your Google Calendar, a morning brief':
    'Météo, recherche sur le web, actualités, rappels, ton Google Agenda, un résumé du matin',
  '“Ultron, remind me at 6 to call mom”': '« Ultron, rappelle-moi à 18 h d’appeler maman »',
  'Mail': 'E-mails',
  'Reads your unread Gmail and drafts replies; nothing is sent until you say yes':
    'Lit tes messages Gmail non lus et prépare des réponses ; rien n’est envoyé avant ton oui',
  '“Ultron, any new email?”': '« Ultron, j’ai de nouveaux e-mails ? »',
  'Your PC': 'Ton PC',
  'Opens and closes apps and sites, finds and moves files, music and volume, brightness, lock, sleep, startup apps, clean temp files':
    'Ouvre et ferme des applis et des sites, cherche et déplace des fichiers, musique et volume, luminosité, verrouillage, veille, applis au démarrage, nettoyage des fichiers temporaires',
  '“Ultron, open Spotify and turn the volume up”': '« Ultron, ouvre Spotify et monte le son »',
  'Screen and browser': 'Écran et navigateur',
  'Reads what is on your screen, drives a browser (open, click, type, read pages)':
    'Lit ce qui est à l’écran et pilote un navigateur (ouvrir, cliquer, écrire, lire des pages)',
  '“Ultron, what is on my screen?”': '« Ultron, qu’est-ce qu’il y a sur mon écran ? »',
  'Live CPU, memory, graphics and app usage; a full system check scored in percent':
    'Processeur, mémoire, graphismes et applis utilisées en direct ; un contrôle complet du système noté en pourcentage',
  '“Ultron, system check please”': '« Ultron, vérifie le système, s’il te plaît »',
  'Memory': 'Mémoire',
  'Remembers facts you tell it, recalls or forgets them': 'Retient ce que tu lui dis, le retrouve ou l’oublie',
  '“Ultron, remember I live in Pune”': '« Ultron, souviens-toi que j’habite à Lyon »',
  'Itself': 'Lui-même',
  'Runs its own regression tests, checks the health of your PC, and restarts itself':
    'Lance ses propres tests, vérifie la santé de ton PC et redémarre tout seul',
  '“Ultron, run a self test”': '« Ultron, lance un autotest »',
  'Security': 'Sécurité',
  'Bug-bounty recon on programs you are authorized for, with findings and a report':
    'Reconnaissance de bug bounty sur les programmes où tu as une autorisation, avec les découvertes et un rapport',
  '“Ultron, start a bug bounty on example.com”': '« Ultron, commence un bug bounty sur example.com »',
  'Answers only your voice once it has learned it. Reset it any time in Settings':
    'Ne répond qu’à ta voix une fois qu’il l’a apprise. Tu peux l’effacer à tout moment dans les Paramètres',
  '“Ultron, learn my voice” · “forget my voice”': '« Ultron, learn my voice » · « forget my voice »',
  '**Left:** the transcript of what we said.': '**À gauche :** la conversation que nous avons eue.',
  "**Right:** System (CPU, memory, graphics, brain speed), Now (what I'm doing) and Self test.":
    '**À droite :** Système (processeur, mémoire, graphismes, vitesse du cerveau), Maintenant (ce que je fais) et Autotest.',
  "Click a card's title to fold it away.": 'Clique sur le titre d’un panneau pour le replier.',
  '**Top right:** everything I did, and Settings. Settings can reset your voice and replay this tour.':
    '**En haut à droite :** tout ce que j’ai fait, et les Paramètres, où tu peux effacer ta voix et revoir cette visite.',
  "You're set": 'Tout est prêt',
  'Try saying:': 'Essaie de dire :',
  "“Ultron, what's the weather?”": '« Ultron, quel temps fait-il ? »',
  '“Ultron, system check please.”': '« Ultron, vérifie le système, s’il te plaît. »',
  '“Ultron, remind me in ten minutes to stretch.”': '« Ultron, rappelle-moi dans dix minutes de m’étirer. »',
  'Press `Space` or turn on **Hands-free** below the orb to start listening.':
    'Appuie sur `Espace` ou active **Mains libres** sous l’orbe pour que j’écoute.',
  'Later': 'Plus tard',
  'Skip setup': 'Passer',
  'Back': 'Retour',
  'Next': 'Suivant',
  'Finish': 'Terminer',

  // voice setup
  'That was too short. Press record, read the whole sentence, then stop.':
    'C’était trop court. Appuie sur enregistrer, lis toute la phrase, puis arrête.',
  'Learning your voice…': 'J’apprends ta voix…',
  'Done. From now on I only take orders from your voice.':
    'C’est fait. À partir de maintenant, je n’obéis qu’à ta voix.',
  "Couldn't save it: {error}": 'Enregistrement impossible : {error}',
  'Forgotten. I answer any voice until you record again.':
    'Oubliée. Je réponds à toutes les voix jusqu’à ton prochain enregistrement.',
  'I already know your voice. Record again to replace it.':
    'Je connais déjà ta voix. Enregistre-la encore pour la remplacer.',
  'Read each sentence out loud in your normal voice. I use them to tell you apart from my own voice, videos and other people.':
    'Lis chaque phrase à voix haute, avec ta voix normale. Elles me servent à te distinguer de ma propre voix, des vidéos et des autres personnes.',
  'Record': 'Enregistrer',
  'Record again': 'Enregistrer à nouveau',
  'Stop recording': 'Arrêter l’enregistrement',
  '● Recording {s} s · click to stop': '● Enregistrement {s} s · clique pour arrêter',
  'Save as my voice': 'Garder comme ma voix',
  'Reset my voice': 'Effacer ma voix',
  "I can't reach my server yet ({error}), so the sentences aren't here. Trying again every 2 seconds.":
    'Je n’arrive pas encore à joindre mon serveur ({error}), donc les phrases ne sont pas là. Nouvel essai toutes les 2 secondes.',
  'Fetching the sentences to read…': 'Chargement des phrases à lire…',

  // brain mode
  'Local': 'Local',
  'Cloud': 'Cloud',
  'Hybrid': 'Hybride',
  'Mode': 'Mode',
  'checking…': 'vérification…',
  'your provider': 'ton fournisseur',
  'the local model': 'le modèle local',
  'Cloud · {provider}': 'Cloud · {provider}',
  'Hybrid · local {model}': 'Hybride · {model} en local',
  'No brain reachable': 'Aucun cerveau joignable',
  'Local only: answers come from {model} on this PC right now. A vision question still posts its picture to the cloud when a vision key is set.':
    'Local uniquement : en ce moment, les réponses viennent de {model} sur ce PC. Une question avec image envoie quand même l’image au cloud si une clé de vision est définie.',
  'Cloud only: prompts go to {provider}; there is no local model to fall back on.':
    'Cloud uniquement : les messages vont à {provider} ; il n’y a pas de modèle local en secours.',
  'Hybrid: {provider} answers first; {model} answers when it is unreachable.':
    'Hybride : {provider} répond en premier ; {model} répond quand il est injoignable.',
  'Activity log: every tool Ultron used, newest first, with secrets hidden':
    'Journal d’activité : tous les outils utilisés par Ultron, du plus récent au plus ancien, avec les secrets masqués',
  'Settings: look, voice, language, privacy and which AI answers':
    'Paramètres : apparence, voix, langue, confidentialité et quelle IA répond',
  'Vision mode: show Ultron anything through your webcam (one frame per question).':
    'Mode vision : montre ce que tu veux à Ultron avec ta webcam (une image par question).',
  'Start listening (Space)': 'Commencer à écouter (Espace)',
  'Tools menu: everything Ultron can use, switched on or off. Type / to filter.':
    'Menu des outils : tout ce qu’Ultron peut utiliser, activé ou désactivé. Tape / pour filtrer.',
  'How Ultron looks on screen: the orb, or the full-screen humanoid sentinel.':
    'L’apparence d’Ultron à l’écran : l’orbe, ou la sentinelle humanoïde en plein écran.',
  'The orb renderer. Neural orb is the WebGL particle cloud; Classic web is lighter and needs no WebGL.':
    'Comment l’orbe est dessiné. L’orbe neuronal est le nuage de particules WebGL ; la toile classique est plus légère et se passe de WebGL.',
  'Cloud first asks the free cloud router first and falls back to the local Ollama model. Local only never sends your prompt off this PC (slower).':
    'Cloud d’abord interroge le routeur cloud gratuit, puis le modèle local d’Ollama s’il échoue. Local uniquement n’envoie jamais ton message hors de ce PC (plus lent).',
  'How your speech becomes text. Instant uses the browser recognizer (fast, audio goes to Microsoft/Google). Private runs Whisper locally (2–4 s slower, nothing leaves this PC).':
    'Comment ta voix devient du texte. Instantanée utilise la reconnaissance du navigateur (rapide, le son est envoyé à Microsoft/Google). Privée utilise Whisper en local (2–4 s plus lente, rien ne quitte ce PC).',
  'The language you speak to Ultron in. Hindi makes Ultron reply in Hindi.':
    'La langue dans laquelle tu parles à Ultron. Avec le hindi, Ultron répond en hindi.',
  'How Ultron sounds. Ultron is the deep metallic voice, browser is instant neural voices, Kokoro is local (~3 s per sentence, private).':
    'La voix d’Ultron. Ultron est la voix grave et métallique, le navigateur a des voix neuronales instantanées, Kokoro est local (~3 s par phrase, privé).',
  "How long Ultron's spoken answers are: short and snappy, or detailed.":
    'La longueur des réponses parlées d’Ultron : courtes et directes, ou détaillées.',
  'While Ultron is speaking, start talking to interrupt it. Works best with headphones.':
    'Pendant qu’Ultron parle, commence à parler pour l’interrompre. Marche mieux avec un casque.',
  'Ultron starts listening on its own after each reply, without pressing Space or the mic button.':
    'Ultron se remet à écouter tout seul après chaque réponse, sans appuyer sur Espace ni sur le bouton du micro.',
  'Only start listening when you say “Ultron”. Follow-up questions within 30 seconds don’t need it again.':
    'Il n’écoute que quand tu dis « Ultron ». Pour les questions posées dans les 30 secondes qui suivent, ce n’est plus nécessaire.',
  'This PC is ready for your phone (port {port}).': 'Ce PC est prêt pour ton téléphone (port {port}).',
  'Tailscale needs your OK once:': 'Tailscale a besoin de ton accord une seule fois :',
  'open its page': 'ouvre sa page',
  ', allow it, then press Pair again.': ', autorise-le, puis appuie encore sur Associer.',
  'Another app already uses this PC’s Tailscale address, so Ultron left it alone. Your phone can’t connect until that app gives it up.':
    'Une autre appli utilise déjà l’adresse Tailscale de ce PC, donc Ultron n’y a pas touché. Ton téléphone ne pourra pas se connecter tant que cette appli ne l’aura pas libérée.',
};
