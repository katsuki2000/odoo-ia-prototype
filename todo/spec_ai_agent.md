Analyse de mise en place IA avec interface enrichie
Décision
Choix
Architecture
Hybride, comme Odoo 19/20 : app « AI » pour la configuration des agents, chat dans Discuss (plein écran + fenêtres flottantes natives)
Module
Module principal autonome miro_ai_agent Les dépendances lourdes ou optionnelles passent par des modules ponts (section 2)
Dépendances Odoo
base, web, mail, bus, web_editor (installé automatiquement dans toute base qui a web)
Fournisseur LLM
N'importe quel endpoint compatible OpenAI (Ollama local compris)
Affichage des données
Vue Odoo intégrée au message (liste, graphique, pivot, fiche), construite à partir de ce que l'agent a réellement lu

1. Périmètre
Lot 1 (lecture seule)
App AI : agents (Instructions, Skills, Knowledge), menu Configuration, réglages du fournisseur. Au lot 1, les sources de l'onglet Knowledge sont les fichiers téléversés sur l'agent (section 4).
Discuss : catégorie « AI » dans la barre latérale, une conversation = un canal, écran d'accueil avec suggestions, panneau de l'agent à droite (4 onglets, lecture seule pour les utilisateurs).
Réponse asynchrone (cron) avec indicateur « en train d'écrire » et étapes en direct (option Show Steps).
Skill « Search Database » (lecture ORM), vérification des réponses, vue de données intégrée, sources citées.
Menu + du composeur : pièces jointes (natif) + réglages de session Show Steps et Think Longer.
Icône dans la barre du haut : ouvre la dernière conversation IA dans une fenêtre flottante, ou en crée une.
Écriture assistée dans l'éditeur HTML (avancée depuis le lot 4, section 14) : gain visible pour tous, indépendant du reste.
Suivi des appels : jetons et modèle utilisé, enregistrés sur chaque run.
Lots suivants (détaillés aux sections 12 à 16)
Lot 2 : skills en écriture, cartes de confirmation, Auto-Approve, sous-agents.
Lot 3 : triggers, actions serveur AI, default prompts sur les fiches.
Lot 4 : live chat, serveur MCP, Web Search, Generate Image, Self Update, dictée, sources Knowledge supplémentaires.
2. Modules et structure
Module
Dépend de
Installation
Lot
miro_ai_agent
base, web, mail, bus, web_editor
Manuelle
1, 2
miro_ai_agent_automation
miro_ai_agent, base_automation
auto_install
3
miro_ai_agent_livechat
miro_ai_agent, im_livechat
auto_install
4
miro_ai_agent_mcp
miro_ai_agent
Manuelle 
4

Les modules ponts évitent d'imposer base_automation (et donc sms, resource) ou im_livechat (et donc rating, digest, utm) à toutes les bases.
miro_ai_agent/
  __manifest__.py
  controllers/main.py            new_conversation, session_settings, generate_text (éditeur)
  data/
    miro_ai_agent_data.xml       agent par défaut + son partenaire (noupdate)
    miro_ai_tool_data.xml        outils déclarés (xml_id)
    miro_ai_skill_data.xml       skill « Search Database »
    ir_cron_data.xml             cron de réponse
  engine/                        recopié de miro_ai puis adapté (voir section 3)
  models/
    miro_ai_agent.py
    miro_ai_skill.py
    miro_ai_tool.py
    miro_ai_knowledge.py         source + passages (pgvector)
    miro_ai_run.py               file d'attente et trace d'exécution
    discuss_channel.py
    discuss_channel_member.py    (si nécessaire pour l'indicateur de frappe)
    mail_message.py
    res_config_settings.py
  security/
    miro_ai_agent_security.xml   groupes, règles
    ir.model.access.csv
  views/
    miro_ai_agent_views.xml      <tree>, <form>, kanban (Odoo 17 : <tree>)
    miro_ai_skill_views.xml
    res_config_settings_views.xml
    miro_ai_menus.xml
  static/src/
    discuss/                     patches Discuss (catégorie, thread, accueil, panneau)
    message/                     rendu de ai_payload (vue de données, sources, étapes)
    composer/                    menu + et réglages de session
    systray/                     icône de la barre du haut
  tests/
  i18n/
3. Code recopié depuis miro_ai
Il s’agit du module de l’IA privée
Source miro_ai
Usage dans miro_ai_agent
Adaptation
engine/core/llm.py, deadline.py, text.py, user_time.py
Client LLM, délais
Configuration lue depuis l'agent et ir.config_parameter au lieu de miro.ai.settings
engine/core/evidence.py, engine/core/verification/*, verify_node.py
Vérification des réponses
Inchangé sur le fond
engine/erp_data/connector/*, runtime/*, tools/read_tools.py, tools/langchain_tools.py
Outils de la skill « Search Database »
Outils exposés par nom (clé de miro.ai.tool) ; liste blanche des modèles conservée
engine/erp_data/agent/*
Boucle d'agent
Le prompt système est assemblé à partir des instructions de l'agent et de ses skills ; les outils sont filtrés par skill
engine/erp_data/tools/verify_link.py
Vue de données intégrée
Ajout de view_type, fields, group_by, measure (section 7)
engine/document_rag/attachments/reader.py, vision.py
Lecture des pièces jointes du message
Lit ir.attachment du message au lieu de miro.ai.attachment
engine/document_rag/vectorstore/*, retrieval/*, ingestion/document_loader.py, pdf_loader.py, docx_reader.py
Onglet Knowledge
Passages rattachés à une source d'un agent
models/miro_ai_log.py : _cron_answer_pending, _answer_deadline, _expire_abandoned
Cron de réponse
Porté sur miro.ai.run
time_limit.py
Limites de temps du cron
Inchangé

Non repris : routage documents/système (remplacé par les skills), tiroir systray et son JS, miro.ai.log (remplacé par le canal et ses messages), miro.ai.settings (remplacé par l'agent et res.config.settings), miro.ai.attachment (pièces jointes natives), synchronisation Google Drive (lot 4).
Les tests pytest du moteur concernés (tests/core, tests/erp_data, tests/document_rag) sont recopiés avec le code.
4. Modèle de données
miro.ai.agent
Champ
Type
Note
name
Char, requis, traduisible


description
Char, traduisible
Sous-titre (« I'm your Odoo sidekick… »)
partner_id
Many2one res.partner, requis, ondelete='restrict'
Identité du bot dans Discuss, créé dans create() ; l'avatar de l'agent est celui du partenaire
instructions
Html
Prompt système
llm_model
Char
Vide = modèle par défaut des réglages
skill_ids
Many2many miro.ai.skill


knowledge_ids
One2many miro.ai.knowledge


restrict_to_knowledge
Boolean
Répond uniquement à partir des sources
prompt_suggestions
Text, traduisible
Une suggestion par ligne, affichées à l'accueil
group_ids
Many2many res.groups
Vide = tous les utilisateurs internes
active, sequence





Agent par défaut livré en données (miro_ai_agent.agent_default, noupdate="1"), avec la skill « Search Database ».
miro.ai.tool
Outils déclarés en XML, liés au code par une clé.
Champ
Type
Note
name
Char, traduisible


technical_name
Char, requis, unique
Nom de la fonction outil dans engine/
description
Text
Description envoyée au LLM
is_write
Boolean
False pour tout le lot 1 ; le lot 2 utilisera ce champ pour exiger la confirmation

miro.ai.skill
Champ
Type
Note
name
Char, requis, traduisible


instructions
Text
Ajoutées au prompt système quand la skill est active
tool_ids
Many2many miro.ai.tool


active
Boolean



Skill livrée : skill_search_database (outils list_models, fields_get, search, search_read, search_count, read, read_group, name_search).
miro.ai.knowledge et miro.ai.knowledge.chunk
L'onglet Knowledge de l'agent est le RAG de l'agent : on y ajoute des sources, chacune passe de « en cours » à « indexée », et l'agent y cherche les passages utiles. L'option « Restreindre aux sources » l'oblige à ne répondre qu'à partir d'elles. 
Le moteur est celui de miro_ai, recopié : découpage, OCR, embeddings pgvector et recherche plein texte.
Types de sources :
Odoo 19/20
Chez nous 
Lot
Fichier téléversé (PDF…)
Fichier téléversé sur l'agent (ir.attachment)
1
Lien web
Lien web (page téléchargée puis indexée, avec bouton « Réindexer »)
4
Fichier de l'app Documents (Enterprise)
Pièce jointe existante d'une fiche Odoo (ir.attachment)
4
Article de l'app Knowledge (Enterprise)
Dossier Google Drive (synchronisation recopiée de miro_ai)
4

Modèles :
Source : agent_id, name, source_type (file au lot 1 ; url, record_attachment, drive_folder au lot 4), attachment_id (Many2one ir.attachment), state (processing, indexed, error), error_message, active. Bouton « Réindexer ».
Passage : repris de miro.ai.document.chunk (pgvector + recherche plein texte), avec knowledge_id à la place de la source Drive.
L'indexation tourne dans le cron, jamais pendant la requête HTTP.
Sans pgvector : aujourd'hui miro_ai refuse de s'installer si l'extension manque. miro_ai_agent s'installe quand même et la recherche passe en mode plein texte seul (retrieval/lexical.py, déjà présent). Les réglages affichent un avertissement ; les embeddings sont calculés dès que l'extension est disponible (bouton « Réindexer »).
miro.ai.run
File d'attente et trace d'une réponse (remplace le rôle de file de miro.ai.log).
Champ
Type
channel_id
Many2one discuss.channel, ondelete='cascade'
question_message_id
Many2one mail.message
answer_message_id
Many2one mail.message
user_id
Many2one res.users (auteur de la question)
company_id
Many2one res.company (société active au moment de la question)
company_ids
Many2many res.company (sociétés autorisées actives au moment de la question, réinjectées comme allowed_company_ids dans le cron)
agent_id
Many2one miro.ai.agent
state
pending, running, done, error
response_time_ms
Integer
llm_model
Char (modèle réellement utilisé)
prompt_tokens, completion_tokens
Integer (lus dans la réponse du fournisseur, 0 s'il ne les donne pas)
steps
Json (étapes pour Show Steps et le diagnostic)

Extensions
discuss.channel
channel_type : selection_add=[('ai_chat', 'AI Conversation')], ondelete={'ai_chat': 'cascade'} (même mécanisme que im_livechat).
ai_agent_id : Many2one miro.ai.agent.
ai_show_steps, ai_think_longer : Boolean (réglages de session).
Membres d'un canal ai_chat : l'utilisateur et le partenaire de l'agent.
_channel_info() renvoie ai_agent_id et les réglages de session au client.
mail.message
ai_payload : Json (vue de données, sources, confiance, étapes).
Exposé par _message_format_extras() : le JS le reçoit sur le modèle Message sans patch du store. Vérifié dans les sources Odoo 17 : Message.update appelle assignDefined(this, remainingData), qui recopie toutes les clés reçues, déclarées ou non (mail/static/src/utils/common/misc.js). À confirmer au prototype : la réactivité du rendu quand la clé apparaît après coup ; sinon, déclarer ai_payload dans un patch de Message.
Écrit à la création : message_post(..., ai_payload=...) est accepté (seuls model, res_id et subtype sont refusés dans les kwargs).
ir.attachment
miro_ai_text : Text, texte extrait d'une pièce jointe envoyée dans le chat. Il est calculé une seule fois, à la première lecture par le cron, puis réutilisé aux tours suivants (pas de nouvel OCR à chaque tour). Les images gardent leur lecture par le modèle de vision, comme dans miro_ai.
5. Flux d'une question
L'utilisateur poste dans un canal ai_chat.
discuss.channel._message_post_after_hook : si le canal est ai_chat, que l'auteur n'est pas le bot et que le message est un commentaire, on crée un miro.ai.run en pending, puis on lance le cron (ir.cron._trigger()). Aucun appel au LLM dans le hook.
Le cron (copie de _cron_answer_pending) prend le plus ancien run (FOR UPDATE SKIP LOCKED), le passe en running et commit. Il active l'indicateur de frappe du membre bot (_notify_typing).
Exécution avec with_user(run.user_id), allowed_company_ids = run.company_ids, et la langue et le fuseau de l'utilisateur. Le contexte envoyé au LLM contient :
les instructions de l'agent et celles de ses skills ;
l'historique du canal : les N derniers messages, dans un budget total de caractères (constantes recopiées de miro_ai, CHAT_HISTORY_MAX_MESSAGES et la troncature des pièces jointes) ; au-delà, les plus anciens sont retirés en premier ;
le texte des pièces jointes du message (ir.attachment.miro_ai_text, extrait une seule fois) ;
les passages des sources Knowledge.
Boucle d'agent avec les outils des skills de l'agent, bornée par un nombre maximal d'itérations et par le délai de la réponse (mécanisme deadline recopié). À chaque étape :
si ai_show_steps est actif, une notification bus est envoyée (miro_ai_agent/step), avec un commit par étape comme dans le cron actuel ;
l'indicateur de frappe est réémis, car le client le retire au bout de 60 s (OTHER_LONG_TYPING, typing_service.js).
Vérification de la réponse (copiée), puis construction de ai_payload à partir du dossier de preuves.
Le bot poste la réponse : channel.message_post(author_id=agent.partner_id.id, message_type='comment', subtype_xmlid='mail.mt_comment', body=..., ai_payload=...). Le message arrive chez le client par le canal bus natif (discuss.channel/new_message).
Le run passe en done ou en error. En cas d'erreur ou de délai dépassé, le bot poste un message lisible (messages existants de miro_ai).
Parallélisme et prérequis d'infrastructure
Odoo n'exécute jamais deux fois en même temps le même ir.cron (la ligne du cron est verrouillée pendant son exécution). Un seul cron de réponse ne bloque donc qu'un fil de cron, mais il traite les questions une par une : c'est la latence qui pose problème, pas la saturation.
Pour répondre à plusieurs questions en parallèle, le module livre N crons de réponse identiques (cron_answer_1 … cron_answer_N, xml_id). N est fixé dans les réglages (1 par défaut) : les crons au-delà de N sont archivés. Chaque cron prend un run différent grâce à SKIP LOCKED.
Prérequis à documenter  : max_cron_threads ≥ N + 1 (Odoo met 2 par défaut), pour qu'un fil reste libre pour les autres crons (mails, factures, stock).
La file est plafonnée : au-delà, le bot répond tout de suite que l'assistant est occupé.
6. Interface 
Élément
Implémentation
Référence Odoo 17 
Catégorie « AI » dans la barre latérale
Patch de DiscussApp (nouvelle DiscussAppCategory ai_chat) et de Thread._insert (les threads ai_chat vont dans cette catégorie) ; + crée une conversation
im_livechat/static/src/core/web/discuss_app_model_patch.js, thread_model_patch.js
Tri par activité récente
Patch de DiscussAppCategory.sortThreads
discuss_app_category_model_patch.js (livechat)
Nom de la conversation
Titre généré à partir de la première question (renommable, action rename-thread native)


Écran d'accueil
Thread vide : avatar, nom et description de l'agent, suggestions cliquables qui remplissent puis envoient le composeur
Composant Thread
Panneau de l'agent
Action de thread miro-ai-agent dans threadActionsRegistry, avec un composant AgentPanel (onglets Instructions, Skills, Knowledge, Triggers). Lecture seule ; bouton « Modifier » (gestionnaires) qui ouvre le formulaire de l'agent
mail/static/src/discuss/core/common/thread_actions.js (ChannelMemberList, AttachmentPanel)
Menu + du composeur
Popover : pièce jointe (natif), interrupteurs Show Steps et Think Longer (écrits sur le canal) ; visible seulement dans un thread ai_chat
composer_patch.js (livechat)
Rendu de ai_payload
Patch du composant Message : vue de données intégrée, sources, badge de confiance, étapes repliables
mail/static/src/core/common/message.js
Étapes en direct
Abonnement bus miro_ai_agent/step, état éphémère sur le thread, affiché sous l'indicateur de frappe
Service à l'image de livechat_core_web_service.js
Icône de la barre du haut
Registre systray ; ouvre la dernière conversation IA (mail.thread service open) ou en crée une
chat_window_service.js
App AI (configuration)
Menus et vues standard : Agents (kanban, tree, form à onglets), Configuration > Skills, Outils (mode développeur), Réglages



Le formulaire de l'agent reprend les 4 onglets du panneau : Instructions (Html), Skills (outils + skills), Knowledge (sources + « Restreindre aux sources »), Triggers (vide au lot 1, avec un message « disponible prochainement »).
7. Vue de données intégrée
Côté serveur. verify_link() (recopié) renvoie en plus le type de vue, déduit de la dernière lecture de l'agent :
Dernière lecture
view_type
Paramètres
read_group
graph (ou pivot si plusieurs regroupements)
group_by, measure
search_read, search
list
fields lus
read d'un seul id
form
res_id
search_count
list
Chiffre affiché au-dessus de la vue

Côté client. Le composant AiDataView intègre le composant standard View (@web/views/view) avec resModel, domain, type et context (group_by, graph_measure), en lecture seule, sans panneau de contrôle et avec une hauteur limitée. Le bouton « Ouvrir » appelle doAction en plein écran.
Charge. Une conversation peut contenir de nombreuses vues intégrées, et chacune déclenche ses propres appels de lecture. Pour limiter la charge :
la vue n'est montée que lorsque le message devient visible (IntersectionObserver) ;
seule la dernière réponse affiche sa vue dépliée ; les plus anciennes montrent un bouton « Afficher les données » ;
les vues liste sont limitées à 10 lignes, le bouton « Ouvrir » donne la liste complète.
Modèles sans vue graphique ou pivot. Ce n'est pas un problème en Odoo 17 : quand un modèle n'a pas de vue déclarée, Odoo en génère une par défaut (ir.ui.view._get_default_graph_view, _get_default_pivot_view, _get_default_tree_view). Le group_by et la mesure sont passés par le contexte. Si un type n'est pas disponible malgré tout (modèle non lisible), le composant ne s'affiche pas.
Droits. ai_payload stocke la requête, pas les données. Les données sont relues par le client avec les droits de la personne qui affiche le message. Si le modèle n'est pas lisible pour elle, le composant ne s'affiche pas (même contrôle que _checked_verify_link).
8. Sécurité
Groupes :
group_miro_ai_user : discuter avec les agents autorisés ;
group_miro_ai_manager : configurer agents, skills, sources et réglages. Il implique group_miro_ai_user.
Les outils s'exécutent toujours avec l'utilisateur auteur de la question, jamais en sudo. Le cron ne garde sudo que pour la file et pour poster le message du bot.
La liste blanche des modèles (model_allowed) est conservée.
Clé API : ir.config_parameter, champ visible du seul base.group_system, en écriture seule (comme dans miro_ai).
Les canaux ai_chat sont privés : seuls leurs membres y ont accès (règles natives de discuss.channel).
Un agent avec group_ids n'est proposé et n'exécute de réponse que pour les membres de ces groupes (vérifié dans le hook et dans le cron).
Aucun ID numérique ni chemin absolu : uniquement des xml_id (todo/rules.md).
9. Réglages (res.config.settings, section « AI »)
URL de l'endpoint, clé API, modèle par défaut, délai maximal d'une réponse, nombre maximal d'itérations de la boucle d'agent, nombre maximal de questions en file, nombre de crons de réponse en parallèle (section 5), rétention des traces, activation de la trace de raisonnement. Valeurs dans ir.config_parameter. Les réglages affichent aussi l'état de pgvector (section 4).
10. Tests
Odoo (TransactionCase / HttpCase) :
création d'un agent (partenaire créé) ;
post dans un canal ai_chat (un run créé, aucun appel LLM dans la requête) ;
cron avec un LLM simulé (réponse postée par le bot, ai_payload présent dans message_format) ;
droits (un utilisateur sans accès au modèle n'obtient ni données ni vue intégrée) ;
agent restreint par groupe ;
réindexation d'une source ;
recherche Knowledge sans pgvector (mode plein texte seul) ;
question posée avec plusieurs sociétés actives (le cron lit avec les mêmes allowed_company_ids) ;
pièce jointe lue une seule fois sur deux tours (miro_ai_text réutilisé) ;
jetons et modèle enregistrés sur le run ;
route /web_editor/generate_text surchargée (LLM simulé).
Tour JS : créer une conversation depuis la catégorie AI, cliquer une suggestion, voir la réponse et la vue intégrée, ouvrir le panneau de l'agent.
pytest : tests du moteur recopiés.
11. Découpage et estimation du lot 1 
Tâche
Jours
Squelette du module, recopie du moteur, tests pytest au vert
1
Modèles agent, skill, outil, réglages, vues de l'app AI, sécurité
1
Canal ai_chat, hook, miro.ai.run, cron, réponse du bot
1
Catégorie AI, accueil et suggestions, icône de la barre du haut
1
Panneau de l'agent (action de thread)
1
ai_payload + vue de données intégrée + sources
1
Show Steps (bus), Think Longer, menu +
1
Knowledge : sources téléversées, indexation, restriction aux sources, mode sans pgvector
1
Écriture assistée : surcharge de /web_editor/generate_text
2
Tests, tour, i18n fr, documentation (prérequis max_cron_threads, pgvector)
3
Total
14 j (2 semaines)

12. Lot 2 : actions en écriture (environ 3 semaines)
Contenu
Skills « Create Records » et « Update Records ».
Carte de confirmation (Accepter / Refuser).
Réglage de session Auto-Approve.
Sous-agents.
Modèle miro.ai.pending.action
Champ
Type
Note
run_id
Many2one miro.ai.run, ondelete='cascade'


message_id
Many2one mail.message
Message qui porte la carte
user_id
Many2one res.users
Seul utilisateur autorisé à décider
tool_id
Many2one miro.ai.tool
Outil d'écriture demandé
res_model, res_id
Char, Integer
res_id vide pour une création
values
Json
Valeurs proposées
summary
Text
Résumé lisible affiché sur la carte
state
pending, done, rejected, error


result_res_id, error_message





Flux
Un outil is_write ne s'exécute jamais pendant la boucle d'agent : il crée une action en attente et renvoie à l'agent « en attente de confirmation ».
La carte est rendue à partir de ai_payload : modèle, fiche, tableau champ / valeur actuelle / valeur proposée, boutons Accepter / Refuser.
Accepter appelle une route JSON (/miro_ai_agent/action/accept). L'écriture s'exécute dans la requête HTTP de l'utilisateur, avec ses droits et dans sa transaction, jamais dans le cron. La carte affiche ensuite « Fait », avec un lien vers la fiche.
Refuser passe l'action en rejected. L'agent en est informé au tour suivant par l'historique.
Auto-Approve (booléen ai_auto_approve sur le canal) : l'action est exécutée immédiatement avec les droits de l'auteur, sans carte, mais elle reste tracée.
Garde-fous
Liste blanche des champs modifiables par modèle, avec interdiction par défaut des champs sensibles (company_id, state, champs de droits, écritures comptables validées).
Une action n'est acceptable que par son user_id et tant qu'elle est en pending.
Les valeurs sont revalidées au moment de l'acceptation (la fiche a pu changer entre-temps).
Sous-agents
miro.ai.agent.subagent_ids (Many2many miro.ai.agent). Chaque sous-agent est exposé comme un outil (« demander à <agent> ») avec ses propres instructions, skills et sources.
Profondeur maximale de 1 (un sous-agent n'appelle pas d'autre agent) et délai partagé avec la réponse principale.
13. Lot 3 : automatisations (environ 3 semaines)
Module pont miro_ai_agent_automation (dépend de base_automation, auto_install), sauf les default prompts, qui restent dans miro_ai_agent.
Contenu
Type d'action serveur « AI ».
Onglet Triggers de l'agent.
Default prompts sur les fiches.
Action serveur AI
ir.actions.server.state : selection_add=[('ai', 'AI')], avec les champs ai_agent_id et ai_prompt.
Exécution : l'agent reçoit l'enregistrement courant et le prompt, choisit ses outils et agit. Comme chez Odoo, il n'y a pas de confirmation : les règles métier doivent être codées dans les outils.
L'action met un run en file au lieu d'appeler le LLM dans la transaction qui l'a déclenchée. Le cron l'exécute avec l'utilisateur de l'action, ou celui de l'automatisation.
Triggers
L'onglet Triggers de l'agent est une façade sur les mécanismes natifs :
base.automation pour création, modification, champ date, changement d'étape, d'utilisateur ou d'étiquette ;
ir.cron pour « planifié ».
Créer un trigger depuis l'agent crée l'automatisation et son action serveur AI, liées à l'agent (miro.ai.agent.trigger_ids).
Plafond d'exécutions par trigger et par heure. Au-delà, les runs sont mis en erreur et le gestionnaire est notifié.
Pas de boucle : les écritures faites par une action serveur AI s'exécutent avec le contexte miro_ai_skip_triggers=True, et les automatisations créées depuis un agent ne se déclenchent pas dans ce contexte. Un agent qui modifie une fiche ne relance donc pas son propre trigger.
Default prompts
Modèle miro.ai.default.prompt :
name ;
model_id (vide = tous les modèles) ;
agent_id ;
instructions ;
button_ids (libellé + prompt).
Un bouton IA ajouté au chatter (patch du chatter Odoo 17) ouvre une conversation ai_chat liée à la fiche (ai_res_model, ai_res_id sur le canal). La fiche est donnée en contexte à l'agent, et les boutons de prompts s'affichent à l'accueil.
14. Lot 4 : extensions (environ 2 à 3 semaines)
Fonction
Mise en œuvre 
IA dans le live chat
Module pont miro_ai_agent_livechat (auto_install avec im_livechat). Agent configuré sur les règles du canal im_livechat , à la place du chatbot. Seuls les outils marqués « autorisés aux visiteurs » lui sont proposés. Escalade vers un opérateur humain ou création d'une piste
Serveur MCP
Module miro_ai_agent_mcp, installé volontairement. Intégration d’un serveur MCP : route /mcp qui expose aux clients externes les outils marqués « disponibles en MCP ». Authentification par les clés API d'Odoo 17 (res.users.apikeys, qui gère un scope)
Web Search
Outil qui appelle une API de recherche (fournisseur à choisir)
Generate Image
API image du fournisseur, résultat enregistré en pièce jointe du message
Self Update
L'agent propose des changements à ses propres instructions, toujours avec confirmation, réservé aux gestionnaires
Dictée
Web Speech API dans le navigateur ; Whisper côté serveur en option
Sources Knowledge supplémentaires
Liens web, pièces jointes existantes des fiches, dossiers Google Drive (section 4)

16. Vue d'ensemble
Lot
Durée
Dépend de
1. Socle, chat en lecture seule, RAG, écriture assistée
~5 sem.
—
2. Écriture, confirmation, sous-agents
~3 sem.
1
3. Triggers, actions serveur AI, default prompts
~3 sem.
2 (pour les actions qui écrivent)
4. Live chat, MCP, extensions
~2–3 sem.
1–2
Total
~15–16 sem.




