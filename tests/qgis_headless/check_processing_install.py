# -*- coding: utf-8 -*-
"""Install a Processing script or model the agent wrote (``adapters.public_api.processing_install``), in a real
(headless) QGIS with its Processing plugin. Run inside a qgis/qgis image:

    docker run --rm -v "$PWD:/src:ro" -e QT_QPA_PLATFORM=offscreen qgis/qgis:ltr \\
        python3 /src/tests/qgis_headless/check_processing_install.py

The scripts and models folders Processing reads are temporary folders, set as the user would in the Processing
options: nothing is written in a profile but the settings of the container's own.
Prints one PASS / FAIL line per check; exits with 1 when one failed.
"""
import os
import shutil
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from qgis.core import QgsApplication, QgsFeature, QgsGeometry, QgsPointXY, QgsSettings, QgsVectorLayer


def _link(source, target):
    """A link to the plugin folder: a symlink, or a junction on Windows (no privilege needed)."""
    try:
        os.symlink(source, target)
    except OSError:
        if os.name != "nt":
            raise
        import subprocess
        subprocess.run(["cmd", "/c", "mklink", "/J", target, source], check=True, capture_output=True)


RESULTS = []


def check(label, condition, detail=""):
    RESULTS.append(bool(condition))
    print(f"{'PASS' if condition else 'FAIL'} {label}" + (f" -- {detail}" if not condition else ""), flush=True)


def raises(call, kind):
    """The exception ``call`` raised, if of ``kind``; None when it raised nothing."""
    try:
        call()
    except kind as exc:
        return exc
    return None


# The algorithm is named otherwise than its file: Install finds it by its file.
SCRIPT = '''
from qgis.core import (QgsProcessingAlgorithm, QgsProcessingParameterFeatureSink,
                       QgsProcessingParameterFeatureSource)


class CopyFeatures(QgsProcessingAlgorithm):
    def name(self):
        return "copied_otherwise"

    def displayName(self):
        return "Copied otherwise"

    def group(self):
        return "FilterMate"

    def groupId(self):
        return "filtermate"

    def createInstance(self):
        return CopyFeatures()

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterFeatureSource("INPUT", "Input"))
        self.addParameter(QgsProcessingParameterFeatureSink("OUTPUT", "Copy"))

    def processAlgorithm(self, parameters, context, feedback):
        source = self.parameterAsSource(parameters, "INPUT", context)
        sink, destination = self.parameterAsSink(parameters, "OUTPUT", context, source.fields(), source.wkbType(),
                                                  source.sourceCrs())
        sink.addFeatures(list(source.getFeatures()))
        return {"OUTPUT": destination}
'''

# A script written with @alg: its code is the decorated function the algorithm keeps.
DECORATED = '''
from qgis.processing import alg


@alg(name="fm_decorated", label="Decorated", group="filtermate", group_label="FilterMate")
@alg.input(type=alg.SOURCE, name="INPUT", label="Input")
@alg.input(type=alg.SINK, name="OUTPUT", label="Copy")
def fm_decorated(instance, parameters, context, feedback, inputs):
    """Copies the features of its input."""
    source = instance.parameterAsSource(parameters, "INPUT", context)
    sink, destination = instance.parameterAsSink(parameters, "OUTPUT", context, source.fields(), source.wkbType(),
                                                 source.sourceCrs())
    sink.addFeatures(list(source.getFeatures()))
    return {"OUTPUT": destination}
'''

BUFFERED = {
    "name": "fm_buffered", "group": "FilterMate",
    "inputs": [{"name": "zone", "step": "buffer", "parameter": "INPUT", "description": "Zone"}],
    "steps": [{"id": "buffer", "algorithm_id": "native:buffer",
               "parameters": {"INPUT": {"input": "zone"}, "DISTANCE": 10}}],
    "outputs": [{"name": "buffered", "step": "buffer", "output": "OUTPUT"}],
}

WRAPS = {
    "name": "fm_wraps", "group": "FilterMate",
    "inputs": [{"name": "zone", "step": "copy", "parameter": "INPUT", "description": "Zone"}],
    "steps": [{"id": "copy", "algorithm_id": "script:copied_otherwise", "parameters": {"INPUT": {"input": "zone"}}}],
    "outputs": [{"name": "copied", "step": "copy", "output": "OUTPUT"}],
}


def points(count):
    layer = QgsVectorLayer("Point?crs=EPSG:2154", "points", "memory")
    features = []
    for number in range(count):
        feature = QgsFeature()
        feature.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(600000 + number * 1000, 6280000)))
        features.append(feature)
    layer.dataProvider().addFeatures(features)
    return layer


def main(install, scripts, models):
    import processing
    registry = QgsApplication.processingRegistry()
    check("Processing is available", install.processing_available())
    check("a script goes to the scripts folder of the options",
          install.target_path("processing_script", "fm_copy") == os.path.join(scripts, "fm_copy.py"),
          install.target_path("processing_script", "fm_copy"))
    check("a model goes to the models folder of the options",
          install.target_path("model", "fm_buffered") == os.path.join(models, "fm_buffered.model3"),
          install.target_path("model", "fm_buffered"))

    installed = install.install_script("fm_copy", SCRIPT)
    check("a script installs and is listed", registry.algorithmById("script:copied_otherwise") is not None
          and os.path.isfile(os.path.join(scripts, "fm_copy.py")), installed)
    check("an algorithm named otherwise is found by its file", installed.algorithm_ids == ("script:copied_otherwise",),
          installed.algorithm_ids)
    check("a script that makes a layer can be run by the agent", installed.runnable == "", installed.runnable)
    check("the script is recorded as the agent's",
          QgsSettings().value(install.RECORD_KEY) in ([installed.path], installed.path),
          QgsSettings().value(install.RECORD_KEY))
    check("an existing script is not replaced without asking",
          raises(lambda: install.install_script("fm_copy", SCRIPT), FileExistsError) is not None)
    again = install.install_script("fm_copy", SCRIPT + "\n# again\n", replace=True)
    check("replace writes over it", again.algorithm_ids == ("script:copied_otherwise",), again)
    # The toolbox runs the first file of a name, the registry of ScriptUtils names the last: the file the code of
    # the algorithm was read from is read too.
    code = install._code_files(registry.algorithmById("script:copied_otherwise"))
    check("the code of a script class is read from its file", any(install._same(item, again.path) for item in code),
          code)
    decorated = install.install_script("fm_decorated", DECORATED)
    code = install._code_files(registry.algorithmById("script:fm_decorated"))
    check("the code of an @alg script is read from its file", decorated.algorithm_ids == ("script:fm_decorated",)
          and any(install._same(item, decorated.path) for item in code), (decorated, code))

    error = raises(lambda: install.install_script("fm_broken", 'raise RuntimeError("broken on purpose")\n'),
                   ValueError)
    check("a broken script (raises at import) says why", error is not None and "did not load" in str(error)
          and "broken on purpose" in str(error), error)
    check("a broken script is removed", not os.path.exists(os.path.join(scripts, "fm_broken.py")))
    check("the other scripts are listed again after it",
          registry.algorithmById("script:copied_otherwise") is not None)
    error = raises(lambda: install.install_script("fm_missing", "import fm_no_such_module\n"), ValueError)
    check("a script whose import fails says QGIS' message", error is not None and "fm_no_such_module" in str(error),
          error)
    check("it is removed too", not os.path.exists(os.path.join(scripts, "fm_missing.py")))
    with open(os.path.join(scripts, "a_theirs.py"), "w", encoding="utf-8") as stream:
        stream.write(SCRIPT.replace("copied_otherwise", "theirs_copy"))
    registry.providerById("script").refreshAlgorithms()
    error = raises(lambda: install.install_script("z_mine", SCRIPT.replace("copied_otherwise", "theirs_copy")),
                   ValueError)
    from processing.script import ScriptUtils
    check("a name another script has in the toolbox is not installed", error is not None
          and not os.path.exists(os.path.join(scripts, "z_mine.py"))
          and ScriptUtils.findAlgorithmSource("theirs_copy") == os.path.join(scripts, "a_theirs.py"), error)
    check("their script is not the agent's", not install.is_agent_script("script:theirs_copy"))

    text = install.model_text(BUFFERED)
    check("the .model3 text of a model", text.lstrip().startswith("<!DOCTYPE model") and "native:buffer" in text,
          text[:120])
    written = os.path.join(tempfile.mkdtemp(prefix="fm_model_text_"), "fm_buffered.model3")
    install.build_model(BUFFERED).toFile(written)
    with open(written, encoding="utf-8") as stream:
        on_disk = stream.read()
    check("the .model3 text is the file toFile writes", text == on_disk,
          f"{len(text)} vs {len(on_disk)} characters")
    check("a broken script removed is no longer recorded", not any(
        os.path.basename(path).startswith(("fm_broken", "fm_missing", "z_mine")) for path in install._recorded()),
        install._recorded())
    check("Processing reads its scripts folder and the subfolders", install.read_by_processing(
        os.path.join(scripts, "x.py")) and install.read_by_processing(os.path.join(scripts, "sub", "x.py")))
    check("Processing reads its models folder for models", install.read_by_processing(
        os.path.join(models, "x.model3")) and not install.read_by_processing(os.path.join(models, "x.py")))
    check("Processing reads its default scripts folder", install.read_by_processing(
        os.path.join(ScriptUtils.defaultScriptsFolder(), "x.py")))
    check("Processing does not read another folder", not install.read_by_processing(
        os.path.join(tempfile.gettempdir(), "fm_elsewhere", "x.py")))
    model = install.install_model(BUFFERED)
    check("a model of native:buffer installs", model.algorithm_ids == ("model:fm_buffered",)
          and model.path == os.path.join(models, "fm_buffered.model3"), model)
    check("an existing model is not replaced without asking",
          raises(lambda: install.install_model(BUFFERED), FileExistsError) is not None)
    algorithm = registry.algorithmById("model:fm_buffered")
    destination = algorithm.destinationParameterDefinitions()[0].name()
    result = processing.run("model:fm_buffered", {"zone": points(3), destination: "TEMPORARY_OUTPUT"})
    made = result.get(destination)
    made = made if isinstance(made, QgsVectorLayer) else QgsVectorLayer(str(made), "made", "ogr")
    check("the installed model runs with processing.run", made.featureCount() == 3
          and made.geometryType() != points(0).geometryType(), made.featureCount())
    check("a model is not recorded", sorted(install._recorded()) == sorted([installed.path, decorated.path]),
          install._recorded())

    from processing.core.ProcessingConfig import ProcessingConfig
    missing = os.path.join(models, "missing")  # a folder of the options deleted since (the options refuse it)
    for folder in (missing, models):
        if "MODELS_FOLDER" in ProcessingConfig.settings:  # QGIS 3
            ProcessingConfig.settings["MODELS_FOLDER"].value = folder
        QgsSettings().setValue("Processing/Configuration/MODELS_FOLDER", folder)
        if folder == missing:
            error = raises(lambda: install.target_path("model", "fm_other"), ValueError)
            check("a models folder Processing reads that cannot be written refuses Install (no default fallback)",
                  error is not None and "no models folder" in str(error), error)

    install.install_model(WRAPS)
    check("is_agent_script: the script", install.is_agent_script("script:copied_otherwise"))
    check("is_agent_script: a model wrapping it", install.is_agent_script("model:fm_wraps"))
    check("is_agent_script: not a model of native steps", not install.is_agent_script("model:fm_buffered"))
    check("is_agent_script: not a native algorithm", not install.is_agent_script("native:buffer"))
    os.remove(installed.path)
    check("a gone file is forgotten", not install.is_agent_script("script:copied_otherwise")
          and install._recorded() == [decorated.path], QgsSettings().value(install.RECORD_KEY))


if __name__ == "__main__":
    app = QgsApplication([], False)
    app.initQgis()
    package_root = tempfile.mkdtemp()
    _link(os.environ.get("FM_REPO", "/src"), os.path.join(package_root, "filter_mate"))
    sys.path.insert(0, package_root)
    sys.path.insert(0, "/usr/share/qgis/python/plugins")
    sys.dont_write_bytecode = True
    print(f"QGIS {__import__('qgis.core').core.Qgis.QGIS_VERSION}, Python {sys.version.split()[0]}", flush=True)
    from processing.core.Processing import Processing
    from processing.core.ProcessingConfig import ProcessingConfig
    Processing.initialize()
    work = tempfile.mkdtemp(prefix="fm_install_")
    scripts_folder, models_folder = os.path.join(work, "scripts"), os.path.join(work, "models")
    os.makedirs(scripts_folder)
    os.makedirs(models_folder)
    # As the Processing options write them: QGIS 3 reads both through ProcessingConfig, QGIS 4 its models folder
    # from the same QGIS setting.
    ProcessingConfig.setSettingValue("SCRIPTS_FOLDERS", scripts_folder)
    ProcessingConfig.setSettingValue("MODELS_FOLDER", models_folder)
    QgsSettings().setValue("Processing/Configuration/MODELS_FOLDER", models_folder)
    from filter_mate.adapters.public_api import processing_install
    QgsSettings().remove(processing_install.RECORD_KEY)
    try:
        main(processing_install, scripts_folder, models_folder)
    except Exception:
        import traceback
        traceback.print_exc()
        RESULTS.append(False)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    failed = RESULTS.count(False)
    print(f"{len(RESULTS) - failed}/{len(RESULTS)} passed", flush=True)
    os._exit(1 if failed else 0)
