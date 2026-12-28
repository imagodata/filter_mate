"""
ExpressionEvaluationTask - Asynchronous expression evaluation for large layers.

This module provides a QgsTask-based implementation for evaluating complex
QGIS expressions on large layers without freezing the UI.

Created: January 2026
Version: 2.5.10

PROBLEM SOLVED:
- When users apply complex custom expressions on large layers (100k+ features),
  the synchronous iteration in get_exploring_features() freezes QGIS
- This task moves expression evaluation to a background thread

USAGE:
    from ...core.tasks import ExpressionEvaluationTask
    task = ExpressionEvaluationTask(
        description="Evaluating expression",
        layer=my_layer,
        expression="complex_expression",
        callback=my_callback_function,
        error_callback=my_error_callback
    )
    QgsApplication.taskManager().addTask(task)
"""

import time
from typing import List, Optional, Callable

from qgis.core import (
    QgsTask,
    QgsApplication,
    QgsVectorLayer,
    QgsFeature,
    QgsFeatureRequest,
    QgsExpression,
)
from qgis.PyQt.QtCore import pyqtSignal, QObject

try:
    from ...filtermate_core.domain.layer_facts import canceled_with
except ImportError:  # loaded outside the plugin package (unit tests)
    from filtermate_core.domain.layer_facts import canceled_with
from ...infrastructure.logging import get_logger

logger = get_logger(__name__)


class ExpressionEvaluationSignals(QObject):
    """
    Signals for ExpressionEvaluationTask communication.

    Using QObject-based signals instead of task signals for thread safety.
    """
    # Emitted when evaluation completes successfully
    # Args: (features: List[QgsFeature], expression: str, layer_id: str)
    finished = pyqtSignal(list, str, str)

    # Emitted on error
    # Args: (error_message: str, layer_id: str)
    error = pyqtSignal(str, str)

    # Emitted during progress (for UI feedback)
    # Args: (current: int, total: int, layer_id: str)
    progress = pyqtSignal(int, int, str)

    # Emitted when task is cancelled
    # Args: (layer_id: str)
    cancelled = pyqtSignal(str)


# QgsFeatureRequest::ALL_ATTRIBUTES, in referencedColumns() of attributes() / $currentfeature.
_ALL_ATTRIBUTES = '#!allattributes!#'


def needs_the_layer(layer, provider, expression, request_fields=None) -> bool:
    """Whether only the layer itself, not the snapshot of its provider, evaluates ``expression`` as QGIS does.

    Read on the main thread. The worker reads the provider: a joined or
    virtual field it does not have, or the unsaved edits of the layer, would
    give other features than the synchronous reading (2026-11-13).
    """
    if layer.isModified():
        return True
    provider_fields = provider.fields()
    layer_fields = layer.fields()
    # The returned features must match too, even if the filter itself reads
    # only provider fields. A provider source cannot return joined/virtual fields.
    returned_fields = request_fields or [field.name() for field in layer_fields]
    if any(provider_fields.lookupField(name) < 0 for name in returned_fields):
        return True
    columns = QgsExpression(expression or '').referencedColumns()
    if _ALL_ATTRIBUTES in columns and layer_fields.count() != provider_fields.count():
        return True
    return any(name != _ALL_ATTRIBUTES and provider_fields.lookupField(name) < 0 for name in columns)


class ExpressionEvaluationTask(QgsTask):
    """
    QgsTask for evaluating complex expressions on large layers asynchronously.

    This task prevents UI freezes when:
    - Evaluating complex expressions on 100k+ feature layers
    - Using custom filter expressions with spatial operations
    - Loading pre-filtered data with expensive expressions

    Thread Safety:
    - Uses layer.dataProvider().featureSource() for thread-safe iteration
    - Does NOT modify layer (no setSubsetString in background thread)
    - Evaluates in a context of values read on the main thread; an expression that
      needs the layer itself is read on the main thread instead (_prepare_context)
    - Results are passed via signals for main thread processing

    Example:
        def on_evaluation_complete(features, expression, layer_id):
            # Handle results in main thread
            layer.select([f.id() for f in features])

        task = ExpressionEvaluationTask(
            description="Filtering features",
            layer=my_layer,
            expression='"population" > 10000 AND intersects(@buffer_geometry)',
            limit=1000
        )
        task.signals.finished.connect(on_evaluation_complete)
        QgsApplication.taskManager().addTask(task)
    """

    # Progress update batch size (reduce UI overhead)
    PROGRESS_BATCH_SIZE = 100

    def __init__(
        self,
        description: str,
        layer: QgsVectorLayer,
        expression: str,
        limit: int = 0,
        request_fields: Optional[List[str]] = None,
        include_geometry: bool = True,
        context_variables: Optional[dict] = None
    ):
        """
        Initialize the expression evaluation task.

        Args:
            description: Task description shown in task manager
            layer: The vector layer to evaluate expression on
            expression: QGIS expression string to evaluate
            limit: Maximum number of features to return (0 = no limit)
            request_fields: Optional list of field names to include (None = all)
            include_geometry: Whether to include geometry in results
            context_variables: Additional variables for expression context
        """
        super().__init__(description, QgsTask.Flag.CanCancel)

        # Store parameters
        self.layer = layer
        self.layer_id = layer.id() if layer else None
        self.layer_name = layer.name() if layer else "Unknown"
        self.expression_string = expression
        self.limit = limit
        self.request_fields = request_fields
        self.include_geometry = include_geometry
        self.context_variables = context_variables or {}

        # Thread-safe feature source (must be created before run())
        self._feature_source = None
        self._total_count = 0
        # The layer's fields, read on the main thread with the feature source (2026-10-17)
        self._fields = None
        # The context of the worker (values only), read on the main thread too (2026-11-13)
        self._context = None
        # The features, when only the main thread can read them (2026-11-13, _prepare_context)
        self._main_thread_features = None

        # Parsed expression cached between _validate_inputs and _build_feature_request
        self._qgs_expr: Optional[QgsExpression] = None

        # Results
        self.result_features: List[QgsFeature] = []
        self.result_expression: str = expression
        self.exception: Optional[Exception] = None

        # Signals for thread-safe communication
        self.signals = ExpressionEvaluationSignals()

        # Performance metrics
        self._start_time: float = 0
        self._processed_count: int = 0

        # Prepare feature source in main thread before task starts
        self._prepare_feature_source()

    def _prepare_feature_source(self):
        """
        Prepare thread-safe feature source from layer.

        CRITICAL: This must be called in the main thread before run() is called.
        dataProvider().featureSource() returns a thread-safe snapshot.
        """
        if self.layer and self.layer.isValid():
            try:
                provider = self.layer.dataProvider()
                if provider:
                    self._feature_source = provider.featureSource()
                    if self.layer.providerType() in ('virtual', 'memory'):  # its query or its subset may look into another
                        from ...adapters.qgis.main_thread_reads import worker_source
                        self._feature_source = worker_source(self._feature_source, self.layer)
                    self._total_count = provider.featureCount()
                    self._fields = self.layer.fields()
                    self._prepare_context(provider)
            except (RuntimeError, AttributeError) as e:
                logger.warning(f"Could not prepare feature source for {self.layer_name}: {e}")
                self._feature_source = None

    def _prepare_context(self, provider):
        """The context of the worker, or the features read now when only the main thread can (main thread).

        2026-11-13: the worker evaluated with the variables of the expression
        only, so the same custom selection gave other features above
        async_expression_threshold: ``$area`` planar, ``is_selected()``,
        ``mean("pop")`` and the other functions reading the layer without it.
        A worker now gets the variables and measure settings as values
        (worker_expression_context). An expression that needs the layer
        itself is read here, as the synchronous EXPLORING reads it: no layer
        or project object is ever handed to the worker.
        """
        if not self.expression_string or QgsExpression(self.expression_string).hasParserError():
            return  # run() reports it
        from ...adapters.qgis.async_query import worker_expression_context
        self._context = worker_expression_context(self.layer, self.expression_string)
        if self._context is not None and not needs_the_layer(
                self.layer, provider, self.expression_string, self.request_fields):
            return
        from ...adapters.backends.source_refusal import with_layer_context
        logger.debug(f"Expression of '{self.layer_name}' read on the main thread: it needs the layer")
        request = self._options(QgsFeatureRequest().setFilterExpression(self.expression_string))
        iterator = None
        try:
            iterator = self.layer.getFeatures(with_layer_context(request, self.layer))
            self._main_thread_features = list(iterator)
        except Exception as e:  # reported by run(), as an error of the worker
            self.exception = e
        finally:
            if iterator is not None:
                iterator.close()

    def _options(self, request: QgsFeatureRequest) -> QgsFeatureRequest:
        """``request`` with the limit, the fields and the geometry flag of this evaluation."""
        if self.limit > 0:
            request.setLimit(self.limit)
        if self.request_fields:
            # read on the main thread: never self.layer from the worker
            request.setSubsetOfAttributes(self.request_fields, self._fields)
        if not self.include_geometry:
            request.setFlags(QgsFeatureRequest.Flag.NoGeometry)
        return request

    def run(self) -> bool:
        """
        Execute expression evaluation in background thread.

        Returns:
            True if evaluation completed successfully, False otherwise
        """
        self._start_time = time.time()

        try:
            if getattr(self, '_main_thread_features', None) is not None:
                # read on the main thread when the task was created (_prepare_context)
                self.result_features = self._main_thread_features
                return True
            if self.exception is not None:
                return False  # the main thread failed to read it (_prepare_context)

            # 2026-10-17: the feature source prepared on the main thread is used as is. The
            # v2.6.7 refresh here read the layer and its provider from the worker thread
            # (QgsVectorLayer is not thread-safe). The task is created right before it is
            # queued, and a newer evaluation of the layer cancels it (ExpressionEvaluationManager).

            # Validate inputs
            if not self._validate_inputs():
                return False

            # Build feature request
            request = self._build_feature_request()
            if request is None:
                return False

            # Iterate features and collect results
            with canceled_with(self.isCanceled):
                success = self._iterate_features(request)

            if success:
                elapsed = time.time() - self._start_time
                logger.info(
                    f"Expression evaluation completed for '{self.layer_name}': "
                    f"{len(self.result_features)} features in {elapsed:.2f}s"
                )

            return success

        except Exception as e:  # catch-all safety net: QgsTask.run() must not propagate exceptions
            self.exception = e
            logger.error(f"Expression evaluation failed for '{self.layer_name}': {e}")
            return False

    def _validate_inputs(self) -> bool:
        """Validate task inputs before execution."""
        if self._feature_source is None:
            self.exception = ValueError("No feature source available (layer may have been removed)")
            return False

        if not self.expression_string:
            self.exception = ValueError("Expression string is empty")
            return False

        # Validate expression syntax (parse once, reuse in _build_feature_request)
        self._qgs_expr = QgsExpression(self.expression_string)
        if self._qgs_expr.hasParserError():
            self.exception = ValueError(f"Invalid expression: {self._qgs_expr.parserErrorString()}")
            return False

        return True

    def _build_feature_request(self) -> Optional[QgsFeatureRequest]:
        """
        Build the QgsFeatureRequest with expression and optimizations.

        Returns:
            Configured QgsFeatureRequest or None on error
        """
        try:
            qgs_expr = self._qgs_expr if self._qgs_expr is not None else QgsExpression(self.expression_string)
            # limit, fields (read on the main thread) and geometry flag
            request = self._options(QgsFeatureRequest(qgs_expr))

            context = getattr(self, '_context', None)
            if context is not None:
                # values read on the main thread (_prepare_context): variables and measure settings
                request.setExpressionContext(context)

            return request

        except (RuntimeError, AttributeError, ValueError) as e:
            self.exception = e
            logger.error(f"Failed to build feature request: {e}")
            return None

    def _iterate_features(self, request: QgsFeatureRequest) -> bool:
        """
        Iterate through features matching the expression.

        Uses batched progress updates to minimize UI overhead.

        Args:
            request: Configured QgsFeatureRequest

        Returns:
            True if iteration completed (or was cancelled), False on error
        """
        try:
            # Use estimated count for progress
            estimated_total = self._total_count if self._total_count > 0 else 1000
            if self.limit > 0:
                estimated_total = min(estimated_total, self.limit)

            # ROBUSTNESS: Check feature source is still valid before iteration
            if self._feature_source is None:
                self.exception = ValueError("Feature source became invalid")
                return False

            # Get feature iterator - this can fail for invalid expressions
            try:
                feature_iterator = self._feature_source.getFeatures(request)
            except (RuntimeError, AttributeError, ValueError) as e:
                self.exception = ValueError(f"Failed to create feature iterator: {e}")
                logger.error(f"Failed to create feature iterator for '{self.layer_name}': {e}")
                return False

            # Iterate with cancellation checks
            for index, feature in enumerate(feature_iterator):
                # Check for cancellation
                if self.isCanceled():
                    logger.debug(f"Expression evaluation cancelled for '{self.layer_name}'")
                    return True  # Cancelled is not an error

                # Store feature
                self.result_features.append(feature)
                self._processed_count = index + 1

                # Batched progress update
                if index % self.PROGRESS_BATCH_SIZE == 0:
                    progress_pct = min(100, (index / estimated_total) * 100)
                    self.setProgress(progress_pct)

                    # Emit progress signal for UI
                    self.signals.progress.emit(index, estimated_total, self.layer_id)

            # Final progress
            self.setProgress(100)
            return True

        except (RuntimeError, AttributeError, StopIteration) as e:
            self.exception = e
            logger.error(f"Feature iteration failed: {e}")
            return False

    def finished(self, result: bool):
        """
        Called in main thread when task completes.

        Emits appropriate signals based on result.

        Args:
            result: True if run() returned True
        """
        try:
            if self.isCanceled():
                self.signals.cancelled.emit(self.layer_id)
                logger.debug(f"Expression evaluation was cancelled for '{self.layer_name}'")

            elif result:
                # Success - emit results
                self.signals.finished.emit(
                    self.result_features,
                    self.result_expression,
                    self.layer_id
                )

            else:
                # Error
                error_msg = str(self.exception) if self.exception else "Unknown error"
                self.signals.error.emit(error_msg, self.layer_id)
                logger.error(f"Expression evaluation error: {error_msg}")
        except Exception as e:  # catch-all safety net: finished() must not crash QGIS
            logger.error(f"Error in finished() callback for '{self.layer_name}': {e}")

    def cancel(self):
        """Cancel the task."""
        logger.debug(f"Cancelling expression evaluation for '{self.layer_name}'")
        super().cancel()


class ExpressionEvaluationManager:
    """
    Manager for running expression evaluation tasks.

    Provides a simple interface for launching async expression evaluations
    and handles task lifecycle management.

    Example:
        manager = ExpressionEvaluationManager()

        def on_complete(features, expression, layer_id):


        manager.evaluate(
            layer=my_layer,
            expression='"field" > 100',
            on_complete=on_complete
        )
    """

    def __init__(self):
        """Initialize the manager."""
        self._active_tasks: dict[str, ExpressionEvaluationTask] = {}

    def evaluate(
        self,
        layer: QgsVectorLayer,
        expression: str,
        on_complete: Optional[Callable[[List[QgsFeature], str, str], None]] = None,
        on_error: Optional[Callable[[str, str], None]] = None,
        on_progress: Optional[Callable[[int, int, str], None]] = None,
        on_cancelled: Optional[Callable[[str], None]] = None,
        limit: int = 0,
        description: Optional[str] = None,
        cancel_existing: bool = True
    ) -> Optional[ExpressionEvaluationTask]:
        """
        Start an async expression evaluation.

        Args:
            layer: Layer to evaluate expression on
            expression: QGIS expression string
            on_complete: Callback(features, expression, layer_id) on success
            on_error: Callback(error_msg, layer_id) on error
            on_progress: Callback(current, total, layer_id) for progress updates
            on_cancelled: Callback(layer_id) when cancelled
            limit: Max features to return (0 = no limit)
            description: Task description (auto-generated if None)
            cancel_existing: Cancel any existing task for this layer

        Returns:
            The created task, or None if creation failed
        """
        if not layer or not layer.isValid():
            logger.warning("Cannot evaluate expression on invalid layer")
            if on_error:
                on_error("Invalid layer", "")
            return None

        if not expression:
            logger.warning("Cannot evaluate empty expression")
            if on_error:
                on_error("Empty expression", layer.id())
            return None

        layer_id = layer.id()

        # Cancel existing task for this layer if requested
        if cancel_existing and layer_id in self._active_tasks:
            old_task = self._active_tasks[layer_id]
            if old_task and not old_task.isCanceled():
                logger.debug(f"Cancelling previous expression task for {layer.name()}")
                old_task.cancel()

        # Create task description
        if description is None:
            description = f"FilterMate: Evaluating expression on {layer.name()}"

        # Create task
        task = ExpressionEvaluationTask(
            description=description,
            layer=layer,
            expression=expression,
            limit=limit
        )

        # Connect signals
        if on_complete:
            task.signals.finished.connect(on_complete)
        if on_error:
            task.signals.error.connect(on_error)
        if on_progress:
            task.signals.progress.connect(on_progress)
        if on_cancelled:
            task.signals.cancelled.connect(on_cancelled)

        # 2026-10-17 (review): the feature source is a snapshot taken here, on the main
        # thread. An evaluation queued behind a filter task ran on the source of before the
        # filter: when the layer's subset changes before the evaluation ends, it starts again
        # on the new one (the new task cancels this one).
        subset_changed = getattr(layer, 'subsetStringChanged', None)

        def _on_subset_changed(*_args):
            _disconnect_subset_watch()
            if self._active_tasks.get(layer_id) is task:
                logger.debug(f"Subset of '{layer.name()}' changed: expression evaluation started again")
                self.evaluate(layer, expression, on_complete=on_complete, on_error=on_error,
                              on_progress=on_progress, on_cancelled=on_cancelled, limit=limit,
                              description=description, cancel_existing=True)

        def _disconnect_subset_watch():
            if subset_changed is None:
                return
            try:
                subset_changed.disconnect(_on_subset_changed)
            except (TypeError, RuntimeError):  # already disconnected / layer deleted
                pass

        if subset_changed is not None:
            try:
                subset_changed.connect(_on_subset_changed)
            except (TypeError, RuntimeError, AttributeError):
                subset_changed = None

        # Track and cleanup
        def _on_task_done(*args):
            _disconnect_subset_watch()
            # 2026-10-17: only this task's entry. The previous task, canceled by this
            # call, ends later and removed the entry that already held its successor.
            if self._active_tasks.get(layer_id) is task:
                del self._active_tasks[layer_id]

        task.signals.finished.connect(_on_task_done)
        task.signals.error.connect(_on_task_done)
        task.signals.cancelled.connect(_on_task_done)

        # Store and run
        self._active_tasks[layer_id] = task
        QgsApplication.taskManager().addTask(task)

        logger.debug(f"Started expression evaluation task for '{layer.name()}'")
        return task

    def cancel(self, layer_id: str) -> bool:
        """
        Cancel any active expression evaluation for a layer.

        Args:
            layer_id: ID of the layer

        Returns:
            True if a task was cancelled
        """
        if layer_id in self._active_tasks:
            task = self._active_tasks[layer_id]
            if task and not task.isCanceled():
                task.cancel()
                return True
        return False

    def cancel_all(self):
        """Cancel all active expression evaluations."""
        for layer_id in list(self._active_tasks.keys()):
            self.cancel(layer_id)

    def is_evaluating(self, layer_id: str) -> bool:
        """Check if expression evaluation is in progress for a layer."""
        return layer_id in self._active_tasks


# Global manager instance for convenience
_expression_manager: Optional[ExpressionEvaluationManager] = None


def get_expression_manager() -> ExpressionEvaluationManager:
    """
    Get the global ExpressionEvaluationManager instance.

    Creates one if it doesn't exist.
    """
    global _expression_manager
    if _expression_manager is None:
        _expression_manager = ExpressionEvaluationManager()
    return _expression_manager
