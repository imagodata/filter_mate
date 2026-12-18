"""
FilterMate accessors: the seam between the surfaces of the API and FilterMate running in QGIS.

The REST routes, the chat tools and the MCP servers read layer state and apply filters, but they must
run without QGIS in the loop (standalone tests, headless deployments): they only call a
:class:`FilterMateAccessor`.

* ``protocol``: :class:`FilterMateAccessor`, the operations the surfaces need.
* ``results``, ``errors``: what an accessor answers, and what it raises instead.
* ``memory``: :class:`InMemoryAccessor`, for the tests and for a server started without QGIS.
* ``qgis``: ``QGISFilterMateAccessor``, on the running plugin. Not imported here: it reaches for the plugin.
* ``main_thread``: runs the calls of the QGIS accessor on the Qt main thread.

The dependency-injection seam is wired in ``server.create_app`` so a test can do::

    app = create_app(accessor=InMemoryAccessor(layers=[...]))
    client = TestClient(app)
"""

from .errors import (
    FavoriteNameTakenError,
    FavoriteSaveError,
    FavoritesUnavailable,
    FilterRejected,
    LayerProtected,
    NoActiveFilterError,
    PROTECTED_HEADER,
)
from .results import (
    AddedCatalogueLayer,
    AddedServiceLayer,
    AlgorithmDescription,
    AlgorithmList,
    AlgorithmRun,
    Bookmarks,
    ContourResult,
    CrossFilterResult,
    EditResult,
    ElevationResult,
    Favorite,
    FeatureSample,
    FieldAdded,
    FieldValues,
    FilteredLayer,
    FilterPreview,
    FilterStatus,
    HistoryStep,
    IdentifyResult,
    JoinAdded,
    LabelsResult,
    LayerDetails,
    LayerRename,
    LayerStatistics,
    LayerSummary,
    LayerTreeChange,
    LayoutExport,
    LayoutResult,
    LocalCopyResult,
    MapContext,
    MapThemes,
    OpenDataResult,
    OperationResult,
    OsmResult,
    PlacesResult,
    PopulationResult,
    ProjectCrs,
    SegmentResult,
    SelectionResult,
    SimilarResult,
    DetectResult,
    StyleResult,
    ViewState,
)
from .protocol import FilterMateAccessor
from .memory import InMemoryAccessor

__all__ = [
    "AddedCatalogueLayer",
    "FavoriteNameTakenError",
    "FavoriteSaveError",
    "FavoritesUnavailable",
    "FilterRejected",
    "LayerProtected",
    "NoActiveFilterError",
    "PROTECTED_HEADER",
    "AddedServiceLayer",
    "AlgorithmDescription",
    "AlgorithmList",
    "AlgorithmRun",
    "Bookmarks",
    "ContourResult",
    "CrossFilterResult",
    "EditResult",
    "ElevationResult",
    "Favorite",
    "FeatureSample",
    "FieldAdded",
    "FieldValues",
    "FilteredLayer",
    "FilterPreview",
    "FilterStatus",
    "HistoryStep",
    "IdentifyResult",
    "JoinAdded",
    "LabelsResult",
    "LayerDetails",
    "LayerRename",
    "LayerStatistics",
    "LayerSummary",
    "LayerTreeChange",
    "LayoutExport",
    "LayoutResult",
    "LocalCopyResult",
    "MapContext",
    "MapThemes",
    "OpenDataResult",
    "OperationResult",
    "OsmResult",
    "PlacesResult",
    "PopulationResult",
    "ProjectCrs",
    "SegmentResult",
    "SelectionResult",
    "SimilarResult",
    "DetectResult",
    "StyleResult",
    "ViewState",
    "FilterMateAccessor",
    "InMemoryAccessor",
]
