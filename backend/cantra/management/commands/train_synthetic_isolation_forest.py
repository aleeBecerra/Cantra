import json
import pickle
import platform

import numpy as np
import sklearn
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from sklearn.metrics import (
    accuracy_score,
    balanced_accuracy_score,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
)

from cantra.services import fit_calibrated_isolation_forest
from cantra.synthetic_model import (
    DATASET_PATH,
    DEFAULT_SEED,
    EVALUATION_PATH,
    FEATURE_NAMES,
    FEATURE_SCHEMA_VERSION,
    MANIFEST_PATH,
    MODEL_PATH,
    MODEL_VERSION,
    SIGNED_OFFSET_V2_FEATURE_NAMES,
    SIGNED_OFFSET_V2_SCHEMA_VERSION,
    SYNTHETIC_MODEL_DIRECTORY,
    canonical_json_bytes,
    generate_synthetic_records,
    sha256_bytes,
    synthetic_partition_counts,
)


def _evaluate_partition(records, scores, threshold):
    expected_labels = np.asarray([row['label'] for row in records], dtype=int)
    predictions = (scores < threshold).astype(int)
    true_negative, false_positive, false_negative, true_positive = confusion_matrix(
        expected_labels,
        predictions,
        labels=[0, 1],
    ).ravel()
    roc_auc = (
        float(roc_auc_score(expected_labels, -scores))
        if len(set(expected_labels.tolist())) == 2
        else None
    )
    metrics = {
        'test_records': len(records),
        'test_anomaly_labels': int(expected_labels.sum()),
        'predicted_anomalies': int(predictions.sum()),
        'precision': float(precision_score(expected_labels, predictions, zero_division=0)),
        'recall': float(recall_score(expected_labels, predictions, zero_division=0)),
        'f1': float(f1_score(expected_labels, predictions, zero_division=0)),
        'accuracy': float(accuracy_score(expected_labels, predictions)),
        'balanced_accuracy': float(balanced_accuracy_score(expected_labels, predictions)),
        'roc_auc': roc_auc,
        'confusion_matrix': {
            'true_negative': int(true_negative),
            'false_positive': int(false_positive),
            'false_negative': int(false_negative),
            'true_positive': int(true_positive),
        },
        'evaluation_scope': (
            'Synthetic test partition only; labels were not used for fitting or calibration.'
        ),
        'reliable_for_real_world_cantra': False,
    }
    scenario_metrics = {}
    for scenario in sorted({row['scenario'] for row in records}):
        indexes = [
            index for index, row in enumerate(records)
            if row['scenario'] == scenario
        ]
        scenario_metrics[scenario] = {
            'records': len(indexes),
            'labeled_anomalies': int(expected_labels[indexes].sum()),
            'predicted_anomalies': int(predictions[indexes].sum()),
            'score_min': float(np.min(scores[indexes])),
            'score_median': float(np.median(scores[indexes])),
            'score_max': float(np.max(scores[indexes])),
        }
    return metrics, scenario_metrics, predictions


class Command(BaseCommand):
    help = 'Entrena y evalúa Isolation Forest exclusivamente con datos sintéticos aislados.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--overwrite',
            action='store_true',
            help='Reemplaza únicamente los archivos sintéticos de esta versión.',
        )

    def handle(self, *args, **options):
        output_paths = [MODEL_PATH, MANIFEST_PATH, DATASET_PATH, EVALUATION_PATH]
        if not options['overwrite'] and any(path.exists() for path in output_paths):
            raise CommandError(
                'El modelo sintético ya existe. Use --overwrite para reemplazar esos artefactos.'
            )

        records = generate_synthetic_records()
        partition_counts = synthetic_partition_counts(len(records))
        train_end = partition_counts['training']
        calibration_end = train_end + partition_counts['calibration']
        training = records[:train_end]
        calibration = records[train_end:calibration_end]
        testing = records[calibration_end:]
        training_rows = np.asarray(
            [[row['features'][name] for name in FEATURE_NAMES] for row in training],
            dtype=float,
        )
        calibration_rows = np.asarray(
            [[row['features'][name] for name in FEATURE_NAMES] for row in calibration],
            dtype=float,
        )
        test_rows = np.asarray(
            [[row['features'][name] for name in FEATURE_NAMES] for row in testing],
            dtype=float,
        )
        parameters = {
            'n_estimators': 100,
            'contamination': 'auto',
            'random_state': 42,
        }
        try:
            estimator, threshold, calibration_scores = fit_calibrated_isolation_forest(
                training_rows,
                calibration_rows,
                parameters,
                settings.CANTRA_ML_TARGET_FALSE_ALERT_RATE,
            )
        except (TypeError, ValueError) as exc:
            raise CommandError(f'Falló el entrenamiento sintético: {exc}') from exc

        test_scores = estimator.decision_function(test_rows)
        metrics, scenario_metrics, predictions = _evaluate_partition(
            testing,
            test_scores,
            threshold,
        )

        baseline_training_rows = np.asarray(
            [[row['features'][name] for name in SIGNED_OFFSET_V2_FEATURE_NAMES] for row in training],
            dtype=float,
        )
        baseline_calibration_rows = np.asarray(
            [[row['features'][name] for name in SIGNED_OFFSET_V2_FEATURE_NAMES] for row in calibration],
            dtype=float,
        )
        baseline_test_rows = np.asarray(
            [[row['features'][name] for name in SIGNED_OFFSET_V2_FEATURE_NAMES] for row in testing],
            dtype=float,
        )
        try:
            baseline_estimator, baseline_threshold, _ = fit_calibrated_isolation_forest(
                baseline_training_rows,
                baseline_calibration_rows,
                parameters,
                settings.CANTRA_ML_TARGET_FALSE_ALERT_RATE,
            )
        except (TypeError, ValueError) as exc:
            raise CommandError(f'Falló el entrenamiento de comparación v2: {exc}') from exc
        baseline_scores = baseline_estimator.decision_function(baseline_test_rows)
        baseline_metrics, baseline_scenario_metrics, _ = _evaluate_partition(
            testing,
            baseline_scores,
            baseline_threshold,
        )

        dataset_payload = {
            'provenance': {
                'kind': 'synthetic_only',
                'generator': 'generate_synthetic_records_v4',
                'seed': DEFAULT_SEED,
                'features': FEATURE_NAMES,
                'simulated_profiles': 10,
                'schedule_templates': 'three recurring meals per profile within 07:00-20:00',
                'normal_temporal_offset_range_minutes': [-45, 45],
                'test_temporal_anomaly_ranges_minutes': {
                    'excessive_early': [-240, -90],
                    'excessive_delay': [90, 240],
                },
                'labels_used_for': 'synthetic holdout evaluation only',
                'database_accessed_or_modified': False,
            },
            'partition_counts': partition_counts,
            'records': records,
        }
        dataset_bytes = canonical_json_bytes(dataset_payload)
        model_bytes = pickle.dumps(estimator, protocol=pickle.HIGHEST_PROTOCOL)
        evaluation_payload = {
            'threshold': threshold,
            'calibration_method': 'calibration_lower_tail_quantile',
            'target_alert_rate': settings.CANTRA_ML_TARGET_FALSE_ALERT_RATE,
            'calibration_records': len(calibration),
            'calibration_score_min': float(np.min(calibration_scores)),
            'calibration_score_max': float(np.max(calibration_scores)),
            **metrics,
            'scenario_metrics': scenario_metrics,
            'same_split_baseline': {
                'feature_schema_version': SIGNED_OFFSET_V2_SCHEMA_VERSION,
                'features': SIGNED_OFFSET_V2_FEATURE_NAMES,
                'threshold': baseline_threshold,
                **baseline_metrics,
                'scenario_metrics': baseline_scenario_metrics,
            },
            'test_scores': [float(score) for score in test_scores],
            'test_predictions': predictions.tolist(),
        }
        dataset_payload['saved_test_predictions'] = predictions.tolist()
        dataset_bytes = canonical_json_bytes(dataset_payload)
        manifest = {
            'model_version': MODEL_VERSION,
            'display_name': 'MODELO EXPERIMENTAL ENTRENADO CON DATOS SINTÉTICOS',
            'algorithm': 'IsolationForest',
            'scoring_method': 'decision_function',
            'feature_schema_version': FEATURE_SCHEMA_VERSION,
            'features': FEATURE_NAMES,
            'artifact_file': MODEL_PATH.name,
            'dataset_file': DATASET_PATH.name,
            'parameters': parameters,
            'threshold': threshold,
            'calibration_method': 'calibration_lower_tail_quantile',
            'target_alert_rate': settings.CANTRA_ML_TARGET_FALSE_ALERT_RATE,
            'partition_counts': dataset_payload['partition_counts'],
            'training_distinct_patterns': len({
                canonical_json_bytes(row['features']) for row in training
            }),
            'training_partition_sha256': sha256_bytes(canonical_json_bytes(training)),
            'calibration_partition_sha256': sha256_bytes(canonical_json_bytes(calibration)),
            'test_partition_sha256': sha256_bytes(canonical_json_bytes(testing)),
            'dataset_sha256': sha256_bytes(dataset_bytes),
            'artifact_sha256': sha256_bytes(model_bytes),
            'evaluation_file': EVALUATION_PATH.name,
            'synthetic_only': True,
            'operationally_activated': False,
            'registered_in_operational_database': False,
            'real_activity_scoring_enabled': False,
            'database_accessed_or_modified': False,
            'startup_loader': 'cantra.apps.CantraConfig.ready',
            'python_version': platform.python_version(),
            'scikit_learn_version': sklearn.__version__,
        }
        evaluation_bytes = canonical_json_bytes(evaluation_payload)
        manifest_bytes = canonical_json_bytes(manifest)

        SYNTHETIC_MODEL_DIRECTORY.mkdir(parents=True, exist_ok=True)
        for path, content in (
            (MODEL_PATH, model_bytes),
            (DATASET_PATH, dataset_bytes),
            (EVALUATION_PATH, evaluation_bytes),
            (MANIFEST_PATH, manifest_bytes),
        ):
            temporary_path = path.with_suffix(path.suffix + '.tmp')
            temporary_path.write_bytes(content)
            temporary_path.replace(path)

        self.stdout.write(self.style.SUCCESS('Entrenamiento sintético completado.'))
        self.stdout.write(f'Versión: {MODEL_VERSION}')
        self.stdout.write(
            'Registros: {}; particiones {}/{}/{}.'.format(
                len(records),
                len(training),
                len(calibration),
                len(testing),
            )
        )
        self.stdout.write(f'Actividades sintéticas independientes en entrenamiento: {len(training)}')
        self.stdout.write(f'Patrones distintos de entrenamiento: {manifest["training_distinct_patterns"]}')
        self.stdout.write(f'Umbral calibrado: {threshold:.8f}')
        self.stdout.write(f'Puntuaciones calculadas para calibración: {len(calibration_scores)}')
        self.stdout.write(f'Puntuaciones calculadas para prueba: {len(test_scores)}')
        self.stdout.write(f'Anomalías de prueba detectadas: {int(predictions.sum())}')
        self.stdout.write(f'Detección por escenario: {json.dumps(scenario_metrics, sort_keys=True)}')
        self.stdout.write(f'Métricas: {json.dumps(metrics, ensure_ascii=False, sort_keys=True)}')
        self.stdout.write(f'Artefacto: {MODEL_PATH}')
        self.stdout.write(f'SHA-256 artefacto: {manifest["artifact_sha256"]}')
