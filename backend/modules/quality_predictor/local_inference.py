import numpy as np
from typing import Dict, List, Tuple


class SimplifiedRFRegressor:
    def __init__(self, n_estimators: int = 50, max_depth: int = 6, random_state: int = 42):
        self.n_estimators = n_estimators
        self.max_depth = max_depth
        self.random_state = random_state
        self.rng = np.random.RandomState(random_state)
        self.trees = []
        self.feature_importances_ = None
        self._is_fitted = False

    def _bootstrap_sample(self, X: np.ndarray, y: np.ndarray):
        n = len(X)
        indices = self.rng.choice(n, size=n, replace=True)
        return X[indices], y[indices]

    def _find_best_split(self, X: np.ndarray, y: np.ndarray):
        best_mse = float('inf')
        best_feature = 0
        best_threshold = 0.0

        n_features = X.shape[1]
        feature_indices = self.rng.choice(
            n_features, size=max(1, int(np.sqrt(n_features))), replace=False
        )

        for f in feature_indices:
            values = np.unique(X[:, f])
            if len(values) <= 1:
                continue

            percentiles = np.percentile(values, [25, 50, 75])
            for threshold in percentiles:
                left_mask = X[:, f] <= threshold
                right_mask = ~left_mask

                if np.sum(left_mask) < 2 or np.sum(right_mask) < 2:
                    continue

                left_y = y[left_mask]
                right_y = y[right_mask]
                mse = (np.var(left_y) * len(left_y) + np.var(right_y) * len(right_y)) / len(y)

                if mse < best_mse:
                    best_mse = mse
                    best_feature = f
                    best_threshold = threshold

        return best_feature, best_threshold

    def _build_tree(self, X: np.ndarray, y: np.ndarray, depth: int = 0):
        if depth >= self.max_depth or len(y) < 5:
            return {"leaf": True, "value": float(np.mean(y))}

        if np.var(y) < 1e-6:
            return {"leaf": True, "value": float(np.mean(y))}

        feature, threshold = self._find_best_split(X, y)

        left_mask = X[:, feature] <= threshold
        right_mask = ~left_mask

        if np.sum(left_mask) < 2 or np.sum(right_mask) < 2:
            return {"leaf": True, "value": float(np.mean(y))}

        left_tree = self._build_tree(X[left_mask], y[left_mask], depth + 1)
        right_tree = self._build_tree(X[right_mask], y[right_mask], depth + 1)

        return {
            "leaf": False,
            "feature": int(feature),
            "threshold": float(threshold),
            "left": left_tree,
            "right": right_tree
        }

    def _predict_tree(self, tree: Dict, x: np.ndarray) -> float:
        if tree["leaf"]:
            return tree["value"]
        if x[tree["feature"]] <= tree["threshold"]:
            return self._predict_tree(tree["left"], x)
        else:
            return self._predict_tree(tree["right"], x)

    def fit(self, X: np.ndarray, y: np.ndarray):
        self.trees = []
        feature_counts = np.zeros(X.shape[1])

        for _ in range(self.n_estimators):
            X_sample, y_sample = self._bootstrap_sample(X, y)
            tree = self._build_tree(X_sample, y_sample)
            self.trees.append(tree)

            if not tree["leaf"]:
                self._count_features(tree, feature_counts)

        total = np.sum(feature_counts)
        if total > 0:
            self.feature_importances_ = feature_counts / total
        else:
            self.feature_importances_ = np.ones(X.shape[1]) / X.shape[1]

        self._is_fitted = True

    def _count_features(self, tree: Dict, counts: np.ndarray):
        if tree["leaf"]:
            return
        counts[tree["feature"]] += 1
        self._count_features(tree["left"], counts)
        self._count_features(tree["right"], counts)

    def predict(self, X: np.ndarray) -> np.ndarray:
        if not self._is_fitted:
            return np.zeros(len(X))

        predictions = np.zeros(len(X))
        for i, x in enumerate(X):
            tree_preds = [self._predict_tree(tree, x) for tree in self.trees]
            predictions[i] = np.mean(tree_preds)
        return predictions

    def predict_single(self, x: np.ndarray) -> Tuple[float, float]:
        if not self._is_fitted:
            return 0.0, 0.0

        tree_preds = [self._predict_tree(tree, x) for tree in self.trees]
        mean_pred = float(np.mean(tree_preds))
        std_pred = float(np.std(tree_preds))
        return mean_pred, std_pred


FEATURE_NAMES = [
    "taphole_temp", "co_hearth", "co2_hearth", "co_shaft", "co2_shaft",
    "hearth_pressure", "shaft_pressure", "hearth_flow", "tuyere_temp",
    "sinter_tfe", "coke_ash", "limestone_ratio", "mgo_content", "al2o3_content"
]

RAW_MATERIAL_FEATURES = [
    "sinter_tfe", "coke_ash", "limestone_ratio", "mgo_content", "al2o3_content"
]

RAW_MATERIAL_DEFAULTS = {
    "sinter_tfe": 58.0,
    "coke_ash": 12.5,
    "limestone_ratio": 8.0,
    "mgo_content": 8.0,
    "al2o3_content": 2.5
}

BATCH_CHANGE_THRESHOLD = 0.15
RETRAIN_INTERVAL_SAMPLES = 30
RETRAIN_INTERVAL_HOURS = 12
MODEL_BLEND_PERIOD = 10

SI_RANGES = {
    "excellent": {"max": 0.40, "grade": "优", "adjustment": "维持当前操作"},
    "good": {"max": 0.55, "grade": "良", "adjustment": "关注趋势，微调风量"},
    "acceptable": {"max": 0.70, "grade": "合格", "adjustment": "适当降硅，减少焦比2-3%"},
    "marginal": {"max": 0.85, "grade": "偏高", "adjustment": "降硅操作：加风降硅，减焦3-5%"},
    "high": {"max": float('inf'), "grade": "超标", "adjustment": "紧急降硅：加风+减焦5-8%+降料线"}
}

S_RANGES = {
    "excellent": {"max": 0.025, "grade": "优", "adjustment": "维持当前操作"},
    "good": {"max": 0.035, "grade": "良", "adjustment": "关注趋势"},
    "acceptable": {"max": 0.050, "grade": "合格", "adjustment": "适当增碱度，加石灰石2-3kg/t"},
    "marginal": {"max": 0.070, "grade": "偏高", "adjustment": "增碱脱硫：加石灰石3-5kg/t，降焦比"},
    "high": {"max": float('inf'), "grade": "超标", "adjustment": "紧急脱硫：加石灰石5-8kg/t，检查炉渣碱度"}
}
