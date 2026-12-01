---
name: processing-models
title: Processing models and designer
description: reusable Processing models
metadata:
  version: 4
  plugin_min: 5.1.3
  audience: chat
  tools: show_code, find_algorithms, describe_algorithm, run_algorithm, describe_layer
  risk: change
  trust: builtin
  requires: show_code
---

# Processing models

## Find, inspect and run

- find_algorithms with query model finds registered models, including project and installed provider models.
  Search a provider name (GDAL, GRASS, SAGA, PDAL) and task words for its algorithms.
- describe_algorithm gives the real parameter names, provider, model steps and requires_disk. Never invent ids,
  parameter names or output names. Missing providers and unsupported steps are not executable through the agent.
- run_algorithm runs a registered model like an ordinary algorithm. Inputs are project layers by name or id,
  and plain values. Outputs are added to the project and undone with the turn. It refuses an algorithm that makes
  no layer or writes a file output.
- Outputs and working files, file-only providers included (also inside a model), are files in QGIS' temporary
  folder, lost when the project closes; Save project and layers in the agent menu keeps them. Never choose a
  folder for the user.

## Write a model

Write a model only when the user asks for one, or accepts an offer to keep a working chain. Nothing is executed and
no file is written until the user clicks on the card.

1. Keep the working Processing steps of the conversation; exclude exploratory or failed calls. Ask which chain
   when several are possible. Filters and styles outside Processing stay outside the model: say so when relevant.
2. describe_algorithm for every step first: real algorithm ids, parameter names and output names. Never guess them.
3. Write the definition from what it returned (name, optional group, inputs, steps, outputs; format below).
4. show_code with kind model, name, a one-sentence summary and the definition. It checks the definition like a
   model is built, and refuses what is wrong with the reason: fix it and call again, once.
5. The card shows the inputs, steps and outputs. The user installs it in the Processing toolbox, or saves a
   .model3 file. Do not repeat the definition in your answer, and do not say it is installed before the user's
   click. An installed model is told to you on the next request: offer to run it, and run it only if the user asks.

Never write .model3 XML nor Python for a model: the definition is the only form.

Definition format (no source code or file paths):

```json
{
  "name": "buffer_centroids",
  "inputs": [
    {"name": "INPUT", "step": "buffer", "parameter": "INPUT", "description": "Input features"},
    {"name": "DISTANCE", "step": "buffer", "parameter": "DISTANCE", "default": 500}
  ],
  "steps": [
    {"id": "buffer", "algorithm_id": "native:buffer", "parameters": {
      "INPUT": {"input": "INPUT"}, "DISTANCE": {"input": "DISTANCE"}, "SEGMENTS": 5
    }},
    {"id": "centroids", "algorithm_id": "native:centroids", "parameters": {
      "INPUT": {"step": "buffer", "output": "OUTPUT"}, "ALL_PARTS": false
    }}
  ],
  "outputs": [
    {"name": "RESULT", "step": "centroids", "output": "OUTPUT", "description": "Centroids of buffers"}
  ]
}
```

- Each model input clones its referenced step parameter, preserving its type and options. Choose layers when
  running: no layer ids or paths as defaults. Numeric, field and option inputs may have checked defaults.
- A step parameter is a plain value, {"input": "NAME"}, or {"step": "earlier_id", "output": "OUTPUT_NAME"}.
  Layers must be connected; never embed a session layer id. An input can feed several compatible steps.
- Names start with a letter and contain only letters, digits or underscores. Step ids and output names are unique.
- Destinations belong in outputs, never in step parameters. QGIS derives the runnable model output names:
  describe_algorithm after saving gives the actual names.
- Up to 30 steps, 60 inputs and 30 outputs. Unsupported parameters, extra command-line options, SQL, recursive
  dependencies and missing algorithms are refused. Never bypass a refusal with code.
