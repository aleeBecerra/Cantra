from django.core.management.base import BaseCommand, CommandError
from django.core.exceptions import ValidationError

from cantra import synthetic_model
from cantra.synthetic_model import predict_synthetic_test_set


class Command(BaseCommand):
    help = 'Carga el artefacto sintético guardado y predice el conjunto de prueba sin acceder a PostgreSQL.'

    def handle(self, *args, **options):
        try:
            manifest, _, _, scores, predictions = predict_synthetic_test_set()
        except (ValidationError, OSError, ValueError, KeyError) as exc:
            raise CommandError(f'No se pudo recuperar el modelo sintético: {exc}') from exc

        self.stdout.write(self.style.SUCCESS('Artefacto cargado e inferencia completada en este proceso.'))
        self.stdout.write(f'Versión: {manifest["model_version"]}')
        self.stdout.write(f'Integridad SHA-256 verificada: {manifest["artifact_sha256"]}')
        self.stdout.write(
            'Modelo sintético recuperado en el arranque de Django: '
            f'{"sí" if synthetic_model.SYNTHETIC_ESTIMATOR is not None else "no"}'
        )
        self.stdout.write(f'Registros de prueba puntuados: {len(scores)}')
        self.stdout.write(f'Posibles anomalías según umbral guardado: {sum(predictions)}')
        self.stdout.write('PostgreSQL: no consultado; datos: únicamente sintéticos.')
