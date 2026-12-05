import hashlib
import json
import pickle
from datetime import date, timedelta
from pathlib import Path

import numpy as np
from django.core.exceptions import ValidationError
from sklearn.ensemble import IsolationForest

from .models import ModeloAnomalia


FEATURE_NAMES = [
    'weekday',
    'scheduled_hour',
    'scheduled_minute',
    'planned_quantity',
    'is_executed',
    'temporal_offset_minutes',
    'absolute_temporal_offset_minutes',
]
SIGNED_OFFSET_V2_FEATURE_NAMES = FEATURE_NAMES[:6]
FEATURE_SCHEMA_VERSION = ModeloAnomalia.VERSION_ESQUEMA
SIGNED_OFFSET_V2_SCHEMA_VERSION = ModeloAnomalia.VERSION_ESQUEMA_SIGNED_OFFSET
MODEL_VERSION = 'synthetic-isolation-forest-4.0.0'
SYNTHETIC_MODEL_DIRECTORY = (
    Path(__file__).resolve().parent
    / 'model_artifacts'
    / 'synthetic'
    / 'signed_offset_v4'
)
MODEL_PATH = SYNTHETIC_MODEL_DIRECTORY / 'isolation_forest.pkl'
MANIFEST_PATH = SYNTHETIC_MODEL_DIRECTORY / 'manifest.json'
DATASET_PATH = SYNTHETIC_MODEL_DIRECTORY / 'synthetic_dataset.json'
EVALUATION_PATH = SYNTHETIC_MODEL_DIRECTORY / 'evaluation.json'
DEFAULT_SEED = 20261128
SCHEDULE_TEMPLATES = (
    ((7, 0), (13, 0), (19, 0)),
    ((8, 0), (14, 0), (20, 0)),
    ((7, 30), (13, 30), (19, 30)),
    ((8, 0), (12, 0), (18, 0)),
    ((8, 30), (14, 0), (20, 0)),
)
SYNTHETIC_DOG_COUNT = 10
MEALS_PER_DAY = 3
ACTIVITIES_PER_DAY = SYNTHETIC_DOG_COUNT * MEALS_PER_DAY
SYNTHETIC_ESTIMATOR = None
SYNTHETIC_MANIFEST = None


def canonical_json_bytes(value):
    return json.dumps(
        value,
        ensure_ascii=True,
        sort_keys=True,
        separators=(',', ':'),
    ).encode('utf-8')


def sha256_bytes(value):
    return hashlib.sha256(value).hexdigest()


def synthetic_partition_counts(count):
    days = count // ACTIVITIES_PER_DAY
    training_days = days * 2 // 3
    calibration_days = (days - training_days) // 2
    test_days = days - training_days - calibration_days
    return {
        'training': training_days * ACTIVITIES_PER_DAY,
        'calibration': calibration_days * ACTIVITIES_PER_DAY,
        'test': test_days * ACTIVITIES_PER_DAY,
    }


def generate_synthetic_records(count=360, seed=DEFAULT_SEED):
    if count < 300 or count % ACTIVITIES_PER_DAY:
        raise ValueError(
            'Synthetic record count must be at least 300 and divisible by 30 '
            'to preserve complete simulated days.'
        )

    rng = np.random.default_rng(seed)
    start_date = date(2025, 1, 6)
    profiles = []
    for profile_index in range(SYNTHETIC_DOG_COUNT):
        schedules = SCHEDULE_TEMPLATES[profile_index % len(SCHEDULE_TEMPLATES)]
        quantity = round(float(np.clip(rng.normal(0.30, 0.075), 0.14, 0.55)), 3)
        profiles.append({
            'profile_id': f'synthetic-profile-{profile_index + 1:02d}',
            'schedules': schedules,
            'quantity': quantity,
        })

    records = []
    day_count = count // ACTIVITIES_PER_DAY
    for day_index in range(day_count):
        day = start_date + timedelta(days=day_index)
        for profile in profiles:
            for meal_slot, (scheduled_hour, scheduled_minute) in enumerate(
                profile['schedules'],
                start=1,
            ):
                behavior = float(rng.random())
                if behavior < 0.4:
                    scenario = 'punctual'
                    signed_deviation = 0
                elif behavior < 0.65:
                    scenario = 'slightly_early'
                    signed_deviation = -int(rng.integers(1, 16))
                elif behavior < 0.7:
                    scenario = 'moderate_early'
                    signed_deviation = -int(rng.integers(16, 46))
                elif behavior < 0.95:
                    scenario = 'mild_delay'
                    signed_deviation = int(rng.integers(1, 16))
                else:
                    scenario = 'moderate_delay'
                    signed_deviation = int(rng.integers(16, 46))

                features = {
                    'weekday': float(day.isoweekday()),
                    'scheduled_hour': float(scheduled_hour),
                    'scheduled_minute': float(scheduled_minute),
                    'planned_quantity': profile['quantity'],
                    'is_executed': 1.0,
                    'temporal_offset_minutes': float(signed_deviation),
                    'absolute_temporal_offset_minutes': float(abs(signed_deviation)),
                }
                records.append({
                    'synthetic_activity_id': f'synthetic-{len(records) + 1:04d}',
                    'synthetic_profile_id': profile['profile_id'],
                    'meal_slot': meal_slot,
                    'scheduled_date': day.isoformat(),
                    'scenario': scenario,
                    'label': 0,
                    'signed_deviation_minutes': signed_deviation,
                    'features': features,
                })

    partition_counts = synthetic_partition_counts(count)
    test_start = partition_counts['training'] + partition_counts['calibration']
    test_indexes = np.arange(test_start, count)
    anomaly_indexes = rng.choice(test_indexes, size=8, replace=False)
    for position, index in enumerate(anomaly_indexes):
        record = records[int(index)]
        is_early = position < 4
        signed_deviation = int(rng.integers(90, 241)) * (-1 if is_early else 1)
        record['scenario'] = 'excessive_early' if is_early else 'excessive_delay'
        record['label'] = 1
        record['signed_deviation_minutes'] = signed_deviation
        record['features']['temporal_offset_minutes'] = float(signed_deviation)
        record['features']['absolute_temporal_offset_minutes'] = float(abs(signed_deviation))
    return records


def load_synthetic_bundle():
    if not MANIFEST_PATH.is_file() or not MODEL_PATH.is_file() or not DATASET_PATH.is_file():
        raise ValidationError('No se encontró el artefacto experimental sintético completo.')
    manifest = json.loads(MANIFEST_PATH.read_text(encoding='utf-8'))
    model_bytes = MODEL_PATH.read_bytes()
    dataset_bytes = DATASET_PATH.read_bytes()
    if sha256_bytes(model_bytes) != manifest.get('artifact_sha256'):
        raise ValidationError('El SHA-256 del artefacto sintético no coincide con su manifiesto.')
    if sha256_bytes(dataset_bytes) != manifest.get('dataset_sha256'):
        raise ValidationError('El SHA-256 del dataset sintético no coincide con su manifiesto.')
    if (
        manifest.get('features') != FEATURE_NAMES
        or manifest.get('feature_schema_version') != FEATURE_SCHEMA_VERSION
    ):
        raise ValidationError('El esquema del modelo sintético no coincide con Cantra.')
    if (
        manifest.get('synthetic_only') is not True
        or manifest.get('operationally_activated') is not False
        or manifest.get('real_activity_scoring_enabled') is not False
    ):
        raise ValidationError('El artefacto no cumple el aislamiento operativo requerido.')

    try:
        estimator = pickle.loads(model_bytes)
    except (pickle.UnpicklingError, EOFError, AttributeError, ImportError, ValueError) as exc:
        raise ValidationError('No se pudo cargar el artefacto sintético guardado.') from exc
    if not isinstance(estimator, IsolationForest):
        raise ValidationError('El artefacto guardado no es una instancia de Isolation Forest.')
    dataset = json.loads(dataset_bytes)
    return estimator, manifest, dataset


def initialize_synthetic_model():
    global SYNTHETIC_ESTIMATOR, SYNTHETIC_MANIFEST

    artifact_files = (MODEL_PATH, MANIFEST_PATH, DATASET_PATH)
    if not any(path.exists() for path in artifact_files):
        return False
    estimator, manifest, _ = load_synthetic_bundle()
    SYNTHETIC_ESTIMATOR = estimator
    SYNTHETIC_MANIFEST = manifest
    return True


def predict_synthetic_test_set():
    estimator, manifest, dataset = load_synthetic_bundle()
    try:
        evaluation = json.loads(EVALUATION_PATH.read_text(encoding='utf-8'))
    except (OSError, ValueError) as exc:
        raise ValidationError('No se pudo recuperar la evaluación sintética guardada.') from exc

    partition_counts = dataset.get('partition_counts', {})
    training_count = partition_counts.get('training')
    calibration_count = partition_counts.get('calibration')
    test_count = partition_counts.get('test')
    if not all(type(count) is int and count > 0 for count in (
        training_count,
        calibration_count,
        test_count,
    )):
        raise ValidationError('Las particiones del dataset sintético no son válidas.')

    records = dataset.get('records', [])
    test_start = training_count + calibration_count
    testing = records[test_start:]
    if len(testing) != test_count:
        raise ValidationError('El conjunto de prueba sintético no coincide con sus particiones.')
    features = np.asarray(
        [[record['features'][name] for name in FEATURE_NAMES] for record in testing],
        dtype=float,
    )
    scores = estimator.decision_function(features)
    predictions = (scores < manifest['threshold']).astype(int).tolist()
    if (
        predictions != evaluation.get('test_predictions')
        or predictions != dataset.get('saved_test_predictions')
    ):
        raise ValidationError(
            'Las predicciones del artefacto sintético no coinciden con los resultados guardados.'
        )

    return manifest, evaluation, testing, scores, predictions


def predict_synthetic_snapshots(snapshots):
    snapshots = list(snapshots)
    if not snapshots:
        return []

    estimator, manifest, _ = load_synthetic_bundle()
    if any(
        snapshot.version_esquema != FEATURE_SCHEMA_VERSION
        or not isinstance(snapshot.valores, dict)
        or set(snapshot.valores) != set(FEATURE_NAMES)
        for snapshot in snapshots
    ):
        raise ValidationError(
            'Los registros de la demostración no coinciden con el esquema del modelo sintético.'
        )

    features = np.asarray(
        [[snapshot.valores[name] for name in FEATURE_NAMES] for snapshot in snapshots],
        dtype=float,
    )
    scores = estimator.decision_function(features)
    return [
        {
            'score': float(score),
            'predicted_anomaly': bool(score < manifest['threshold']),
        }
        for score in scores
    ]
