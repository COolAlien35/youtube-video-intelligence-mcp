"""Collect the specified eval metric tests in the normal guarded CI suite."""

from eval import test_ranking_eval as cases

test_metric_examples = cases.test_metric_hand_computed_examples
test_synthetic_regression = cases.test_frozen_synthetic_regression_and_reproducibility
