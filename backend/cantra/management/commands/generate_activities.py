from datetime import date

from django.core.management.base import BaseCommand, CommandError

from cantra.services import generate_activities


class Command(BaseCommand):
    help = 'Genera de forma idempotente las actividades de alimentación de una fecha.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--fecha',
            help='Fecha local America/Lima en formato AAAA-MM-DD; por defecto, hoy.',
        )

    def handle(self, *args, **options):
        target = None
        if options['fecha']:
            try:
                target = date.fromisoformat(options['fecha'])
            except ValueError as exc:
                raise CommandError('La fecha debe usar el formato AAAA-MM-DD.') from exc
        created = generate_activities(target)
        self.stdout.write(self.style.SUCCESS(f'Actividades nuevas generadas: {len(created)}'))
