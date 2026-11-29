import signal
from django.core.management.base import BaseCommand
from studio.worker.worker import run_worker, _stop_event


class Command(BaseCommand):
    help = "Run the Viral Clipper background extraction worker"

    def handle(self, *args, **options):
        self.stdout.write(self.style.SUCCESS("Viral Clipper worker started. Press Ctrl+C to stop."))

        def stop(signum, frame):
            _stop_event.set()

        signal.signal(signal.SIGINT, stop)
        signal.signal(signal.SIGTERM, stop)
        run_worker()
        self.stdout.write(self.style.SUCCESS("Viral Clipper worker stopped."))
