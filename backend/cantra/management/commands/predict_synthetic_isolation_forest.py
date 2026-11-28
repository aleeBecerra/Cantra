import json

import numpy as np
from django.core.management.base import BaseCommand, CommandError
from django.core.exceptions import ValidationError

from cantra import synthetic_model
from cantra.synthetic_model import EVALUATION_PATH, FEATURE_NAMES, load_synthetic_bundle


class Command(BaseCommand):
    help = 'Carga el artefacto sintético guardado y predice el conjunto de prueba sin acceder a PostgreSQL.'

    def handle(self, *args, **options):
        try:
            estimator, manifest, dataset = load_synthetic_bundle()
        except (ValidationError, OSError, ValueError) as exc:
            raise CommandError(f'No se pudo recuperar el modelo sintético: {exc}') from exc
        try:
            evaluation = json.loads(EVALUATION_PATH.read_text(encoding='utf-8'))
        except (OSError, ValueError) as exc:
            raise CommandError(f'No se pudo recuperar la evaluación sintética: {exc}') from exc

        records = dataset['records']
        training_count = dataset['partition_counts']['training']
        calibration_count = dataset['partition_counts']['calibration']
        test_start = training_count + calibration_count
        testing = records[test_start:]
        features = np.asarray(
            [[record['features'][name] for name in FEATURE_NAMES] for record in testing],
            dtype=float,
        )
        scores = estimator.decision_function(features)
        predictions = (scores < manifest['threshold']).astype(int)
        if predictions.tolist() != evaluation['test_predictions']:
            raise CommandError('Las predicciones del artefacto recuperado no coinciden con la evaluación guardada.')

        self.stdout.write(self.style.SUCCESS('Artefacto cargado e inferencia completada en este proceso.'))
        self.stdout.write(f'Versión: {manifest["model_version"]}')
        self.stdout.write(f'Integridad SHA-256 verificada: {manifest["artifact_sha256"]}')
        self.stdout.write(
            'Modelo sintético recuperado en el arranque de Django: '
            f'{"sí" if synthetic_model.SYNTHETIC_ESTIMATOR is not None else "no"}'
        )
        self.stdout.write(f'Registros de prueba puntuados: {len(scores)}')
        self.stdout.write(f'Posibles anomalías según umbral guardado: {int(predictions.sum())}')
        self.stdout.write('PostgreSQL: no consultado; datos: únicamente sintéticos.')
