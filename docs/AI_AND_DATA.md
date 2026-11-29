# AI and data

What the AGENT section of FilterMate sends, to whom, and when. Filtering, exploring, export, favorites and
segmentation run locally in QGIS; connections to your remote data sources still operate as usual.

## In short

- **No account, no telemetry.** FilterMate collects no usage data and has no server of its own.
- **You choose the model.** Claude, Mistral, OpenAI or any OpenAI-compatible server with your own API key, or a
  local Ollama model. FilterMate never ships or holds a key.
- **Nothing leaves before you agree.** The chat asks for consent the first time you use a provider, and asks again
  when you change the provider or its address.
- **A local chat model keeps chat inference on your computer.** Optional remote data sources, connectors and cloud
  microphone transcription still contact the services you choose. Local dictation uses a service on localhost.

## What a request sends to the provider you chose

| Sent | When |
| --- | --- |
| Your message and the conversation so far (older turns summed up past a budget) | Every request |
| The instructions and the list of tools of the chat | Every request |
| A summary of the project: the map extent, the layer tree (names, types, fields, CRS), what changed since the last request | Every request |
| Project notes you asked the agent to remember | Every request |
| Notes you keep from one project to the next (the Memory tab of the AGENT settings): those for every project, and those of a layer whose source is in the open project. 3 000 characters at most | With the first request of a conversation, and again when they change. Never when the option is off |
| Field values: statistics by group, a sample of features, what lies at a point, the values of a field | Only if you allow attribute values in the consent dialog |
| An image of the map | Only with a provider that reads images, and only if you allow attribute values (a map shows its labels) |
| Values already written in your filters and favorites | Every request: the consent dialog says so |

The provider's own terms apply to what it receives: check whether it keeps or trains on your requests.

## What stays on your computer

- **The memory of the agent** is one file, `agent_memory.json`, in the `FilterMate` folder of your QGIS profile. You write its notes yourself in the Memory tab of the AGENT settings, where you correct and remove them; you can open the file, copy it to another computer or delete it. FilterMate has no server to send it to. A note goes to the provider you chose only as the table above says.
- **The conversation** of each project is kept in the settings of QGIS until you start a new one.
- **Microphone recordings** stay in RAM for at most two minutes. After transcription or cancellation, the recording
  is discarded; FilterMate creates no audio file in the profile or a temporary folder. Recognized text is inserted
  into the draft and enters the conversation only when you press Send.

## Microphone transcription

The microphone records only after you click it. Click again to stop and transcribe; Esc or Cancel dictation discards
the recording or aborts its upload. It never submits an agent request by itself.

**⋯ → Settings… → Integrations → Set up the microphone…** chooses the device, service, model and language independently of the chat provider:

- **Local:** a running OpenAI-compatible transcription service on localhost receives the audio. These requests
  bypass network proxies; no cloud transcription fallback is used.
- **OpenAI or Mistral:** enabling audio transmission to the selected service sends the recording to that address
  for transcription. Its terms and charges apply, even when your chat uses a local Ollama model or another provider.

Transcription requests contain only the audio, selected model and optional language hint. They contain no layers,
project summary or conversation. The service's key is stored in QGIS's authentication database, and a chat key can
be reused only when you choose it for the same provider and exact address. Audio uploads never follow redirects.

## What is never sent

- Your API key, except to the server you typed it for. It is kept in the QGIS authentication database, never in a
  settings file.
- Database addresses and credentials: the model names a connection by an id, and the address stays in QGIS.
- Whole GIS layers or datasets: the chat reads them through QGIS and sends what a tool returns. Microphone audio
  uses the separate transcription flow described above.

## Other network calls, only when you ask for them

- **Public data the agent fetches:** open data portals (behind the "open data" setting), OpenStreetMap through an
  Overpass server you ticked, elevation and population tiles, basemaps. The request names a place or an area, never
  your own data.
- **Downloads after a confirmation:** the segmentation model and its runtime, and portable Git for sharing favorites.
- **The built-in MCP server** is off by default; once on, it listens on your computer only (`127.0.0.1`) and asks for
  an access token.
- **Your own remote layers** (PostgreSQL, WFS, WMS...) are reached by QGIS as usual when you filter them.

## Model in use

The model is the one you pick in the AGENT settings; FilterMate adds none of its own. For details on the providers,
the levels of autonomy and the undo of a turn, see [docs/AGENT_MODE.md](AGENT_MODE.md).
