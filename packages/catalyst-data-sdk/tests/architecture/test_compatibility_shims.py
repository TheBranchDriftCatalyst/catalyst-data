"""Every pre-restructure import path still resolves, and says it is deprecated.

Two host repos serve live routes off these paths -- including a **mounted**
route at ``portfoliarr/src/portfoliarr/web/snapshots.py`` -- and both install the
published wheel, so a missing shim would surface as a broken page after the next
publish rather than as a failing test here.
"""

import importlib
import warnings

import pytest

# Old dotted path -> the names it must still export.
SHIMS = {
    "catalyst_data_sdk.testing.snapshots": (),
    "catalyst_data_sdk.testing.snapshots.store": ("SnapshotStore", "SnapshotResponse"),
    "catalyst_data_sdk.testing.snapshots.identity": ("response_key", "keyed_responses", "capture_case_id"),
    "catalyst_data_sdk.testing.snapshots.config": ("SnapshotConfig", "DEFAULT_TABLE_PATH", "DEFAULT_ROOT"),
    "catalyst_data_sdk.testing.snapshots.transforms": (
        "record_transform",
        "read_transform",
        "stage_snapshot",
        "PipelineSnapshotObserver",
    ),
    "catalyst_data_sdk.testing.snapshots.receipts": (
        "manifest_digest",
        "record_receipt",
        "receipts",
        "descriptor",
    ),
    "catalyst_data_sdk.testing.snapshots.baselines": ("BaselineSelections", "main"),
    "catalyst_data_sdk.testing.snapshots.compatibility": ("ComparisonPolicy", "Difference", "compare_json"),
    "catalyst_data_sdk.testing.snapshots.suite": ("compare_capture",),
    "catalyst_data_sdk.testing.snapshots.prompts": ("snapshot_prompts",),
    "catalyst_data_sdk.testing.snapshots.viewer": (),
    "catalyst_data_sdk.testing.snapshots.viewer.review": (
        "build_snapshot_review",
        "SnapshotReview",
        "write_private",
        "pretty_json",
    ),
    "catalyst_data_sdk.testing.snapshots.viewer.browser": ("render_browser", "STYLES"),
    "catalyst_data_sdk.testing.snapshots.viewer.pipeline": (
        "render_pipeline_runs",
        "PIPELINE_STYLES",
        "stage_preview",
    ),
    "catalyst_data_sdk.testing.snapshots.viewer.preview": (
        "response_format",
        "readable_response",
        "formatted_response",
    ),
}

# Paths that are not shims: these modules stayed put, so they must NOT warn.
UNMOVED = (
    "catalyst_data_sdk.testing",
    "catalyst_data_sdk.testing.assertions",
)


@pytest.mark.parametrize("dotted", sorted(SHIMS))
def test_old_path_still_exports_its_names(dotted):
    module = importlib.import_module(dotted)
    missing = [name for name in SHIMS[dotted] if not hasattr(module, name)]
    assert not missing, f"{dotted} no longer exports {missing}"


@pytest.mark.parametrize("dotted", sorted(SHIMS))
def test_old_path_warns_on_import(dotted):
    """Reload rather than import: the warning fires in the module body, once.

    A plain ``import_module`` on an already-cached module emits nothing, which
    would make this test pass against a shim that forgot to warn at all.
    """
    module = importlib.import_module(dotted)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        importlib.reload(module)
    deprecations = [w for w in caught if issubclass(w.category, DeprecationWarning)]
    assert deprecations, f"{dotted} imported without a DeprecationWarning"
    assert dotted in str(deprecations[0].message)
    # 0.4.0, not 0.3.0: 0.3.0 SHIPPED with these shims still present
    # (portfoliarr's live /catalog/snapshots route still imports the old
    # paths), so a warning naming 0.3.0 asserted a removal that did not
    # happen. The point of this assertion is that the warning names the
    # real removal version -- so it has to move when that version does.
    assert "0.4.0" in str(deprecations[0].message), "the warning must name the removal version"


@pytest.mark.parametrize("dotted", UNMOVED)
def test_unmoved_paths_do_not_warn(dotted):
    """Guard against blanket-warning ``testing/`` and training hosts to ignore it."""
    module = importlib.import_module(dotted)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        importlib.reload(module)
    assert not [w for w in caught if issubclass(w.category, DeprecationWarning)], dotted


def test_shimmed_symbols_are_the_relocated_ones_not_copies():
    """A shim that re-implemented a symbol would pass the import test and diverge."""
    from catalyst_data_sdk.capture.atomic import write_private
    from catalyst_data_sdk.capture.digest import manifest_digest
    from catalyst_data_sdk.capture.store import SnapshotStore
    from catalyst_data_sdk.testing.snapshots import receipts as shim_receipts
    from catalyst_data_sdk.testing.snapshots import store as shim_store
    from catalyst_data_sdk.testing.snapshots.viewer import review as shim_review

    assert shim_store.SnapshotStore is SnapshotStore
    assert shim_receipts.manifest_digest is manifest_digest
    assert shim_review.write_private is write_private
