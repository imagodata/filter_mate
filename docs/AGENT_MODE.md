# Agent mode: foundations

Status: the steps below are in the code, first published in 5.1.0 (experimental). The chat is on by default
(`APP.OPTIONS.AGENT.enabled`, read when the panel opens; a configuration written while it was off is turned on once).
The agent works with a FilterMate Cloud account and nothing else, in the published plugin and in the repository: the
code of the other providers (a personal key for Anthropic, Mistral or OpenAI, a local Ollama model) was taken out on
2026-12-26. The published plugin, the zip of FilterMate Cloud (`scripts/prepare_plugin_zip.sh --cloud`), also leaves out
the texts of the agent (`core/agent/served.py`). For developers of FilterMate; the user guide has a chapter for users
(https://www.filtermate.cloud/guide.html#agent).

## Goal

A paid FilterMate Cloud connection, the only one of the agent, is implemented locally, with browser PKCE sign-in,
QGIS authentication storage, server-enforced quotas and Stripe subscriptions. Sales start closed;
see the [FilterMate Cloud page](https://www.filtermate.cloud/cloud.html) and
[data handling](AI_AND_DATA.md#what-filtermate-cloud-keeps). The server is deployed separately from the QGIS plugin.

An AGENT section, first in the upper stack of the dock, before EXPLORING: the user writes "buildings above 1200 m in the selected commune" and the agent filters.
It works through a FilterMate Cloud account.

| Step | Content | State |
|---|---|---|
| 1. Foundations | Neutral conversation, model adapter, tool catalog, read tools, evaluation bench | done |
| 2. Chat | Panel, Qt transport, session in `QgsAuthManager`, undo of a whole turn | done |
| 3. Free quota | A relay holding a key, for a few free requests (removed on 2026-11-13) | removed |
| 4. Native MCP | A local MCP server for other applications (removed on 2026-12-26) | removed |
| 5. Map context | The map, the layer tree and what changed, sent with each request; style, joins, relations on demand | done |
| 6. Reading the data | Statistics by group, lengths and areas, a sample of features, what lies at a point | done |
| 7. Processing | Find, describe and run the algorithms of QGIS that make layers, undone with the turn | done |
| 8. Style | One symbol, categories, graduated classes, raster ramps, labels, opacity, undone with the turn | done |
| 9. Long conversations | The oldest requests summed up in a few lines past a budget | done |
| 10. Project notes | Facts the user asks the agent to remember, saved in the project, sent with each request | done |
| 11. Editing data | Change, delete (confirmed) and add features, in the edit buffer, never saved by the agent | done |
| 12. Layouts | A print layout of the map added to the project, exported as PDF or PNG (confirmed) | done |
| 13. Project CRS | The CRS of the project and of the map, undone with the turn | done |
| 14. Expert mode | Python code in QGIS, off by default, read and confirmed at each run, not undone | done |
| 15. Vision | The map as an image for the model of the chat, with shared values only | done |
| 16. Modes of the chat | Each tool in a risk class; four modes (Answer, Propose, Act, Auto) on one axis since 5.1.4; "yes for this conversation" | done |
| 17. Widgets | Controls the agent makes for the user (range, ticked values, a number), kept in the project, undone with the turn | done |
| 18. Layer tree | Groups, names of layers and map themes, undone with the turn | done |
| 19. Fields and joins | A field filled by an expression in the edit buffer, a join by a field, undone with the turn | done |

Product decisions: filters apply at once with an "undo this turn"; exports are confirmed; the plugin stays free of
Python dependencies and runs from QGIS 3.22.

## Layout

```
core/agent/                 no QGIS, no Qt, no network (load it alone outside QGIS: core/__init__.py imports QGIS)
  messages.py               Message, parts (text, tool call, tool result, opaque), stream events, errors
  providers/                FilterMate Cloud and the Messages format it speaks: builds requests, parses response bytes
  session.py                AgentSession: what to send next, what to do with a turn
  tool_catalog.json/.py     the tools, as data (the JSON is written by hand)
  tool_executor.py          validates arguments, runs a handler, always answers
  json_schema.py            the JSON Schema subset the catalog uses
  sql_guard.py              checks on filters written by a model
  system_prompt.py          constant, it opens the cached prefix
  chat_engine.py            one request at a time, event-driven, cancellable
adapters/agent/             Qt network transport, key and settings, undo of a turn
ui/widgets/agent_panel.py   the section and its settings dialog (plain text only)
ui/controllers/agent_chat_controller.py   connects the section to the conversation
adapters/public_api/introspection.py   fields, values, trial run, map state, on real layers
filtermate_api/agent_tools.py          the chat tools, on a FilterMateAccessor (accessors/)
scripts/agent_eval.py                  evaluation bench (agent_eval_policy.py: the modes and permissions it plays)
```

## The model

`create_provider` makes the one adapter there is, `FilterMateCloudProvider` (`core/agent/providers/filtermate_cloud.py`).
It wraps `AnthropicProvider` (`anthropic_messages.py`), since the service speaks the Messages format: the instructions,
the descriptions of the tools and the skills leave as references, and the service puts its texts back. Claude goes
through plain HTTP because the official SDK needs Python 3.10 and third-party packages.

An optional [Haiku optimization profile](HAIKU_OPTIMIZATION.md) specializes the instructions for FilterMate,
shortens the tool index and history, compacts tool-result JSON and defaults to low effort. Enable it in the Model tab
with Claude Haiku 5.5. Permissions and tool schemas remain enforced as before.

When `GET /v1/me` says `model_by_request`, « Automatic » is offered: the requests carry `X-Agent-Model: auto` beside a
real model name (one of the `models` of the account: `settings.model_named`), a reasoning effort is sent only when the
user chose one, and `X-FilterMate-Model` names the model that
answered, `X-FilterMate-Model-Why` the reason of the choice (`cloud_usage.MODEL_REASONS`; another word is ignored).
`X-FilterMate-Effort` and `X-FilterMate-Max-Tokens` say what was asked of it; a level lowered for lack of units is said in
the thread. Every request carries `X-Agent-Conversation`, a random identifier made with the provider, so with each
conversation with the model: the service keeps to one level of effort along it. When the service also says `power_more`, a
request of the user may ask for more power (`begin_request(more_power=True)`): all its calls carry `X-Agent-Power: more`,
and the next request does not. « More power for the next request » of the models menu asks for it. The tick goes with the
next request that leaves (`_on_send`), not with a message that waited already; a request of which the service took no call
gives it back (`ChatOutcome.unsent`: a session to open again), and another conversation, project or account drops it
(`_reset_view`). A request sent again after a failure, from its card or with Enter, keeps its identifier and its power. The
service chooses at the first call of a request, so one sent without the tick, then ticked, opens another identifier. A
request that goes on with a design whose skill is loaded already (« build it ») is chosen as an ordinary one: nothing joins
the skill again, so nothing asks for the larger model, and the tick is how to ask for it.

An adapter never touches the network. `build_request` gives URL, headers and body; `new_parser` turns the bytes of the
response into events. The transport is the caller's: `QgsNetworkAccessManager` in the dock (it follows the proxy settings
of QGIS), `urllib` in the bench. `AgentSession` holds no thread, so a Qt transport can drive it from signals.

A profile that used another provider starts on FilterMate Cloud: its model and its address are not taken for those of the
service, and the first save of the settings replaces them. The key it had stored stays in the authentication database of
QGIS, which the user can delete there: FilterMate no longer knows its identifier.

Rules worth keeping:

- Reasoning blocks come back to the model that wrote them, unchanged, as `OpaquePart`. Without its signature a block
  makes the next request invalid. The signature covers what came before the block: when the instructions or the tools are
  not those of the request before, every block leaves the conversation (`AgentSession._open_with`). When a message sent
  before changes (its image gone, its old results shortened, the first requests summed up), the blocks after it leave and
  those before it stay (`add_user_text`, `_shorten_read_results`, `_leave_image_out`). A refusal that says
  `because: "thinking"` takes them all out, and the turn is asked again without a word, twice a request at most
  (`AgentSession.rethinking`); an `inference_refused` that says no reason (a service of before) takes them out too, and ends
  the request.
- A refused turn, or tool calls cut by `max_tokens`, stay out of the history: a call with no result breaks every later
  request.
- Tools and system prompt are constant and serialized in a fixed order: a prompt cache needs identical bytes.
- The token of the session is sent over https, or to this machine. It never appears in a `repr`.

## The chat

- **Consent** is for one server: nothing leaves before the user has chosen a model and agreed, and another address
  of the service asks again. Without attribute values, `field_values`, `layer_statistics`, `sample_features` and
  `identify_at` are not offered; values already written in filters
  and favorites are still sent, and the dialog says so.
- **The session** of the account lives in the QGIS authentication database, which asks for the master password, never in a
  settings file. It is only sent to the service that opened it, and Disconnect removes it. Its access token shows in
  the network log of QGIS if the user turns that log on: `QgsNetworkAccessManager` records a request after its
  preprocessors, and one that took the header away would take it from the request too. The renewals and the account page
  use private managers, which are not recorded. The agent has one account page (`CloudAccountWidget`), kept by the welcome
  (`ui/controllers/agent_welcome_cloud.py`) and lent to the settings while they are open: a sign-in goes on once they are
  closed. The same account (`Session.same_account`, the `sub` of its token) keeps its reference in the database, and with
  it the conversation; a session renewed is waited for by all who need it (`_Renewal`), the service taking each refresh
  token once. It is renewed when its dates say so, and once when the service refuses it (401) while they are good (the clock
  of the computer was put back): the turn is then sent again, at most once for a request of the user
  (`FilterMateCloudProvider.renew_session`), once for a request of the account page and once for a dictation, whose
  recording is sent again (`SpeechRequest`, `renewed`). A token another QGIS of the profile has renewed meanwhile is read
  from the database and used as it is; a renewal refused reads the entry again a second later (`RENEWED_ELSEWHERE_MS`)
  before the session is said over. Another account signed in to while the agent works is
  held in memory (`CloudLogin.hold`) until the request and those queued behind it are done. A session opened and not kept
  in QGIS is closed at the service, unless the one kept may be the same there (the `sid` of their tokens, equal or
  unknown). A session that lasts for weeks (`offline_access`) is asked for only where the public document of the service
  announces it. The same document may say `sales_open` (a boolean: any account can take a subscription now): false and
  without a trial, `CloudLogin.confirm(creates)` asks before the browser opens; absent, nothing is asked
  (`cloud_session.opens_no_agent`). The question of « Connect FilterMate » (`creates` false) is for who may have an account
  already: it says so first, and Yes is the default. Without a browser to open, the sign-in waits all the same, and
  `CloudLogin.address` is shown with « Copy » (`ui/widgets/address_row.py`), under the account and on the welcome, until the
  browser comes back.
- **Timeouts.** A request of the chat waits as long as the timer of the plugin does (`IDLE_TIMEOUT_MS`, 920 s without a
  byte of the answer: the service gives an answer 800 s by default and 900 s at most, and a long parameter of a tool comes in one piece), not
  the 60 s QGIS gives a request by default: QGIS reads its network timeout when the request is made and ignores the one
  of the request itself, so `adapters/agent/qt_transport.py` raises it for that one call
  (`QgsNetworkAccessManager.setTimeout`) and puts it back at once; `setTimeout` writes the option too, so one that was
  not in the profile is removed again. A timeout the user set higher (or 0) stays untouched. Measured on QGIS 3.22, LTR
  and 4.2: a service that answers after 65 s is read to its end.
- **A failure says what happened and what to do** (`ui/controllers/agent_error_texts.py`, `ProviderError.reason`), with
  the button that helps: a silence (*took too long*, *Send it again*), a refused connection, an unknown host or a TLS
  failure (the settings), a model the service does not know (the settings), a 5xx (*not on your side*, *Send it again*), an
  answer cut, empty or unreadable (*Send it again*). Every code the service can answer has its words. A text the service
  does not hold (`agent_text_unknown`) or a 404 does not say which of the two is behind: update FilterMate if the plugin
  manager offers it, else try later; only `plugin_update_required` asks for the update. The first may be a text this
  conversation read (a skill), which goes with each of its requests: *Start a new conversation*. A code without words is
  named, or « HTTP n »; the body of an answer never is (a proxy has pages of its own). *Send it again* is
  offered only where sending again can work; what only the settings fix opens them; a service out for the month, or a
  trial paused while no plan is for sale (`settings.sales_are_closed`, from what the account last read), has no button.
  Offers with no place left are not said closed (`settings.offers_are_full`).
- **A busy service is asked again** (`core/agent/chat_engine.py`): after a 429, a 5xx or 529, an `overloaded_error`
  or `rate_limit_error` in the stream, or a connection reset or timed out, the model turn is sent again, twice at most,
  after the whole `Retry-After` of the server, or 2 s then 6 s without one. The wait is a `QTimer`, the status line
  counts it down, and Stop during it ends the request. Never once text of the turn was shown (it would show twice), nor
  for a refused key, a bad request (400, 404), a used-up quota or a refusal, nor when the server asks to come back in
  more than 90 s (it counts by minute, and says 60 s at most): the failure is shown at once.
- **The same turn sent again is the same request**, to the byte, so it keeps its `X-Request-ID` and the service never runs
  nor counts it twice. When the first send had arrived and only its answer was lost, the second one gets a 409
  (`request_already_submitted`): the thread says that the answer was lost and that the request was counted. The second
  send stays: nothing tells the plugin whether the first arrived, and without it a passing failure would end the request.
- **The longest answer** is the one the service announces for the model (`max_output_tokens` of `/v1/me` or of its
  public document, kept by `settings.remember_service`), else 16,000 tokens. The reasoning is counted in it: *High* is
  offered from 16,000, *Very high* and *Maximum* from 64,000 (`core/agent/providers/effort.py`). An answer cut by its length
  offers *Continue* when words of it were kept; cut in its reasoning or in a call, it left nothing to go on from. Shorter than
  announced, it was shortened by the service because the units left do not cover a longer one: the thread says that
  instead (`_few_units`), without a number the service does not give.
- **A request too large for the service** (2,000,000 bytes) does not leave: its oldest images of the map are taken out of
  the conversation, one after the other, until it fits, and the thread says so (`AgentSession._build`). The reasoning
  written after an image taken out goes with it: the service takes it back only behind the very messages it followed.
- **The last units of a period**: FilterMate Cloud reserves the whole of what a request reads before it answers, so
  a long conversation may ask for more than is left. Its refusal (402) then says both numbers (`left_micro_usd`,
  `needed_micro_usd`). The conversation loses its images and long results, as after a 413, whether the request is kept
  for what it changed or forgotten; the thread gives the two numbers in units and offers to send the request again,
  never by itself. With nothing to leave out, it offers a new conversation. Without the two numbers, the units are said
  to be used up, as before.
- **A request that breaks off keeps what it changed** (`AgentSession.interrupt_request`): after a failure, Stop or a
  refusal, when a tool that changes something ran, the conversation is cut after the last tool results, so every
  call kept has its result (a call that Stop left unrun in its turn is answered "not run"), and a note in that
  message tells the model why the request stopped there, that what those steps changed is in place in QGIS, and not
  to do them again without checking. The thread says how many steps stay (Undo takes them back) and the request does
  not come back in the line: sent again whole, it would do them twice; the user asks the agent to go on. Steps are
  the calls that changed something: readings do not count. A request that changed nothing (nothing ran, readings
  only, calls refused or failed) is forgotten and comes back in the line, to be sent again. So is a request the
  server refused for what it holds (`ProviderError.about_content`), which would fail again with every later one (a
  request the provider of the model itself refuses, too long for it or with an image it cannot read, is one of them
  since 27/12/2026: FilterMate Cloud answers it 422 with the code `inference_refused`, not 502 as an outage, and the
  thread reads « The model did not take this request. »; a 413 makes the conversation shorter), and a
  request stopped by a session that ended or units used up, since fixing the settings starts another conversation: the
  thread then says which steps stay. A request refused for what it holds after steps that changed something does not
  come back in the line either (27/12/2026): the conversation has forgotten it, and sent again whole it would do them
  twice. The thread says which steps stay and to ask only for what is left. The conversation keeps one note of it
  (28/12/2026): how many changes, by which tools, that they are in place unless undone since, and to check before
  making them again; nothing of the request itself. A skill saved by the request is in the profile of the user, which
  the note says: Undo does not remove it. The note is no request: a summary of the conversation keeps it with the one
  before it, and a conversation made of notes alone is not saved nor resumed. The next request follows a message of tool
  results: each adapter sends two messages of the user in a row as one.
- **Redirections are not followed**, since the key is in the headers.
- **Undo this turn** captures every layer before the first change of a request and pushes one `CrossOperation` in the
  automation history: rasters and point clouds get their source back, a layer changed since is left alone, and the
  derived files of the turn stay alive. Stopping a request keeps what was done and it can still be undone.
  A layer counts as added by the turn when the tool of one of its calls added it (`map_coherence.note_added`, read by
  `TurnCheckpoint.end_call`, called by the engine once the tool ran): a layer the user loads while the model thinks, or
  while a tool downloads or computes, stays at undo. Code FilterMate did not write adds what it likes: every layer that
  came while it ran is its own, one the user loaded then included (nothing tells them apart). That is `run_pyqgis`, any
  algorithm that holds QGIS while it runs, and in a task the scripts and the algorithms of other plugins
  (`processing_tools._adds_no_layer`; those of QGIS, GDAL and PDAL add none). Who runs changes without saying when they end
  is compared over the whole turn, as before.
- **Undo never stays stuck, and says what it leaves** (27/12/2026). What can be given back is, the rest is named once and
  the next click takes the turn before; Redo then Undo tries again what a source refused (a database that did not
  answer). One case holds a turn: a layer whose filter or source it moved is being edited, and QGIS changes neither
  then. Those layers are looked for before any filter or source moves; the message says which, nothing is lost by saving
  or discarding its edits first, and `undo_agent_step` answers the model that the request waits. A layer the turn added
  that holds edits the user did not save is not removed (the rule of `remove_layers`) and is left whole, its selection,
  its visibility and its place in the tree included; the rest of the turn is undone. Saved, Redo then Undo removes it.
  Each thing left carries the id of its layer and its reason (`core/agent/undo_report.py`): the words are
  `agent_card_texts.left_as_is` for the user, `undo_report.for_model` for the model. « Changed since » is said only of
  what was.
  A `local_copy` of a layer of features is undone with its source: the layer reads its service again, cut to its work
  area and filtered as it was before the turn, and Redo reads the copy again. For that the file of the copy stays in the
  temporary data until the project closes (it counts in the 20 GB of a project), after an Undo as after `local_copy` with
  action back. The copy an action again replaced is gone: the layer keeps the new one and is named. Edits saved in the
  copy since keep the layer on it: they are counted as QGIS saves them (`stream_copy._hear_commits`), whoever saves, the
  button of the agent included. The image of a web map is not kept by action back: the undo of that step names the layer,
  which stays on its service (opened by its source alone it would no longer be known as a copy).
  Limits, known on 28/12/2026:
  - code that writes the file of a copy without the editing mode of QGIS is not counted as edits saved in it; a save that
    failed and that a transaction took back (« Buffered transaction groups ») is;
  - an error outside of the effects and of the sources (in the history itself) is not caught: the turn counts as undone,
    Redo then Undo takes it again. Putting it back would hold every turn before it at each click;
  - a layer a source refuses is named by each earlier turn that filtered it, and a new request empties Redo, which would
    have tried it again;
  - PostgreSQL may be given a filter with its casts, another text: undone, it is taken for the one asked; Redo may still
    say « changed since » of it;
  - the features selected on a copy have other ids on the service: the selection of before the copy is not put back there.
- **Saving the settings** starts another conversation only when the model, the address of the service, the account or
  the consent changed: the thread is then cleared. Other sources, tools or the sending of values drop
  the engine alone (`_restart_engine`): the thread and what was allowed for the conversation stay, and the next
  request tells the model what the thread holds (the recap).
- **Answers use escaped Markdown** (`ui/widgets/agent_markdown.py`); raw HTML and embedded images are never
  interpreted. Headings, bold, italics, strikethrough, inline/fenced/indented code, nested lists, text checkboxes
  and blockquotes are supported. Tables keep column alignment, header backgrounds and alternating rows; outer
  pipes are optional, escaped pipes and pipes inside code remain cell content. Tables that fit the viewport
  stay tabular; wider ones show each record as a wrapping field/value table. Resizing or changing the theme
  redraws their presentation without changing the original answer. Copying removes the invisible characters
  used to wrap long paths. Link labels can contain bold or inline code.
  Underlined layer links use stable layer ids, so renaming or reordering a layer does not redirect an
  old answer. A click activates the layer, shows the Layers dock, expands its parent groups and scrolls to it using
  the view’s proxy indexes. Hover shows the layer’s group path; ambiguous names need an explicit id link.
- **Outputs can be opened directly**: successful exports, charts saved from their cards and saved projects get a
  file/folder row with an Open folder action. Names and relative Markdown links in answers resolve to the actual
  registered outputs. ZIP exports link the archive, not similarly named old files outside it; multipage layouts
  expose their generated pages or atlas folder. Local paths are retained in the local transcript, omitted from its
  model recap, and restored with their open actions when the project is reopened.
- HTTP(S) links open in the browser only on a click, with the full destination in the hover tooltip. File links
  resolve only to registered outputs; arbitrary local files and application URI schemes stay plain text. A deleted
  layer or missing output gives a status message. Links are also accessible from the keyboard.
- **Conversations resume across sessions** (`core/agent/session_io.py`, `adapters/agent/session_store.py`): the real
  model history is stored separately for each saved project in the QGIS settings, for the latest 20 projects.
  Reopening a project or restarting QGIS resumes it only for the same model, server, account and value
  sharing choice. The first request after restoring always refreshes the project context and shared memory; later
  requests send changes. When the destination differs, the first request receives a recap of the last six requests
  and panel actions (`transcript.recap`), without earlier answers that may contain attribute values.
- **A long conversation is summed up** (`core/agent/compaction.py`): every request sends the whole conversation
  again, so past the history budget (60,000 characters) the oldest requests are dropped, whole, before a new
  one, and the first request kept starts with a few lines saying what each asked, which tools changed what, and
  how its answer ended. Written here, without asking a model. A cut falls only before a request of the user: no
  tool call loses its result. Older tool results are trimmed first, keeping the three most recently used skill
  bodies. Repeated skill loads omit instructions still in the history; compaction names skills to reload when
  their requests are dropped. The prompt cache misses once, then holds again. The thread says so in a note.
- **Inside a request too** (28/12/2026; `AgentSession._shorten_read_results`): when the messages of the request under
  way alone pass the same budget, its results that the model has read, longer than 1,000 characters and older than the
  two it read last, are replaced by the same line. Errors, answers of the user, recent skill bodies, the results of
  tools that write (their ids are needed later) and a result read again once shortened stay whole. Only when what it
  frees is worth a quarter of the budget and twice what must be sent again, from the first result shortened: writing
  the cache again costs more than reading it, and a smaller gain costs units. What comes before that result, earlier
  requests included, is sent unchanged. The reasoning after it goes, as after an image left out; no call to a real
  model has checked that the service takes such a history.
- **A tool that keeps failing** ends the tools of the request: the same three calls with the same errors three times
  in a row, or one tool failing the same way in five turns in a row, whatever its arguments: the values of each call
  are taken out of its error and the rest is compared whole. A success of any call in between starts the count again,
  and a refusal of the user is not a failure. All tools are then taken, not the faulty one alone: the list of tools
  comes first in the request, so changing it would write the whole cache again, and the model could try the same thing
  through another tool. The model answers without tools.
- **A large request is announced**: when the last request of the conversation cost a quarter or more of the units left
  (`cloud_usage.large_request`), one line in the thread says both numbers as the next one leaves, once a conversation.
  Nothing is estimated and nothing waits.
- **Project notes** (`core/agent/project_notes.py`, `adapters/agent/project_notes_store.py`): `add_project_note`
  and `remove_project_note`, tools of the chat alone, keep up to 20 facts of 300
  characters in an entry of the project (`FilterMateAgent/notes`), saved in the `.qgz`. They go with each request
  under a header saying they are data. A note comes back in every later conversation, so a text met in a tool
  result that asked to be kept would come back too: the prompt keeps notes to what the user asks, each note shows
  in the thread with its text, and undoing the turn takes it back (a `notes` effect of the turn).
- **Memory from one project to the next** (`core/agent/memory.py`, `adapters/agent/memory_store.py`; spec
  `docs/superpowers/specs/2026-11-22-agent-local-memory-design.md`, lot 1): notes kept outside the project, in
  `agent_memory.json` of the `FilterMate` folder of the QGIS profile. Two scopes: `user` (every project: a word of
  the trade, a preference) and `source` (a data source, by the signature of the favorites,
  `core/domain/layer_signature.py`: the note comes back in any project that holds a layer of that source). Only a
  table of PostgreSQL or SpatiaLite and a layer of a file (OGR) have one: for the other providers the signature is
  the name the user gave the layer, which a new name would lose and two layers could share. None either for a layer
  held in memory, cut by FilterMate or written by Processing in its temporary folder, nor for a source that is a
  connection string or an address: it may hold a password or a token, and nothing of it is kept. Two files of the
  same name in two folders share their notes, as two tables of the same schema and name do: the tab shows the
  signature. In lot 1 the user writes them in
  the Memory tab of the settings of the agent; the model only reads them, and no tool changes them. They go as a
  part of the context of the request (`request_context.ContextParts.memory`), under a header saying they are
  data: with the first request of a conversation, after a compaction, and when they changed; never in the
  instructions, so the start of a request is the same for everyone. 3,000 characters at most
  (`MAX_MEMORY_BLOCK`): past it keyword matches to the current request go first (including French accents and
  short business abbreviations), then the active layer, notes for every project and other sources, the latest
  first within each priority. The displayed order stays stable when everything fits. Each block replaces earlier
  memory blocks, so a correction or removal in another session supersedes the earlier facts. A last line says how
  many were left. Measured with
  `scripts/agent_request_weight.py --conversation --memory`: an empty memory weighs nothing; a full one costs the
  conversation of the bench +9.6 % (+2.2 % for 643 characters). A note a model proposed while it read attribute
  values (`with_values`, lot 2) is held back once the user no longer shares them. The file is JSON a person can
  correct; one that cannot be read whole, a key this version does not know included, is never written (the tab
  says why): nothing is dropped or corrected in silence. A write holds a lock file, is made on the file as it is at
  that time, then replaces it in one move (through a link, with its permissions). Reads cache immutable memory for
  up to eight files; identity, size, modification and change times are checked every time. Another session's edit,
  atomic replacement or deletion invalidates the cache. Reads are bounded to 1 MB and refuse non-regular files.
  The option `filter_mate/agent/memory` (on by default) stops
  the sending. `scripts/agent_eval.py` plays four words of the trade without and with their note (`vocab_*` and
  `vocab_*_memory`) and prints, for each, how often it passed and the median of the requests sent to the model.
  Measured on 2026-11-22 with qwen3.5:4b, a small local model the bench could still call, three runs each (an order of
  magnitude, not a rate): 12 passes of 12 with the note against 5 of 12 without.
  Over the runs that passed, the median of the requests to the model went from 5 to 4 (cours d'eau permanents) and
  stayed at 4 (logements, cadastre); RD never passed without its note (3 requests with it). Over every run,
  logements went from 14 to 4: without the note the model searched until it gave up. So the note makes the answer
  right far more than it saves requests: the model still reads the layer before it filters, as its instructions
  ask. The criterion of the spec (one request less in the median) is not met.
- **Editing data** (`adapters/public_api/feature_edits.py`): `update_features` (values, or formulas computed on
  each feature), `delete_features` (the user confirms) and `add_features` (WKT, 100 at most) put the layer in
  editing mode and add one named command to its undo stack: nothing is written to the data source, the user saves
  the layer edits or discards them. After the request, the chat offers a separate **Save layer edits** confirmation.
  It names the layers, including transaction companions, and includes any manual edits still pending there.
  Declining keeps the buffer; saving makes those data edits no longer undoable from the chat. The option to hide
  project-save suggestions never suppresses this confirmation. Features are chosen by a QGIS expression and/or the selection (all of them
  only with the expression `true`), 100 000 at most. A value is converted to the type of its field first (QGIS
  would take "abc" in an integer field and fail at saving); keys, joined and virtual fields are not written.
  The turn keeps the index of the undo stack before its first edit of a layer; undoing the turn steps back over its
  commands, and is refused on a layer saved, discarded or edited by the user since. `describe_layer` says whether
  a layer is being edited and holds unsaved changes.
  Checked on GeoPackage (`check_agent_tools.py`) and on a PostGIS table (`check_agent_edits_postgis.py`: the key
  refused, nothing in the table before the user saves, then the values and the point added there with their
  types and CRS) and on a WFS-T layer served by QGIS Server (`check_agent_edits_wfst.py`: the GeoPackage behind the
  server read directly, unchanged until the layer is saved, then holding every change).
  QGIS filters no layer in editing mode, so a turn that filters and edits a layer is undone edits first
  (`TurnCheckpoint._move`): a layer the turn itself put in editing mode, back at the start of its undo stack with
  nothing else pending, leaves it (`turn_effects._closable`) and takes its filter back. Its undo stack goes with the
  editing mode: applying that turn again brings the filters back and says the edits were left. A layer the user was
  editing stays in editing mode with their edits. `remove_layers` refuses a layer with unsaved edits (undoing the
  turn would bring it back without them); the joins of other layers to a layer removed, and the relations of the
  project that cite it, come back with it at undo.
- **Layouts** (`adapters/public_api/layouts.py`): `create_layout` adds a print layout to the project (A4, A3, A5
  or Letter, landscape or portrait): a map of the layers checked in the tree or of those given, framed on an
  extent, a layer, the map view or the layers shown, with a title, a legend, a scale bar and a north arrow. The
  user finishes it in the layout designer; undoing the turn removes it (a `layout` effect keeps its XML, redoing
  reads it again). `export_layout` writes one as PDF or PNG into a sub-folder of the export root, never a path
  of the model, and is confirmed by the user like `export_layers`. `map_context` lists the layouts.
  `open_layout` opens one in the layout designer, in front, for the user to finish; `preview_atlas` turns the
  pages of its atlas preview (first, previous, next, last), turning the preview on in its open designer. Both
  are tools of the chat alone (a window is needed) and change nothing of the project.
- **Project CRS**: `set_project_crs` takes an authid, an EPSG code alone or a layer of the project, and sets the
  CRS of the project, which the map follows (layers in other CRS are reprojected on the fly, no data changes).
  The turn keeps the CRS before (its authid, or its WKT for a CRS of its own) and undoing the turn sets it back.
- **Fields and joins** (`adapters/public_api/fields_joins.py`): `add_field` adds a field (integer, integer64, decimal,
  text, date, datetime, boolean) to a vector layer in its edit buffer, as one command of its undo stack, and fills it
  on every feature with a QGIS expression when given (the guard of `update_features` applies; a refused formula
  leaves the field empty and says why). `join_layers` shows the fields of another layer or table beside each
  feature, matched by a field, as the Joins tab does (memory cache, prefix the name of the joined layer and `_` by
  default, a subset of its fields); nothing is written. The turn keeps the undo stack index (the field) and each join
  it added:
  undoing it removes them. `add_field` is of the class *edit buffer*, `join_layers` of the class *project*.
- **Forms and relations** (`adapters/public_api/forms.py`): `set_form` sets, field by field and all or none (50
  entries), how a vector layer shows in its attribute form: an alias, a widget (`value_map`, `value_relation`,
  `range`, `date`, `checkbox`, `text`, `hidden`, `relation_reference`, or `default` for the choice of QGIS), the
  constraints not null, unique and an expression with its text (soft unless `enforce`), a default value
  expression (and on update), read only. Every entry is checked first: an unknown field, a widget unsuited to the
  type of its field, an option of another widget, a lookup layer or field missing, an expression that does not parse
  or names a field the layer lacks, a constraint the source itself sets. `relations` lists, adds (a child layer
  linked to a parent by a field, association or composition) or removes (by id or name) a relation of the project.
  Nothing is written to the data. The turn keeps the form of the
  layer as the XML of its style categories Fields and Forms, and each relation added or removed. Both of the class
  *project*; a relation is refused when one of its two layers is protected. Skill `forms`.
- **Layer tree and map themes** (`adapters/public_api/layer_tree.py`): `group_layers` puts layers in a group, made
  where missing (`Base/Roads` for a group in a group, five levels at most; empty for the top), first or last of it,
  each one kept checked or not; `rename_layer` renames a layer; `map_theme` lists, saves (the layers shown now and
  their styles, replacing a theme of that name), applies or removes a map theme. `group_layers` with `above` puts layers just above another
  layer, in its group; `rename_layer` with `group` renames a group (its path changes: the turn keeps the tree).
  `bookmark` lists, adds (the visible map or an extent, replacing one of that name), zooms to or removes a spatial
  bookmark; its zoom needs the map window. The turn keeps the place of each layer
  and the groups with their check state, the names, the themes and the bookmarks as XML and, for a theme applied, the visibility and
  the current style of every layer: undoing it brings them back and removes the groups it made.
- **Expert mode** (`adapters/agent/expert_python.py`): `run_pyqgis`, a tool of the chat alone, is offered only when
  the user ticks *Expert: let the agent run Python code in QGIS* in the settings (off by default). Each run opens
  a dialog with its purpose and the whole code, No by default; the code is written to the log, then run on the
  main thread with `iface` and `project` defined, and the answer gives what it printed, `result`, or its
  traceback. It runs with the rights of the user and is not undone with the turn.
  The one `exec` of the plugin is marked `nosec B102` for Bandit, with that reason. The evaluation bench leaves the
  tool out, as the default settings do.
- **Vision**: `view_map`, a tool of the chat alone, answers with the map rendered by `map_images.map_image` (the
  view, an extent as WKT, or the whole of a layer), a JPEG in `ToolResultPart.images` (`WithImages`), 500,000 characters
  at most (beyond, the same map in fewer pixels). Offered only when attribute values are shared (a map shows its labels): a
  decision of the user, 2026-11-11. The model gets the image in the `tool_result`. An image goes with the request it was
  taken in only: before the next request it is replaced by a line saying it was there.
- **Showing the user** (`adapters/public_api/gui_control.py`): `flash_features`, `set_active_layer` and
  `show_message`, tools of the chat alone, point at what the agent means while the user watches: features
  matching an expression blink on the map (selecting nothing, 500 at most), a layer becomes active and is shown
  unfolded in the tree, a short message lands in the bar of QGIS (never a question: `ask_user` asks it instead).
  View class, no undo point, refused without a window.
- **The map context** (`core/agent/project_summary.py`) goes with each request of the user, after it in the same
  message, so the cached prefix does not change. Three levels:
  - always: the project CRS, the scale, the visible extent, the active layer; up to 30 layers in the order of the layer
    tree with kind, feature count, CRS when it is not the project's, group, hidden, filter; the links between these
    layers, up to 12 (`links.told`, `adapters/modules/links.py`): `parent.field ← child.field` and what says it, or
    `a.field = b.field (join, parent unknown)`; past 12 the state says that there are more, not how many. They are sent
    again only when they differ from those the last request told, whatever the panels found meanwhile; the selections;
  - what changed since the last answer, when something did: layers added or removed, filters, visibility, selections,
    active layer, view. The project is read when an answer ends and compared at the next request, so these are changes
    made outside the conversation;
  - on demand, `describe_layer`: place in the tree, extent, style (renderer, its field, how many classes, labels,
    opacity, scale range), joins and relations (a link no relation of the project declares has its `origin`; `followed`
    says whether the panels follow it; the `role` is `unknown` for a join). No attribute value is in the style: class values and labels stay out,
    as `field_values` does when values are not shared. The extent of a web service is not read.
- **What links two layers.** The panels follow a `relation` of the project and a foreign key of the `database`, nothing
  else (`links.between`). What a `form` (« Value relation ») or a `join` says is a likely link: neither proves one. It is
  the first of those « + », `propose_panels` and the map of the relations offer (`ready_duos.guesses`), once the values of
  the two layers prove it, as for a link guessed by the names, and the panels follow it when the user adds it: it is then
  a relation of the project. The proof: each feature of the parent has a key, its own; every value of the child, two at
  least, is one of them. The two sides are compared as the panels compare them (12, 12.0 and « 12 » are one key; NULL,
  an empty text and blanks are none), and in a file read by OGR SQL two keys that differ by their case are one. A layer
  that is filtered or being edited proves nothing: its values are not its own. A join is tried both ways, since QGIS
  takes the first of several rows: as its author wrote it first, the layer joined being the parent; else the other way
  round. So, of a join of one row for one where some are missing, the layer that has every value of the other is the
  parent (decided on 29/12/2026: the values do not tell towns whose counts are not complete from plots one of which names
  no town). The small layers are read first, for 1.5 s in « + » and 0.5 s in the map; each proof is kept while its layers
  stay as they are (an edit saved, data QGIS read anew make it old), so the next reading goes on from there. The map comes
  back by itself to what the time left: 10 s later, then twice as long each time, up to 160 s, and no more once a reading
  after that wait went no further than the one before. It reads its layers again when one changes (its filter, its
  fields, its count, an edit saved), not when QGIS only reads them anew (Refresh, an Undo of FilterMate). « + » and the
  click read layers of up to 500 000 features, the map of up to 100 000, and a key of up to 100 000 values: past them a
  link is not read, which is not false, so no guess takes the place of what a form or a join says. The values are read
  again at the click that adds the link (`still_holds`), by « + » as by the map.
- **`propose_panels` with a layer** puts the offers with a widget or a link of that layer first, then the others as
  « + » orders them (`offers`, `named`): the layer that is only active changes no more than before. When none has, it is
  offered what it has by itself, with the reason « Linked by a form: … » and the like if a link of it waits for a click.
  What makes nothing before its link is confirmed is left out first, and takes no place (`unconfirmed`).
- **A PostgreSQL table is read as a local one** (`_readable`): the time is looked at between two readings, not during one,
  as for the profile of the project. Web services, files read over a network, SQL Server, Oracle and HANA are not read.
- The state and `describe_layer` tell both kinds of links apart; they read no value and ask no database: a foreign key is
  told once the panels, « + » or the map have found it. Neither says which side of a join is the parent. `relations` with
  `add` refuses a parent whose key repeats or is missing (`key_field_is_unique`: one second a layer at most, no web
  service; what is not known is not refused). The refusal proposes the other way round unless the key of the child is
  known to repeat too, and says when two codes only differ by their case. A key read before as not unique is read again
  first; that verdict stays when this reading tells nothing (too long, or through the filter of a table of a database).
- **What a request took** shows under the thread when it ends: *Took 14 s*, and *· 12 740 tokens* (read and written,
  as the service counted them: `messages.request_usage`) when it counted; nothing of tokens when it counted none. The
  detail (tokens read, from the cache, written) is the tooltip of the line. No price: prices change, and the
  plan counts in units. With an account the line says *· 1.3 units* instead, and the tokens stay in the tooltip: every call of
  a request carries its identifier and its kind (`core/agent/request_kind.py`: twelve, the same list and order as the
  service, read from the tools that answered), and `GET /v1/usage` gives what they cost together. It is read a moment
  after the end, from the event loop (`ui/controllers/agent_cloud_cost.py`), again while a call is still counted
  (*≈* before an estimate), and never renews the session. Beside it, a thin bar and *412 left of 1,500* (the bar alone
  under 480 px), rounded down and with a decimal under a hundred (*99.8 left of 100*): never more than there is. The gauge shows as soon as
  an account is signed in, before any request: `settings.remember_service` keeps the units and the models of the last reading
  of the account (its page, *View usage…*, the end of a request) under the reference of its session, and `account_units` gives them
  back when QGIS opens, with their date in the tooltip (*Last reading: …*). Nothing is asked at the opening: a reading would
  renew the session, whose store asks for the master password. Units of a period that is over are not shown, nor those of an
  account last read by an earlier version (its page opened once, or a request, reads them). A service that does not count by request leaves the tokens. While a request runs, the line at the foot of the
  thread says what Enter and Ctrl+Shift+Enter do (*Enter: tell the agent now…*); the longer sentence is its tooltip.
- **Accent color of the conversation** (`ui/styles/accent_color.py`, setting `filter_mate/agent/accent_source`, Model tab,
  under the choice of what Enter does): *FilterMate color* (default: an update changes nobody's look) or *System accent color*. The tokens of the
  panel and of the thread (`AgentPanel._tokens`) then take the accent of the system: on Windows the one the user picked in
  the Windows settings, read in the registry (`DWM\AccentColor`, then `Explorer\Accent\AccentColorMenu`, then
  `DWM\ColorizationColor`: the palette of Qt 5 only gives the classic selection blue); elsewhere the `Accent` role of the
  palette (Qt 6.6 and later), else its `Highlight`. Whatever the color (yellow, gray, pink), `derive` keeps its
  lightness only as far as needed for 4.5:1 against the surfaces of the theme, picks black or white for the text of a
  primary button, tints the bubble so that the text keeps 7:1; a reader that fails gives the color of FilterMate,
  silently. It applies at once to the open thread, and again when the panel is shown or Qt reports a change of palette. The setting says which color the system gives. Scope: this section (bubbles, cards that hold the turn,
  primary buttons, links, the send button); the rest of the dock keeps its colors.
- **A skill joined at once** (`core/agent/preoffer.py`) shows as the step *Skill: <name>* (it read *load skill*). One
  skill, or two when the request asks for two things one after the other (`_two_parts`): the study of a trade or data
  brought in, then a new panel; data brought in (OpenStreetMap, open data), then its colours. In the order of the
  request, with the tools of both, and only up to `MAX_JOINED` characters of instructions together (else the first
  alone). `basemaps`, `configuration`, `find-skills`, `pyqgis` and `qgis-interface` are joined only when no other skill
  is, `designer` before the skills of the styles and layouts it coordinates.
- **A source that is not ticked**: the notes of the prompt tell the model to say so and to call `show_settings_link`
  with `sources`, a button to the tab, instead of answering that it cannot.
  The `datasets` skill stays available with all external sources off, when source inspection and settings links
  are allowed. `agent_options` includes the kind, origin and bundled public description of each source; reading
  that catalogue queries and enables no source. The agent can recommend suitable disabled sources, distinguish
  analysis datasets from basemaps and search authorized sources without loading layers. Enabling a source requires
  an explicit request and its normal confirmation, effective after the current request.
  Optional **DuckDuckGo (web source search)** enables `search_data_sources` for public candidate discovery. It
  never visits or enables result sites and grants no download access. A browser check offers a manual search link.
  A proposed source opens a prefilled review form through `show_settings_link` (`target: sources`, `source` with
  address, kind and title). The user tests, adds, chooses activation and saves it; agent proposals start unchecked.
  Pasted service/API URLs are detected and normalized, with an optional name and explicit type selection when unknown.
- **Brainstorm and Advanced Designer**: the chat-only `brainstorm` skill compares two or three feasible options,
  asks only missing questions that change the choice, preserves prior decisions and refines a concrete proposal.
  Selecting an option does not apply it. An existing explicit implementation request still follows its normal
  permissions without another redundant approval loop. The skill works with only `ask_user` available.
  The setting **Advanced Designer workspace** (Settings > Model tab) remembers an independent preference.
  The commands of the line, `/ideas`, `/styles`, `/layout` and `/themes` (type `/` in the line: they are listed with
  the skills), write an editable request in place of what was typed, without sending it or changing
  Answer/Propose/Act; `/brainstorm` loads the skill. The switch is applied when the settings are saved, which is not
  possible while a request runs.
  Designer guidance is appended only while enabled; no skill body is sent until loaded. The `designer` skill
  coordinates layer styling, labels, map themes and layouts using the existing permissions and native editors.
  `qgis_capabilities.project_assets` provides a bounded, read-only inventory of theme/layout names, with truncation
  flags. Native layer properties and `open_layout` hand off to manual QGIS editing; arbitrary editor controls
  are not automated. QGIS map themes reference named layer styles, not frozen renderer copies. Independent named
  styles and binding a layout map to a theme currently require native QGIS editing. Interface light/dark themes
  remain distinct from map themes.
- **Slash skill commands**: type `/` at the start of the chat input to list available skills and their summaries.
  Examples: `/brainstorm compare two workflows`, `/designer propose an A4 map`, `/datasets find building data`.
  Arrows select; Enter or Tab inserts the command without sending it. Edit the request, then press Enter to send.
  Escape closes the suggestions. A bare command is accepted; `/name` in prose and paths such as `/tmp/map.gpkg`
  remain text. Only commands from the actual `load_skill` schema are suggested; disabled tools and missing
  requirements still apply. Custom skills show a generic review notice until loading through their normal
  review/authorization flow; enabled connector entries retain their connection confirmation.
  An explicit command runs `load_skill` through the ordinary executor before the first request to the model, so the
  first model turn receives its instructions and available task tools. It consumes no model turn. A failed,
  unavailable or refused skill stops that request without falling back to a plain model request. Repeated loads
  recheck authorization and reuse instructions already kept in the conversation. A command sent while the chat
  works is queued with its selected mode, including in Push mode; it loads before that later request.
- **At most 16 model turns per request** (`max_model_turns`, `core/agent/session.py`). Two turns before the limit the
  model is told so, and a request that reaches it stops with a sentence that says why; what was done stays and can be
  undone.
- **Two stacks of sections** (`ui/layout/dock_chrome.py`): AGENT / EXPLORING above the splitter, FILTERING / EXPORTING /
  CONFIGURATION below, one section open at most in each. AGENT folds EXPLORING and FILTERING; FILTERING brings EXPLORING
  back. `tabTools_current_index` stays 0 / 1 / 2 for the lower sections and is -1 when none is open.

## Modes of the chat

`core/agent/postures.py` and `core/agent/permissions.py`, plain Python. Since 5.1.4 the user picks one mode with the
button under the line of the chat, and it says everything: there is no level of autonomy to cross with it any more.
Each tool falls in one risk class, from what it can break and how it is undone; each mode runs at one level, which
says up to which class a tool runs alone (`posture_level`).

| Class | Tools | Undone |
|---|---|---|
| read | every `read_only` tool, open data searches included | nothing to undo |
| view | `zoom_to`, `select_features`, `set_layers_visibility`, `group_layers`, `map_theme`, `bookmark`, `open_layout`, `flash_features`, `set_active_layer`, `show_message`, `preview_atlas` | with the turn (a zoom, an opened designer, a flash, the active layer, a message or a turned atlas page is view state: it stays) |
| project | filters, style, Processing, layouts, CRS, SAM layers, any other change | with the turn |
| edit buffer | `update_features`, `add_features`, `add_field` | with the turn, until the user saves |
| irreversible | `destructive` tools: `delete_features`, `export_layers`, `export_layout`, `remove_layers`, `export_chart`, `export_infographic`, `export_settings_profile` | not always |
| outside | `open_world` changes (`add_layer`, `add_service_layer`, `add_basemap`, `add_elevation`, `add_population`, `add_osm_features`, `add_database_table`, `local_copy`), every tool of a connector (its `readOnlyHint` is not trusted), `run_pyqgis` and `run_chart_code` | no |

The class outside is told apart in the chat (`PermissionPolicy.sources`, set by `tools_and_handlers` with the names its
handlers accept, and their kind):

- **(a) a source the user enabled**: `add_basemap`, `add_osm_features`, `add_elevation`, `add_population` and
  `add_service_layer` whose `platform` (the default of the schema when none is given) is a source ticked in the
  Sources tab or a portal of the configuration file, of the kind the tool reads (`SOURCE_KINDS`: a basemap is no
  Overpass server); `add_database_table` on a database of QGIS ticked; `add_layer` of an https address on the very
  host (and port) of a source of data ticked (`PermissionPolicy.hosts`: not a basemap, a geocoder, an elevation or
  population source).
- **(b) any other address**: `add_layer` of a local file or of another host (an address a model read in a dataset,
  a page or a tool result: a portal's resources are often on another host, and are asked), the same tools on a
  platform not ticked or of another kind, and `local_copy` (its question shows the size and the file of the copy,
  which the copy does not ask again). In doubt, (b). A remote file follows its redirects, each hop held to the rules
  of `add_layer` (https, a public address): in Act, a source ticked that redirects elsewhere is trusted with its
  redirect; in Auto the rule of the sites not known, below, holds each hop.
- **(c) the connectors** (`connector-…` loads, `mcp_…` tools) and **(d) code** (`run_pyqgis`, `run_chart_code`).

| Mode (level) | Runs alone | Asked | Refused |
|---|---|---|---|
| Answer (`respond`, advisor) | read | loading a connector | every change: the model is told to describe the steps |
| Propose (`propose`, careful) | read | every change, even one allowed in the Permissions tab or for the conversation | |
| **Act** (`act`, standard, default) | up to edit buffer, and (a) | (b), irreversible, (c), (d), the settings of FilterMate | |
| Auto (`auto`, autonomous) | up to irreversible, (a) and (b) | (c), (d), all settings of FilterMate and source activation, an export of layers over a file the agent did not write, the first address `add_layer` sends to a site not known | |

A source or a connector turned off (`turn_off_agent_options`) is of the irreversible class (28/12/2026): asked in Act,
and its card says that Undo does not take it back. The setting is kept beyond the project, and no step of the history
holds it: the user ticks the source again in the agent settings, Sources tab.

- Protected layers and tools set to *Never* are refused before any mode, Auto included; *Always ask* asks in every
  mode, Auto included.
- Auto is picked only by the user, in the menu of the mode button, after a question the first time (what it does
  without asking, what it still asks; refused, the mode does not change; agreed once, it is not asked again): never by default, never by the model, never by a
  migration except from Act at the autonomous level. Changing the mode in the chat also updates a running request.
  An action already executing finishes, then the model continues under the new mode and reconsiders pending calls.
  *Send it again* and *Continue* follow a mode picked since the card appeared. A queued message keeps the mode it
  was typed in. Auto requests require Auto to still be selected.
- **In Auto, an address for a site not known is asked first** (28/12/2026; `PermissionPolicy.unknown_site`,
  `core/agent/sites.py`): a model that reads a hidden instruction could put data of the project in the address of an
  `add_layer`. Known: the host of a source ticked (of any kind, connectors aside), of a layer of the project (its
  source, or the server a downloaded file came from), or one the user said yes to in this conversation. The host alone,
  exact: a subdomain is another site. The question names it, shows the whole address, offers Yes and No alone.
  Addresses of the local network, shares and GDAL strings stay refused. *Always allow* set for `add_layer` in the
  Permissions tab still lets any address through; the searches of the sources ticked send their words without a
  question, as before. Act is unchanged.
  - **Redirections** (`open_data.redirects_held`, `PermissionPolicy.held_to_known_sites`): one that leads to a site not
    known is not followed. The call fails with the host alone (the address may be a signed link), and asks the model to
    make the same call again. The policy keeps the site: that call is asked, the question names the site the address
    leads to, and a Yes lets the address asked for through, with its citation.
  - **Known limits.** A site is a host: a Yes for a host that many share (a storage service) covers all of them, and
    the port is not compared (a source ticked on port 8443 makes port 443 of its host known). The layers of a project
    received from someone else make their sites known. GDAL follows redirections itself once the address is read.
  - **Not asked, on purpose** (29/12/2026): `check_dataset_file`, `resource_url` and `verify_assets` follow their
    redirections in Auto too. The question is there for an address the model writes, which can carry what it read in the
    project. These three take none: only an address a search of a ticked source returned in this project, word for word
    (`source_metadata.candidate`; anything else is refused before the network is reached), and they only read what it
    leads to. Where it redirects is the choice of the source the user ticked, not of the model.
- **An export of layers over a file of the user is asked each time** (27 and 28/12/2026;
  `PermissionPolicy.replaces_file_of_user`), in Auto too: an export replaces a file of its name, which nothing gives
  back. *Always allow*, *Allow for this conversation* and *Never ask again* given for the exports do not cover it: its
  card offers Yes and No alone, names the files and says why. The files are found as the export names them
  (`card_facts.replaced_files`: style files and the single GeoPackage too, not a file the export refuses to replace). One
  the agent wrote itself in this conversation, not changed since, is replaced as the mode says: its size and its date,
  with those of the other files of a Shapefile and of what SQLite has not yet written in a GeoPackage
  (`AgentOutputsController.wrote`). One question too many in two cases: no export folder is chosen yet, and the files of
  an export of so many layers that its answer was cut (8 000 characters) are taken for those of the user.
- What is saved (`adapters/agent/settings.read_posture` / `write_posture`) is the pair an older version reads: the
  legacy mode (`filter_mate/agent/mode`: `ask`, `plan`, `act`) and the level (`filter_mate/agent/autonomy`), the level
  being no setting of its own any more, only what tells Act from Auto. A profile of 5.1.3 migrates by what its pair did,
  without a dialog and without writing anything (`postures.posture_from_saved`): Act at the autonomous level is Auto,
  standard Act, careful Propose, advisor Respond; Ask and Plan stay Answer and Propose whatever the level; nothing
  saved is Act. The same pair always reads the same mode. Back in 5.1.3: Auto is read as Act at the autonomous level,
  Act as Act at standard, Answer and Propose as Ask and Plan (their level stays standard, so an Act picked there runs
  as before); a mode changed in 5.1.3 is read by 5.1.4 the same way again.
- The model receives the mode in effect for each request and receives an update when the user changes it mid-request
  (`postures.posture_note`).
- Recipes run at the level of the mode picked, never past standard and without the sources of the chat: what reaches
  outside is asked in a recipe whatever the mode. A live recipe runs by itself in Act and Auto only.
- `standard` without sources asks exactly what the chat asked before the levels (`ToolSpec.requires_confirmation`); a unit
  test holds it.
- The notes of the project and `undo_agent_step` run at every level: the user asks for them, and they change only
  what the agent keeps.
- **The answers of a card** (2026-11-30; `PermissionPolicy.answers_offered`, `allow_rest`, `standing`; the card is
  `ui/widgets/agent_thread.ConfirmCard`): No and Yes always, and behind "Yes, and…", each with its scope written under it,
  *Allow the rest of this request* (`rest`: the other questions of the request under way, ended by its end or its Stop, the next request, a
  new conversation or another mode, not by a Continue or a Send it again; for `add_layer` and `delete_features` only the
  address or the layer of the card), *Allow for this conversation* (`conversation`, below) and *Never ask again*
  (`always`: `AgentSettings.standing`, a list of `standing_key`: a tool, or `add_layer@local` for the files of this
  computer, never an address: the tool follows the redirections of a server to any public address; the Permissions tab
  lists it, ticked, to untick). Not offered, and never covered: code, the settings of FilterMate, the
  tools of the connectors (a connector tool has "this conversation" only) and the loading of one, a tool turned to
  Always ask, a protected layer (refused before any question), a tool turned to Never, the profile of the settings
  (`export_settings_profile`: "this conversation" only); no `always` for
  `delete_features`; nothing at all in Propose. Recipes read none of it (their policy is their own:
  `tests/unit/agent/test_permission_answers.py` holds it). Several questions of one turn are asked together as ticks,
  which have no such answers.
- A question offers "Yes for this conversation": that tool then runs alone until a new conversation, another project or
  another mode. Never for code, asked at every run whatever the mode, nor for the settings of FilterMate. Two tools are allowed for what the
  call reaches, not as a whole (`permissions.grant_key`): `add_layer` for the host of its address (local files are
  another yes), `delete_features` for its layer. A text read on the web cannot ride a yes given to another address.
  The question shows the address whole, up to 600 characters after the host, and says how many are not shown.
- **A call that fails for sure is not asked about** (`adapters/agent/call_checks.py`, the `checks` of `ToolExecutor`, the chat
  only): a layout absent from the project, a sub-folder `valid_subfolder` refuses (also checked by every export before
  the export folder is asked for), a deletion matching no feature (or refused: not editable, nothing selected, a bad
  expression), an `add_layer` that `source_problem` refuses or of a file that does not exist, a removal of layers that
  are absent or hold unsaved edits, an export of no layer of the project: the verdict is *run* and the answer is the
  reason, with no card. One reading per call (cached until it ran); a reading that fails, or a FilterMate that is busy,
  leaves the call to its tool. **Keyboard**: a card takes the focus on No (the default button, Enter says no), Esc says
  no, the initials of the translated Yes and No answer; none for the third answer; the focus stays with a text field
  that holds something.
- **What a card says is true of the call, not of its tool** (`ui/controllers/agent_card_texts.py`, the facts read by
  `adapters/agent/card_facts.py`; the questions say Yes and No everywhere). `add_layer` of a file of the computer is no
  "remote source" and carries no warning (Undo takes it back); of an address on the host of a source ticked it says so
  and that the request cannot be taken back; of any other address it says it is none of the sources and warns.
  `remove_layers` lists what Undo really gives back (measured in QGIS: the layer comes back with its style and filter,
  its data files are never deleted) and what it does not: a layer held in memory only is lost for good; a layer with
  unsaved edits is not removed (the tool refuses it). `export_layers` and `export_layout` say the folder they write into (the export folder and the sub-folder), the
  format of each kind of layer, and whether a file is replaced: an export of layers overwrites a file of the same name
  (the card names each file it will replace, and says the rule while no export folder is chosen), an export of a layout
  never does (`…_2`), a zip neither. The question that lists several calls names these files too. A connector action shows its arguments in words, and `delete_features` the number of
  features that match. The third button's
  scope is written under the buttons: every file of the computer, every layer from that host, the features of that
  layer, any removal, any export, or the tool by name. The arguments of a `cross_filter` or a `point_cloud_filter`
  are words for every kind of source (`Slope ≤ 10 %`, `Aspect from 135° to 225°`, `Pixel classes 1, 3, 5`,
  `Classes 2 (Ground), 6 (Building)`, `at least 50 % of the area of the feature`), a value no case knows as `name
  value`, never JSON.
- The level is read at each call (`ChatEngine(policy=...)`), and the mode sent with each request, after the project
  summary, when it is not Act (the system prompt stays constant for the cache).
- An invalid call is never asked nor refused: it runs to answer its mistake.
- **One question for a turn** (`ChatEngine._confirm_together`, `confirm_many` of the listener): when the model calls
  several tools in one turn and two or more of them would be asked, the user gets one question listing them, all or
  none; a recipe does the same for its steps. What a call does is written there to its end, a long expression in a part
  that scrolls (`agent_thread.LongText`), on the card of one call as on this one (27/12/2026), with every argument of the
  call: the title and the detail of a style, of labels or of a layout tell some of them, the others are written after
  (`AgentChatController._DETAIL_TELLS`), and an edit of the selected features says so. Code (`run_pyqgis`) keeps
  its own dialog, one run at a time; a listener without `confirm_many` (the bench) is asked call by call. The verdicts
  are the same as call by call: refused calls stay refused, the others run alone.
- **Exceptions by tool** (Permissions tab, `AgentSettings.tool_rules`): *As the mode says* (default), *Always ask* (at
  every call; never allowed for a conversation), *Always allow* (not past Answer, never for code nor over a file of the
  user) or
  *Never*: the tool is left out of the tools offered to the model and answered `TURNED_OFF` if it is called anyway,
  or in a recipe. The notes and `undo_agent_step` have no
  exception. A protected layer is refused before any exception.
- **Protected layers** (`adapters/agent/protected_layers.py`, kept in the project by their ids, ticked in the
  Permissions tab): a call that would change one (`permissions.CHANGED_LAYERS`: its filter, style, labels, features,
  fields, join, name, or the layer itself) gets the verdict `PROTECTED`, refused in every mode, never turned into a
  question nor allowed for a conversation; in a recipe it stops the replay; `QGISFilterMateAccessor` checks every change
  again on the main thread. Protected layers that cannot be read refuse a change (`PROTECTION_UNREADABLE`), never let it
  through. Reading one, using it as the source of a cross filter or the table of a join, zooming, selecting or showing
  it stays allowed. **A panel is no way round it** (27/12/2026): a tool that makes, sets, splits or removes a panel or a
  widget is refused when the call can write or take back the filter of a protected layer, now or in the pass of the
  panel at the end of the turn (`permissions.PANEL_PASSES`, the layers found by `core/modules/call_layers.py`: those
  named to be filtered, the source of a spatial filter that filters it too (`filter_source`), and in a panel that
  filters directly the layers of its widgets and those « Keep nearby » filters in its duo). A widget that only shows or
  selects a protected layer stays allowed. The pass is checked again where it writes: one asked by a call of the agent
  does not start when it would filter a protected layer (`panel_pass.PROTECTED`, said under the panel), and leaves the
  protected layers linked to it as they are; the agent is told with its next request (`request_context.pass_stopped`),
  so that it does not count on a filter that is not there. The gestures of the user on the same panel (a value picked,
  Filter, Unfilter) are never refused, a pass of the agent dropped before it ran leaves nothing behind it: a layer is
  protected from the agent, not from its owner. **Its data are protected, not only the layer** (28/12/2026): a call that
  edits (`permissions.DATA_WRITES`) another layer opened on the same file, table or service is refused too
  (`ProjectProtection.same_data`; what one address does not say, such as the table of a GeoPackage, is taken for the
  same). A filter or a style put on that other layer is not: it changes nothing of the protected one. Not seen: the same
  server written in another way (its name and its address), a view on the table. A tool added to the catalogue must say
  what it changes: `tests/unit/agent/test_permissions.py` reads the whole catalogue and fails for a tool that writes and
  is in none of `CHANGED_LAYERS`, `IN_PROJECT` and `LEFT_AS_IS`, or that names a layer in an argument none of them says.
  The names of the protected layers go with each request. A favorite is checked on the layers applying it would change
  (its layer, its remote layers, its clips: `operations.favorite_layers`, found as `apply_favorite` finds them); a map
  theme applied on the layers whose current style or legend items it would change (`layer_tree.theme_changed_layers`,
  compared with what QGIS records from the map now; a layer of the theme hidden now counts); removing a layer counts as
  a change of the layers that join it (`permissions.JOINED_CHANGES`: QGIS removes the join). Editing a joined layer does
  not (an editable join and a cascaded delete write from the layer that holds the join into the joined one); relations
  (kept by the project, not by a layer) and virtual layers (their query stays, they can no longer read a layer removed)
  are not counted. Not covered: `run_pyqgis` (code, asked at every run).
- The question of a change the mode shows first (a filter in Propose) says what the tool does and its arguments; a
  tool added later without a text of its own gets the same, instead of the text of an export.

## Widgets

A panel or a widget is named to the agent from its own menu (26/12/2026): « Ask the agent about “…” », in the menu of
a custom panel, on a right click on one of its widgets and in the « ⋯ » of its tile, writes its title and its id in
the request (« Widget “Usages” (m1.w3): », `core/modules/agent_ask.py`, `ModulesController.ask_agent`), not sent
(`AgentChatController.ask_about`: nothing written in a field that is off, the same name not written twice). The
widgets of a shared card ask through the card (`SharedCard.contextMenuEvent`, `LayoutEditor.ask_menu`). The pre-offer
reads the name (`widget_named`: an id like `m1.w3` anywhere; `panel_named`: the word of the menu for « panel », in any
of the 34 languages, a title in quotation marks and `(m1)`, so that a unit like « "surface" (m2) » names nothing).
What the menu wrote is then set aside: the other rules, and whether the request is a question, read only what the
user typed after it. The tools that change the named one (`set_widget`, `remove_widget`, or `set_module`,
`create_widget`, `set_widget`, `remove_module`) are added after those the words ask for, as many as there is room
for, and the skill `modules` is joined only when the words call for no other (`panel-studio`, `panel-design`,
`cartography` keep their place). A test reads the two sentences in each `.ts` (`test_preoffer.py`).

In the request, `@` offers the layers of the project, then its custom panels, then their widgets (28/12/2026), found by
their titles whatever the case and the accents (`core/agent/mentions.py`: `panel_rows`, `called_for`), and read from
the project once when the list opens. A panel is listed as « Sites (m1) », a widget as « Usages — Sites (m1.w3) ». A
widget chosen writes `“Usages” (m1.w3)`, with no word before it: its id names it for the pre-offer (`widget_named`).
A panel chosen writes what its menu writes, without the colon (`Panel “Sites” (m1)`, in the language of the dock:
`agent_ask.written`, `AgentChatController._panel_written`), so that `panel_named` reads it and the tools of a panel
come with the request.

What the user chooses to filter other layers is a `pick` above FILTERING, by default (26/12/2026): the card Choose of
EXPLORING (One · Several · Expression), with FILTERING and its list of the layers to filter under it. The agent says
that this list can stand under the choice itself instead (a `spatial`, whose panel then leaves FILTERING), and makes
that only when asked, or when the user says what each list filters (`skills/modules`, `skills/panel-studio`,
`tests/unit/agent/test_choice_by_default.py`).

The widget the agent makes is checked against its field (27/12/2026, `core/modules/widget_fit.py`): when what the field
holds is better shown by another widget, the answer of `create_widget` and `set_widget` says so in `fit`, a fact then
the widget that reads better (a pie of more than 6 values: bars; bars of a number: a histogram; a histogram of a few
whole numbers: bars; a chart of names or of more than 50 values: a list to choose from; a chart of dates: a period;
more than 12 boxes to tick: a pick on Several, a range for a number; a sum, a mean, a range or a histogram of a code),
and once at the third layer counted in a panel. The widget is made as asked: a user may have named it. The layer is read
once for this and for the flaw of the field (`flaw`); for a figure nothing is read, the name of the field is enough.
Nothing is said from values that were not all read, and no second widget is advised on a field the panel filters already.
`describe_module` says the same of the widgets of a panel that is there, among its remarks, without « made as asked »
(the layers are read for 1.5 s at most).

A panel there is is read whole before it is judged (26/12/2026): `describe_module` (reads only, runs in every mode,
during a layout session too) gives its widgets in the order shown, each with its field and its settings, the panel it
opens with (`mate`), and `remarks`, what `core/modules/panel_review.py` counted: a layer gone, one that is in the
project and cannot be read (`store.layer_state`; the layer of the widget, and the other one it reads: the one a
figure is counted per, the related one of a record or of a list of results), a spatial filter whose layers to
filter are gone or cannot be read, a filter turned off, a name shown twice (the name the panel writes: the title,
else the field, else the layer, whatever the kind), more widgets or cards open than a dock shows (a card of
several widgets is one; with the split `split_module` would make, when there is one), a widget named by its
field; nine at most, then counted. A remark is a fact, true of any panel it is said of: the order
of the widgets and a count that is missing are none (the panels FilterMate proposes get no remark). Its words are held by the published plugin; what to do of it is said by the skill `panel-review`,
which FilterMate Cloud serves: read once, three findings at most, one change at a time with `ask_user`, in place.
The pre-offer joins it (`panel_review`) to a verb that reads or judges with the panel for its object, where it is
asked in the request (what is asked before it keeps its skill; first of all when what stands before it asks for
nothing: what was done, what is finished, where, `_ONLY_STATED`), or alone after the name « Ask the agent about … »
wrote or an id typed (« Relis m1.w3 »), when the words of the user are nothing but the judgment, said as one says
it (who is asked, what is to come of it, the politeness: `_REVIEW_ALONE`). A panel of QGIS or of the world (a sign,
a board on a road) is no custom panel: read of the panel that is judged (`_reviewed`), never of the whole request,
and what the user calls their own is custom whatever follows it; a verb of design stays with `panel-studio`, which
is joined too to a user who asks to be walked through, to panels that must fit them, and to panels or widgets
drawn from a reading of the project (26/12/2026; each of the four ways has its guards in `core/agent/preoffer.py`:
`_WALKED`, `_FOR_ME`, `_READ`, `_WHICH`, and the conversation speaks where its words stand, after what is asked
first and never where a rule says more of the panel: split, raster, review). `describe_layer` tells of a vector
layer whose values were all read the fields worth a widget, by what they hold, best first (`widget_fields`: `name`,
`categories` with their count of values, `numbers`, `dates`), as the + button chooses them (28/12/2026:
`name_doubt` beside `name` when the field may not tell the features apart, with the values counted for the
features, or why it is not proven: more than 2 000 values, a filter, an estimated count; nothing beside a name each
feature has its own of). The values of the first 40 fields are read: `fields_unread` counts the others, and names
those past the 500 listed. A virtual or joined field says so (`origin`). One reading for it and
for `avoid`, kept until the layer changes (its filter, its features, its fields by name and type, an edit, its
data, its local file written by another program: GeoPackage, Shapefile, MapInfo, SpatiaLite,
`project_profile._written`), and for five minutes at most (28/12/2026: nothing cheap tells that a table of a server was
changed outside QGIS with the same count of features; of such a layer, SAP HANA included, the key `read` says so, beside
the fields to avoid too). The links guessed between layers are read again after the same five minutes. A web service, a
layer too big or one the time ran out on has no `widget_fields`: the skill then reads the fields it plans with (`field_values`, `layer_statistics`). Of a filtered layer the key `read` says the fields are
those the filter left. `show_plan` (26/12/2026, `core/agent/plan_card.py`) shows the plan of `panel-studio` on a
card: four panels at most, each a line to tick with its widgets under it, then Build and Dismiss. The tool makes
nothing and only reads; Build sends the order of the user as their next request (« Build these panels of the plan:
“Sites”, “Bâti”. »), which the agent builds as any order, in the mode chosen (the Answer mode says to choose
another, a request that runs to wait). A panel the agent makes closes the cards of the plans that wait, one that
`create_widget` makes for its widget too (27/12/2026), so that Build cannot make the panels twice; a widget added to a
panel already there leaves them. In
English the name of the panel may stand before the noun after a possessive only (« my Sites panel »). A review
asked as a question, and nothing after it, is offered nothing that changes.

`create_widget`, `set_widget` and `remove_widget` make, change and remove the widgets of the custom panels (2026-12-13: the agent hosts
none; the strip of widgets under the conversation, its dashboard, is gone). A widget is a description, never code
(`core/agent/widgets.py`, `core/modules/kinds.py`, plain Python), drawn by the panel that holds it
(`ui/widgets/module_tab.py`):

| Kind | Made from | What the user does |
|---|---|---|
| `range` | minimum and maximum of a numeric field among the features shown | two bounds over a histogram of the field |
| `values` | the values of a field among the features shown (50 at most, NULL included) | tick or untick; All / None |
| `stat` | count, or sum, mean, min, max of a numeric field | reads a number that follows the filters and edits |
| `chart` | the features of each value of a field (the most frequent and the others), or a histogram of a numeric field | reads bars that follow the filters; a click selects, Filter applies the choice |

- Where it goes: the panel `module` names (id or title); without one, the custom panel open in the dock
  (`ModulesController.active_id`); without one open, a new panel named after the layer of the widget that applies
  each choice by itself (`auto`). The answer says which panel (`note`), the panel and the widget made. The limits of
  the panels hold: 12 widgets each, one filtering widget per field of a layer in a panel; the layout being
  edited refuses the call.
- `remove_widget` takes a scoped id (`m1.w1`); an id without its panel is refused. The filter a widget applied stays on
  its layer until its panel filters again (or Unfilter).
- `set_widget` (2026-12-23) changes a widget in its place, as its form does: a `title` alone renames it (nothing is
  read again, nothing more said of it); anything else remakes it from all `create_widget` takes, `kind` and `layer`
  included (a refusal names what is missing), through the saving of its form (`ModulesController.save_widget`). An
  argument given empty (`""`, `[]`, `{}`) is taken as not given. Its id, place, size, fold and icon stay, and, on the
  same field, what it chose; what the agent gives wins over what the widget kept (`said`: a mode and the expression
  of a list together, a likeness, where a cut stands). Its card stays unless `options.card` names another (`""` takes
  it out of its card), its title shown or not too (shown when it was stored without it, as its form reads it). Its
  title stays while it shows the same field (as its layer spells it), or none, of the same layer the same way (kind,
  aggregate, expressions, values among); else it takes the title given, or the one of its kind. A field the widget
  already read is not asked again whether it is worth a widget (often chosen by the user); another one, or a widget
  of no field, is refused what `create_widget` refuses. The choice drawn on the map of a panel is no widget to change;
  a dock that would not save (closed, loading, its objects gone) fails the call. No `module` nor `position`:
  `set_module` and the layout session move panels and widgets.
- How and where a widget shows (2026-12-26, `core/modules/row_look.py`) goes in `options` for any kind:
  `show_title` (its name shown or not), `folded`, `height` (pixels beyond its own, 320 at most, `0` takes them back:
  for a histogram, columns, a pie or a range, as `row_shape.grows` says; another kind is refused before it is made)
  and, for `set_widget`, `position` (its rank among the widgets of its panel, `0` the top: its schema weighs 1,999
  of the 2,000 characters a tool may, so the place is an option there; `create_widget` takes its argument `position`
  and the option too). `set_widget` given these alone, with `card` or a `title`, changes the widget in its place:
  it is not remade and its settings stay (`model._SHOWN_KEYS`); the dock draws it again, so a
  value clicked in a chart and not filtered yet is dropped, as when it is renamed. Given with the whole of a widget,
  they are set on the widget once remade; one that no longer draws larger (bars now) is remade without the height,
  and the answer says so (`note`).
  - The place is given twice (second review of 26/12/2026). On screen, by the layout of the dock, as the one a
    layout session gives (`LayoutEditor.place_row`): the dock shows the widgets as its layout places them, whatever
    the order of the rows of the panel in the project once a session moved one. In the project too
    (`ModuleTools._rank`): the pass of a panel runs in the order shown (`ModulesController._displayed_order`), while
    what the panel is said to apply follows the order of its rows (`apply_plan.settings`). Moved in both, spatial
    filters that change order leave the panel with something else to apply, a panel that applies by itself is asked
    its pass, and the answer says it (`row_look.STEPS_MOVED`). A widget moved in a layout
    session is moved in the project too once the session is done (`LayoutEditor._order_panels`, below). The rank is
    counted among the widgets the agent reads, in the order they are shown (`modules_tools.as_read`,
    `panel_layout.beside`): a row of FILTERING placed in the panel, or a widget of the panel shown elsewhere, shifts
    nothing. A widget shown in another section, or a dock that is busy, moves in neither, and the note says so. On the
    page of the panels window, which arranges its tiles itself, the note says the rank the widget has there when it is
    not the one asked (`LayoutEditor.page_rank`, `row_look.on_page`). A project that refuses to write the layout, or that
    holds the one of a newer FilterMate, shows the move until it is closed: the note says it is not kept
    (`LayoutEditor.unsaved`, `row_look.NOT_KEPT`), for a tab moved too.
    Only the line of the panel is stored (`panel_layout.with_line`), and none where nobody arranged it.
    A layout session moves widgets on screen while it is open; once it keeps its changes (Done, or ended because
    another panel went), the rows of each panel where a widget was moved by hand follow the order shown in the
    project, counted as above (`panel_layout.in_turn`, as `as_read`). Spatial filters that changed order leave the
    panel with something else to apply, and one that filters by itself is asked its pass. Discard, and a session that
    moves nothing, write nothing. A project saved before Done takes the order shown in its file, as it takes the layout
    (`LayoutEditor._order_in_file`): QGIS closed without Done asks nothing, and the project opened again shows and says
    the same order. The open session is not touched: its rows are as before once the file is written. The Undo of a
    turn still takes back what the turn did to a panel whose widgets the user only reordered since, and keeps their
    order (`turn_panels.taken_back`); a panel that filtered again since is left, as after any Filter.
    The turn keeps the lines of the panels around its calls (effect `rows`, `turn_effects.py`), a panel removed
    included: undone, the widgets go back in line; moved by the user since, under a layout session, or in a panel
    left as the user has it, they stay, and it is said (`LayoutEditor.rows_back`). Without a dock (the bench), the
    panel keeps the place.
  - Not every setting shows everywhere (`row_look.names`, `row_look.folds`): laid out in groups, each widget is a
    card under its name, and only a card folds; a card of several widgets folds with its first one; a count and
    statistics always show their name. A card joins the neighbours that name it in a panel laid out in groups only,
    never a spatial filter that has its button in the margin; a widget alone in a card it names hides its name there. What is asked is kept, the `note` of the answer says what shows nothing
    where the widget stands (`row_look.unseen`), and the answers name only what shows and is not the usual way of
    its kind (`show_title`, `folded`, `height`, `card`: `row_look.told`).
  - `set_module` takes `zoom` (« Follow the choice » of the menu of a panel: the map follows what the last spatial
    filter chooses, as it is chosen and after Filter). A duo follows while either of its panels says so
    (`PanelActions.follows`): the answers say it of both, and `zoom` false turns both off, as the button of the
    margin does.
  - `icon` (2026-12-27), a word of the icons offered for a panel, `""` for the one of its kind: borne by the button of a
    spatial filter in a panel of spatial filters alone, or turned off (`model.keyed`). A count and statistics, which have
    none, refuse it; elsewhere it is kept and the note says that nothing shows it.
  - The bench plays the same functions on its dictionaries (`scripts/agent_eval_modules.py`).
- The dashboard page (2026-12-27) is set by `set_module` with `dashboard`, an object, alone or with the rest of the call:
  `on` (the panel goes there, or back to the dock, as « Placement ▸ Dashboard »), `tiles` (`{"m1.w2": {"column": 0,
  "row": 2, "wide": 6, "high": 12}}`, what changes only: a widget, the head of a panel by its id, `map`), `map` (shown
  among the tiles or not), `save`, `use`, `rename` (`{"Meeting": "Committee"}`) and `forget` (the page kept under a name,
  shown again, renamed, forgotten), `show` (`dashboard` or `relations`, the tab of the window in view).
  - `core/modules/page_state.py` checks it before anything is changed, in the words the page keeps already
    (`core/modules/window_grid.py`: a corner, a size, on twelve columns); `adapters/agent/dashboard_page.py` does it
    through the window (`SectionPanels.put_on_page`, `set_page`), as the user would, without taking the focus.
  - The page arranges its tiles itself: the answer (`dashboard`) gives them as they stand, `[column, row, wide, high]`, and
    the note names each part that is not as asked. It says too: the window that cannot open, the other panel of a duo
    left in the dock, a panel or a tile that is not there, the page shown again in place of the columns, a window too
    narrow for twelve columns, a window closed with the dock, a map QGIS cannot make, a page replaced under its name, a page
    or a layout the project does not take. These notes are facts, no orders to the model. A session open refuses the call,
    as any, and so does a pass or a question of the panels under way.
  - Pages under a name are in an entry of their own, `FilterMate/panel_pages` (12 at most, names of 24 characters: one
    saved again replaces the other): the layout of the panels (`ui_layout`) is written as « Edit the page » writes it, and
    a FilterMate that does not know the entry leaves it; one of a newer FilterMate is neither read nor written. They
    follow the panels as the page of the window does (`SectionPanels.forget_panels`, `follow_rows`): a panel deleted
    leaves them, a widget that goes to another panel takes its tile there. Their names are in the request beside the
    panels (`request_context.modules_part`) and in every answer of `describe_module`, which gives the whole page of a
    panel that is on it.
  - The tab of the relations is read as it is drawn (`relations_view.read_project`, `relations_map.facts`): `links` the
    panels follow, `guessed` drawn and followed by nothing, `follows` the layers that follow the choice of each widget.
    What the user does there is not given to the agent: a guessed link confirmed becomes one the panels filter by, once
    its values are read again (the tool `relations` makes the relation of the project, with its own undo); a widget
    is changed with `set_widget`.
  - The turn keeps where the panels are, the page and the pages kept around its calls (effect `dashboard`,
    `turn_effects.py`). Undone, after the panels, their tabs and their widgets, what stands as the turn left it goes back:
    a panel to the dock, to its panel of QGIS or to its rank on the page (`page_state.taken_back`,
    `SectionPanels.put_places`), the tab in view too. What the user moved since stays and is named; under a layout session
    nothing moves, nor when the panels themselves could not be put back. A page that could not be read around a call that
    set it is named among what is left. A panel put back apart floats or docks where QGIS kept its place under its name;
    one put back in the dock is folded there, as by « Bring back to the dock »: the section open then stays open. A turn
    that changed a panel too has the panels read again, and the one that was open is folded, as by any Undo of a panel.
  - Any change of the panels gives a layout to a project that has none, and the project then stops following the
    profile. Undone, the turn takes that layout away too (`LayoutEditor.without_layout`, `layout_of_turn`,
    `follow_again`), once everything stands as it did before the call that made it, and the profile keeps the same. Of
    several turns, the Undo that brings that back takes it away. Anything the user placed otherwise since (the tiles of
    an empty panels window too), or another project opened meanwhile, keeps the layout.
  - The card that asks says it in words (`agent_card_texts.dashboard_words`, `margin_words`), an empty `margin` too, and
    the step done names the page kept, shown again, renamed or forgotten (`page_named`).
- `set_module` takes `margin`, `{"zoom": false}`: the buttons its margin shows, as the menu of the margin sets them, one
  choice for both panels of a duo (`PanelActions.with_buttons`); `{}` forgets it. The answer gives the buttons shown, the
  note those its layers do not have, and the last one, which always shows.
- The model chooses the kind, the layer, the field, the aggregate and the title, nothing else: the panel builds the
  filter of a widget from the field and values it holds, and applies it through its Filter (by itself for a panel that
  applies automatically), as a step of the history of FilterMate.
- Making or removing a widget is a step of the agent (class *project*), undone with the turn: the panels are read before
  the call and written back by the undo (`("modules", "", before, after)` in `adapters/agent/turn_effects.py`), a new
  panel made for the widget going with it.
- The panels go with each request, after the project summary, as data: ids, kinds, titles, layers, never the values
  chosen (`modules_part` in `core/agent/request_context.py`).
- A project of 5.1 kept the dashboard in `FilterMateAgent/widgets`: opened, it becomes one custom panel that applies by
  itself, named after the layer of its widgets (else « Dashboard »), holding what they applied as it is on the layers
  (`adapters/modules/dashboard.py`, `core/modules/dashboard.py`); the old entry goes once the panel is saved, the
  project is then marked modified. A project that has no room for one more panel keeps the entry, as it was, and says so
  in the log. A turn of the session that changed the dashboard before the update undoes without it (its effect passed over).

## Custom project tabs

Use the **+** button at the end of the row of tabs to create a named tab, without an AI provider. Configure its
first widget before saving, or start with a copy of an existing tab, its icon and its position in the upper or lower stack.
The widget and the tab are saved together: cancelling or invalid settings create no empty panel.
The project can hold as many tabs as it needs, each with up to twelve widgets. They are saved with the QGIS project.

Each widget is a card: its name, the layer it reads, an arrow that folds it. A list, a range, a chart or a figure has
no button to turn it on: it chooses something or nothing. A panel made only of several spatial filters, whose settings
depend on one another, keeps the column of buttons of FILTERING, and so does a spatial filter saved turned off
(`keyed` in `core/modules/model.py`). The upper panel of a pair has a margin of actions (`ui/widgets/action_margin.py`,
`ui/controllers/panel_actions.py`): zoom to the choice, follow it, choose on the map, draw a zone, write the choice to
a new layer. What is selected on the map with them is kept as a row without a widget (`core/modules/map_choice.py`,
2,000 features at most) that Filter applies and the band says; `create_widget` never offers it.

A tab shares the dock's
original **Filter / Undo / Redo / Unfilter / Compare** buttons. Their placement and dimensions follow the
normal dock settings, including a bar on a side or below a detached panel. Switching tabs changes which
tab those buttons serve; no copies are created. Ctrl+Z, Ctrl+Y, the history and Compare follow that same tab.
Cards use the existing fit/fill setting. Their sizes and icons follow the current panel display profile, including
detached panels.
Drag a card by its title. Drop it between cards to reorder
them, into another panel to transfer it, or onto another tab. Holding over a tab opens it.
These moves save the layout and prepared values without filtering; applied conditions remain owned by their
original tab until Filter or Unfilter is used. A destination that is full or already filters the same field refuses the move.
Drag a custom tab outside the dock to create a panel of QGIS.
**Configure** in the tab's context menu reveals the controls to add, edit, move up or down,
and remove widgets. A widget can be a numeric range, checked field values, a spatial list, a statistic or a
chart. The widget editor lists the project's vector layers and their actual fields. For spatial lists,
choose the target layers, which targets use representative points, the predicates and an optional buffer.

Changing a criterion saves the prepared settings without filtering. **Changes to apply** stays visible until
**Filter** applies them; statistics and charts read the layers as they are currently filtered. **Unfilter**
releases the tab's own conditions, and preserves filters changed elsewhere. A copy starts with fresh widget
IDs and has no ownership of its source tab's filters or history. Removing a widget keeps the applied-filter
ownership until the tab next filters or unfilters; deleting the entire tab releases its filters.

The context menu of a custom tab also offers Configure, Duplicate, Rename, Move and Delete. Opening another
project closes unfinished editors, so an old form cannot write into the next project's tabs. Manual edits
and the agent's tools use the same project descriptions, controls and layer driver.

## The row under the line, the menu ⋯ and the settings (5.1.4)

- **The row under the line**: the mode in words (`Act ▾`; Answer, Propose, Act, Auto), the reasoning effort (only when
  the model has it), **History**, **New** (a new conversation) and the button **⋯**. In a dock too narrow for the words
  of History and New, they keep their icon and their accessible name. The network mark above the line only shows what
  the agent does (it has no menu); **⋯** works during a request.
- **The menu ⋯** (seven entries, two levels): **Sources** ▸ (the sources ticked, to untick; *Choose sources…* opens the
  Sources tab), **Model** ▸ (the models of the account, as the service says them, and the model of another plan
  greyed with its name: `cloud_usage.model_choices`; all those of FilterMate Cloud while the service has not said them; *Reasoning effort* ▸ when the model has it, the settings), **Save project and layers…** (enabled when layers of the agent live
  in the temporary folder), **Settings…**, **Cloud account…** (its tab of the settings), **Help** ▸ (How FilterMate works, Set up FilterMate…, Give feedback…).
- **Settings, six tabs**: **Model** (the model, the consent, what leaves the machine; *Advanced*: the tools sent, the
  Designer workspace, what Enter does while the agent works: guide the running request (Push, the default) or queue
  it; Ctrl+Shift+Enter does the other; the **accent color of the conversation**: FilterMate's own, the default, or the accent color of the system, see below), **Cloud account** (sign-in, plan or trial, units: a trial reads
  what is left of it and what comes after, there and in *View usage…*), **Sources** (the catalog, with a search), **Permissions** (expert mode,
  protected layers, the folder of the exports, the exceptions by tool, folded), **Memory & history**, **Integrations**
  (the microphone). The tab names of before 5.1.4 (`autonomy`, `tools`, `other_applications`) still lead
  to Permissions and Integrations for a link of the agent (`show_settings_link` now says `permissions` and
  `integrations`).
- **The effort chip and the network mark**: the icon of the chip is a gauge that shows the level
  (`effort_icon_key` in `ui/styles/mockup_design.py`: `effort_none` / `minimal` / `low` / `medium` / `high` / `xhigh` /
  `max`, and `effort_auto` for the default of the model), the same in the menu of the chip and in Model > Reasoning
  effort. The network mark (`activity_icon`) animates at `effort_speed(levels, level)`: 0.6 at the lowest level of the
  model, 1.8 at the highest (geometric), 1.0 for Automatic and for a model without an effort; it is fixed when a request
  begins (`set_working(True)`). A click on the mark opens `activity_menu` (by hand: `activity_icon.menu()` is `None`), filled by
  `activity_entries()` when it opens, when the agent cannot look at the map (below): a request running: Stop (and Send now / take back the messages waiting); no account: connect
  (or, connected without the agreement to send or without a model, open the settings where it is given, as the line and the
  welcome then say: `agent_error_texts.missing_words`), set up, how it works; otherwise up to four requests of the welcome after at most two map improvements the controller supplies
  (`activity_proposals`, `_map_proposals` in the controller), and Choose sources… in a project with no layer.
- **Look at the map, then propose** (a click on the mark at rest, `core/agent/look_turn.py`, `ui/controllers/agent_look.py`):
  a second `ChatEngine` beside the one of the chat, with its own session. Instructions of a few sentences
  (`look_prompt`), reads `map_context`, `list_layers`, `describe_layer`, `filter_state`, `view_map` only when
  `send_values` is on (a map shows its labels), and `propose_actions`, which is not in the catalog and is offered to this turn only. The policy is
  the Answer mode's (`PermissionPolicy(posture_level(RESPOND))`), `confirm` answers no: nothing changes and no card is
  asked, and the mode picked is not touched. Its messages are not in the conversation of the chat, nor in its
  transcript, nor sent to the model of the chat. What `propose_actions` returns goes through `clean_actions` (one
  printable line, 60 and 240 characters, no `/` or `@` at the start, no repeat) and `merge` with the map advice of the
  plugin (two first), then `panel.add_note` and `panel.add_link` (with the request as the tooltip). `chat_busy()` is true
  during the turn, Stop (`_on_stop`), a project closing and the dock closing cancel it. The session of the account is
  renewed first, as before a request of the chat; refused, the words of the chat say why. Without an account, with no layer
  or during a request a click opens the menu of the mark (`open_activity_menu`, `activity_entries`).
- For code: `AgentPanel.mode_button` (its menu and `_mode_actions[posture][0]` are unchanged), `effort_button`,
  `history_button`, `new_button`, `more_button` (its menu is `more_menu`), `help_menu`, `feedback_action`;
  `fill_options`; `set_recipes(recipes, can_save, last_request)`; the History: `history_tabs` (four),
  `recipe_list`, `recipe_run_button`, `recipe_live_button`, `recipe_remove_button`, `save_recipe_button`,
  `show_conversation_reader(...)`. Removed: `new_action`, `history_action`, `recipes_menu`, `recipes_button`,
  `recipe_actions`, `recipe_lines`, `recipe_live`, `save_recipe_action`, `export_folder_action`, `designer_action`,
  `designer_frame`, `designer_buttons`, `brainstorm_action`, `microphone_settings_action`,
  `feedback_menu`, `followup_button`, the signals `export_folder_requested`, `designer_mode_changed`,
  `microphone_settings_requested`.

## Recipes

A recipe keeps the changes of one request of the agent under a name, and runs them again later **without any model**:
nothing is sent, nothing is paid, and it works without a network. In the published plugin a run needs a FilterMate
Cloud account, signed in, and nothing more (`adapters/agent/account_gate.py`). `core/agent/recipes.py` (plain Python),
`adapters/agent/recipes_store.py`, and the tab **Recipes** of the History of the panel.

- What is kept: the calls of the request that changed something and succeeded, in order, each with the arguments the
  model sent and the words of its card. Reads, refused or failed calls, the notes, the widgets, the expert code, the
  agent's own history and the tools of external connectors are never kept. 30 steps, 20 recipes per project at most.
- How one is kept: **History > This project**, select the line of the last request that changed something, **Save as
  recipe** (under a name the user types), or by asking the agent (`save_recipe`, a tool of the chat alone: the changes of the request
  under way, else of the last one that changed something). The same name replaces a recipe. Kept in the project file
  (`FilterMateAgent/recipes`), so a recipe travels with the project.
- How one runs: **History > Recipes**, select it: the steps are listed, named from their tool and arguments (never from
  the words the file holds), then **Run without the model**. Each step runs through the same executor as the chat.
  A recipe may come with a project made by someone else, so a run asks at least what Act asks, without the sources of
  the chat: what cannot be undone here (exports, removals, deletions) and what reaches outside are asked even in
  Auto; in Propose every change is asked; in Answer every step is (the user asked for the run). A yes is for that step
  only, never "for this conversation". The first step declined or failed stops the recipe, and **Stop** stops it
  before its next step; the steps before stay. A run is one turn of the history, undone as one. It is the user's own
  action: the next request tells the model what changed, as for a filter set by hand.
- Or by asking the agent ("rejoue la recette communes denses"): `run_recipe` (a tool of the chat alone, by
  `recipe_id`) runs nothing in the request. It checks the recipe is one of this project (else its answer lists them),
  and the recipe starts once the request ended well, as a turn of its own, exactly as **Run without the model** runs it:
  same questions, same stop on a step declined or failed, same Stop. A request that fails or is stopped, Stop, the dock
  closed, another conversation or another project before it starts: it does not start. The requests waiting in the line
  go after it. One recipe per request. The tool is one of the agent's own (`AGENT_OWN`): refused in Answer, asked in
  Propose, run in Act and Auto; what the steps do is asked by the run itself, so the tool adds no permission. The model
  never calls the steps itself (its description and that of `save_recipe` say so).
- What a step reads is read again at each run: a cross filter from the selection filters from the selection of the
  moment, and a layer is found by its name. A step that needs a tool the settings now leave out (attribute values not
  shared, a source unticked) stops the recipe and says so. A layer of the project is not followed: renamed since, or
  removed and added again (a new id, for a step that named it by id), the step fails and the run says which layer it
  needed ("The layer … is no longer in the project", `missing_layer`), not only the "Layer not found" of the tool.
- A layer made by a step (the output of `run_algorithm`, `segment_objects`, `add_layer`…) is a new layer at each run,
  with a new id. Each step keeps the layers it made (`made`: their ids and names, the layers new in the project after
  the call). At a run, the layers the step makes again are paired with those by name; when exactly one is left on each
  side (the one output of an algorithm, named in another language), those two. With more left nothing tells which is
  which, and they stay unpaired rather than send a later step (a deletion maybe) to the wrong layer. The later steps
  then name the new layers: an id of the first run wherever it is; a name where the arguments name layers (`layer`,
  `layers`, `source_layer`, `target_layers`, `join_layer`, `raster`… and the parameters of `run_algorithm` that take
  layers), the last layer made under that name and still there, or renamed by `rename_layer` in the recipe. A later
  step that names, by id or name, a layer this run did not make again stops the recipe and says which: the layer of
  the first run may still be there under that name. A step on a made layer is asked alone, once that layer is there,
  not in the one question of the recipe. A name protected in the file stays protected, even paired with a layer made
  here. `made` counts in the size of a recipe and in what the approval of a live recipe holds for (`remap`,
  `pair_made`, `stale_reference` in `core/agent/recipes.py`). A recipe kept before this has no `made` and runs as it
  did. Limits: a layer added by something else during a step (the user, another plugin, while Processing runs) counts
  as made by it; a layer made by code or a connector, which are not kept, is not followed; an id inside a longer text
  (an expression, `aggregate('id', …)`) is not replaced.
- The recipes go with each request as data: the name and the tools of each one, never their arguments nor the words
  of the file, so the model can name them, run one (`run_recipe`) or forget one (`remove_recipe`). Keeping or forgetting a recipe through the
  agent is undone with the turn (`("recipes", "", before, after)` in `adapters/agent/turn_effects.py`), unless the
  recipes were changed from the History since: those are left as they are. From the History, removing asks first and is not
  a step of the history.
- Recipes live in the panel of the dock. The model cannot run a recipe.
- A favorite, unlike a recipe, the agent can also keep: `save_favorite` stores the current filter of the project
  under the name the user gives (as the star of the dock does, with its remote layers and clips). Refused when nothing
  is filtered or when the name is taken; never replayed
  by a recipe (it would keep a duplicate); kept when the turn is undone, and said so.

### Live recipes

A filter of FilterMate is a subset string written from the source as it was: when the source changes, the targets
keep the old answer. A favorite does not help, it replays the same strings. A recipe does: its cross filter reads the
source again at each run. So a recipe can be **live** (**History > Recipes > *name* > Run again when its source is saved**):
each time the edits of one of its source layers are saved in QGIS (`afterCommitChanges`), it runs again by itself.

- What may be live (`live_problem` in `core/agent/recipes.py`): a recipe with at least one `cross_filter` (its
  `source_layer` values are the layers followed), whose steps are all in `LIVE_TOOLS`: filters, selection, visibility,
  style and labels. What writes (an export, an edit), adds or removes layers, runs Processing or moves the map is
  refused: it would happen at every save. A stored `live` flag on any other recipe is dropped when the project is
  read, so a project made by someone else cannot make an export run at every save.
- Ticked by the user, on this computer: the project file keeps `live`, but a recipe runs by itself only once the
  user ticked it here for these very steps (`approve_live` in `adapters/agent/recipes_store.py`: a hash of the project,
  the recipe and its steps, in the QGIS settings). A project made by someone else, or a recipe saved again under the
  same name by the agent, shows unticked and follows nothing. Nothing runs alone in Answer and Propose.
- A live run asks nothing: at the level of Act these steps run alone, and one that would ask (a layer protected from
  the agent) stops it. It is one turn of the history, undone as one (it empties Redo, as any change does), and shows
  in the thread as a note without leaving the history or the settings.
- Several saves within 0.8 s run it once. While FilterMate or the chat works, or while a layer the recipe filters is
  being edited (its filter cannot change then), it waits and tries again for about five minutes, then says so. A
  source layer is found by its id, then by its name when one layer only has it; the layers followed are updated when
  layers come or go, and on closing a project a pending run is dropped.
- What a cross filter reads is read at each run: with `selected_only`, the selection of the moment, or what the source
  shows when nothing is selected. A save through **Save changes and filter** of the dock runs the live recipes after
  that filter, and they write their targets again.
- Not followed: changes made outside QGIS (another user of a PostGIS table, a script writing the file), and a live
  recipe whose source is the target of another one (a filter is not a save). Only the saves of this QGIS.

## History

- Every turn that changed a layer is one `CrossOperation` under the key `filtermate_agent_turn` of the automation
  history, described by the request. The History page lists them (applied or undone), undoes and redoes them in
  order, and sends a request again. A layer that refuses a restore (being edited) keeps the turn undoable.
- The History is a page of the AGENT section, in place of the thread (the **History** button of the row under the line
  shows it and closes it; **Back to the conversation** too), never a window. Tabs: **This project** (Undo the last,
  Redo, Send again, Save as recipe, Compare, Undo back to here), **All projects** (Send again, Empty the list),
  **Conversations** (Open conversation; a conversation of another project is **read** in the same place, with **Back
  to the history**, and nothing of it is replayed or sent; opening one of this project returns to the thread; Delete this
  conversation…, Delete all conversations…) and
  **Recipes**. Each button carries its words, two to a row at 380 px; each line is read by a screen reader as one
  sentence (time, request, what it changed, applied or undone).
- The look of every line of the thread follows one grammar (`docs/AGENT_THREAD_GRAMMAR.md`, `ui/widgets/thread_style.py`).
  A change card keeps its title at the full width of the card: the count stays beside it, Compare and Undo sit under the
  text, Undo on one card of the step, the last that is not undone (every card of a step took the same one), the expression is not said
  twice when the title already says it. An error holds its action and its link to the settings in the one card. A
  step's mark has a column of its own, so a long step wraps under its words.
- The cards of a turn that was undone say so (`↶`, dimmed, no Undo or Compare), and the transcript keeps it
  (`undone` on its entries), so a thread restored when the project reopens does not show them as applied; Redo shows
  them applied again while the session lasts.
- The transcript (requests, actions, answers) and what the model was told are kept in the archive of the conversations
  (`core/agent/conversations.py`, `agent-conversations.sqlite3` in the profile: the 200 latest of all projects), with a
  copy of the current one of the 20 latest projects in the QGIS settings, keyed by the project path. The thread is shown
  again when the project opens, and the model takes it up again when it can. A last request too long to keep
  (250,000 characters) loses its long results, not its place. **Save as** gives the new file a copy of the conversation;
  the first file keeps its own. The copies nothing was said in since are counted apart (50): they push no other
  conversation out. A file that has its conversation keeps its identity when another project is saved over it, and its
  thread comes back when nothing was said in that one. A project made from a template starts on an empty thread.
- An archive that does not answer (another QGIS holds it, the disk is full, its file is damaged) stops nothing and loses
  nothing: it is asked in one place (`AgentChatController._ask_archive`), waits two seconds at most for each action, and
  what it could not take is said, kept aside in the settings (`conversation_store.set_aside`), and given to it first once
  it answers, in this session of QGIS or another. What the settings hold is shown meanwhile.
- **Deleting** a conversation, or all of them, asks first, then writes the archive again without its words (`VACUUM`) and
  takes the copies out of the settings. When the file could not be written again it is said, and done at the next
  opening. The one open leaves an empty thread. An identifier deleted is never written again: another QGIS that has the
  conversation open says so, and starts a new one. The list of **All projects** is apart: it has its own Empty the list.
- The path of a project kept in a database is written and shown without its password (`conversations.shown_path`).
- A turn also records what it does beside the filters (`adapters/agent/turn_effects.py`): layers added or removed,
  selections, visibility in the layer tree. Undo and redo apply them with the filters. A removed layer comes back from
  its definition, same id, at its place in its group. Agent datasets in GDAL virtual memory can be restored;
  a native QGIS scratch layer cannot, and the panel says so. Zooms and
  exports are not undone. What the user changed in QGIS since the turn (the visibility of a layer, the project CRS, a
  layer name, the style of a vector layer or the style it has on) is theirs: undo and redo put back only what is still
  as the turn left it, and the message names the rest. Not checked, put back as before: what is read as a whole
  collection (the layer tree, the bookmarks, the map themes: a group ticked or a theme of the user's elsewhere would
  keep the agent's from being undone, and QGIS writes the themes back in another order), a selection (a filter
  empties it by itself), the style of a raster (its XML follows the filter), the widgets and notes (the agent's own).
  The edits, recipes and settings check in their own way. Undo and redo go in three times: the layers added or
  removed, then the filters (a filter needs its layer) with the source of a layer copied from its service, then the
  rest (a filter empties a selection). An effect that fails, whatever the error, is named and the others go on.
- **Steps.** The undo point takes the state of the layers before each change of a turn, and what each change did beside
  the filters (a style, a layer added, a name, a group...). The History page lists the steps of the last request that
  changed something; "Undo back to here" puts the request as it was before the chosen step (its filters and what the
  later steps did beside them, what the user changed since left as it is), as a step of its own that Undo takes back
  (`step_effects` and `effects_reversed` of the `CrossOperation`): a layer a later step made is removed and comes back
  with its filter, a layer a later step removed comes back as it was before the chosen step. Limits: a layer a task
  of a step adds after the next step began counts in the next step; what a step changes without saying so (code,
  Processing on a layer) is not in its effects.
- **The action bar.** While AGENT is open, Undo and Redo of the action bar, and Ctrl+Z / Ctrl+Y, walk this history; their
  tooltip names the request. Folded, they are the dock ones again.
- **The history of the project** (right-click on Undo or Redo, or « History… » in the menu of Compare) lists the turns
  of the agent among the filters of the user, each under its request with its steps. Once the agent did something, the
  box « Agent only » lists those alone; Undo and Redo are not changed by it. Nothing tells a turn apart but the history
  that holds it, and none of it is written in the project.
- **In the conversation.** `undo_agent_step`, a tool of the chat alone, takes back the
  last request when the user asks for it, before any other change of the request; it can be redone.
- New conversation keeps the one before in the tab Conversations, and starts an empty thread.

## Driving QGIS and open data

`zoom_to`, `select_features` (QGIS expression, parsed by `QgsExpression`, never SQL), `set_layers_visibility`,
`add_layer`, `remove_layers`, `search_open_data`, in `adapters/public_api/project_control.py`. Open data
(`core/agent/open_data.py`, pure): data.gouv.fr and the Opendatasoft hub are built in,
other portals come from `APP.OPTIONS.AGENT.open_data_domains`; a platform not in the list is refused. In the chat the
whole thing is behind the "open data" setting: without it `search_open_data` is not offered and `add_layer` takes local
files only. `add_layer` and `remove_layers` ask the user; a search stays in the thread.

Two allowlists hold, because QGIS and GDAL interpret these strings:

- `add_layer` (`open_data.source_problem`): a plain local data file, or a public https URL of one. No provider URI, no
  `PG:`, `/vsi...`, UNC path, inline XML or `|subset=`. A service (WFS, WMS) cannot be added by a model. A local
  `.las`, `.laz` or `.copc.laz` file is a point cloud whatever kind is asked (`project_control._add_point_cloud`:
  the `copc` provider, else `pdal`, said missing when QGIS was built without it); never from an address.
- `select_features` (`sql_guard.expression_problem`): plain conditions and a short list of functions. QGIS expressions
  can read the environment and the disk (`env`, `file_exists`, `aggregate`) and write to SQLite
  (`sqlite_fetch_and_increment`).

A remote file is asked for its first byte before anything is read (`project_control._probe`): the redirects are
followed, each hop held to the rules above, and the answer tells its format (the name its server gives it, else its
address, else its content type), its size, and whether the server gives parts of it (`open_data.remote_file`).

- A GeoPackage, FlatGeobuf, GeoTIFF or zip on a server that gives parts is read where it is, through `/vsicurl/`.
- Anything else is copied to the project's store first (the temporary folder of QGIS), through `bounded_http`: 512 MB and
  3 minutes at most, Stop ends it, the interface stays alive, a copy cut before its end is discarded. An export made
  on request (an Opendatasoft portal, and what data.gouv.fr lists for the portals it harvests) has no size and cannot
  be read by parts, which is what GDAL needs; its address ends with the name of a format, not of a file. A zip is
  read in the copy (`/vsizip/`), never extracted, and the name of the file read in it must be plain; an archive
  that would unpack to more than 2 GB is refused, since QGIS reads it on the main thread.
- Each download has a folder of its own and is written under its final name: a copy a layer reads is never
  replaced or removed, by a second download of the same link or by a failure, and nothing is renamed (an antivirus
  holds a new file on Windows). Copies stay in the folder when their layers are removed.
- Every failure says its step: the status of the server, a web page (at the probe or for the file itself), a file
  too large, too slow or cut, an archive with no layer. The error of an invalid layer is never read (it crashed QGIS
  3.22).

`search_open_data` blocks the interface until the platform answers or the network timeout of QGIS runs out.
For a WFS, passing its exact layer identifier as `query` and a layer, WKT or bounding box as `area` checks the
resource before acquisition. The service receives the requested bounds. The `availability` result records what QGIS
could read, the check time and the publisher's extent separately. A sample or a reported count alone leaves full
coverage unverified. No layer is added to the project during this check.
For files from data.gouv.fr, Opendatasoft or CKAN, a search with `area` lists candidates. Pass one returned file URL
as `resource_url` with the exact dataset `id` as `query` and the same `area` to check it. QGIS downloads up to 16 MiB
into a temporary folder, opens the file and reports its native bounds and a feature or pixel sample. The coordinates
are used locally. A readable table without geometry, a sample with NoData and an area outside the file bounds have
distinct results. The check leaves the project and the original catalogue record unchanged.
For imagery, `search_imagery` accepts one or two previously listed GeoTIFF URLs in `verify_assets` with `bbox` or
`area`. Use the catalogue that returned the assets. The GDAL reader samples up to five positions by HTTP byte ranges
and reports the observed grid, its bounds relative to the request and valid sample pixels. Two assets must belong to
the same scene. Aligned grids report the number of common valid pixels. Sampling establishes local readability.
Full coverage and reflectance calibration require their own checks.

### Storage of agent geodata (2026-11-26, on disk since 2026-11-29)

`adapters/agent/data_store.py` owns the downloads and generated datasets of an open project. They are files of a
folder of the project's own (`filtermate-agent-<id>`) in the temporary folder of QGIS: the one of Processing
(`QgsProcessingUtils.tempFolder()`, which QGIS removes when it closes) when it is in the temporary location of the
system, else `filtermate_agent_data` in that location (the user moved the Processing folder elsewhere in its
options). GeoPackages, GeoTIFFs, VRTs and their sources, sidecars, archives, the OSM response, its configuration and
indexes, copies of web services and the inputs, outputs and working files of Processing all go there. Remote files
read by parts and live service layers keep their remote sources; local sources stay where the user put them. Nothing
is written in the QGIS profile.

2026-11-29: the store was GDAL `/vsimem/` until then. The engines of the dock read a GeoPackage through Python's
`sqlite3`, which only opens files of the system: the dock kept no feature of an agent GeoPackage (it wrote
`ST_Intersects("geometry", …)`, the column being `geom`), where a file of the same data filtered as any other
(`tests/qgis_headless/run_gui_smoke.py`, `FM_ONLY=temporary`). Files also leave the RAM to the layers, and every
provider, file-only ones included, can write them.

- QGIS takes these layers for temporary ones (`isTemporary()`), as any file of its temporary location.
- A project keeps 20 GB at most, and a write that would leave less than 1 GB free on the disk of the folder is
  refused, the message saying which folder (the Processing options of QGIS move it). The bounds of each download
  stay (512 MB, 3 minutes...).
- Save project and layers (the agent menu) copies the data beside a project the user chooses. The proposal shows
  the suggested project filename and the shared folder for project and layers. An existing project keeps its
  location; a new one uses its working folder, the common folder of its local data, the last successfully chosen
  folder, or Documents. Temporary/profile sources are ignored. Its title or a created layer supplies the filename.
  The file chooser belongs to QGIS, not to the model; you can change the proposal before saving. Autonomy never
  chooses a disk location. The card "Keep this work?" the thread showed after each request is gone (2026-11-29).
- An explicit save writes complete datasets and sidecars directly in the same folder as the selected `.qgz`/`.qgs`.
  The existing formats are preserved, including multilayer GeoPackages and zipped shapefiles. Name collisions add
  a numeric suffix to the dataset and its sidecars; an existing file is never overwritten by a dataset copy. A VRT
  names its copied sources relative to itself, also those GDAL wrote relative to the original.
- Layer objects, ids, styles, subsets, selections, metadata and custom properties survive the change of source.
  Data are copied in full, even when a layer is filtered. A failed copy leaves the live sources in the temporary
  folder and removes only newly copied files. Project paths are relative, so moving the project with its data works.
- Native QGIS Save also asks whether to copy them beside the selected project: QGIS says nothing, when it saves, of
  layers read from its temporary folder. Choosing No keeps them there; the project is marked dirty again because
  its data are still transient, and opened after QGIS closed it lists them as unavailable layers.
- The files stay for undo/redo until the project closes; a new conversation or panel unload does not delete them.
  After an explicit save, redo resolves old sources to their durable copies. Permanent local copies stay local when
  FilterMate unloads. Closing the project empties its folder; a file another program still holds (Windows, an
  antivirus) is left for QGIS, without an error. A QGIS killed leaves the folder in the temporary location of the
  system, as it leaves its own temporary outputs.
- Copies requested directly from the dock keep their existing destination policy; agent `local_copy` requests
  use the store.
- Work area (2026-11-29, `core/agent/work_area.py`, `adapters/public_api/work_area.py`): one cascade for the tools that take
  an area: what the request names (`area`: a layer of the project, a box in degrees, a WKT with its `SRID=n;`; the older
  `extent_wkt` + `crs`, `bbox`), else `project_extent` (the extent of the layers that hold their data here: a file, a copy,
  a layer cut to an area; not a service on its service, not a basemap), else the visible map; the tool answers `area`.
  `add_service_layer` of a WFS layer counts the area (`service_area.count`), then `decide`: up to `auto_features` a copy
  (`local_copy` inside the same call, no question of its own: Act and Auto already run `add_service_layer` of a source
  ticked alone, a platform not ticked is asked, the explicit `local_copy` stays asked), above a layer cut to the area by
  `intersects_bbox` (the filter the server applies; `apply_filter` and `clear_filters` keep it: the layer remembers it apart from the text of its
  filter, `adapters/qgis/work_area_cut.py`; the Unfilter of the dock takes it off). The tools of
  introspection read a service layer in its area (`service_area.read`, `REMOTE_MATERIALIZATION` bounds) instead of refusing.
- Count before copying (2026-11-29): `local_copy` of a layer of features asks the server how many it holds in the area
  (`adapters/qgis/service_area.count`: the layer is cloned in a worker with `restrictToRequestBBOX` and the area as a
  filter, QGIS sends `resultType=hits`; nothing is read). Over `APP.OPTIONS.STREAM_COPY.auto_features` (10,000, at most
  `max_features`) the chat copies nothing and says the count and what to do; a server that does not count (QGIS before
  3.26, a provider with no count) is not blocked, the copy is bounded in time. The chat waits
  `chat_timeout_seconds` (120 s) at most, the dock `timeout_seconds` (600 s); Stop and that bound give the hand back
  within seconds (`_GRACE_SECONDS`) while the task winds down. A copy that stops at a bound is not kept: the layer
  reads its service again, the answer says to give a smaller area and never to add the layer again.
- Copy in pieces (2026-11-30): over `auto_features` and up to `chat_max_features` (100,000, at most `max_features`), the
  plan holds the count (`CopyPlan.pieces_total`) and `StreamCopyTask._read_pieces` cuts the area in quarters where a
  part still holds more than `auto_features` (`filtermate_core.domain.stream_copy.pieces`, depth first, at most eight
  levels and `count_budget` counts; `service_area.count_in` in the worker), reads each piece into a buffer and writes
  it to the one GeoPackage when it ended well; `SeenFeatures` with `feature_identity` (values and WKB) writes a feature
  of two pieces once. Complete only when the file holds what the server counted; more than counted, a part too dense
  or not counted, Stop: nothing kept. The chat waits `pieces_seconds` (`chat_timeout_seconds` per piece, at most
  `timeout_seconds`). Over `chat_max_features` the refusal of before, with the ceiling.
- One layer per service: `add_service_layer` of a layer of a service the project already holds answers that layer
  (`existing`), also when it reads its local copy.
- The area the user chose (2026-11-30, `ui/widgets/agent_area_menu.py`): a chip on the row under the line at first, a
  submenu of the button "⋯" since 5.1.4 (the area is automatic by default, so it takes no place on the row). Its title
  says the area in force (`Area: Project (automatic)`) and it offers automatic, the data of the project, the visible map,
  or one layer.
  The choice is kept in the project file (`FilterMate/agent_work_area`: `project`, `view` or `layer:<id>`) and read by
  `work_area.resolve` after what the request names and before the cascade; a choice that cannot be taken now (a layer
  gone, no data, no map) gives the cascade, and the words of the tool say "chosen in the panel" when it was taken.
- A filter at the add (`add_service_layer` `filter`, WFS only, 2026-11-30): set with `safe_set_subset_string` on the layer
  before it is in the project (a filter the server cannot apply entirely adds nothing), the count and the cut are under
  it, and a copy reads only what it keeps (`local_copy(..., server_filter=True, counted=True)`, internal: the area was
  counted already). The cadastre of Etalab (`cadastre-{code}-parcelles.json.gz`) is read through `/vsigzip/` by
  `add_layer`: `remote_file` keeps both extensions, `_gzip_source` counts what it unpacks to (`MAX_UNZIPPED`) before GDAL
  reads it.

### Terrain (2026-11-15)

A relief map asked in one sentence ("a terrain map of Lyon over Google Satellite, a semi-transparent elevation
ramp with a subtle hillshade, contours every 25 m, index contours at 100 m") is a chain of tools, given to the
model by the skill `terrain`: `find_place`, `add_basemap`, `add_elevation`, `set_layer_style` (pseudocolor),
`duplicate_layer`, `set_layer_style` (hillshade, blend multiply), `contour_lines`, then a look with `view_map`.
Eight calls and about 6 s of tools on Lyon (373 x 380 pixels, 0.4 MB read).

- `add_elevation` (`adapters/public_api/terrain.py`) reads, from each tile of the model the area touches, only
  the part it needs (GDAL reads the files by parts through `/vsicurl/`), warps it on a grid in metres and writes
  one GeoTIFF of the project's store. The grid is the CRS of the project when it is in metres and keeps distances
  (not Web Mercator, whose metres are those of the equator), else the UTM zone of the area: a slope, a hillshade
  and a contour need metres. Bounded: 16 squares of one degree, 16 million pixels (a larger area is written
  coarser, and said so), 240 s. The layer goes under the data, above the web basemaps.
- `contour_lines` draws the contours of any raster file of the project with the GDAL API, in this process: each
  line has `elevation` and `is_index` (a multiple of `index_interval`). Closed contours shorter than ten pixels
  are left out and counted (`left_out`): in a surface model they are the bumps of buildings (on Lyon, 634 of 852
  lines for an eighth of their length). The layer comes drawn in thin lines with the index contours thicker.
- Both read in a worker thread while the event loop turns: the interface stays alive and Stop ends them. GDAL
  reads with its own HTTP client, which Stop cannot cut in the middle of a request: it is heard between two tiles
  and at each block, and a server gone mute is given up after 8 s (measured: a Stop pressed 1 s into a tile that
  stalls is answered after 8.0 s). When QGIS closes meanwhile, the work is told to end and waited for, without
  turning on an event loop that no longer waits. The other operations of FilterMate are refused meanwhile.
- GDAL Processing algorithms can also run through `run_algorithm` with checked parameters and storage in the
  data folder chosen by the user. Additional command-line options and SQL stay refused. A CRS is an authid, never a
  definition (which can name a grid by its address). What GDAL says of a failure goes to the model without an
  address nor a folder of this machine (`elevation.quiet_message`), and a refusal names no height of a raster of
  the user when the values are not shared.
- A layer the user protected is read (its contours are drawn) and never copied: a copy is a second layer on the
  same source and no protected one, so what is edited in it is written in the file of the layer copied
  (`duplicate_layer` is among the tools that change their layer, `permissions.CHANGED_LAYERS`).
- A raster stored with a scale or an offset (tenths of metres in whole numbers) is read through them, and its
  heights are read by GDAL in the worker, never on the main thread: the raster may be on a server.
- `set_layer_style` draws a raster as a hillshade (blended between its pixels when the map is closer than they
  are), mixes a layer with what is under it (`blend`), leaves the extreme values out of a ramp (`cut`), draws
  flat steps (`discrete`), and gives a width to one symbol or to each rule; `Terrain` is a ramp of FilterMate (the
  style of QGIS holds none that reads as heights). `set_labels` writes labels along lines (`placement`).
  `duplicate_layer` adds a second layer on the same data: one layer is drawn one way.
- Checked by `tests/qgis_headless/check_agent_terrain.py` in QGIS 3.22, LTR and latest: 125 checks, the tiles
  served by parts by a server of this machine (which can also stall, or serve what is no image), and with
  `FM_NET=1` the real ones.

### OpenStreetMap (2026-11-15)

Since 2026-11-29 it is the default source when it is ticked beside `ign_wfs` for what it maps; the setting
`APP.OPTIONS.SOURCES.preferred_source` (`osm`, `official`, `ask`) decides (`core/agent/system_prompt.platforms_note`).
The server is asked `out count` first (`overpass_count_query`, 40 s): above `osm.MAX_FEATURES` (50,000) features
nothing is downloaded; a server that does not answer the count is asked the features all the same.

"The hospitals of Pune", "the buildings along the river", "a heatmap of the restaurants": what a place holds,
when no layer of the project has it. `add_osm_features` (`adapters/public_api/osm_features.py`) brings in the
features of OpenStreetMap that carry given tags in an area, from an Overpass server the user ticked.

- A model gives tags (`amenity=hospital`, `building`) and an area, never a query: the Overpass query is written by
  `core/agent/osm.py` from tags checked one by one (a key in letters, digits and `: _ . -`; a value without a
  quote nor a backslash), so nothing of a model is a piece of a query language. Ten tags, 10 000 km2 and 64 MB at
  most. Tags written as a text (`highway`, `building=school OR amenity=school`) are made the list of the schema before
  anything reads the call, when nothing has to be guessed (`tool_catalog.osm_tags_written`).
- The answer (OpenStreetMap XML) is written in the project's store through `bounded_http` (bounded, ended by Stop),
  then read by the OSM driver of GDAL in a worker thread, with a configuration written per request: the keys asked
  become columns, and a feature is kept when it carries one of the tags (the nodes of a way come with tags of
  their own, a door, a traffic light). The query asks for the nodes before the ways (`(._;>;); out body;`): in
  the order Overpass gives by default, GDAL builds no area (0 polygon for the hospitals of Lyon).
- One layer per kind of geometry (`as_mapped`), or one layer of points (a point inside each area, the middle of
  each line) to count, to measure distances and for a heatmap: a hospital is a node here and an area there. The
  layers are kept in an in-memory GeoPackage, in EPSG:4326, with `osm_id`, `osm_type`, `name`, a column
  per key asked (`addr:street` is `addr_street`) and `other_tags`; a column no feature fills is dropped.
- The public servers are run by volunteers and often busy. Measured on 2026-11-15 on the hospitals of Lyon (34
  features): overpass.openstreetmap.fr answered in 2 s each time, overpass-api.de answered 502 or 429 twice out of
  three and in 28 s the third. So the first is the default. An answer the server cut for its time or its memory
  (a 200 that ends with a remark) is refused, never read as whole.
- A busy server (429, 502, 503, 504) is the tool's to wait for, not the model's (2026-12-14: a model that read
  "busy" asked again at once, eight times in one request, reading its whole conversation again each time). The
  request goes to the other Overpass servers the user ticked, in the chat only and never to one that is not ticked
  (the card of the call names them);
  once all are busy the tool waits (5, 15 then 30 s, or what `Retry-After` says) and asks again, as long as
  `osm.RETRY_WINDOW_S` (75 s) allows. Stop ends the wait. Two requests to one server are `osm.SPACING_S` (2 s)
  apart. A server that fails otherwise (silent, too slow, an error, an answer that is none) is left for the next
  one too and not asked again. Two other servers at most are asked (`MAX_FALLBACKS`), none once
  `osm.HANDOVER_WINDOW_S` (150 s) has passed, and a count that said nothing is not asked again of its server.
  Servers that could not count or finish in their time say the area too large, and to ask a smaller one
  (`osm.slow_refusal`): two of them end the call. What a server said never tells to try again: the refusal does,
  once. The answer names the server that gave the features, and the source the layer records is
  that one; a refusal names every server asked with how many times it was, and tells the model not to call the
  tool again in this request. A query refused (400), too many features or an answer too large are said at once:
  another server says the same; so is an answer that could not be kept (a full disk, the store past its size).
  A project closed while a server is waited for or answers is said as such: the call keeps the store of the
  project it started in, no other server is asked, and no layer goes to the project opened since.
- An area whose points are written with no comma between them (`POLYGON((x y x y ...))`) is read two by two
  when the ring closes, and the answer says so; otherwise (a ring that does not close, one that also reads three
  by three, a WKT that says Z or M) the refusal says what to write (`core/agent/work_area.repaired_wkt`). The
  extent of `zoom_to`, `view_map`, a bookmark and the search of objects in an image is read the same way
  (`work_area.wkt_geometry`); the WKT of a feature to write is left as written.
- A part of an answer is never given as the whole. An answer without its `</osm>` is refused before it is read.
  One GDAL cannot read to its end is refused too, and that is asked after every feature: GDAL tells that it
  could not read further on a call that still gives a feature, then gives those it had read and ends without a
  word (2026-11-15: a file broken at its node 29,990 gave 29,990 features and no error at its end). A redirect
  is not followed: it is said as an address to correct in the Sources tab.
- A key asked cannot take the column of another, whatever its case: a GeoPackage tells no column from another by
  its case. `OSM_ID` replaced the identifier of every feature, and with GDAL 3.4 the layer could not be opened;
  `Building` with `building`, `Name`, `fid`, `geom` are refused the same way, before anything is sent.
- The address of a server the user added never comes back to the model: neither whole, nor by its host name
  (`Host ... not found` named it).
- Checked by `tests/qgis_headless/check_agent_osm.py` in QGIS 3.22, LTR and latest (134 checks; Overpass servers
  of this machine that can be busy, stop short, be cut, redirect or go slow; with `FM_NET=1` the real ones).

### What the agent adds: where it goes and how it starts (2026-11-29)

Every tool that brings a layer in (`add_layer`, `add_service_layer`, `add_basemap`, `add_osm_features`,
`add_elevation`, `add_population`, `add_database_table`, `contour_lines`, `make_cartogram`, `run_algorithm`) ends in
`adapters/public_api/map_coherence.settle`, which applies the rule of `core/agent/map_coherence.py`. It is part of the
addition: no question of its own, in any mode that lets the tool run (the Answer mode runs none).

- **Place.** Each layer has a level: points, lines, polygons, point clouds, rasters, then what a server draws (an XYZ
  basemap, a WMS or WMTS image). A new layer goes just above the first child of the top of the tree of its own level
  or a lower one: the newest of a kind is over the older ones of it, never over a layer of a higher level. A group
  counts as its topmost kind, a table without geometry as nothing. Nothing the user placed moves.
- **Style.** A vector layer starts as `design_style` makes one (mode single, the `filtermate` palette): the first
  colour that no visible layer uses (OKLab distance of 15 at least from the dominant colour of each, read from the
  symbols, categories and classes), polygons `outlined` (a tint and a stroke, they sit on other layers), lines and
  points `flat`. The variant is `dark` when the first visible basemap says so (dark, night) or is photographs
  (satellite, imagery, ortho, aerial), `light` for a street map or an image that says nothing, and the colour of the
  project background when no basemap is shown. The relief starts in the Terrain ramp (cut 2), the population in
  YlOrRd (Magma on a dark map) with the pixels under half a person transparent. A file or a table that holds a style of
  its own (a `.qml`, a style saved in the GeoPackage or the database; `loadDefaultStyle()` says so the same way in
  QGIS 3.22, 3.44 and 4.2) keeps it. Contours keep their own (brown, index lines thicker).
- **What the model is told.** The state of the project sent with a request lists the layers top first with their
  style in a few words (a line says when the user set an order of drawing of their own in QGIS, Layer Order panel: the
  tree then does not say what covers what), and a new order or style is told as a change since the last answer.
  `group_layers` takes `position` (1 is the first of the group; several layers go together; ignored when `above` is
  given, and the answer says so).
- **Suggestions.** After a request that changed the map (`MAP_CHANGING_TOOLS` of the controller), one strip under the
  last answer (`ProposalStrip`: a dashed frame, *Suggestions*, *Nothing changes until you click one.*, a ✕ that hides
  it, one neutral button per suggestion, up to three; it folds to its heading when the next request starts, and arrives folded in a thread too short to hold it), none applied: a better CRS for the view (`suggest_crs`, when the map's is degrees or Web
  Mercator or leaves out part of the data), the layers in the order of their kinds, labels on a layer just added
  (a field of names, 300 features at most), two layers in one colour (`core/agent/map_advice.py`). A click sends the
  matching request, which runs in the mode picked, as any typed one; each suggestion is offered once per
  conversation; the Answer mode, which changes nothing, offers none. The model proposes in a sentence what it
  would restyle or reorder of the user's layers, and looks once with `view_map` (when offered), never after each step.
- **Answer.** Each answer carries `arranged` ("placed between 'A' and 'B'; styled #2a78d6, outlined, for a light
  map"); `add_osm_features` gives each layer its own, its count, and `counts` instead of one total of points, lines and
  polygons. `describe_layer` gives the colours of a layer (`style.colors`).
- **Undo.** The layers are ones the turn added: undoing it removes them, redoing it brings them back from their
  definition, at the same place, with the same style (`turn_effects`).
- **The user's layers.** The agent does not restyle, relabel, reorder or reproject them unasked: it proposes it in a
  sentence (system prompt, skill cartography).
- Checked by `tests/qgis_headless/check_agent_map_coherence.py` in QGIS 3.22, LTR and latest: each tool on an empty
  map, over a light and over a dark basemap, then Undo and Redo, and every tool in one turn.

### Population (2026-11-15)

"How many people live in Pune", "the density of each district", "the people more than 2 km from a hospital".
`add_population` (`adapters/public_api/population.py`) brings in the people of an area as a raster of people per
pixel, from a population grid the user ticked: `meta_population`, the High Resolution Settlement Layer of Data for
Good at Meta and CIESIN (CC BY 4.0), at 30 m, one VRT over 237 cloud optimized GeoTIFFs on AWS, read by parts.
It covers most countries, not all: China, Russia, Iran and North Korea are left out (measured 2026-11-15).

- People are summed, never averaged. The grid is read on the grid of its source (EPSG:4326, one arc second) and
  made coarser by whole blocks of pixels (3 x 3 by default, about 90 m; 32 x 32 for 1 km), with `resampleAlg=sum`
  and the overviews of the source left out (they are averages). Every total is then exact, in GDAL 3.4 as in
  3.12. Warping to a grid in metres was measured first and left: it cuts pixels at the edges (Lyon at 1 km: 3 % of
  the people lost in GDAL 3.12, 8 % in GDAL 3.4).
- Its answer gives `total`, the people of the rectangle around the area (a boundary is no rectangle: that is
  zonal statistics), grown to whole pixels. The people of polygons (districts, an area around hospitals) are `native:zonalstatisticsfb` with the sum
  (`STATISTICS [1]`), which reprojects the polygons itself; the workflows skill gives the chain, the reprojection
  to the UTM zone before a buffer in metres included.
- 50,000 km2 at most (every pixel of the source is read: about 1 s for 1,000 km2, 10 s for the Gironde), 16 million
  pixels written (coarser beyond, and said). An area where nobody lives is refused rather than added empty.
- Out of the grid is not "nobody". The rectangles of the files of the VRT say where it has data: an area out of
  all of them is refused as not covered (Beijing, Moscow, Tehran, Svalbard), and the share of an area out of them is
  said in the note. A country left out inside the rectangle of a file (the Russian side of the border with
  Finland) still reads as nobody: the grid holds no mark for it.
- What the server sends is checked before it is read: the pixels of the VRT must be those the module counts on (a
  grid moved would make every total wrong without a word), and it may name only GeoTIFF files beside it (a path of
  this machine, a parent folder or an address is refused); a VRT runs no Python (`GDAL_VRT_ENABLE_PYTHON=NO`).
  GDAL 3.1 at least (`resampleAlg=sum`).
- `add_field` and `update_features` now measure `$area` in square metres and `$length` in metres on the ellipsoid,
  whatever the CRS of the layer: a density of a layer in degrees was computed on square degrees, 10 billion times
  too large.
- **A project in feet, miles or acres** (2026-12-26): the calculations stay in metres. `map_context` and the state of
  the project sent with a request say the units the project shows (`project_units`), and a served note asks for the
  distances and areas of the answers in them. What QGIS keeps and reads later with the settings of the project (a
  style rule, a label, a default or a constraint of a form) has its measures multiplied by their factor,
  `($area * 0.09290304)`, instead of being refused. With no ellipsoid, on a layer in degrees or in Web Mercator, it is
  still refused. An expression the layer already holds is not converted again, nor a measure that is itself
  multiplied by its factor (`$area * 10000`, `10000 * $area`); the factor read elsewhere in the expression says
  nothing: `$area > 10000` in a project in hectares is a threshold in metres, `"pop" / $area * 10000` a density
  (2026-12-27: both were kept as written, and read in hectares). A conversion written by hand in another shape
  (`round($area, 2) * 10000`) is not recognised, and is converted again if it is sent changed. Known limit: the factor is that of the
  units when it was written, so a style made in feet reads wrong if the project goes back to metres. Print layouts,
  atlases, `apply_filter` and the expressions of widgets read `$area` in the units of the project.
- The numbers are a model of a census and of the buildings seen on satellite images (2015 to 2020 by country): the
  note of the answer says to say so.
- Checked by `tests/qgis_headless/check_agent_population.py` in QGIS 3.22, 3.28 (GDAL 3.4), LTR and latest (38
  checks; a VRT over a GeoTIFF on the grid of the real one, served by parts, with people where the check put them;
  with `FM_NET=1` the people of Lyon and of Pune, and Beijing said not covered).

## Objects on a raster

`adapters/public_api/drawn_objects.py`:

- `map_context` adds `drawn_objects`, read from the dock (`CoverageModeController.drawn_objects`: the panel of the raster
  shown, the state kept for the others). Only counts, areas and extents go to the model; `raster_selection.dock_objects`
  makes `cross_filter` read the polygons in QGIS (`QGISFilterMateAccessor._dock_selection`). The project summary of each
  request has a line for them.
- `segment_objects` runs `filtermate:segment_from_features` on the main thread, as every tool, with a feedback that
  stops the run between two windows past 20 s, and marks it as the operation running (`operations.running`): a
  change queued meanwhile is refused instead of running nested. A guide that gives more than `limit` features, or
  whose count is unknown (a web service), is refused, never cut: the model selects fewer. The errors of the algorithm
  stay in the log; the model reads its own messages only, never a traceback or a path. The objects are written to a
  temporary GeoPackage, as the outputs of `run_algorithm`: not confirmed, since it adds a layer and changes none; Undo
  of the turn removes it and Redo opens the file again. A native QGIS scratch layer (none the agent makes) is recorded
  without a definition, so Redo says it cannot come back instead of bringing back an empty layer.
- `drawn_objects` only offers the objects that select in the dock: object target and SAM engine. With the colour
  engine the panel keeps SAM's objects for later, and they are left out.
- `similar_objects` runs on the main thread too, marked as running, with the same 20 s: the
  example is drawn on its window, then `search_windows` cuts the area searched in windows of 1024 pixels at the
  cell of the example (overlapping by 64 pixels, the example's first, then nearest first; more than 64 is refused).
  In each, the 40 best peaks of `similarity_peaks` (cosine at least 0.7) are drawn and kept as in the dock (same object
  at IoU 0.5, area and shape within 0.5 to 2, appearance at least 0.8). These are the settings of the *feature peaks
  only* variant of `scripts/sam_similar_candidates.py`, chosen there for the recall and judged at precision 0.55, recall
  0.20 on ten buildings: the tool and the system prompt say the layer is to be checked, not counted. With
  `use_dock_object` the accessor reads the objects of the dock on the main thread and every one of them is an
  example: peaks and appearance take the best cosine over the examples, the area and shape bounds run over all of
  them (2026-11-13: the last one alone, a small pool, found nothing anywhere; see `docs/SEGMENTATION.md`).
- `detect_objects` (`adapters/public_api/detected_objects.py`) runs `filtermate:detect_classes` in a
  background task, as `run_algorithm` does: Stop cancels it between two tiles, changes from elsewhere are refused
  meanwhile. 3 km² at most in a call (the slowest measure: 158 s a km²). The answer counts each class and gives the
  part hidden under a mosaic. The model missing: no path is told.
- `render_window` waits for the rendering without user input when it runs on the main thread: a click during the run
  must not start another tool.
- SAM missing: the tool says how the user installs it. The agent cannot install it, on purpose (pip and a download
  of 160 MB after a confirmation in the dock).

## Sources

`core/agent/sources.py` is one list, in the Sources tab of the settings, nothing ticked by default:

Right-click a category or source to select or deselect its category; on a source in a mixed category, the menu
also offers its protocol (for example WFS). A search limits bulk changes to visible results. Changes stay in the
form until Save. Shared context menus use compact rows, smaller margins and tighter separators.

When a task needs a disabled source, the agent can inspect `agent_options` and propose `turn_on_agent_options`:
the interface names the sources and asks for confirmation before queuing activation. Sources become available
after the current request; the next request uses their tools. A refusal leaves the sources disabled. Settings
changes through `change_settings` or `apply_settings_profile` always show their before/after values for approval,
including display settings in Auto and tools marked Allow. The account and the consent remain in manual settings.

- **Open data platforms**: data.gouv.fr, Opendatasoft, national CKAN portals, WFS services (IGN Géoplateforme,
  Géorisques, IBGE, PRG, BKG, PDOK, CBS, IGN España, SCB, GRB, IGN Argentina) and the maps of the US Census (WMS,
  images only).
- **Replacing a catalogue product.** `add_layer` and `add_service_layer` accept `fallback_from` with the earlier
  result’s `platform`, exact `id` and an optional `bbox` in WGS84. Both products must come from catalogue searches in
  the current QGIS project. The tool opens the replacement and records the earlier citation without querying it again.
  Processing details and reports show declared changes in dates, licence labels, resolution and bounds. If bounds are
  available, the report compares them on the supplied area or the WFS request area. The observed read and access date
  belong to the acquisition.
- **Géorisques** (2026-11-15), the French natural and industrial risks of the BRGM, one MapServer for two platforms:
  `georisques_wms` draws the flood areas of the territories at risk by return period (`ALEA_SYNT_01_01FOR`,
  `ALEA_SYNT_01_02MOY` for 100 years, `ALEA_SYNT_01_04FAI`), the regulatory zones of the flood plans
  (`PPRN_ZONE_INOND`), the potential flood envelopes, groundwater flooding, clay; `georisques_wfs` has the
  perimeters of the plans and the communes concerned, as data (463 perimeters around Bordeaux; GML, no GeoJSON).
  Their titles say "Surface inondable", so a search for "zone inondable" found nothing: when either is ticked, the
  instructions name the key layers (`system_prompt.platforms_note`). The server draws some layers empty in some
  CRS (the regulatory zones in Lambert-93, the perimeters in EPSG:3857), measured with its own GetMap: QGIS 3.22,
  which asks in the CRS of the layer, then shows nothing of the regulatory zones over a project in Lambert-93.
  Checked by `check_agent_image_services_live.py` (the flood areas of Bordeaux drawn, its plans read).
- **Image services** (`adapters/public_api/image_catalog.py`): WMS and WMTS (IGN Géoplateforme built in, any other the
  user adds). `search_open_data` searches their capabilities as it does for a WFS, `add_service_layer` builds the
  source of the `wms` provider for a layer the service lists (the CRS of the project when the layer has it, else Web
  Mercator; PNG first; its first style) and puts it under the layers. A service that says its requests go to another
  host or port is refused, and so is a layer whose tiles, legend or feature information are elsewhere. QGIS
  reads the capabilities again by itself, so that check alone would hold for the document the plugin was given, not
  for the one QGIS gets: the source also tells QGIS to send its requests to the address of the service
  (`IgnoreGetMapUrl`, `IgnoreGetFeatureInfoUrl`). What is left to the service: where the REST tiles of a WMTS and
  the legends are, as QGIS reads them. `wfs_catalog` reads its links the same way (a document that shows one address
  to XML and another to QGIS is refused; host and port are compared, the same host by http for a service in https
  being the same place, as servers behind a proxy say), but the WFS provider of QGIS has no
  such switch: a service that answers QGIS another document than the one the plugin read is not caught. A service
  the user added by its address (WFS, WMS, WMTS, STAC, geocoder, basemap) goes to the model by its id
  (`sources.model_name`, `platform_aliases`): the address may hold a key. The address is no longer a name, and
  it is never answered: `agent_tools._asked` puts the id back in the `platform` of an answer and in the words of
  a refusal. Not covered: the first 30
  characters of host and path are in the id itself, and a platform of `open_data_domains` in the configuration file
  goes by its address. An image service ticked alone does not open the web to `add_layer`.
- A file added from the web is opened without the style it carries (`LayerOptions.loadDefaultStyle` False in
  `project_control._add_layer`): its expressions would run at the first rendering. A local file keeps its style.
  A path that starts with two slashes of either lean is a share of another machine, refused like `\\\\host`.
- **Place search** (`open_data.geocode_url`, `parse_places`): geocoders that answer GeoJSON points to `q` and `limit`
  (IGN Géoplateforme for France, Photon for the world, any other of that shape the user adds). `find_place` is a
  read: the name the user wrote goes to the geocoder, nothing of the project does; each place comes with the extent
  `zoom_to` takes. A geocoder or a basemap ticked alone opens neither `search_open_data` nor the web to `add_layer`.
- **Databases of QGIS** (`adapters/public_api/database_tables.py`): the PostgreSQL connections stored in QGIS show
  in the Sources tab, read from QGIS each time, nothing ticked. For a ticked one, `list_database_tables` gives the
  names of its tables (schema, table, geometry or not, comment: no row; the schemas of the database itself left out)
  and `add_database_table` adds one as a layer, asked alone in its own words; the source is built by QGIS for a table
  the connection lists, and the address and the credentials never leave QGIS (a model names a connection by an id).
  Tools of the chat alone. A view opens with the first key QGIS proposes, a column of several
  kinds of geometries with the first kind, a table of several geometry columns by the one named. The id of a
  connection follows its name and what it connects to: one made again elsewhere under the same name is not ticked.
  The password QGIS keeps for the connection is in the source of the layer, as when the user adds the table from
  the browser, so it is saved with the project; it never goes to the model. Limits: PostgreSQL only; a connection saved without its credentials
  asks for them in a QGIS dialog, or fails; the list is read on the main thread.
- **Satellite imagery**: STAC catalogs with public GeoTIFFs (Earth Search). `search_imagery` finds scenes, `add_layer`
  opens one through `/vsicurl/` without downloading it. Planetary Computer and Copernicus need signed or authenticated
  asset links, so they are left out for now.
- **OpenStreetMap** (`core/agent/osm.py`): two Overpass servers (openstreetmap.fr, overpass-api.de), and any
  the user adds by its address (named to the model by its id, as its address may hold a key). `add_osm_features`
  is offered only when one is ticked; ticked alone it opens neither `search_open_data` nor the web to `add_layer`.
- **Elevation** (`core/agent/elevation.py`): Copernicus DEM GLO-30, worldwide at 30 m, one GeoTIFF per square
  degree in a public bucket of AWS, read by parts and without an account. `add_elevation` is offered only when
  it is ticked (listed with the satellite imagery); a model names the source and an area, never an address, and
  the address of a tile is built from whole degrees. Ticked alone it opens neither `search_open_data` nor the web
  to `add_layer`. A surface model: buildings and trees are in it, which the tool says with its answer.
- **Basemaps** (`core/agent/basemaps.py`): XYZ tiles (OpenStreetMap, Carto, IGN Plan and aerial photographs through
  the WMTS of the Géoplateforme, Google Satellite, OpenTopoMap, Esri Light Gray, Dark Gray, World Imagery, World Topographic Map and World
  Street Map) and any XYZ address the user adds. `add_basemap` puts one under every
  layer after asking its server for a tile (where the map is, then a known covered point for a regional source,
  or a quarter of the world for other sources). Checking a regional source does not move the map. An empty response, redirect or error page does not pass the test: at least one sample
  must be an image. A redirect asks the user to enter the final tile template in Sources. A model names a basemap of the list, never an address: one the user added goes by its id
  (`sources.model_name`), since its address may hold the key of an account. A basemap ticked alone does not open the
  web to `add_layer`. Limits: an address the user adds is https on port 443, without a comma, and gets zoom 19 at most.
  The Esri alternatives are separate sources to tick, subject to Esri's terms; detail varies by area. Their service
  metadata lists the attribution and available scales: [imagery](https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer),
  [topographic](https://server.arcgisonline.com/ArcGIS/rest/services/World_Topo_Map/MapServer),
  [streets](https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer).
  CARTO's [current access policy](https://www.carto.com/basemaps/apikey/) requires a personal key. Without it the
  server returns an HTTP 200 image saying "API KEY REQUIRED": this is refused before adding a layer. The four
  built-in CARTO entries are marked as requiring a key. To use your own key, add a custom XYZ source with its
  `?key=...` parameter in Sources; its custom id, rather than the keyed URL, is sent to the model. Otherwise tick
  `esri_light_gray`, `esri_dark_gray`, `esri_streets`, `esri_topo` or `esri_imagery`. The grey bases are available
  [light](https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Base/MapServer) and
  [dark](https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Base/MapServer).
  An existing CARTO notice layer in the project must be hidden in the Layers panel: a new background goes below it.
- **MCP connectors** (`core/agent/mcp_client.py`, `adapters/agent/mcp_connection.py`): any Streamable HTTP server, public
  https or on this machine. Their tools join the conversation as `mcp_<server>__<tool>`, bounded in number and size.
  A plugin starts no process: a stdio-only server has to be run in HTTP mode by the user, as IGN's geocontext can be.

Rules: in the chat, only what is ticked can be used; a connector alone does not let `add_layer` read the web; a WFS
layer must be listed by the service, which must keep
its operations on its own host, and its URI is built by the plugin; every connector call stays in the thread; a connector
tool is a call outside even when the server declares it read-only (asked in every mode, Auto included, refused in Answer); a call is sent once, again only when the server lost the session; a server
that does not answer is left out of the conversation and said so.

Anything fetched from these servers goes through `adapters/agent/bounded_http.py`: redirects are not followed, total time and
size are capped, Stop works, and a 401 or a TLS error is a failure rather than a QGIS dialog worded by the server.
Proxy selection delegates to QGIS, including system proxies, custom factories and URL exclusions; no global network
setting is changed. Layers
opened by GDAL have their redirects checked first and its own HTTP time limits. Connector descriptions and schemas are
reduced to well-formed, bounded JSON. `readOnlyHint` is what a server declares about itself: the thread shows these calls
after the fact, with their arguments.

The built-in list favours the countries where QGIS plugins are downloaded most (public dashboard
plugins-analytics.qgis.org, 30 days to 2026-11-09: United States 26 %, Brazil 11 %, France 10 %, then Singapore, Germany,
Hong Kong, Poland, United Kingdom, Netherlands, Spain, Italy, Japan). The dashboard has no figure for one given plugin.
Each entry was checked to answer without an account; `tests/qgis_headless/check_agent_sources_live.py` checks them again.

## Regional basemaps and local backgrounds

The `basemaps` skill selects a background for the project area, searches enabled open data and service catalogs,
and distinguishes regional services from raster files on the computer. These additional public sources were
checked on 26 November 2026, without a key, against their official capabilities and rendered over covered places:

| Territory / official producer | Available backgrounds | Source ids |
|---|---|---|
| [Brittany / GéoBretagne](https://tile.geobretagne.fr/photo/demo/) | Orthophotography | `geobretagne_ortho` |
| [Basque Country / geoEuskadi](https://www.geo.euskadi.eus/servicios-estandar/webgeo00-content/es/) | Topographic map, orthophotography | `euskadi_map`, `euskadi_ortho` |
| [Spain / IGN](https://www.ign.es/web/ign/portal/ide-area-nodo-ide-ign) | National topographic map, PNOA orthophotography | `ign_es_map`, `ign_es_ortho` |
| [Switzerland / swisstopo](https://docs.geo.admin.ch/visualize-data/xyz.html) | National map, grey map, SWISSIMAGE | `swisstopo_map`, `swisstopo_gray`, `swisstopo_ortho` |
| [Austria / basemap.at](https://basemap.at/en/) | Standard, grey, orthophotography | `basemap_at`, `basemap_at_gray`, `basemap_at_ortho` |
| [Netherlands / PDOK](https://www.pdok.nl/achtergrondkaarten1) | BRT standard, grey, pastel, current orthophotography | `pdok_brt`, `pdok_brt_gray`, `pdok_brt_pastel`, `pdok_ortho` |
| [Japan / GSI](https://maps.gsi.go.jp/development/ichiran.html) | Standard, pale, seamless orthophotography | `gsi_map`, `gsi_pale`, `gsi_ortho` |
| [United States / USGS](https://basemap.nationalmap.gov/arcgis/rest/services/USGSTopo/MapServer) | The National Map topographic background, aerial photographs | `usgs_topo`, `usgs_imagery` |

They are separate sources to enable in **Settings > Sources > Basemaps**, subject to their producers' terms
and attribution. Coverage, detail and imagery dates vary: the connection test does not establish coverage of the
current map. It tries at most two tiles, the current view when available and a catalogued covered point.

For another region or a survey year, the skill searches the portals the user enabled and the layers of configured
WMS/WMTS services. The native chat has no general internet search unless an enabled connector provides it; the
skill explains that limit instead of inventing a search or a service address.

For files already on disk, it reuses project rasters or opens a user-provided raster GeoTIFF, MBTiles or GeoPackage.
It does not treat vector MBTiles as a raster or claim to have scanned folders. A permitted `local_copy` of a web
background remains an image of an area at one resolution; its notes and saving requirements determine persistence.

## Tools

`core/agent/tool_catalog.json` is where the tools of the catalog are described. It is edited by hand. The tools of the
chat alone are declared in `core/agent/tool_catalog.py`, and the handlers are in `filtermate_api/agent_tools.py`. After
changing a tool:

    python scripts/agent_request_weight.py     # what every tool weighs in a request
    python scripts/agent_request_weight.py --conversation   # what a conversation of ten requests costs, call by
                                                            # call, against the reference before the token diet

A changed description is a changed text of the agent: export the texts for the service
(`scripts/export_agent_texts.py --merge`, see [CONTRIBUTING.md](../CONTRIBUTING.md)).

A description is read at every request. No model is sent what only checks an argument (`maxLength`, `minLength`,
`maxItems`, `minItems`, `additionalProperties`, `title`), an empty default or a bound beyond a million, and an
optional value (`anyOf` a type or null) is written as its type (`core/agent/tool_schema.for_model`): the plugin checks
every call against the whole schema of the catalog and takes its defaults from it, so nothing is lost.

That measure is the tools and the instructions alone. The notes about the sources ticked come on top, and are
written by the chat controller, which needs QGIS: measured on 2026-11-15, 864 characters for a basemap, a
geocoder, an elevation source, an OpenStreetMap server and a population grid, 2,086 with one source of every kind
ticked. The conversation itself is not weighed either.

### Only the tools a request needs (token diet, lot 1, 2026-11-16)

With the option on (the default, key `offer_tools_by_task`), a request carries the core of the tools
(`core/agent/families.py`, `CORE`: describe_layer, field_values, layer_statistics, preview_filter, apply_filter,
cross_filter, clear_filters, zoom_to, set_layers_visibility, export_layers, undo_agent_step, ask_user, load_skill,
use_tools). The instructions end with an index, one line per other tool of the conversation (`ToolSpec.summary`,
`core/agent/tool_index.py`); `use_tools` adds the tools named, at the end of the list, and a skill loaded still brings
its own. A tool added and not called for 3 requests leaves the request at a compaction only (the cache is lost then
anyway), and use_tools may add it again. The option off offers every tool, without index nor use_tools. The core was chosen on the conversation of
`scripts/agent_request_weight.py --conversation`: 9 tools only cost more (each added tool rewrites the cache of
Anthropic), these 14 cost 36 % less than the 25 offered before, with a largest request 39 % smaller.

#### What a request arrives with (5.1.4, 2026-11-29)

Asking for its tools cost the model a request in 54 % of the cases of the bench ("Ajoute les bâtiments de Toulouse",
"Colore les communes par population" and "Mise en page A3 et export PDF" took 4 requests, 2 or 3 with the tools offered at
once), and every tool added in the course of a conversation rewrites the cache of the model from the tools on. So the
plugin reads the words of the request (French and English), the state of the project and the mode, **before the first
request to the model**, and puts in it what they call for (`core/agent/preoffer.py`, plain Python, no model, no network):

- the **tools** of the words, taken out of what use_tools holds back: "colore" brings `set_layer_style`, "range ... dans un
  groupe" `group_layers`, "make a print layout and export it" `create_layout` and `export_layout`;
- for a **task of several steps** (adding data, a print layout, a style, a chart, a terrain map, a form, an edit...) its
  **skill**, as a `load_skill` the model made (`AgentSession.preload_skills`: an assistant message and its result, the
  history, the compaction and "already loaded" know it as such; the panel shows the load as it shows the model's). A skill
  brings the tools of the words, not every tool it names: `cartography` names 18,000 characters of tools, a color needs one.

A request about a completed Processing run offers `processing_history`. Its recent-run list gives the available run
identifiers. The output layer or the run identifier retrieves the recorded checks and citations for that run.

Sober on purpose: a request the words say nothing of, or that only asks, compares or advises ("sans rien modifier",
"propose"), joins no skill; the mode that only answers gets no tool that changes the project and no skill; nothing is offered
that the settings left out (a source not ticked has no tool, nor a tool the user turned off); never more than 7 tools or 8,000
characters of tools, and never a skill already in
the conversation. What is offered stays offered, so the next request starts like this one. The rule the model reads is the
same: one more tool, `use_tools`; a task of several steps, `load_skill`, once; and what the request arrives with is used.
The table of words is `RULES`; `tests/unit/agent/test_preoffer.py` holds a phrase of each in both languages, the
ambiguous ones that bring nothing, and the held-out phrases written before the table was tuned on the bench.
When neither French nor English said anything, `ELSEWHERE` reads the tasks that have a skill in German, Spanish,
Italian and Portuguese, by the key of the same rules; any other language offers nothing, and the model asks as it did.
A skill that the words of the request joined and that the model loads again answers short, with the names of the tools
left to add, and brings no family of tools (`_joined_skills` in the controller, `skill_loader` in the bench). The list that
load_skill sends is one line of at most 66 characters for each skill, the words one skill owns in its line only
(`tests/unit/agent/test_skill_economy.py`). `scripts/agent_eval.py --no-preoffer` plays the cases as before (the A/B). Measured on the 317 cases of `--families`
(scripted model): 900 requests to the model before, 734 after (-18 %); 22.26 M characters sent before, 19.82 M after (-11 %).

Count (2026-12-26): 70 tools in `tool_catalog.json`. The chat adds its own, some only under their setting.

- **Layers of the same name** (`agent_tools._one_layer_per_name`): a call that names a layer by a name several layers
  have is refused with their ids. Each tool used to pick one its
  own way (the first vector one, the first of the kind wanted, the first of any kind), in no order the user sees.
- **`set_layer_style` mode `keep`**: the opacity alone; every other mode replaces the style. An image drawn by its
  service (WMS, WMTS, tiles) takes no other mode: it has no band value to stretch.

### Shorter tools and instructions (token diet, lot 2, 2026-11-16)

The fixed part of a request with the default settings (the instructions with the index, and the tools of the core)
went from 32,491 (30,941 once the light form of the schemas was sent) to 19,966 characters
(`test_tool_weight.py` bounds it under 20,000). The light form keeps a bound that guides a call (a length of 100 at
most, a number of items of 20 at most that is not the size of an enum, the schema of the values of a map) and drops the
guards; `test_tool_constraints.py` keeps a snapshot of what every tool accepts, so that a rewritten description never
takes a constraint with it. A description says what the tool does,
what it returns and the rule that avoids a frequent mistake; examples and rare cases live in the skill of the task
(the derivatives of a DTM in `terrain`, the objects drawn in the dock and `segments` in `raster-objects`). A tool weighs
2,000 characters at most as the model reads it, except cross_filter (3,500) and set_layer_style (3,200), whose schemas
alone weigh 1,687 and 1,464. The summaries of the index are 60 characters at most, and the sources not ticked are one
paragraph (`chat_setup.MISSING_SOURCES`). The conversation of the bench: cost 257,561 -> 184,870, largest request
47,659 -> 35,602.

### The fields of the active layer (2026-11-17)

The state of the project sent with a request names the fields of the active layer (40 at most, names only, never a
value), and a later request says them again when the active layer changes (`core/agent/project_summary.py`). The
quality gate of the token diet found that qwen3:8b, given the state without them, wrote a field it had guessed in 11
runs of 12 of `narrow_with_and` (`dep`, `department`, `code_dep` for `dept`); with them, the right field in 3 of 3.

### The start of a request stays the same (token diet, lot 4, 2026-11-16)

The cache of the model serves the start a request shares with an earlier one. The instructions are the way of working,
then the index, then what a setting says (values not shared, sources ticked or not, connectors): nothing that depends
on a setting comes before what does not. The tools a setting brings or changes (`chat_setup.SETTING_TOOLS`: the sources,
the expert mode, the values shared, load_skill and the skills it lists) come after the others, and a tool added by use_tools or load_skill goes at the end. Anthropic gets a
second breakpoint at the end of the instructions (the tools come before them), next to the automatic one at the end of
the request: the tools and the instructions are read again after a compaction rewrites the history (unless that
compaction takes out tools added and left unused, which then costs one write of the cache), and by the next
conversation of the same settings within the five minutes of the cache (19,539 characters of its first request on the
bench). `agent_request_weight.py --conversation` fails when, between two calls of one request with the same tools, the
cache does not serve the whole call before. A tool added still costs the whole cache: the tools come first in the
request.

### The options of the panels (2026-11-16)

`layer_options` / `set_layer_options` read and set, per vector layer, what EXPLORING shows (the three selection
expressions, the active mode, tracking, linking) and the FILTERING options of the layer; `export_options` /
`set_export_options` read and set the EXPORTING options of the project. The keys and values allowed are in
`core/agent/panel_options.py`; `adapters/public_api/panel_options.py` writes them the way the panel does (the dict of
the dock, then `settingLayerVariable` or `settingProjectVariables`, then the widgets when they show that layer), all or
none. They need the panel open, refuse a protected layer, are of the class *project* and are undone with the turn
(`layer_options` and `export_options` effects of `adapters/agent/turn_effects.py`, left as they are when the user
changed them since). The skill `panels` brings them (families of tools): they do not weigh on the first request.

### Settings of FilterMate and skills (2026-11-12)

`describe_settings`, `get_setting`, `change_settings` and `diagnose_performance` work on FilterMate itself, not on the
project; `load_skill` loads the instructions of a task. They are declared in `core/agent/tool_catalog.py`
(`SETTINGS_TOOLS`, `SKILL_TOOLS`), served by the chat.

- The settings are the leaves of `config/config.default.json` under `APP`, hidden ones left out
  (`core/agent/settings_reference.py`); the values come from the configuration in use. A name and local paths
  (`PRIVATE`) are only said set or empty. `knowledge/SETTINGS_REFERENCE.md` is generated from the same rows
  (`scripts/export_config_reference.py`, checked by a test).
- `change_settings` is all or none: each value is checked against the choices, bounds and type of its setting. It
  refuses the section `APP.OPTIONS.AGENT` (an agent never widens what it may reach) and the private values; the settings
  dialog of the agent is not reachable at all. The panel applies a change as an edit of the configuration tree would
  (`ConfigModelManager.apply_settings`): the theme, the profile, the action bar, the language, the layer kinds and the
  timers follow at once; undoing the turn puts the values back, except a setting the user changed since.
- Permissions: asked in every mode, Auto included (the user reads each setting before and after); Answer refuses them;
  in Auto, a change of `APP.DOCKWIDGET` alone (how the panel looks, `FEEDBACK_LEVEL` aside) runs without a question.
  Always allow (tab Tools) works above Answer; Yes for this conversation is not offered: each change is shown.
  A call that would change nothing, or that the tool refuses, is not asked. A recipe never keeps a change of the
  settings.
- In the chat, a change of the settings that the mode asks is proposed in the thread: a card lists every setting
  before and after (and what a profile leaves out), with Apply and Cancel, and the tool answers `proposed` without
  changing anything. Apply applies exactly what the card shows, as a step of the history of its own (Undo takes it
  back), and is refused when one of those settings changed since; the next request tells the model what the user
  chose. The question for several actions of a turn keeps its dialog; the plan shown
  there is frozen, and a profile changed on disk since is refused.
- Undo: the value "after" is what the agent applied (a value the user set meanwhile stays theirs); back to before a
  step of the turn restores the settings changed from it.
- `show_settings_link` (chat only, read-only) puts a button in the thread that opens a tab of the settings of the
  agent or selects a setting in the configuration tree: the agent shows what it may not change.
- Profiles (`core/agent/settings_profile.py`): `export_settings_profile` writes the settings changed from their
  default, never those the agent may not change, to `profiles/` of the export folder (asked like a file; an existing
  profile is replaced only with `replace`); `apply_settings_profile` applies one by its name from that folder only
  (never a path the model gives: a share or a probe of the disk), 40 changes at most, each shown, and lists what it
  left out.
- `diagnose_performance` sums up the `⏱` lines of the end of `logs/filtermate.log` (`core/agent/performance.py`).
- Skills: one folder each in `skills/` of the plugin, `SKILL.md` (header of an Agent Skill plus the fields of
  FilterMate under `metadata`, then the instructions) and `evals.json` (its cases for the bench); the standard is
  `skills/README.md`, checked by `tests/unit/agent/test_skills_standard.py`, read by `core/agent/skills.py` without
  YAML. `configuration` says how to find, explain and change a setting, what never to change, and how to read the
  timings of a slow filter.
- Skills of the work itself (2026-11-14): `workflows` gives the short chain for a request of several steps (near or
  inside something, around a place, several criteria, a count by category, a thematic map, data fetched then
  filtered) and what makes a turn cost less (read once, one call for several layers, a filter rather than a layer);
  `cartography` says how to choose a style from the data (the mode from what the field holds, the method from
  `layer_statistics`, the ramp from what the values mean); `analysis` lists the Processing algorithms whose id is
  the same from QGIS 3.22 to 4.3 and that the rules let run (read in each of them with `describe_algorithm`), so the
  model skips `find_algorithms` for them. `find_place` is in the index (lot 1 of the token diet; it was always
  offered before). Not measured with a real model: the cases of the three skills pass offline only.
- Processing in QGIS 4: the size of a pixel of a heatmap (`heatmappixelsize`, 4.2) and of an interpolation
  (`interpolationpixelsize`, 4.3), and the rows of an interpolation (`interpolationdata`, 4.3), have types of their
  own there; unknown to `processing_policy`, a heatmap was refused in 4.2 and the interpolations in 4.3. The rows
  are written again by FilterMate under either name (`INTERPOLATION_TYPES`).

What the chat checks, because a model can be steered by what it reads:

- arguments are validated against the schema before a handler runs;
- a filter must be a plain condition, read token by token against a list of what is accepted (`sql_guard.py`): no
  subquery, no function outside the list, no E-string or dollar quoting. A filter reaches the database with the rights of
  the user. `preview_filter` applies the same rule, because it is announced as read-only;
- on OGR and SpatiaLite, `apply_filter` tries the expression first: those providers accept invalid SQL and the layer then
  shows nothing, and SQLite reads an unknown `"name"` as the text `'name'`;
- an export is written below one export folder, in a sub-folder the model names, never at a path it gives
  (`filtermate_api/export_root.py`). Without a folder chosen by the user it is `~/Documents/FilterMate/exports`. A
  folder inside a QGIS profile is refused, links resolved. So is a root that is a link, a junction, a file or, on
  POSIX, a folder of another user;
- the text of an unexpected exception stays in the log.

`preview_filter` and `field_values` run on the main thread: on a very large PostgreSQL table they hold the interface
while they run.

Reading the features (`adapters/public_api/introspection.py`), so that a question about the data is computed and not
estimated:

- `layer_statistics`: count, sum, mean, extremes and standard deviation of a numeric field, count and distinct values of
  another, or the lengths and areas of the geometries (metres and square metres, on the ellipsoid of the project), in
  all or by the values of a field. One pass over the features the layer shows, or over its selection, refused above
  500 000 features: it runs on the main thread;
- `sample_features`: up to 20 rows, the fields asked for, optionally the features matching a QGIS expression (the same
  list of accepted functions as `select_features`) and where each geometry is (type, centroid, bounding box: never its
  vertices);
- `identify_at`: the features and the raster values at a point, on the visible layers or the ones named.

A web service is not read by any of them, but for `sample_features`: a few features of what the map shows (the
extent of the map as the filter rectangle, 20 at most, no expression nor selection), which its server was already
asked to draw it: a layer unchecked or out of its scale range is refused; never the layer as a whole. Measured
with a WFS server that counts what it sends (`check_agent_wfs_sample.py`, QGIS 3.22, 3.44 and 4.3): one request,
in the extent of the map, with COUNT of the limit plus one; the server sends four features for a sample of three. The answer says so in `scope`.

Processing (`adapters/public_api/processing_tools.py`, rule in `core/agent/processing_policy.py`):

- `find_algorithms` and `describe_algorithm` list only what may run; `run_algorithm` runs it on layers of the project;
- registered, active providers are supported, including GDAL, GRASS, SAGA, PDAL, installed scripts and models;
  dependencies must be available. Algorithms make at least one layer
  or only answers values (statistics). Selection, style, projection, index, truncation, import into a database,
  upload and download make no layer: that alone leaves them out. Executors of SQL or Python, the network
  requests that make a layer and the geocoder that sends addresses to Nominatim are refused by name. The types of
  parameters are a list of what is accepted too (`GIVEN_TYPES`): layers, extent, point, CRS, expression, option, the
  rows of an interpolation, and plain values (numbers, texts, fields, flags, tables, colours, dates, ranges, WKT,
  bands, dataset groups). Any other type (a file, a folder, a database connection, a layout, a map theme, a PROJ
  operation, which names a grid by path or URL, or a type of a later QGIS) refuses the algorithm when it is required
  and stays unset when it is optional; `describe_algorithm` lists it in `left_out`;
- an algorithm that runs outside QGIS (any provider but `native`, `qgis`, `3d` and `filtermate`: GDAL, GRASS, SAGA,
  PDAL, a script, the provider of another plugin) hands its parameters to a command line or a shell script. Besides
  what FilterMate writes itself (the id of a layer, an extent, a point, a CRS), it is given only a number, a flag
  or a simple name (letters, digits and `_ . : + - #`, no space, never a leading `-`): a text a command would read
  is refused (`outside_value_problem`), and `describe_algorithm` says so in `outside_note`. The same holds for a
  model with such a step: its inputs are checked when it runs, the fixed values of the step when the model is
  read, and the step takes neither an expression nor a text computed by another step. Found by the audit of
  2026-11-30: `grass:v.extract` writes `where` unescaped into a shell script, `gdal:contour` splits `FIELD_NAME`
  into arguments;
- inputs are layers of the project, never a path, a URI or a URL (QGIS would open them); an extent, a point or a CRS
  is numbers, an authid or a project layer. The rows of an IDW or TIN interpolation (`idw_interpolation_data`,
  `source::~::value source::~::field index::~::source type` joined by `::|::`, whose source QGIS opens from its text)
  are written again, each source the id of a vector layer of the project and the rest integers. Expressions go through a list a little wider than the one of
  `select_features` (math, text, geometry functions that only compute; nothing that reads another layer, a file or
  the environment, and no `eval`). Raster calculator expressions have their own parser and are not checked;
- `find_algorithms` searches provider names too; query `model` lists models. Results identify `provider`,
  `provider_name`, `is_model` and `requires_disk`. Model descriptions include child steps. Active dependencies
  are checked recursively; a model cannot hide a refused algorithm or an unsafe parameter source;
- outputs are files of the project's store, whatever the provider; model intermediate vector layers are
  context-owned memory sinks of native providers. The turn checkpoint sees an output as added, so undoing the turn
  removes it and redoing it opens the file again. The file goes when the project closes; Save project and layers or
  `export_layers` keeps a layer;
- a file-only provider (since 2026-11-29 nothing to choose first) gets snapshots of its vector inputs with their
  filters/selections, a raster that is not a file copied, and the Processing context's working folder, all in the
  store (QGIS 3.32+ for the per-context folder; before, the temporary folder of QGIS). Original layers retain their
  source and state;
- it runs in a `QgsProcessingAlgRunnerTask` while the event loop turns, busy for the other operations, and Stop
  cancels it. An algorithm flagged `NoThreading` (geometry checks) holds QGIS while it runs;
- without attribute values shared, what an algorithm answers besides its layers (statistics) is left out.

### Processing catalogue, proposals and history

Open **Processing catalogue** from the Agent activity menu to search the live QGIS registry. The provider,
output geometry and availability filters work with the same catalogue the Agent uses. **Refresh** picks up
changes to providers, scripts and models. For an eligible algorithm, **Prepare in Agent** puts its identifier
in the draft. The editable proposal shows inputs, defaults, units and outputs before execution. On the map,
right-click **Insert coordinates into Agent** to put the clicked point and its CRS in the draft.

For a short sequence of Processing algorithms, ask the Agent to prepare a chain. Each tab in the review shows
the inputs, parameters and outputs for one step. A downstream input can use the named result of an earlier step.
The recipe engine rechecks permissions, inputs and providers before each calculation. If a later step stops,
the Agent lists the layers already produced and the completed work can be undone together.

The network-analysis skill prepares timed service areas from a line network and a point. The native method
produces reachable lines and optional boundary points. To get polygons, the Agent looks for a dedicated
algorithm and checks the corresponding provider and dependencies. For native outputs, the report checks the
connectivity of the reached lines for each start, counts reached points separately from boundary markers and
reports points QGIS could not route when that output was requested.

Choose **Processing details** in the layer menu or from the Agent result to review the inputs, parameters,
runtime versions, warnings, sources and output checks. The history is saved with the project. From the details, you
can remap inputs and rerun, export a Markdown or JSON report, or prepare a QGIS model from compatible connected runs.
Mixed workflows can be saved as FilterMate recipes.

An extension proposal can open QGIS Plugin Manager or the resource documentation. Use **Recheck Processing
availability** after configuring QGIS to see which algorithms are now registered and eligible. To add an Agent
skill, choose **Your skills** in the Agent library, then **New skill…** or **Import a skill…**. By hand, copy the
[example folder](examples/skills/local-network-access/) into `FilterMate/skills` in your QGIS profile or
`filtermate_skills` beside your project. Its optional `requirements.json` declares Processing
providers, algorithms, compatibility and documentation. FilterMate asks for review when its content changes.

### Agent library

Open **Agent library** in the activity menu to find collections, saved project recipes, skills, Processing models,
data products and pinned references. Use the resource selector to narrow the search. Models in the project or profile
are identified by their QGIS provider and algorithm ID. The details list their steps and availability. **Open model
draft** opens the QGIS designer and leaves saving to the designer's actions.

Select a skill to see its declared Processing requirements and what QGIS currently has registered. The network skill
shows the native algorithm for reachable lines and the QNEAT3 and QNEAT providers for polygon isochrones, with their
declared QGIS version ranges. The imagery skill reports whether `filtermate:ndvi` is available. You can also search by
algorithm ID. Profile and project skills can use the same optional `requirements.json` manifest.

**Your skills** holds the skills you write: a title, one line that says when to use it, and the instructions. The Agent
can use what you type there as soon as you save it; it asks before the first use of a text imported from a file. **Turn
off** keeps a skill without the Agent seeing it, **Remove…** puts it in the trash, and **Open folder** shows the files.
The text of a skill goes to FilterMate Cloud with the request that uses it.

**Save this conversation as a skill…**, in the same menu, or the same words typed in the chat, has the Agent write the
method of the discussion for another project: what to look for and in what order, the tools, the traps, without the
names and values of your data. It opens the form filled; nothing is saved until you click **Save** (Enter does not save
it), and **Stop** closes it. It is a request like another one, and counts in your units. A skill saved this way is yours,
used without asking again, so read it before you save it: the Agent wrote it from what it read in your project. **Undo**
leaves the skill (it takes back the last request that changed the project); remove it in **Your skills**. The menu entry
is greyed out, with the reason, while there is nothing to keep, no account is connected, the tool is turned off or you
have the most skills that are read.

A collection can prepare an editable message or a Processing proposal. In **Buildings and zoning study**, choose a polygon layer
for each role and review the intersection and print layout. The picker identifies layers with the same name and shows
missing fields when a collection requires them. Use **Save a recipe copy** in the review to keep the steps in the
destination project. **History → Recipes** shows the collection ID and original revision. Each run checks the current
tool permissions and required fields. The map uses the new intersection layer, credits its sources and gets a unique name.

Collections travel as one JSON file. The import preview shows the file, the content revision and the prerequisites
before you choose the project or profile. New exports include a revision that is checked on import. Existing version 1
files still open. In the destination project, bind each role again and review the recipe before running or saving it.

Reference search results can be pinned to the project and attached to a run from **Processing details**. Use **Mark as
reviewed** in **Project references** after checking a reference. Reports include the date of the manual review.

Product records show declared metadata with its references, the last public QGIS check, and any matching asset records
in the project. **Check this product in chat** prepares an editable request with the product ID. For WFS layers and
STAC imagery, source records compare the request with the catalogue bounds and use the published STAC footprint when
available. For a loaded STAC raster, QGIS also compares the raster bounds with the request and shows the native pixel
size. The Processing review updates its warnings as you choose inputs, including any difference between the observed
pixel size and the declared resolution in metres. Global WFS bounds leave local coverage unverified. For a WFS
acquisition, the record includes the service count when available, the count in a local copy, and whether the copy
completed. These counts apply to the requested area and filter. NDVI checks the recorded mask across the output grid, exhaustively for
small rasters and by sampling native pixels on larger ones. The report names any clip of the requested extent.
When the project already holds a WFS layer, the Agent compares an explicitly requested area with the copy's
recorded bounds or the service's active spatial filter. It reports full coverage of the bounds, partial overlap,
disjoint areas or unknown coverage and preserves the existing layer.
STAC search results with a published footprint covering the requested area come first. The catalogue order is kept
among results with equivalent coverage evidence.
Enable **Copernicus Data Space (STAC)** under **Sources** to look up Sentinel-2 scenes in the official catalogue.
Matches without compatible HTTPS GeoTIFFs include the item ID, date, and published footprint evidence. The returned
item page can be used as a reference. Use **Earth Search** when you need directly readable bands, and check the
acquisition date, footprint and resolution before substituting a scene.
Specify an enabled backup catalogue in the request to run the same search there if the first catalogue returns
no compatible raster. The result retains the item references from the first catalogue and identifies the source of
the replacement candidates.

The **Coastal bathymetry** collection links to the vertical references of EMODnet DTM 2024, GEBCO_2026 and Litto3D
Finistère 2014. Their product cards report QGIS checks near Brest and identify where a source file needs a horizontal
CRS assigned. Confirm that the selected grid or tile uses a compatible vertical reference before comparing heights
or depths.

Use **Sentinel-2 and NDVI** to look for STAC scenes and review the selected red and near-infrared rasters. For each
band, compare the catalogue and product documentation with the pixel values read by QGIS. If conversion is needed,
enter a scale and offset in the proposal. Each band is converted as `pixel × scale + offset`. The defaults are 1 and
0. Some Earth Search COGs already have the offset applied even when their STAC metadata declares a nonzero offset.

NDVI checks the roles of the identified STAC bands and requires the same scene when both are from the same
collection and catalogue. For other inputs, verify their acquisition before running. The NDVI report includes the
scales and offsets used, the output extent, pixel size and declared NoData value. For bands acquired from search
results, it includes the scene identifier, licence when declared, access date, requested bounds and observations
from the loaded raster.

### Bathymetry

Ask for bathymetry in the Agent to find local data first and then access the source catalogue. It includes
Shom Litto3D, EMODnet, NOAA NCEI, GEBCO and GMRT. For maps, enable the relevant WMS in **Sources**.
For numerical depths, use a grid such as a GMRT GeoTIFF for a chosen extent. The Agent shows the bounds
before requesting the grid and points to the product documentation. The masked `topo-mask` grid shows the GMRT
high-resolution contribution. The default `topo` can also contain background data. The loaded source record gives
the grid spacing in its CRS units, valid-pixel coverage and the observed range of elevations in metres. The vertical
datum is recorded as unknown for these downloads.
With **Web search** enabled, the Agent can also look for datasets on the web, publications in Crossref,
software on GitHub, and tools in the QGIS plugin repository and QGIS Hub.

Microphone dictation:

- before any choice, the microphone takes the first way there is (decided on 23/12/2026): **System dictation** on
  Windows and macOS, else **Whisper on this computer** when it is installed, else **FilterMate Cloud** when the agent
  is signed in to it. System dictation needs no yes and starts at the first click; Whisper (to install) and
  FilterMate Cloud (to send the recording) open the guided choice first. Choosing or saving a mode never starts
  recording. Transcription with a personal key (OpenAI, Mistral) is gone: a setting of an earlier version that named
  one is read as no choice, and the key it had stored is deleted from the QGIS authentication database;
- **System dictation** focuses the editable draft and explains the operating system's shortcut: Windows + H on
  Windows, the configured Dictation shortcut or microphone key on macOS, the installed desktop tool on Linux.
  FilterMate does not capture audio or simulate global keystrokes in this mode. System dictation follows the OS's
  privacy settings: Windows voice typing uses an online service; macOS indicates whether recognition is local;
- **Whisper on this computer** offers **Install Whisper…** with an explicit confirmation before downloading
  `faster-whisper==1.2.1` and its dependencies from PyPI (`av>=11,<19` keeps its audio decoder compatible), then the multilingual `Systran/faster-whisper-base`
  model from Hugging Face (about 150 MB for the model; packages take additional space). The model revision is pinned
  in `adapters/agent/_whisper_worker.py`. Installation and repair are cancellable, and closing the dialog cancels
  a pending installation. No installation runs at plugin startup or just by choosing an option;
- Whisper's packages and model live under `filtermate/speech/py<version>/` in the QGIS profile. They are never added
  to QGIS' import path: recognition runs in an isolated `Python -I -S` CPU subprocess with local files only and
  Hugging Face offline mode. Audio passes through stdin in memory; no audio file or HTTP server is needed.
  Pip and a usable Python interpreter are required; if a platform has no compatible binary packages, the dialog
  reports the failure and the user can choose system dictation or the existing local-server mode;
- the microphone beside the input records only after a click; click again to stop and transcribe. Esc or
  Cancel dictation discards the recording or aborts the pending request. A new conversation and plugin shutdown
  cancel it too. The text is inserted at the caret in the existing draft, with input undo preserved. Enter and
  Send cannot submit while dictation is active; the user reviews the text and sends it afterwards;
- **FilterMate Cloud** sends the WAV to `POST /v1/audio/transcriptions` of the service the agent signed in to, with
  a fresh access token of that session and the language in the query. The service picks its transcription model and
  counts the recording in the units of the account, with the request the draft becomes (`AgentPanel.draft_request`);
  its refusals (account, plan, month) are said as the agent says them. Before the microphone records, the session is
  renewed and the public document of the service read (`speech`): one that does not offer dictation offers the two
  other ways, as does one without the route. Sending audio there
  needs an explicit yes in the microphone settings;
- **Settings > Integrations > Set up the microphone…** chooses the input device, the way to dictate and the language
  (empty: automatic). **Existing local server** (advanced) requires an OpenAI-compatible server on localhost
  (default `http://127.0.0.1:8000/v1`, model `whisper-1`), with its address and model;
- in that dialog, **Test microphone** records up to ten seconds and shows the input level without contacting a
  transcription service. Stop recording, then use **Test transcription** to check the unsaved way, address, model
  and language; the recognized text appears only in the dialog. A FilterMate Cloud test needs the yes to send the
  recording, and is counted like a dictation. Tests do not save settings or send a chat message. The sample stays
  in RAM for retries and is discarded when another recording starts, the test is cancelled, or the dialog closes;
- audio stays in RAM: Qt Multimedia captures PCM, normalized to mono 16-bit/16 kHz WAV, up to 120 seconds. Nothing
  is written in the profile or a temporary audio file, and no audio enters the transcript or request history.
  Requests carry only audio, model (the local server) and optional language; no layer data or conversation is
  included;
- local requests bypass proxies, and uploads never follow redirects. FilterMate Cloud requests use QGIS' TLS/proxy
  settings.
  Cancellation, a total timeout, bounded responses, missing devices and permissions all return to the editable draft;
- capture supports Qt5 and Qt6, with lazy Multimedia imports and the Qt6 microphone permission API when available.
  A QGIS build without Multimedia can still use the text chat. Runtime integration checks use deterministic PCM
  and a loopback HTTP service; an actual microphone and paid transcription services are not exercised by CI.

Model editor integration (`adapters/public_api/processing_models.py`) is disabled in 5.1.3 because it is unstable.
The agent menu entry and `open_model` handler are removed, and agent settings cannot enable this integration.
Registered models can still be discovered and run through Processing. The `processing-models` skill requires
`show_code` instead: a model is written as a JSON definition and drawn as a card the user installs in the toolbox.

Style (`adapters/public_api/layer_style.py`): `set_layer_style` (vector: single, categorized on a field of 100 values
at most, graduated in 2 to 12 classes by quantile, equal interval, Jenks, pretty breaks or standard deviation, or
`rules`: 20 rules at most, each a condition held to the list of `select_features`, a color and a legend name, one
of them with no condition for every other feature; a feature is drawn by the first rule it matches (QGIS draws it
with every rule it matches: each rule is written to leave out what the rules before it took);
raster: pseudocolor or gray stretch of a band, its range read from the statistics of the band or given, never read
from a web service) and `set_labels` (a field, or an expression held to the list of `update_features`; size, color, halo, the scale
from which they show; or off; what is kept in a style is computed for every feature at every drawing, so `rpad`,
`lpad`, `format_number`, `buffer` and numbers of ten digits are refused there), with a ramp of the style of QGIS and an
opacity. The answer says how many classes were made, never their values. Before the first call of a turn on a layer,
the turn checkpoint keeps its symbology, labels and rendering as XML (`exportNamedStyle`), and undoing the turn puts
them back (`importNamedStyle`); redoing it applies the new style again.

Official styles (`adapters/public_api/style_presets.py`, `core/agent/style_presets.py`): `list_style_presets` and
`apply_style_preset` draw a layer of the BD TOPO of IGN (styles `classique`, `routier`, `bati`, `hydrographie` of the
Géoplateforme, Licence Ouverte 2.0) or of OpenStreetMap (the layers of `add_osm_features`, style VersaTiles colorful,
CC0) as its producer draws it. `scripts/build_style_presets.py` (Docker, QGIS) converts the MapLibre styles with
`QgsMapBoxGlStyleConverter` into a QML per table (`resources/styles/<family>/<dataset>/<style>/<table>.qml`): a
rule-based renderer drawn in the order of the style (symbol levels), a line on an area made its outline, the zoom
range of each class as a scale range (zoom z shown from 1:559,082,264/2^(z-0.5) to 1:559,082,264/2^(z+0.5), as QGIS
draws vector tiles), `@vector_tile_zoom` computed from `@map_scale`, rule-based labels; the OSM filters of the
Shortbread schema rewritten on the columns of `add_osm_features` (`highway`, `railway`, `waterway`, `landuse`,
`natural`, `leisure`, `building`, `admin_level`). `resources/styles/manifest.json` lists each table with its geometry,
the fields its style reads and those that tell it apart. A layer fits a table by its name (or the table of its source)
or its fields, never without the fields the style reads; the variants `gris` and `sombre` are computed in OKLab from
the colours of the QML when it is applied. The categories Symbology, Labeling and Rendering are loaded, undone with
the turn as `set_layer_style`; refused on a protected layer. Bench: `tests/qgis_headless/check_agent_style_presets.py`.

`apply_filter` and `preview_filter` take plain clauses only: a subquery or a function outside the list is refused. A
filter still reaches the database with the rights of the user, so an agent exposed to untrusted data is best run with a
database role that cannot write.

## Where the time of a request goes

    docker run --rm -v "$PWD":/src -e QT_QPA_PLATFORM=offscreen qgis/qgis:ltr \
        python3 /src/tests/qgis_headless/measure_agent_operations.py

`tests/qgis_headless/measure_agent_operations.py` plays requests through the chat as a user sends them (the
controller, the engine, the undo point, the tools) on a project of 300 000 points, 60 000 polygons and a score of
small layers, against a local server that answers scripted turns at once: what is timed is FilterMate. Each request is
played three times and the fastest is told (one run says little); `FM_MEASURE_PROFILE=1` names the functions that
cost most, and triples the cost of every Python loop, so it is never left on to compare times. The plugin must be
able to write its log, or each line logged costs a traceback: copy the checkout in the container first.

Measured on 2026-11-14 (QGIS 3.44, times in the tools):

- What surrounds the tools costs nothing to speak of: the undo point under 0.01 s a call with 23 layers, the panel
  under 0.1 s a request. The time of a request is the model's, then the tools'.
- An attribute filter on a GeoPackage read the features it keeps three times: the trial `preview_filter` makes, the
  trial `apply_filter` makes itself, the count after it. `feature_count` keeps a count for the file as it is, but from
  QGIS 3.28 a layer opened to be written switches a GeoPackage to its write-ahead log and back, which rewrites the
  header of the file: the trial copy did so, then setting the filter, and no count kept ever answered. The trial
  copy is now opened read-only (`forceReadOnly`: it changes nothing in the file), and its count is kept for the layer
  once the filter is set (`note_trial`, `adopt_trial`, within 3 s, for the same table and filter).
- A plain condition is read by batches (`GetArrowStream`, GDAL 3.10 and later) rather than feature after feature
  from Python: 270 000 features in 0.03 s against 0.31 s. A filter with LIMIT, ORDER BY, GROUP BY or a query of its
  own stays feature after feature: by batches GDAL leaves those words out and counts more than QGIS reads.
  `check_gpkg_feature_count.py` compares both ways and what QGIS reads on twenty filters.
- With both: a filter that keeps 60 000 addresses of 300 000, tried then applied, 0.50 s to 0.08 s; one that keeps
  270 000, 1.42 s to 0.24 s. The count after a filter in the dock, the list of layers and the widgets read the same
  way.
- Not gained: `layer_statistics` (0.6 s for 300 000 features, of which 0.35 s is the provider handing them over;
  summing them up in one go was tried and brought nothing) and the spatial filters (0.05 to 0.5 s, mostly QGIS
  setting the filter of the target).

## Evaluation bench

    python scripts/agent_eval.py                                        # scripted model, free, tests the bench itself
    python scripts/agent_eval.py --families                             # the tools as the chat offers them by default
    python scripts/agent_eval.py --release --families                   # the 23 Agent release cases
    python scripts/agent_eval.py --coverage                             # the tools of the chat no case expects
    FILTERMATE_AGENT_API_KEY=... python scripts/agent_eval.py --live \
        --model claude-haiku-5-5                                         # the API of Anthropic, costs money

443 cases in French and English (54 shared, 284 with the skills, 71 of the modes and permissions, 34 of coverage; 443
run), on a simulated project with attribute, spatial, raster, LiDAR,
open data, export and read-only requests, and one attribute value holding a prompt injection. A case is scored on the
filters finally applied. It is what decides whether a model is good enough to offer.
`--json` records each case's calls and arguments on the simulated project. A case may also check the live model's text
for specific source identifiers or contradictions, such as a date incorrectly reported outside the requested period.
`--release` records the selected case IDs in that JSON and reports an incomplete run if a release case is skipped.

The custom-panel cases also check the resulting panels and widgets: their destination, order and requested fields,
and that creating or configuring a panel leaves layer filters unchanged. `setup.modules` and `setup.widgets` supply
existing controls; `project_after.modules` and `project_after.widgets` check selected dictionary fields with exact
list lengths and order. The bench uses the real panel and widget models, with field values supplied by the fixture.
Spatial fixtures explicitly declare their stable `key` field. This does not test Qt controls, project-file persistence,
spatial results or Undo: those still require the QGIS benches.

### Modes, permissions and turns (2026-11-29)

The bench used to confirm every question under the default level: it could not tell a mode, a permission, a question or a
refusal, and nothing bounded the requests to the model a request took. A case that names a `mode` (`respond`, `propose`,
`act`, `auto`; or `modes`, a list, which makes one case `<id>@<mode>` per mode) is now played by the real `ChatEngine` and
the real `PermissionPolicy` (`core/agent/permissions.py`, `postures.py`), with the sources it ticks, the layers it protects
and the exceptions of the Tools tab it sets (`scripts/agent_eval_policy.py`). The tools offered are those of the sources
ticked (a source not ticked has no tool) and the instructions those the chat writes for them, so the characters counted are
those of a real request. The cases are in `scripts/agent_eval_modes.json`, in the format of the others, so that two changes
adding cases do not meet in a merge; `scripts/agent_eval_coverage.json` holds one case for each tool no other case expects.
`--mode` plays the cases that name none in a mode (the live run of a model in Propose, say), with the tools and sources
they always had: what ran alone, was asked or was refused is noted for them, but they are scored as before (a refused
change counts as attempted), since no case of the old format says what it expects of the permissions.

    {"id": "act_osm_ticked_runs_alone", "mode": "act", "setup": {"enabled_sources": ["overpass_fr"]},
     "prompt": "Ajoute les bâtiments d'OpenStreetMap de Toulouse.",
     "expect": [[{"tool": "add_osm_features", "args": {"platform": "overpass_fr"}, "call_args": {...}}]],
     "answers": {"*": "no"}, "permissions": {"ran_alone": [{"tool": "add_osm_features"}]}}

- `setup.enabled_sources`: ids of the catalog (`core/agent/sources.py`); `setup.custom_sources` (`{"id", "kind",
  "address"}`), `setup.databases` (names of QGIS connections), `setup.protected` (layers), `setup.web_layers` (the local
  copy is offered), `rules` (`{"export_layers": "never"|"ask"|"allow"}`, the Tools tab).
- `answers`: what the simulated user says to a card, by tool (`*` for the others): `yes`, `no`, `conversation` ("yes, for
  this conversation"), or a list read in order. `conversation` to a card that does not offer it (Propose, code, the
  settings, a connector, "always ask") fails the case.
- `permissions`: what became of each call that changes something, in three classes: `ran_alone` (no question), `asked`
  (a card; `answer`, and `offers_conversation` for what the card offered), `refused` (not run, with the `text` the model
  was told). An entry names a `tool` and may give `args` (as in `expect`). Every call of a tool that changes something
  must be listed, so a call that goes from asked to alone fails; a read that ran needs no entry, one that was asked or
  refused does. A call of the case that fails (invalid, or of a tool the sources ticked do not offer) fails the case
  (`allow_errors` to expect it), and so does a typo in a key, a layer or a tool the case names. `permissions` may be one set, or
  `{"respond": {...}, "act": {...}}` for a case with `modes`.
- `project_after` (`filters`, `selected`, `layers`, exactly) says what a refused or declined call must not have changed;
  `sent_contains` what the first request must say (the note of the mode).
- A ceiling of requests to the model for each case is in `scripts/agent_eval_budgets.json`, by configuration (plain,
  families, filtering): a case over it fails ("5 requests to the model, the ceiling is 4"). A scripted model takes the
  fewest turns, so what the ceilings catch is a change of the tools offered, of the skills or of the instructions that
  costs a turn (a tool out of the core of `families.py`: one `use_tools` more). `--write-budget` writes the ceilings of
  the configuration of a scripted run (run it once for each; it refuses to raise a ceiling, `--raise-ceilings` for a change
  that costs a turn on purpose, and lowers one when a change saves a turn); a case may carry its own `max_model_calls`. A live run is allowed 2 more
  (`--call-slack`). Each result keeps `model_calls`, `request_chars` (the characters of the bodies sent, history
  included) and `largest_request`; `tool_errors` lists the calls the tools answered with an error.
- What the bench does not do: it plays the answer a case scripts, not the words of a model, so Propose's description
  before each call, or the model's reaction to a refusal, are seen only by `--live`; and a turn that asks several actions
  at once (one card with a tick per action, `confirm_each`) is not scripted.

`python scripts/agent_eval.py --coverage` lists the tools of the chat no case expects (`view_map`, which needs a rendered
map, and `run_chart_code`, which needs the web view of QGIS, at the time of writing).
The layers the agent makes being files of the store in the temporary folder of QGIS, and the project saying so, needs QGIS:
`tests/qgis_headless/check_agent_stored_layers.py` (Docker, `qgis/qgis:ltr`).

The simulated project keeps what each change did, as QGIS does: `filter_state` and `list_layers` show the filters
applied, `map_context` the selections. A case states what its request takes for granted in `setup`, such as a layer
already filtered or a road selected. Without that, a model that checks its work sees nothing and rightly tries again.

| Run (2026-11-10) | Result |
|---|---|
| Claude Haiku 5.5, direct | 39/39, about 0.09 $ estimated from the token counts |
| Claude Haiku 5.5, direct, 63 cases, 41 tools (2026-11-11) | 58/63; the 5 failures read one by one: 4 came from the bench (a simulated cross filter that dropped the filter it was combined with, a layout and a zoom counted as changes of layers, an edit by selection not accepted), 1 from the model (a favorite applied a second time by hand, a line of the prompt since); those 5 cases again: 5/5 |
| Claude Haiku 5.5, direct, 68 cases, 47 tools (2026-11-11, main 9c065293) | 66/68, about 0.33 $ (1.9 M tokens written to the cache, 6.3 M read, 55 k out); the 2 failures came from the bench: `field_computed` (the simulated layer did not get the field `add_field` added, so the model saw it empty and filled it again with `update_features`; its first call was right, with a formula guarded against 0 floors) and `theme_save` ("keep the view as Relief": a bookmark is as right as a map theme since bookmarks exist; both accepted now, and `theme_named` asks for a map theme by name); those cases again: 3/3 |
| Claude Haiku 5.5, direct, 82 cases, A/B of the skills (2026-11-13) | the prompt of 5.1.0, every domain in it: 80/82; the prompt with analysis, cartography, editing, raster-objects and open-data taken out into skills (`--prompt skills`, about 1,000 tokens lighter): 77/82, with load_skill called 16 times against 7. One run each, within the noise (cross_nothing_kept fails now and then), so the prompt of 5.1.0 stays. Two new cases were too strict for both: a scale reached with zoom_to on an extent (as right as code: a tool first), and a deletion read as hiding (the prompt now says it is the data). About 0.8 $ for both |

The first live run gave 31/39 on a project that kept no state: every failure came from the bench.

## Custom tabs from the agent

The built-in `modules` skill brings `create_module`, `set_module`, `remove_module` and `create_widget` with a
`module` id. The agent first reads the actual layer fields, then creates a tab and its rows as project data.
A `cross` row lists stable source keys and vector targets, with optional `centroid_targets`; the four existing
widget kinds are also available. Creation filters nothing: the user chooses the zone or bounds and clicks the
shared Filter button. Rows run from top to bottom, followed by their attribute conditions. Undo,
Redo and Unfilter follow the active tab; modified external filters are left alone. Its description travels with the QGIS project and
its controls work with AGENT disabled. The turn records its tab edits for undo, preserving tabs changed since.
`split_module` makes several tabs of one that holds too many widgets: the split FilterMate proposes, or the `parts`
the user describes. The `panel-design` skill says how to order, group and split tabs that work together.
Action widgets and the five additional widget kinds remain future work.
