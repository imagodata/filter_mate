# AI and data

What the AGENT section of FilterMate sends, to whom, and when. Filtering, exploring, export, favorites and
segmentation run locally in QGIS; connections to your remote data sources still operate as usual.

## In short

- **The agent works with a FilterMate Cloud account.** Its recipes and the Processing algorithms of FilterMate
  need the account too; running them sends nothing to FilterMate Cloud. Filtering, exploring, exporting, favorites and
  the panels you set up by hand need no account. The service keeps an account, a subscription and a usage ledger. No
  plugin telemetry.
- **The model is one of your plan.** FilterMate Cloud forwards the requests of the agent to Anthropic (Claude). The
  plugin holds no provider key: the key of the provider stays on the server.
- **Nothing leaves before you agree.** The chat asks for consent the first time you use the service, and asks again
  when its address changes. Under the agreement, when no legal page of the service is known yet, the link « Read the
  terms of this service » asks that address for its public document when you click it: no account and nothing of your
  project is sent, and nothing else happens.
- **You read what leaves before you agree.** The screen of the consent says it in five sentences, quoted below; this
  page gives the detail.
- **Dictation needs no cloud.** The dictation of your system or Whisper installed on this computer keep the audio on
  it; FilterMate Cloud receives a recording only if you choose it and allow it.

## What a request sends to FilterMate Cloud

The consent (**⋯ → Settings… → Model → What leaves this machine**) says:

- Your requests go to FilterMate Cloud, under its terms. It passes them on to Anthropic, whose model, Claude, answers.
- With each request: your words and the conversation so far; the extent and scale of the map; the names of your
  layers, groups and fields, your filters, styles and selections, and how many objects you drew; your notes; the names
  of your panels, recipes, skills, sources and protected layers.
- While it works: what the agent reads in QGIS to answer you, such as fields, numbers of features, favorites or
  layouts.
- Never sent: the files of your layers and the passwords of your databases. The expert mode alone can send more: what a
  Python code you accepted prints or returns is sent, whatever it holds.
- The last 200 conversations are kept on this computer, in your QGIS profile. You can delete them in the History.

Under the box « Allow attribute values to be sent »: Without it, the agent does not
read the values of your fields. Those already written in your filters and favorites are still sent. When it is ticked,
an image of the map or of a chart can be sent too.

In detail:

| Sent | When |
| --- | --- |
| Your message and the conversation so far (older turns summed up past a budget) | Every request |
| The instructions and the list of tools of the chat (named by references the service puts back), with the names of your skills, of the sources and connectors you turned on and the ids of your database connections | Every request |
| A summary of the project: the CRS, the scale and the extent of the map; for each layer, up to 30, its name, type, number of features, group, filter and style (the kind of style, its color, its field and how many classes, not their values); the names of the fields of the active layer; the links between these layers, up to 12: the names of the two layers and of their fields, and what says it (a relation of the project, the database, a form or a join); how many features are selected and how many objects you drew; what changed since the last request | Every request |
| The titles of your panels and of their widgets, the names of your recipes and the tools they use, the names of the protected layers, what became of the cards of the agent (accepted, refused) and its mode | Every request |
| Project notes you asked the agent to remember | Every request |
| Notes you keep from one project to the next (the *Memory & history* tab of the AGENT settings): those for every project, and those of a layer whose source is in the open project. 3 000 characters at most | With the first request of a conversation, and again when they change. Never when the option is off |
| What the tools of the agent answer: fields and their types, extents, numbers of features, favorites, layouts and their texts, bookmarks, map themes, joins and relations, the results and the messages of Processing, the version of QGIS | When the agent reads them to answer you |
| Field values: statistics by group, a sample of features (20 at most, with their center and their bounds when the agent asks), what lies at a point, the values of a field or of a chart | Only if attribute values are allowed: the consent asks, with the box ticked at first |
| An image of the map or of a chart | Only if attribute values are allowed (a map shows its labels) |
| Values already written in your filters and favorites | A filter with every request, a favorite when the agent reads it: the consent says so |
| What a Python code prints and returns, and its error: 6 000 characters of each at most, your home folder written `~` | Only in the expert mode, off at first, and only for a code you accepted. Whatever it holds, even if attribute values are not allowed |
| An identifier of your request, the same for all its calls, and its kind: one of twelve (a filter, a style, a layout…), read from the tools the agent used, never from your words | Every request, and a dictation through FilterMate Cloud |
| An identifier of the conversation with the model, drawn at random when it starts or is taken up again: it is made from nothing you write, nor from your account or your project | Every request |
| That you asked for more power | That request only |

FilterMate Cloud sends each request on to Anthropic; the terms of Anthropic for its API apply to what it receives.

## What FilterMate Cloud keeps

The requests above go to the service address shown in the settings (by default https://filtermate.cloud), then to
Anthropic. The consent and attribute-sharing choices apply.
The cloud API relays conversation content in memory without storing prompts, responses or GIS data in its database.
It stores technical account/payment identifiers, model names, request dates/states and costs to enforce quotas.
With each call it keeps the identifier and the kind of the request it belongs to, so that your usage reads by request
and not by call. The text of the request is not kept.
When the agent loads a skill of FilterMate, it keeps the name of that skill and the identifier of the call under your
account for 30 days, so that its instructions go only to the agent that asked for them. This does not apply
to skills you write. Closing the account erases these names with the library.
If you explicitly upload an item to the personal Cloud library, the selected filter or recipe and up to three
versions are stored under your account. The confirmation shows the content to be sent. The library stores
filter expressions, descriptions, tags and layer names, or supported recipe steps and their arguments. The
recipe transfer omits the original chat request and the project's live replay settings. Imported items become
local copies. You can delete the Cloud versions separately. Backup copies follow the service's backup retention.
Keycloak stores your account and email; Stripe handles payment details and invoices in its hosted pages.
The server's European location does not by itself establish European processing for these other services.

Sign-in opens your system browser with OAuth PKCE. The personal access and refresh tokens stay in the QGIS
authentication database, bound to the exact service address.
QGIS has a network log (View > Panels > Debugging/Development Tools), which records nothing until you turn it on. While
it records, it shows whole what the agent and the dictation send to FilterMate Cloud: the words, and the token of your
session, valid for a few minutes. Do not share a screenshot or an export of that log. The token that renews the session
and the requests of the account page are not in it.
In **Agent settings → Cloud account**, you can register, sign in, open your identity profile or billing portal,
and sign out. Account changes take effect immediately: signed in again to the same account, the conversation goes on;
with another one it is put away, once the agent has finished the request under way, and the former session is closed at the
service. Where the service offers it, a session lasts for weeks: « Sign out » closes it. Two QGIS on one computer (QGIS 3
and QGIS 4, or two profiles) signed in through a browser where you were signed in to your account on the site share the
session of that browser: signing out of one signs out the other, and the site. QGIS waits fifteen minutes for the
browser, on `127.0.0.1` alone, whether the settings are open or not, until « Cancel ». The page the browser then shows is
written by QGIS on this computer and loads nothing from elsewhere. Where there is no browser to open (a container, a
remote session), the address of the page is shown, to copy into a browser of the same computer. When the service says that
an account created now could not use the agent (no trial, no subscription for sale), FilterMate says it before it opens
the browser, with what the account opens all the same, and asks whether to go on. Signing out needs the master password of
QGIS too: refused, or forgotten, FilterMate asks whether to sign out of QGIS only. The session then stays open at FilterMate
Cloud until you close it in your account on the site, and its entry stays in the QGIS authentication
database, which only its master password opens. The account screen can copy a support
reference for requests such as account closure. It uses your verified email for display without adding it to the usage
database.
New account labels are available in French and English. Existing translations are reused in other locales
where available, with English used for the remaining labels.
Connecting, refreshing the account and opening billing pages make explicit account-related requests.
<!--private-->Cloud registration, data retention and billing require the operator's published terms before public launch;
the implementation starts with sales closed.
<!--/private-->See the [FilterMate Cloud page](https://www.filtermate.cloud/cloud.html).

An earlier version of FilterMate could keep a key of yours for Anthropic, Mistral, OpenAI or another service in the
authentication database of QGIS. The agent no longer uses it. If one is left, FilterMate names the services when you open
the agent settings and asks, once, whether to delete the keys. It deletes nothing without your yes, and your accounts with
these services do not change. One exception: a key an earlier version kept for transcription alone, which nothing reads any
more, is deleted the first time the microphone settings are read.

## What stays on your computer

- **The memory of the agent** is one file, `agent_memory.json`, in the `FilterMate` folder of your QGIS profile. You write its notes yourself in the *Memory & history* tab of the AGENT settings, where you correct and remove them; you can open the file, copy it to another computer or delete it. A note goes to FilterMate Cloud only as the table above says.
- **The conversations**: the last 200, all projects together, are kept in your QGIS profile, in the file
  `filter_mate/agent-conversations.sqlite3`, with what the agent read to answer you. The settings of QGIS hold a copy of
  the current one of your last 20 projects, and what the file could not take yet (another QGIS was using it, the disk was
  full), until it can. *New conversation* keeps the one before. *Save as* gives the new project a copy of its
  conversation; the last 50 copies nothing was said in since are kept beside the 200. **History → Conversations** deletes
  one, or all of them, for good: from the file and from the settings. It tells you when a copy stays in another project,
  and when what was said may stay in the file until FilterMate starts again. Your requests alone are also listed in
  **History → All projects**, until you empty that list.
- **The last reading of your account** is kept in the settings of QGIS, so that the gauge and the models show before any
  request: your units (of the period and of the trial), when the period ends, whether a renewal is under way, the models
  of your account, the state of your subscription, whether a first payment is open or being confirmed, whether the
  service can choose the model for you, whether it takes more power asked for one request, the date of the reading and
  the reference of the session in the QGIS authentication database. Neither your e-mail address nor the list of your
  requests is kept there.
- **Microphone recordings** stay in RAM for at most two minutes. After transcription or cancellation, the recording
  is discarded; FilterMate creates no audio file in the profile or a temporary folder. Recognized text is inserted
  into the draft and enters the conversation only when you press Send.

## Microphone transcription

The microphone never submits an agent request by itself. **⋯ → Settings… → Integrations → Set up the microphone…**
chooses the way, the device and the language, in this order of preference:

- **The dictation of your system** (Windows, macOS): the system types into the request field. FilterMate records and
  sends nothing.
- **Whisper on this computer**, installed from the same dialog after a confirmation: the audio is transcribed locally
  and never leaves the computer.
- **FilterMate Cloud**, once you are signed in and have ticked *Send recorded audio to FilterMate Cloud for
  transcription*. Before it records, FilterMate renews the session of your account if it ended and asks the service
  whether it offers dictation: if not, it says so and records nothing. The recording (a WAV, at most two minutes) and the language hint go to FilterMate Cloud, which has
  it transcribed by its transcription service and counts it in the units of your account. The recording and the text
  are kept nowhere on the server. The request contains no layers, project summary or conversation.
- **A local OpenAI-compatible transcription server**, as an advanced choice: it must already run on this computer;
  these requests bypass network proxies, and no cloud transcription is used as a fallback.

When the microphone records, click it again to stop and transcribe; Esc or Cancel dictation discards the recording or
aborts its upload. Audio uploads never follow redirects.

## What is never sent

The expert mode is the exception to all of this: a Python code you accept can read anything QGIS can, and what it prints
or returns is sent. The question shows the code first; the mode is off until you turn it on.

- Your FilterMate Cloud tokens, except to the service address they were issued for. They are kept in the QGIS
  authentication database, never in a settings file.
- The passwords of your databases: the model names a connection by an id, and its settings stay in QGIS. In a message of
  Processing, of GDAL or of an error, what FilterMate recognises as a password, a token or a key (in an address or in a
  header such as `Authorization`) is masked, and the home folder too; the name of the server or of the database can
  show in it.
- The files of your layers and the vertices of their geometries: the chat reads the layers through QGIS and sends what
  a tool returns. An extent, the center of a feature or an image of the map still tells where they are. Microphone
  audio uses the separate transcription flow described above.

## Other network calls, only when you ask for them

- **Public data the agent fetches:** open data portals (behind the "open data" setting), OpenStreetMap through an
  Overpass server you ticked, elevation and population tiles, basemaps. The request names a place or an area, never
  your own data. When that Overpass server cannot answer, the same request (the same tags and area) goes to the other
  Overpass servers you ticked, two at most, and never to one you did not tick; the question the chat asks names them,
  and its answer says which one gave the features.
- **Downloads after a confirmation:** the segmentation model and its runtime, Whisper and its model, and portable
  Git for sharing favorites.
- **The connectors you turned on** (MCP servers) receive what the agent asks them, and what they answer is sent like
  the answer of any tool.
- **Your own remote layers** (PostgreSQL, WFS, WMS...) are reached by QGIS as usual when you filter them.

## Model in use

The model is one of those of your FilterMate Cloud plan, picked in the AGENT settings; FilterMate adds none of its
own. When the service can choose the model for your plan, « Automatic » is listed with them: FilterMate Cloud then
picks one for each request, and the model that answered is said beside it. When the service names its terms, privacy
policy or legal notice, links to them are shown under the agreement and on the account page, signed in or not.
FilterMate reads where they are when a sign-in starts, and asks nothing of the service before. Until the first sign-in
at an address, a link under the agreement asks for them when you click it; the account page shows none until then. For
the levels of autonomy and the undo of a turn, see [docs/AGENT_MODE.md](AGENT_MODE.md).
